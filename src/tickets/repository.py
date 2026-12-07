"""Porta e adaptadores de persistência de chamados.

Desenho de chaves (ADR 0003): pk = "TICKET#<id>", sk = "TICKET".
"""

from __future__ import annotations

from typing import Any, Protocol

from tickets.domain import Ticket

ENTITY_TYPE = "Ticket"
_KEY_ATTRIBUTES = ("pk", "sk", "entityType")


class DuplicateTicketError(Exception):
    """Já existe um chamado com o mesmo id."""


class TicketRepository(Protocol):
    def add(self, ticket: Ticket) -> None: ...

    def get(self, ticket_id: str) -> Ticket | None: ...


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
