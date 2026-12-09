from datetime import UTC, datetime, timedelta

import pytest

from tickets.domain import (
    DESCRIPTION_MAX_LENGTH,
    MAX_PRIORITY_CHANGES,
    REASON_MAX_LENGTH,
    RESOLUTION_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    HistoryLimitError,
    Priority,
    PriorityChange,
    Ticket,
    TicketClosedError,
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
            "priorityHistory": [],
        }

    def test_reconstroi_a_partir_da_representacao(self):
        ticket = self.open()
        assert Ticket.from_dict(ticket.to_dict()) == ticket

    def test_reconstroi_item_antigo_sem_historico(self):
        data = self.open().to_dict()
        del data["priorityHistory"]
        assert Ticket.from_dict(data).priority_history == ()


def open_ticket(priority=Priority.BAIXA):
    return Ticket.open(
        ticket_id=TICKET_ID,
        title="Sem rede",
        description="Switch apagado",
        priority=priority,
        opened_at=OPENED_AT,
    )


CHANGED_AT = datetime(2026, 1, 10, 10, 30, tzinfo=UTC)


class TestChangePriority:
    def test_recalcula_prazo_a_partir_da_abertura(self):
        changed = open_ticket(Priority.BAIXA).change_priority(
            Priority.CRITICA, changed_at=CHANGED_AT
        )
        assert changed.priority is Priority.CRITICA
        assert changed.sla_due_at == datetime(2026, 1, 10, 13, tzinfo=UTC)
        assert changed.opened_at == OPENED_AT

    def test_baixar_prioridade_estende_o_prazo(self):
        changed = open_ticket(Priority.CRITICA).change_priority(
            Priority.MEDIA, changed_at=CHANGED_AT
        )
        assert changed.sla_due_at == datetime(2026, 1, 11, 9, tzinfo=UTC)

    def test_registra_mudanca_no_historico(self):
        changed = open_ticket(Priority.ALTA).change_priority(
            Priority.CRITICA, changed_at=CHANGED_AT, reason="  Afeta o andar todo "
        )
        assert changed.priority_history == (
            PriorityChange(
                from_priority=Priority.ALTA,
                to_priority=Priority.CRITICA,
                changed_at=CHANGED_AT,
                reason="Afeta o andar todo",
            ),
        )

    def test_historico_acumula_na_ordem(self):
        ticket = (
            open_ticket(Priority.ALTA)
            .change_priority(Priority.CRITICA, changed_at=CHANGED_AT)
            .change_priority(Priority.MEDIA, changed_at=CHANGED_AT + timedelta(hours=1))
        )
        assert [(c.from_priority, c.to_priority) for c in ticket.priority_history] == [
            (Priority.ALTA, Priority.CRITICA),
            (Priority.CRITICA, Priority.MEDIA),
        ]

    def test_nao_altera_o_chamado_original(self):
        original = open_ticket(Priority.BAIXA)
        original.change_priority(Priority.ALTA, changed_at=CHANGED_AT)
        assert original.priority is Priority.BAIXA
        assert original.priority_history == ()

    def test_mesma_prioridade_e_no_op(self):
        ticket = open_ticket(Priority.ALTA)
        assert ticket.change_priority(Priority.ALTA, changed_at=CHANGED_AT) is ticket

    @pytest.mark.parametrize("reason", ["", "   ", None])
    def test_motivo_vazio_vira_nulo(self, reason):
        changed = open_ticket().change_priority(Priority.ALTA, changed_at=CHANGED_AT, reason=reason)
        assert changed.priority_history[0].reason is None

    def test_rejeita_motivo_longo_ou_que_nao_e_texto(self):
        ticket = open_ticket()
        ticket.change_priority(Priority.ALTA, changed_at=CHANGED_AT, reason="x" * REASON_MAX_LENGTH)
        with pytest.raises(ValidationError, match="motivo"):
            ticket.change_priority(
                Priority.ALTA, changed_at=CHANGED_AT, reason="x" * (REASON_MAX_LENGTH + 1)
            )
        with pytest.raises(ValidationError, match="motivo"):
            ticket.change_priority(Priority.ALTA, changed_at=CHANGED_AT, reason=42)

    def test_limite_de_mudancas(self):
        ticket = open_ticket(Priority.BAIXA)
        cycle = [Priority.ALTA, Priority.BAIXA]
        for i in range(MAX_PRIORITY_CHANGES):
            ticket = ticket.change_priority(cycle[i % 2], changed_at=CHANGED_AT)
        assert len(ticket.priority_history) == MAX_PRIORITY_CHANGES
        with pytest.raises(HistoryLimitError):
            ticket.change_priority(Priority.CRITICA, changed_at=CHANGED_AT)

    def test_exige_instante_com_fuso(self):
        with pytest.raises(ValueError):
            open_ticket().change_priority(Priority.ALTA, changed_at=datetime(2026, 1, 10, 10))

    def test_representacao_e_reconstrucao_do_historico(self):
        changed = open_ticket(Priority.ALTA).change_priority(
            Priority.CRITICA, changed_at=CHANGED_AT, reason="Afeta o andar todo"
        )
        data = changed.to_dict()
        assert data["priorityHistory"] == [
            {
                "from": "alta",
                "to": "critica",
                "changedAt": "2026-01-10T10:30:00.000Z",
                "reason": "Afeta o andar todo",
            }
        ]
        assert data["slaDueAt"] == "2026-01-10T13:00:00.000Z"
        assert Ticket.from_dict(data) == changed


