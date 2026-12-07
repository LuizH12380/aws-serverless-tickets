"""Porta e adaptadores de persistência de chamados.

Desenho de chaves (ADR 0003): pk = "TICKET#<id>", sk = "TICKET".
Índice esparso gsi1 (ADR 0005): gsi1pk = "STATUS#aberto#<shard>", gsi1sk = slaDueAt.
"""

from __future__ import annotations

import heapq
import zlib
from typing import Any, Protocol

from tickets.domain import STATUS_ABERTO, Priority, PriorityChange, Ticket

ENTITY_TYPE = "Ticket"
OPEN_INDEX = "gsi1"
OPEN_SHARDS = 4
DEFAULT_LIST_LIMIT = 50
_KEY_ATTRIBUTES = ("pk", "sk", "entityType", "gsi1pk", "gsi1sk")


class DuplicateTicketError(Exception):
    """Já existe um chamado com o mesmo id."""


class ConcurrentModificationError(Exception):
    """O chamado mudou (ou sumiu) entre a leitura e a gravação."""


class TicketRepository(Protocol):
    def add(self, ticket: Ticket) -> None: ...

    def get(self, ticket_id: str) -> Ticket | None: ...

    def list_open(
        self, *, priority: Priority | None = None, limit: int = DEFAULT_LIST_LIMIT
    ) -> list[Ticket]:
        """Chamados abertos ordenados por (slaDueAt, id), opcionalmente de uma prioridade."""
        ...

    def update_priority(self, ticket: Ticket, *, expected_priority: Priority) -> None:
        """Grava a prioridade, o prazo e a última entrada do histórico de `ticket`.

        Só grava se a prioridade atual ainda for `expected_priority` (concorrência otimista).
        """
        ...


def open_shard(ticket_id: str) -> int:
    """Shard estável do chamado no gsi1 (write sharding, ADR 0005)."""
    return zlib.crc32(ticket_id.encode()) % OPEN_SHARDS


def _open_partition(shard: int) -> str:
    return f"STATUS#{STATUS_ABERTO}#{shard}"


def _sort_key(ticket: Ticket) -> tuple[Any, str]:
    return (ticket.sla_due_at, ticket.id)


def _last_change(ticket: Ticket, expected_priority: Priority) -> PriorityChange:
    if not ticket.priority_history:
        raise ValueError("chamado sem mudança de prioridade para gravar")
    change = ticket.priority_history[-1]
    if change.from_priority is not expected_priority or change.to_priority is not ticket.priority:
        raise ValueError("última mudança do histórico não corresponde à prioridade esperada")
    return change


def ticket_key(ticket_id: str) -> dict[str, str]:
    return {"pk": f"TICKET#{ticket_id}", "sk": "TICKET"}


class InMemoryTicketRepository:
    """Dublê para testes de handler."""

    def __init__(self) -> None:
        self.items: dict[str, Ticket] = {}

    def add(self, ticket: Ticket) -> None:
        if ticket.id in self.items:
            raise DuplicateTicketError(ticket.id)
        self.items[ticket.id] = ticket

    def get(self, ticket_id: str) -> Ticket | None:
        return self.items.get(ticket_id)

    def update_priority(self, ticket: Ticket, *, expected_priority: Priority) -> None:
        _last_change(ticket, expected_priority)
        current = self.items.get(ticket.id)
        if current is None or current.priority is not expected_priority:
            raise ConcurrentModificationError(ticket.id)
        self.items[ticket.id] = ticket

    def list_open(
        self, *, priority: Priority | None = None, limit: int = DEFAULT_LIST_LIMIT
    ) -> list[Ticket]:
        matching = [
            t
            for t in self.items.values()
            if t.status == STATUS_ABERTO and (priority is None or t.priority is priority)
        ]
        return sorted(matching, key=_sort_key)[:limit]


class DynamoDbTicketRepository:
    """Adaptador DynamoDB. Recebe um `Table` do boto3 (resource API)."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def add(self, ticket: Ticket) -> None:
        data = ticket.to_dict()
        item = {**ticket_key(ticket.id), "entityType": ENTITY_TYPE, **data}
        if ticket.status == STATUS_ABERTO:
            item["gsi1pk"] = _open_partition(open_shard(ticket.id))
            item["gsi1sk"] = data["slaDueAt"]
        try:
            self._table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        except self._table.meta.client.exceptions.ConditionalCheckFailedException as exc:
            raise DuplicateTicketError(ticket.id) from exc

    def get(self, ticket_id: str) -> Ticket | None:
        response = self._table.get_item(Key=ticket_key(ticket_id))
        item = response.get("Item")
        if item is None:
            return None
        return _from_item(item)

    def list_open(
        self, *, priority: Priority | None = None, limit: int = DEFAULT_LIST_LIMIT
    ) -> list[Ticket]:
        """Consulta em leque nos shards do gsi1 e intercala os resultados (ADR 0005)."""
        per_shard = [self._query_shard(shard, priority, limit) for shard in range(OPEN_SHARDS)]
        return list(heapq.merge(*per_shard, key=_sort_key))[:limit]

    def _query_shard(self, shard: int, priority: Priority | None, limit: int) -> list[Ticket]:
        params: dict[str, Any] = {
            "IndexName": OPEN_INDEX,
            "KeyConditionExpression": "gsi1pk = :pk",
            "ExpressionAttributeValues": {":pk": _open_partition(shard)},
            "ScanIndexForward": True,
            "Limit": limit,
        }
        if priority is not None:
            params["FilterExpression"] = "priority = :priority"
            params["ExpressionAttributeValues"][":priority"] = priority.value
        tickets: list[Ticket] = []
        # Limit vale antes do filtro: continua paginando até ter `limit` itens ou acabar.
        while True:
            response = self._table.query(**params)
            tickets.extend(_from_item(item) for item in response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if len(tickets) >= limit or not last_key:
                break
            params["ExclusiveStartKey"] = last_key
        # Dentro de um shard o índice ordena só por gsi1sk; o desempate por id é feito aqui.
        return sorted(tickets, key=_sort_key)[:limit]

    def update_priority(self, ticket: Ticket, *, expected_priority: Priority) -> None:
        """Um único `UpdateItem` atômico (ADR 0004): prioridade + prazo + histórico."""
        change = _last_change(ticket, expected_priority)
        try:
            self._table.update_item(
                Key=ticket_key(ticket.id),
                UpdateExpression=(
                    "SET priority = :to, slaDueAt = :sla, gsi1sk = :sla, "
                    "priorityHistory = list_append(if_not_exists(priorityHistory, :empty), :entry)"
                ),
                ConditionExpression="attribute_exists(pk) AND priority = :from",
                ExpressionAttributeValues={
                    ":to": ticket.priority.value,
                    ":from": expected_priority.value,
                    ":sla": ticket.to_dict()["slaDueAt"],
                    ":empty": [],
                    ":entry": [change.to_dict()],
                },
            )
        except self._table.meta.client.exceptions.ConditionalCheckFailedException as exc:
            raise ConcurrentModificationError(ticket.id) from exc


def _from_item(item: dict[str, Any]) -> Ticket:
    return Ticket.from_dict({k: v for k, v in item.items() if k not in _KEY_ATTRIBUTES})
