"""Porta e adaptadores de persistência de chamados.

Desenho de chaves (ADR 0003): pk = "TICKET#<id>", sk = "TICKET".
"""

from __future__ import annotations

from typing import Any, Protocol

from tickets.domain import Priority, PriorityChange, Ticket

ENTITY_TYPE = "Ticket"
_KEY_ATTRIBUTES = ("pk", "sk", "entityType")


class DuplicateTicketError(Exception):
    """Já existe um chamado com o mesmo id."""


class ConcurrentModificationError(Exception):
    """O chamado mudou (ou sumiu) entre a leitura e a gravação."""


class TicketRepository(Protocol):
    def add(self, ticket: Ticket) -> None: ...

    def get(self, ticket_id: str) -> Ticket | None: ...

    def update_priority(self, ticket: Ticket, *, expected_priority: Priority) -> None:
        """Grava a prioridade, o prazo e a última entrada do histórico de `ticket`.

        Só grava se a prioridade atual ainda for `expected_priority` (concorrência otimista).
        """
        ...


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


class DynamoDbTicketRepository:
    """Adaptador DynamoDB. Recebe um `Table` do boto3 (resource API)."""

    def __init__(self, table: Any) -> None:
        self._table = table

    def add(self, ticket: Ticket) -> None:
        item = {**ticket_key(ticket.id), "entityType": ENTITY_TYPE, **ticket.to_dict()}
        try:
            self._table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        except self._table.meta.client.exceptions.ConditionalCheckFailedException as exc:
            raise DuplicateTicketError(ticket.id) from exc

    def get(self, ticket_id: str) -> Ticket | None:
        response = self._table.get_item(Key=ticket_key(ticket_id))
        item = response.get("Item")
        if item is None:
            return None
        data = {k: v for k, v in item.items() if k not in _KEY_ATTRIBUTES}
        return Ticket.from_dict(data)

    def update_priority(self, ticket: Ticket, *, expected_priority: Priority) -> None:
        """Um único `UpdateItem` atômico (ADR 0004): prioridade + prazo + histórico."""
        change = _last_change(ticket, expected_priority)
        try:
            self._table.update_item(
                Key=ticket_key(ticket.id),
                UpdateExpression=(
                    "SET priority = :to, slaDueAt = :sla, "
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
