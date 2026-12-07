from datetime import UTC, datetime

import boto3
import pytest
from moto import mock_aws

from tickets.domain import Priority, Ticket
from tickets.repository import (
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
