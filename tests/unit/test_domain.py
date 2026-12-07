from datetime import UTC, datetime, timedelta

import pytest

from tickets.domain import (
    DESCRIPTION_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    Priority,
    Ticket,
    ValidationError,
    sla_due_at,
)

OPENED_AT = datetime(2026, 1, 10, 9, 0, tzinfo=UTC)
TICKET_ID = "5f0c6d1e-8a51-4c43-9d55-1b2f3c4d5e6f"


class TestPriority:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("baixa", Priority.BAIXA),
            ("media", Priority.MEDIA),
            ("média", Priority.MEDIA),
            ("alta", Priority.ALTA),
            ("critica", Priority.CRITICA),
            ("crítica", Priority.CRITICA),
            ("  CRÍTICA ", Priority.CRITICA),
        ],
    )
    def test_parse_aceita_codigos_com_e_sem_acento(self, raw, expected):
        assert Priority.parse(raw) is expected

    @pytest.mark.parametrize("raw", ["urgentissima", "", "   ", None, 3])
    def test_parse_rejeita_prioridade_desconhecida(self, raw):
        with pytest.raises(ValidationError, match="prioridade"):
            Priority.parse(raw)


class TestSlaPolicy:
    @pytest.mark.parametrize(
        ("priority", "hours"),
        [
            (Priority.CRITICA, 4),
            (Priority.ALTA, 8),
            (Priority.MEDIA, 24),
            (Priority.BAIXA, 72),
        ],
    )
    def test_prazo_em_horas_corridas_por_prioridade(self, priority, hours):
        assert sla_due_at(priority, OPENED_AT) == OPENED_AT + timedelta(hours=hours)

    def test_chamado_critico_aberto_as_9h_vence_as_13h(self):
        assert sla_due_at(Priority.CRITICA, OPENED_AT) == datetime(2026, 1, 10, 13, tzinfo=UTC)

    def test_chamado_baixo_vence_tres_dias_depois(self):
        assert sla_due_at(Priority.BAIXA, OPENED_AT) == datetime(2026, 1, 13, 9, tzinfo=UTC)


class TestTicketOpen:
    def open(self, **overrides):
        props = {
            "ticket_id": TICKET_ID,
            "title": "Impressora não imprime",
            "description": "Fila travada desde cedo",
            "priority": Priority.ALTA,
            "opened_at": OPENED_AT,
        }
        props.update(overrides)
        return Ticket.open(**props)

    def test_abre_chamado_com_status_aberto_e_prazo_de_sla(self):
        ticket = self.open()
        assert ticket.id == TICKET_ID
        assert ticket.status == "aberto"
        assert ticket.priority is Priority.ALTA
        assert ticket.opened_at == OPENED_AT
        assert ticket.sla_due_at == datetime(2026, 1, 10, 17, tzinfo=UTC)

    def test_remove_espacos_das_pontas(self):
        ticket = self.open(title="  Sem rede  ", description="  Cabo solto \n")
        assert ticket.title == "Sem rede"
        assert ticket.description == "Cabo solto"

    @pytest.mark.parametrize("title", ["", "   ", None, 42])
    def test_rejeita_titulo_vazio_ou_ausente(self, title):
        with pytest.raises(ValidationError, match="título"):
            self.open(title=title)

    def test_rejeita_titulo_longo_demais(self):
        self.open(title="x" * TITLE_MAX_LENGTH)
        with pytest.raises(ValidationError, match="título"):
            self.open(title="x" * (TITLE_MAX_LENGTH + 1))

    def test_rejeita_descricao_vazia_ou_longa_demais(self):
        self.open(description="x" * DESCRIPTION_MAX_LENGTH)
        with pytest.raises(ValidationError, match="descrição"):
            self.open(description=" ")
        with pytest.raises(ValidationError, match="descrição"):
            self.open(description="x" * (DESCRIPTION_MAX_LENGTH + 1))

    def test_exige_instante_com_fuso(self):
        with pytest.raises(ValueError):
            self.open(opened_at=datetime(2026, 1, 10, 9, 0))

    def test_representacao_publica_em_iso_8601_utc(self):
        assert self.open().to_dict() == {
            "id": TICKET_ID,
            "title": "Impressora não imprime",
            "description": "Fila travada desde cedo",
            "priority": "alta",
            "status": "aberto",
            "openedAt": "2026-01-10T09:00:00.000Z",
            "slaDueAt": "2026-01-10T17:00:00.000Z",
        }

    def test_reconstroi_a_partir_da_representacao(self):
        ticket = self.open()
        assert Ticket.from_dict(ticket.to_dict()) == ticket