CLOSED_AT = datetime(2026, 1, 10, 12, 15, tzinfo=UTC)


class TestClose:
    def test_fecha_chamado_aberto_com_instante_e_resolucao(self):
        closed = open_ticket().close(closed_at=CLOSED_AT, resolution="  Cabo trocado ")
        assert closed.status == "fechado"
        assert closed.is_closed
        assert closed.closed_at == CLOSED_AT
        assert closed.resolution == "Cabo trocado"

    def test_preserva_prioridade_prazo_e_historico(self):
        ticket = open_ticket(Priority.BAIXA).change_priority(Priority.ALTA, changed_at=CHANGED_AT)
        closed = ticket.close(closed_at=CLOSED_AT)
        assert closed.priority is Priority.ALTA
        assert closed.sla_due_at == ticket.sla_due_at
        assert closed.priority_history == ticket.priority_history

    @pytest.mark.parametrize("resolution", ["", "   ", None])
    def test_resolucao_e_opcional(self, resolution):
        assert open_ticket().close(closed_at=CLOSED_AT, resolution=resolution).resolution is None

    def test_rejeita_resolucao_longa_ou_que_nao_e_texto(self):
        ticket = open_ticket()
        ticket.close(closed_at=CLOSED_AT, resolution="x" * RESOLUTION_MAX_LENGTH)
        with pytest.raises(ValidationError, match="resolução"):
            ticket.close(closed_at=CLOSED_AT, resolution="x" * (RESOLUTION_MAX_LENGTH + 1))
        with pytest.raises(ValidationError, match="resolução"):
            ticket.close(closed_at=CLOSED_AT, resolution=42)

    def test_nao_fecha_duas_vezes(self):
        closed = open_ticket().close(closed_at=CLOSED_AT)
        with pytest.raises(TicketClosedError):
            closed.close(closed_at=CLOSED_AT + timedelta(hours=1))

    def test_nao_muda_prioridade_de_chamado_fechado(self):
        closed = open_ticket(Priority.BAIXA).close(closed_at=CLOSED_AT)
        with pytest.raises(TicketClosedError):
            closed.change_priority(Priority.CRITICA, changed_at=CLOSED_AT)

    def test_exige_instante_com_fuso(self):
        with pytest.raises(ValueError):
            open_ticket().close(closed_at=datetime(2026, 1, 10, 12))

    def test_aberto_nao_expoe_campos_de_fechamento(self):
        data = open_ticket().to_dict()
        assert "closedAt" not in data
        assert "resolution" not in data

    def test_representacao_e_reconstrucao_do_fechado(self):
        closed = open_ticket().close(closed_at=CLOSED_AT, resolution="Cabo trocado")
        data = closed.to_dict()
        assert data["status"] == "fechado"
        assert data["closedAt"] == "2026-01-10T12:15:00.000Z"
        assert data["resolution"] == "Cabo trocado"
        assert Ticket.from_dict(data) == closed


class TestOverdue:
    def test_vencido_quando_o_prazo_ja_passou(self):
        ticket = open_ticket(Priority.CRITICA)  # vence 13:00
        assert ticket.is_overdue(datetime(2026, 1, 10, 13, 0, 1, tzinfo=UTC))
        assert not ticket.is_overdue(datetime(2026, 1, 10, 13, 0, tzinfo=UTC))
        assert not ticket.is_overdue(datetime(2026, 1, 10, 12, tzinfo=UTC))

    def test_fechado_nunca_esta_vencido(self):
        closed = open_ticket(Priority.CRITICA).close(closed_at=CLOSED_AT)
        assert not closed.is_overdue(datetime(2026, 2, 1, tzinfo=UTC))
