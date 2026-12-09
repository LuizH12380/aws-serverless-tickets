"""Domínio do contexto Atendimento: chamado, prioridade e política de SLA.

Módulo puro: não conhece AWS, HTTP nem DynamoDB.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

TITLE_MAX_LENGTH = 120
DESCRIPTION_MAX_LENGTH = 5000
REASON_MAX_LENGTH = 500
RESOLUTION_MAX_LENGTH = 1000
MAX_PRIORITY_CHANGES = 50
STATUS_ABERTO = "aberto"
STATUS_FECHADO = "fechado"


class ValidationError(ValueError):
    """Uma invariante do domínio foi violada pela entrada recebida."""


class HistoryLimitError(Exception):
    """O chamado já atingiu o número máximo de mudanças de prioridade (ADR 0004)."""


class TicketClosedError(Exception):
    """A operação exige um chamado aberto, mas ele já está fechado (ADR 0006)."""


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


class Priority(Enum):
    """Grau de urgência de um chamado (value object)."""

    BAIXA = "baixa"
    MEDIA = "media"
    ALTA = "alta"
    CRITICA = "critica"

    @classmethod
    def parse(cls, raw: object) -> Priority:
        """Aceita os códigos com ou sem acento, em qualquer caixa ("Crítica" -> CRITICA)."""
        if isinstance(raw, str):
            normalized = _strip_accents(raw.strip().lower())
            for priority in cls:
                if priority.value == normalized:
                    return priority
        codes = ", ".join(p.value for p in cls)
        raise ValidationError(f"prioridade inválida: {raw!r} (use {codes})")


SLA_HOURS: dict[Priority, int] = {
    Priority.CRITICA: 4,
    Priority.ALTA: 8,
    Priority.MEDIA: 24,
    Priority.BAIXA: 72,
}


def sla_due_at(priority: Priority, opened_at: datetime) -> datetime:
    """Prazo de SLA: abertura + horas corridas conforme a prioridade."""
    return opened_at + timedelta(hours=SLA_HOURS[priority])


def _require_text(field: str, value: object, max_length: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} é obrigatório")
    text = value.strip()
    if len(text) > max_length:
        raise ValidationError(f"{field} deve ter no máximo {max_length} caracteres")
    return text


def to_iso(instant: datetime) -> str:
    """ISO 8601 em UTC com milissegundos e sufixo Z (mesmo formato do support-tickets-api)."""
    return instant.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def from_iso(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def _optional_text(field: str, value: object, max_length: int) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} deve ser texto")
    text = value.strip()
    if len(text) > max_length:
        raise ValidationError(f"{field} deve ter no máximo {max_length} caracteres")
    return text


def _require_aware(instant: datetime, name: str) -> None:
    if instant.tzinfo is None:
        raise ValueError(f"{name} precisa ter fuso horário")


@dataclass(frozen=True, slots=True)
class PriorityChange:
    """Entrada do histórico de prioridade (value object)."""

    from_priority: Priority
    to_priority: Priority
    changed_at: datetime
    reason: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "from": self.from_priority.value,
            "to": self.to_priority.value,
            "changedAt": to_iso(self.changed_at),
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PriorityChange:
        return cls(
            from_priority=Priority(data["from"]),
            to_priority=Priority(data["to"]),
            changed_at=from_iso(data["changedAt"]),
            reason=data.get("reason"),
        )


@dataclass(frozen=True, slots=True)
class Ticket:
    """Chamado: agregado raiz do contexto Atendimento."""

    id: str
    title: str
    description: str
    priority: Priority
    status: str
    opened_at: datetime
    sla_due_at: datetime
    priority_history: tuple[PriorityChange, ...] = ()
    closed_at: datetime | None = None
    resolution: str | None = None

    @classmethod
    def open(
        cls,
        *,
        ticket_id: str,
        title: object,
        description: object,
        priority: Priority,
        opened_at: datetime,
    ) -> Ticket:
        _require_aware(opened_at, "opened_at")
        return cls(
            id=ticket_id,
            title=_require_text("título", title, TITLE_MAX_LENGTH),
            description=_require_text("descrição", description, DESCRIPTION_MAX_LENGTH),
            priority=priority,
            status=STATUS_ABERTO,
            opened_at=opened_at.astimezone(UTC),
            sla_due_at=sla_due_at(priority, opened_at).astimezone(UTC),
        )

    def change_priority(
        self, new_priority: Priority, *, changed_at: datetime, reason: object = None
    ) -> Ticket:
        """Nova prioridade com prazo recalculado a partir da abertura e entrada no histórico.

        Mesma prioridade devolve o próprio chamado (operação idempotente, sem histórico).
        """
        _require_aware(changed_at, "changed_at")
        self._require_open()
        clean_reason = _optional_text("motivo", reason, REASON_MAX_LENGTH)
        if new_priority is self.priority:
            return self
        if len(self.priority_history) >= MAX_PRIORITY_CHANGES:
            raise HistoryLimitError(
                f"chamado já teve {MAX_PRIORITY_CHANGES} mudanças de prioridade"
            )
        change = PriorityChange(
            from_priority=self.priority,
            to_priority=new_priority,
            changed_at=changed_at.astimezone(UTC),
            reason=clean_reason,
        )
        return replace(
            self,
            priority=new_priority,
            sla_due_at=sla_due_at(new_priority, self.opened_at),
            priority_history=(*self.priority_history, change),
        )

    @property
    def is_closed(self) -> bool:
        return self.status == STATUS_FECHADO

    def is_overdue(self, now: datetime) -> bool:
        """Aberto com o prazo de SLA já ultrapassado em `now`."""
        return not self.is_closed and self.sla_due_at < now

    def _require_open(self) -> None:
        if self.is_closed:
            raise TicketClosedError(f"chamado {self.id!r} já está fechado")

    def close(self, *, closed_at: datetime, resolution: object = None) -> Ticket:
        """Fecha o chamado registrando o instante e a resolução opcional (ADR 0006)."""
        _require_aware(closed_at, "closed_at")
        self._require_open()
        return replace(
            self,
            status=STATUS_FECHADO,
            closed_at=closed_at.astimezone(UTC),
            resolution=_optional_text("resolução", resolution, RESOLUTION_MAX_LENGTH),
        )

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "priority": self.priority.value,
            "status": self.status,
            "openedAt": to_iso(self.opened_at),
            "slaDueAt": to_iso(self.sla_due_at),
            "priorityHistory": [change.to_dict() for change in self.priority_history],
        }
        if self.closed_at is not None:
            data["closedAt"] = to_iso(self.closed_at)
            data["resolution"] = self.resolution
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Ticket:
        return cls(
            id=data["id"],
            title=data["title"],
            description=data["description"],
            priority=Priority(data["priority"]),
            status=data["status"],
            opened_at=from_iso(data["openedAt"]),
            sla_due_at=from_iso(data["slaDueAt"]),
            priority_history=tuple(
                PriorityChange.from_dict(change) for change in data.get("priorityHistory") or ()
            ),
            closed_at=from_iso(data["closedAt"]) if data.get("closedAt") else None,
            resolution=data.get("resolution"),
        )
