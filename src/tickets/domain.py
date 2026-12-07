"""Domínio do contexto Atendimento: chamado, prioridade e política de SLA.

Módulo puro: não conhece AWS, HTTP nem DynamoDB.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

TITLE_MAX_LENGTH = 120
DESCRIPTION_MAX_LENGTH = 5000
STATUS_ABERTO = "aberto"


class ValidationError(ValueError):
    """Uma invariante do domínio foi violada pela entrada recebida."""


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
        if opened_at.tzinfo is None:
            raise ValueError("opened_at precisa ter fuso horário")
        return cls(
            id=ticket_id,
            title=_require_text("título", title, TITLE_MAX_LENGTH),
            description=_require_text("descrição", description, DESCRIPTION_MAX_LENGTH),
            priority=priority,
            status=STATUS_ABERTO,
            opened_at=opened_at.astimezone(UTC),
            sla_due_at=sla_due_at(priority, opened_at).astimezone(UTC),
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "priority": self.priority.value,
            "status": self.status,
            "openedAt": to_iso(self.opened_at),
            "slaDueAt": to_iso(self.sla_due_at),
        }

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
        )
