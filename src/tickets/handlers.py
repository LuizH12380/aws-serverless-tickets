"""Handlers Lambda (integração AWS_PROXY do API Gateway REST).

`make_*_handler` recebem as dependências (repositório, relógio, gerador de id) para que os
testes usem dublês. As funções do fim do módulo (`create_ticket`, `get_ticket`, ...) são os
entrypoints configurados nas Lambdas e montam o repositório DynamoDB a partir da variável de
ambiente `TABLE_NAME`.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from tickets.domain import (
    STATUS_ABERTO,
    STATUS_FECHADO,
    HistoryLimitError,
    Priority,
    Ticket,
    TicketClosedError,
    ValidationError,
)
from tickets.repository import (
    DEFAULT_LIST_LIMIT,
    ConcurrentModificationError,
    DynamoDbTicketRepository,
    TicketRepository,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

Event = dict[str, Any]
Response = dict[str, Any]
Handler = Callable[[Event, Any], Response]
Clock = Callable[[], datetime]
IdGenerator = Callable[[], str]


def _response(status: int, body: dict[str, Any], headers: dict[str, str] | None = None) -> Response:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8", **(headers or {})},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _error(status: int, error: str, message: str) -> Response:
    return _response(status, {"error": error, "message": message})


def _system_clock() -> datetime:
    return datetime.now(UTC)


def _parse_body(event: Event, *, required: bool = True) -> dict[str, Any]:
    raw = event.get("body")
    if not raw:
        if not required:
            return {}
        raise ValidationError("corpo da requisição é obrigatório")
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError("corpo não é um JSON válido") from exc
    if not isinstance(data, dict):
        raise ValidationError("corpo deve ser um objeto JSON")
    return data


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def make_create_handler(
    repository: TicketRepository, *, clock: Clock, new_id: IdGenerator
) -> Handler:
    def handler(event: Event, _context: Any) -> Response:
        try:
            data = _parse_body(event)
            ticket = Ticket.open(
                ticket_id=new_id(),
                title=data.get("title"),
                description=data.get("description"),
                priority=Priority.parse(data.get("priority")),
                opened_at=clock(),
            )
            repository.add(ticket)
        except ValidationError as exc:
            return _error(400, "validation_error", str(exc))
        except Exception:
            logger.exception("falha ao abrir chamado")
            return _error(500, "internal_error", "erro interno")
        logger.info("chamado aberto id=%s prioridade=%s", ticket.id, ticket.priority.value)
        return _response(201, ticket.to_dict(), {"Location": f"/tickets/{ticket.id}"})

    return handler


def make_get_handler(repository: TicketRepository) -> Handler:
    def handler(event: Event, _context: Any) -> Response:
        ticket_id = (event.get("pathParameters") or {}).get("id") or ""
        not_found = _error(404, "not_found", f"chamado {ticket_id!r} não encontrado")
        if not _is_uuid(ticket_id):
            return not_found
        try:
            ticket = repository.get(ticket_id)
        except Exception:
            logger.exception("falha ao consultar chamado")
            return _error(500, "internal_error", "erro interno")
        if ticket is None:
            return not_found
        return _response(200, ticket.to_dict())

    return handler


def make_change_priority_handler(repository: TicketRepository, *, clock: Clock) -> Handler:
    """PATCH /tickets/{id}/priority — ADR 0004 (histórico no item, concorrência otimista)."""

    def handler(event: Event, _context: Any) -> Response:
        ticket_id = (event.get("pathParameters") or {}).get("id") or ""
        not_found = _error(404, "not_found", f"chamado {ticket_id!r} não encontrado")
        if not _is_uuid(ticket_id):
            return not_found
        try:
            data = _parse_body(event)
            new_priority = Priority.parse(data.get("priority"))
            current = repository.get(ticket_id)
            if current is None:
                return not_found
            changed = current.change_priority(
                new_priority, changed_at=clock(), reason=data.get("reason")
            )
            if changed is current:
                return _response(200, current.to_dict())
            repository.update_priority(changed, expected_priority=current.priority)
        except ValidationError as exc:
            return _error(400, "validation_error", str(exc))
        except (HistoryLimitError, TicketClosedError) as exc:
            return _error(409, "conflict", str(exc))
        except ConcurrentModificationError:
            return _error(409, "conflict", "chamado alterado por outra requisição; tente de novo")
        except Exception:
            logger.exception("falha ao mudar prioridade")
            return _error(500, "internal_error", "erro interno")
        logger.info(
            "prioridade alterada id=%s %s->%s",
            changed.id,
            current.priority.value,
            changed.priority.value,
        )
        return _response(200, changed.to_dict())

    return handler


def make_close_handler(repository: TicketRepository, *, clock: Clock) -> Handler:
    """POST /tickets/{id}/close — troca o chamado de índice esparso (ADR 0006)."""

    def handler(event: Event, _context: Any) -> Response:
        ticket_id = (event.get("pathParameters") or {}).get("id") or ""
        not_found = _error(404, "not_found", f"chamado {ticket_id!r} não encontrado")
        if not _is_uuid(ticket_id):
            return not_found
        try:
            data = _parse_body(event, required=False)
            current = repository.get(ticket_id)
            if current is None:
                return not_found
            closed = current.close(closed_at=clock(), resolution=data.get("resolution"))
            repository.close(closed)
        except ValidationError as exc:
            return _error(400, "validation_error", str(exc))
        except TicketClosedError as exc:
            return _error(409, "conflict", str(exc))
        except ConcurrentModificationError:
            return _error(409, "conflict", "chamado alterado por outra requisição; tente de novo")
        except Exception:
            logger.exception("falha ao fechar chamado")
            return _error(500, "internal_error", "erro interno")
        logger.info("chamado fechado id=%s", closed.id)
        return _response(200, closed.to_dict())

    return handler


MAX_LIST_LIMIT = 100
LIST_STATUSES = (STATUS_ABERTO, STATUS_FECHADO)


def _parse_limit(raw: str | None) -> int:
    if raw is None:
        return DEFAULT_LIST_LIMIT
    text = raw.strip()
    if not text.isdigit() or not 1 <= int(text) <= MAX_LIST_LIMIT:
        raise ValidationError(f"limit deve ser um inteiro entre 1 e {MAX_LIST_LIMIT}")
    return int(text)


def _parse_overdue(raw: str | None) -> bool:
    if raw is None:
        return False
    text = raw.strip().lower()
    if text not in ("true", "false"):
        raise ValidationError("overdue deve ser true ou false")
    return text == "true"


def make_list_handler(repository: TicketRepository, *, clock: Clock = _system_clock) -> Handler:
    """GET /tickets?status=<aberto|fechado>&priority=<p>&limit=<n>&overdue=<bool>.

    Abertos pelo gsi1 (ADR 0005), fechados pelo gsi2 e vencidos pela condição de chave
    `gsi1sk < agora` (ADR 0006).
    """

    def handler(event: Event, _context: Any) -> Response:
        params = event.get("queryStringParameters") or {}
        try:
            status = (params.get("status") or STATUS_ABERTO).strip().lower()
            if status not in LIST_STATUSES:
                raise ValidationError(
                    f"status {status!r} não suportado (use {' ou '.join(LIST_STATUSES)})"
                )
            raw_priority = params.get("priority")
            priority = None if raw_priority is None else Priority.parse(raw_priority)
            limit = _parse_limit(params.get("limit"))
            overdue = _parse_overdue(params.get("overdue"))
            if status == STATUS_FECHADO:
                if overdue:
                    raise ValidationError("overdue=true só vale para chamados abertos")
                tickets = repository.list_closed(priority=priority, limit=limit)
            else:
                tickets = repository.list_open(
                    priority=priority, limit=limit, due_before=clock() if overdue else None
                )
        except ValidationError as exc:
            return _error(400, "validation_error", str(exc))
        except Exception:
            logger.exception("falha ao listar chamados")
            return _error(500, "internal_error", "erro interno")
        return _response(200, {"items": [t.to_dict() for t in tickets], "count": len(tickets)})

    return handler


# --- Composition root (executado uma vez por ambiente de execução da Lambda) ---------------

_handlers: dict[str, Handler] = {}


def _build() -> dict[str, Handler]:
    import boto3  # importado aqui para o domínio/handlers não dependerem de boto3 nos testes

    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    repository = DynamoDbTicketRepository(table)
    return {
        "create": make_create_handler(
            repository, clock=_system_clock, new_id=lambda: str(uuid.uuid4())
        ),
        "get": make_get_handler(repository),
        "change_priority": make_change_priority_handler(repository, clock=_system_clock),
        "close": make_close_handler(repository, clock=_system_clock),
        "list": make_list_handler(repository, clock=_system_clock),
    }


def _handler(name: str) -> Handler:
    if not _handlers:
        _handlers.update(_build())
    return _handlers[name]


def reset_dependencies() -> None:
    """Descarta as dependências montadas (usado nos testes)."""
    _handlers.clear()


def create_ticket(event: Event, context: Any) -> Response:
    return _handler("create")(event, context)


def get_ticket(event: Event, context: Any) -> Response:
    return _handler("get")(event, context)


def change_ticket_priority(event: Event, context: Any) -> Response:
    return _handler("change_priority")(event, context)


def list_tickets(event: Event, context: Any) -> Response:
    return _handler("list")(event, context)


def close_ticket(event: Event, context: Any) -> Response:
    return _handler("close")(event, context)
