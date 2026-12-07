import base64
import json
from datetime import UTC, datetime

import boto3
import pytest
from moto import mock_aws

from tickets import handlers
from tickets.repository import InMemoryTicketRepository

NOW = datetime(2026, 1, 10, 9, 0, tzinfo=UTC)
NEW_ID = "5f0c6d1e-8a51-4c43-9d55-1b2f3c4d5e6f"
MISSING_ID = "00000000-0000-4000-8000-000000000000"


def post_event(body, *, raw=False, base64_encoded=False):
    text = body if raw else json.dumps(body)
    if base64_encoded:
        text = base64.b64encode(text.encode()).decode()
    return {
        "resource": "/tickets",
        "path": "/tickets",
        "httpMethod": "POST",
        "headers": {"content-type": "application/json"},
        "pathParameters": None,
        "body": text,
        "isBase64Encoded": base64_encoded,
    }


def get_event(ticket_id):
    return {
        "resource": "/tickets/{id}",
        "path": f"/tickets/{ticket_id}",
        "httpMethod": "GET",
        "pathParameters": {"id": ticket_id},
        "body": None,
        "isBase64Encoded": False,
    }


def body_of(response):
    assert response["headers"]["Content-Type"] == "application/json; charset=utf-8"
    return json.loads(response["body"])


VALID = {
    "title": "Impressora não imprime",
    "description": "Fila travada desde cedo",
    "priority": "alta",
}


@pytest.fixture
def repo():
    return InMemoryTicketRepository()


@pytest.fixture
def create(repo):
    return handlers.make_create_handler(repo, clock=lambda: NOW, new_id=lambda: NEW_ID)


@pytest.fixture
def get(repo):
    return handlers.make_get_handler(repo)


class TestCreateTicket:
    def test_abre_chamado_valido_e_responde_201_com_location(self, create, repo):
        response = create(post_event(VALID), None)

        assert response["statusCode"] == 201
        assert response["headers"]["Location"] == f"/tickets/{NEW_ID}"
        assert body_of(response) == {
            "id": NEW_ID,
            "title": "Impressora não imprime",
            "description": "Fila travada desde cedo",
            "priority": "alta",
            "status": "aberto",
            "openedAt": "2026-01-10T09:00:00.000Z",
            "slaDueAt": "2026-01-10T17:00:00.000Z",
        }
        assert NEW_ID in repo.items

    def test_prioridade_com_acento_e_normalizada(self, create):
        response = create(post_event({**VALID, "priority": "crítica"}), None)
        assert response["statusCode"] == 201
        assert body_of(response)["priority"] == "critica"
        assert body_of(response)["slaDueAt"] == "2026-01-10T13:00:00.000Z"

    def test_aceita_corpo_em_base64(self, create):
        response = create(post_event(VALID, base64_encoded=True), None)
        assert response["statusCode"] == 201

    @pytest.mark.parametrize(
        ("body", "raw"),
        [
            ({**VALID, "priority": "urgentissima"}, False),
            ({**VALID, "title": "   "}, False),
            ({**VALID, "title": "x" * 121}, False),
            ({k: v for k, v in VALID.items() if k != "description"}, False),
            ({k: v for k, v in VALID.items() if k != "priority"}, False),
            (["não", "é", "objeto"], False),
            ('{"title":', True),
            ("", True),
            (None, True),
        ],
        ids=[
            "prioridade-desconhecida",
            "titulo-em-branco",
            "titulo-longo",
            "sem-descricao",
            "sem-prioridade",
            "corpo-nao-objeto",
            "json-malformado",
            "corpo-vazio",
            "sem-corpo",
        ],
    )
    def test_entrada_invalida_responde_400_sem_gravar(self, create, repo, body, raw):
        response = create(post_event(body, raw=raw), None)

        assert response["statusCode"] == 400
        payload = body_of(response)
        assert payload["error"] == "validation_error"
        assert payload["message"]
        assert repo.items == {}

    def test_falha_inesperada_responde_500_sem_vazar_detalhes(self, repo):
        class BrokenRepo:
            def add(self, ticket):
                raise RuntimeError("segredo interno")

        create = handlers.make_create_handler(
            BrokenRepo(), clock=lambda: NOW, new_id=lambda: NEW_ID
        )
        response = create(post_event(VALID), None)
        assert response["statusCode"] == 500
        assert body_of(response) == {"error": "internal_error", "message": "erro interno"}


class TestGetTicket:
    def test_consulta_chamado_existente(self, create, get):
        created = body_of(create(post_event(VALID), None))

        response = get(get_event(NEW_ID), None)

        assert response["statusCode"] == 200
        assert body_of(response) == created

    @pytest.mark.parametrize("ticket_id", [MISSING_ID, "nao-e-uuid", ""])
    def test_chamado_inexistente_ou_id_invalido_responde_404(self, get, ticket_id):
        response = get(get_event(ticket_id), None)
        assert response["statusCode"] == 404
        assert body_of(response)["error"] == "not_found"

    def test_sem_path_parameters_responde_404(self, get):
        response = get({**get_event(MISSING_ID), "pathParameters": None}, None)
        assert response["statusCode"] == 404


class TestLambdaEntrypoints:
    """Os handlers exportados montam o repositório real a partir de TABLE_NAME."""

    @pytest.fixture
    def table_env(self, monkeypatch):
        with mock_aws():
            boto3.client("dynamodb", region_name="us-east-1").create_table(
                TableName="tickets-local",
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
            monkeypatch.setenv("TABLE_NAME", "tickets-local")
            handlers.reset_dependencies()
            yield
            handlers.reset_dependencies()

    def test_cria_e_consulta_pelo_dynamodb(self, table_env):
        created = handlers.create_ticket(post_event(VALID), None)
        assert created["statusCode"] == 201
        ticket_id = json.loads(created["body"])["id"]

        fetched = handlers.get_ticket(get_event(ticket_id), None)
        assert fetched["statusCode"] == 200
        assert json.loads(fetched["body"])["title"] == VALID["title"]
