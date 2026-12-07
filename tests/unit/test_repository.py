from datetime import UTC, datetime, timedelta

import boto3
import pytest
from moto import mock_aws

from tickets.domain import Priority, Ticket
from tickets.repository import (
    ConcurrentModificationError,
    DuplicateTicketError,
    DynamoDbTicketRepository,
    InMemoryTicketRepository,
    ticket_key,
)

TABLE = "tickets-test"


def make_ticket(ticket_id="5f0c6d1e-8a51-4c43-9d55-1b2f3c4d5e6f", title="Sem rede"):
    return Ticket.open(
        ticket_id=ticket_id,
        title=title,
        description="Cabo solto",
        priority=Priority.CRITICA,
        opened_at=datetime(2026, 1, 10, 9, 0, tzinfo=UTC),
    )


@pytest.fixture
def dynamodb_table():
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="us-east-1")
        table = resource.create_table(
            TableName=TABLE,
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield table


@pytest.fixture(params=["memoria", "dynamodb"])
def repository(request):
    if request.param == "memoria":
        return InMemoryTicketRepository()
    table = request.getfixturevalue("dynamodb_table")
    return DynamoDbTicketRepository(table)


def test_chave_de_particao_prefixada_pelo_tipo():
    assert ticket_key("abc") == {"pk": "TICKET#abc", "sk": "TICKET"}


def test_grava_e_recupera_chamado(repository):
    ticket = make_ticket()
    repository.add(ticket)
    assert repository.get(ticket.id) == ticket


def test_retorna_none_para_chamado_inexistente(repository):
    assert repository.get("00000000-0000-4000-8000-000000000000") is None


def test_nao_sobrescreve_chamado_existente(repository):
    repository.add(make_ticket(title="Original"))
    with pytest.raises(DuplicateTicketError):
        repository.add(make_ticket(title="Impostor"))
    assert repository.get(make_ticket().id).title == "Original"


def test_item_dynamodb_segue_o_desenho_de_chaves_do_adr(dynamodb_table):
    ticket = make_ticket()
    DynamoDbTicketRepository(dynamodb_table).add(ticket)
    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert item["pk"] == f"TICKET#{ticket.id}"
    assert item["sk"] == "TICKET"
    assert item["entityType"] == "Ticket"
    assert item["priority"] == "critica"
    assert item["slaDueAt"] == "2026-01-10T13:00:00.000Z"


CHANGED_AT = datetime(2026, 1, 10, 10, 0, tzinfo=UTC)


def test_grava_mudanca_de_prioridade_com_historico(repository):
    ticket = make_ticket()
    repository.add(ticket)
    changed = ticket.change_priority(Priority.BAIXA, changed_at=CHANGED_AT, reason="Contornado")

    repository.update_priority(changed, expected_priority=Priority.CRITICA)

    assert repository.get(ticket.id) == changed


def test_mudancas_sucessivas_acumulam_historico(repository):
    ticket = make_ticket()
    repository.add(ticket)
    first = ticket.change_priority(Priority.ALTA, changed_at=CHANGED_AT)
    repository.update_priority(first, expected_priority=Priority.CRITICA)
    second = first.change_priority(Priority.MEDIA, changed_at=CHANGED_AT + timedelta(hours=1))
    repository.update_priority(second, expected_priority=Priority.ALTA)

    stored = repository.get(ticket.id)
    assert stored == second
    assert len(stored.priority_history) == 2


def test_conflito_quando_prioridade_mudou_depois_da_leitura(repository):
    ticket = make_ticket()
    repository.add(ticket)
    # Duas requisições leram o chamado como "critica"; a primeira grava "alta".
    winner = ticket.change_priority(Priority.ALTA, changed_at=CHANGED_AT)
    loser = ticket.change_priority(Priority.BAIXA, changed_at=CHANGED_AT)
    repository.update_priority(winner, expected_priority=Priority.CRITICA)

    with pytest.raises(ConcurrentModificationError):
        repository.update_priority(loser, expected_priority=Priority.CRITICA)

    assert repository.get(ticket.id) == winner


def test_conflito_quando_chamado_nao_existe(repository):
    changed = make_ticket().change_priority(Priority.ALTA, changed_at=CHANGED_AT)
    with pytest.raises(ConcurrentModificationError):
        repository.update_priority(changed, expected_priority=Priority.CRITICA)
    assert repository.get(changed.id) is None


class _SpyTable:
    """Registra as operações chamadas na tabela e repassa para o moto."""

    def __init__(self, table):
        self._table = table
        self.meta = table.meta
        self.calls = []

    def __getattr__(self, name):
        self.calls.append(name)
        return getattr(self._table, name)


def test_mudanca_e_um_unico_update_item_que_preserva_os_demais_atributos(dynamodb_table):
    ticket = make_ticket()
    DynamoDbTicketRepository(dynamodb_table).add(ticket)
    spy = _SpyTable(dynamodb_table)
    changed = ticket.change_priority(Priority.MEDIA, changed_at=CHANGED_AT, reason="Contornado")

    DynamoDbTicketRepository(spy).update_priority(changed, expected_priority=Priority.CRITICA)

    assert spy.calls == ["update_item"]
    item = dynamodb_table.get_item(Key=ticket_key(ticket.id))["Item"]
    assert item["priority"] == "media"
    assert item["slaDueAt"] == "2026-01-11T09:00:00.000Z"
    assert item["title"] == "Sem rede"
    assert item["entityType"] == "Ticket"
    assert item["priorityHistory"] == [
        {
            "from": "critica",
            "to": "media",
            "changedAt": "2026-01-10T10:00:00.000Z",
            "reason": "Contornado",
        }
    ]


def test_mudanca_sem_historico_novo_nao_grava(repository):
    ticket = make_ticket()
    repository.add(ticket)
    with pytest.raises(ValueError):
        repository.update_priority(ticket, expected_priority=Priority.CRITICA)
