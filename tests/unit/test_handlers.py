import base64
import json
from datetime import UTC, datetime

import boto3
import pytest
from moto import mock_aws

from tickets import handlers
from tickets.domain import MAX_PRIORITY_CHANGES, Priority
from tickets.repository import ConcurrentModificationError, InMemoryTicketRepository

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


def patch_event(ticket_id, body, *, raw=False):
    return {
        "resource": "/tickets/{id}/priority",
        "path": f"/tickets/{ticket_id}/priority",
        "httpMethod": "PATCH",
        "headers": {"content-type": "application/json"},
        "pathParameters": {"id": ticket_id},
        "body": body if raw else json.dumps(body),
        "isBase64Encoded": False,
    }


def close_event(ticket_id, body=None, *, raw=False):
    return {
        "resource": "/tickets/{id}/close",
        "path": f"/tickets/{ticket_id}/close",
        "httpMethod": "POST",
        "headers": {"content-type": "application/json"},
        "pathParameters": {"id": ticket_id},
        "body": body if raw or body is None else json.dumps(body),
        "isBase64Encoded": False,
    }


def list_event(params=None):
    return {
        "resource": "/tickets",
        "path": "/tickets",
        "httpMethod": "GET",
        "queryStringParameters": params,
        "pathParameters": None,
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
            "priorityHistory": [],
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


LATER = datetime(2026, 1, 10, 10, 30, tzinfo=UTC)


class TestChangePriority:
    @pytest.fixture
    def change(self, repo):
        return handlers.make_change_priority_handler(repo, clock=lambda: LATER)

    @pytest.fixture
    def ticket_id(self, create):
        create(post_event(VALID), None)  # prioridade "alta", aberto às 9h
        return NEW_ID

    def test_muda_prioridade_recalcula_prazo_e_registra_historico(self, change, get, ticket_id):
        response = change(
            patch_event(ticket_id, {"priority": "crítica", "reason": "Afeta o andar todo"}), None
        )

        assert response["statusCode"] == 200
        body = body_of(response)
        assert body["priority"] == "critica"
        assert body["openedAt"] == "2026-01-10T09:00:00.000Z"
        assert body["slaDueAt"] == "2026-01-10T13:00:00.000Z"
        assert body["priorityHistory"] == [
            {
                "from": "alta",
                "to": "critica",
                "changedAt": "2026-01-10T10:30:00.000Z",
                "reason": "Afeta o andar todo",
            }
        ]
        assert body_of(get(get_event(ticket_id), None)) == body

    def test_motivo_e_opcional(self, change, ticket_id):
        response = change(patch_event(ticket_id, {"priority": "baixa"}), None)
        assert response["statusCode"] == 200
        assert body_of(response)["priorityHistory"][0]["reason"] is None
        assert body_of(response)["slaDueAt"] == "2026-01-13T09:00:00.000Z"

    def test_mesma_prioridade_e_idempotente_e_nao_grava(self, repo, ticket_id):
        class SpyRepo:
            updates = 0

            def get(self, ticket_id):
                return repo.get(ticket_id)

            def update_priority(self, ticket, *, expected_priority):
                SpyRepo.updates += 1

        change = handlers.make_change_priority_handler(SpyRepo(), clock=lambda: LATER)
        response = change(patch_event(ticket_id, {"priority": "Alta"}), None)

        assert response["statusCode"] == 200
        assert body_of(response)["priorityHistory"] == []
        assert SpyRepo.updates == 0

    @pytest.mark.parametrize(
        ("body", "raw"),
        [
            ({"priority": "urgentissima"}, False),
            ({}, False),
            ({"priority": "baixa", "reason": "x" * 501}, False),
            ({"priority": "baixa", "reason": 42}, False),
            (["baixa"], False),
            ('{"priority":', True),
            (None, True),
        ],
        ids=[
            "prioridade-desconhecida",
            "sem-prioridade",
            "motivo-longo",
            "motivo-nao-texto",
            "corpo-nao-objeto",
            "json-malformado",
            "sem-corpo",
        ],
    )
    def test_entrada_invalida_responde_400_sem_alterar(self, change, repo, ticket_id, body, raw):
        before = repo.get(ticket_id)
        response = change(patch_event(ticket_id, body, raw=raw), None)

        assert response["statusCode"] == 400
        assert body_of(response)["error"] == "validation_error"
        assert repo.get(ticket_id) == before

    @pytest.mark.parametrize("ticket_id", [MISSING_ID, "nao-e-uuid", ""])
    def test_chamado_inexistente_ou_id_invalido_responde_404(self, change, ticket_id):
        response = change(patch_event(ticket_id, {"priority": "alta"}), None)
        assert response["statusCode"] == 404
        assert body_of(response)["error"] == "not_found"

    def test_sem_path_parameters_responde_404(self, change):
        event = {**patch_event(MISSING_ID, {"priority": "alta"}), "pathParameters": None}
        assert change(event, None)["statusCode"] == 404

    def test_alteracao_concorrente_responde_409(self, repo, ticket_id):
        class RacingRepo:
            def get(self, ticket_id):
                return repo.get(ticket_id)

            def update_priority(self, ticket, *, expected_priority):
                raise ConcurrentModificationError(ticket.id)

        change = handlers.make_change_priority_handler(RacingRepo(), clock=lambda: LATER)
        response = change(patch_event(ticket_id, {"priority": "baixa"}), None)

        assert response["statusCode"] == 409
        assert body_of(response)["error"] == "conflict"

    def test_limite_de_mudancas_responde_409(self, change, repo, ticket_id):
        cycle = ["baixa", "alta"]
        for i in range(MAX_PRIORITY_CHANGES):
            assert (
                change(patch_event(ticket_id, {"priority": cycle[i % 2]}), None)["statusCode"]
                == 200
            )

        response = change(patch_event(ticket_id, {"priority": "critica"}), None)

        assert response["statusCode"] == 409
        assert body_of(response)["error"] == "conflict"
        assert repo.get(ticket_id).priority is Priority.ALTA

    def test_falha_inesperada_responde_500_sem_vazar_detalhes(self, ticket_id):
        class BrokenRepo:
            def get(self, ticket_id):
                raise RuntimeError("segredo interno")

        change = handlers.make_change_priority_handler(BrokenRepo(), clock=lambda: LATER)
        response = change(patch_event(ticket_id, {"priority": "baixa"}), None)
        assert response["statusCode"] == 500
        assert body_of(response) == {"error": "internal_error", "message": "erro interno"}


CLOSED_AT = datetime(2026, 1, 10, 11, 45, tzinfo=UTC)


class TestCloseTicket:
    @pytest.fixture
    def close(self, repo):
        return handlers.make_close_handler(repo, clock=lambda: CLOSED_AT)

    @pytest.fixture
    def ticket_id(self, create):
        create(post_event(VALID), None)
        return NEW_ID

    def test_fecha_chamado_aberto_com_resolucao(self, close, get, ticket_id):
        response = close(close_event(ticket_id, {"resolution": "Cabo trocado"}), None)

        assert response["statusCode"] == 200
        body = body_of(response)
        assert body["status"] == "fechado"
        assert body["closedAt"] == "2026-01-10T11:45:00.000Z"
        assert body["resolution"] == "Cabo trocado"
        assert body["priority"] == "alta"
        assert body_of(get(get_event(ticket_id), None)) == body

    @pytest.mark.parametrize("body", [None, "", "{}"], ids=["sem-corpo", "vazio", "objeto-vazio"])
    def test_corpo_e_opcional(self, close, ticket_id, body):
        response = close(close_event(ticket_id, body, raw=True), None)
        assert response["statusCode"] == 200
        assert body_of(response)["resolution"] is None

    def test_fechar_duas_vezes_responde_409_sem_alterar(self, repo, close, ticket_id):
        close(close_event(ticket_id, {"resolution": "Primeira"}), None)
        later = handlers.make_close_handler(repo, clock=lambda: CLOSED_AT.replace(hour=12))

        response = later(close_event(ticket_id, {"resolution": "Segunda"}), None)

        assert response["statusCode"] == 409
        assert body_of(response)["error"] == "conflict"
        stored = repo.get(ticket_id)
        assert stored.resolution == "Primeira"
        assert stored.closed_at == CLOSED_AT

    @pytest.mark.parametrize("ticket_id", [MISSING_ID, "nao-e-uuid"])
    def test_chamado_inexistente_ou_id_invalido_responde_404(self, close, ticket_id):
        response = close(close_event(ticket_id), None)
        assert response["statusCode"] == 404
        assert body_of(response)["error"] == "not_found"

    @pytest.mark.parametrize(
        ("body", "raw"),
        [
            ({"resolution": "x" * 1001}, False),
            ({"resolution": 42}, False),
            ('{"resolution":', True),
            ("[1, 2]", True),
        ],
        ids=["resolucao-longa", "resolucao-numero", "json-malformado", "nao-e-objeto"],
    )
    def test_entrada_invalida_responde_400_sem_alterar(self, close, repo, ticket_id, body, raw):
        response = close(close_event(ticket_id, body, raw=raw), None)
        assert response["statusCode"] == 400
        assert body_of(response)["error"] == "validation_error"
        assert repo.get(ticket_id).status == "aberto"

    def test_fechamento_concorrente_responde_409(self, repo, ticket_id):
        class RacingRepo:
            def get(self, ticket_id):
                return repo.get(ticket_id)

            def close(self, ticket):
                raise ConcurrentModificationError(ticket.id)

        close = handlers.make_close_handler(RacingRepo(), clock=lambda: CLOSED_AT)
        response = close(close_event(ticket_id), None)
        assert response["statusCode"] == 409
        assert body_of(response)["error"] == "conflict"

    def test_mudar_prioridade_de_chamado_fechado_responde_409(self, repo, close, ticket_id):
        close(close_event(ticket_id), None)
        change = handlers.make_change_priority_handler(repo, clock=lambda: CLOSED_AT)

        response = change(patch_event(ticket_id, {"priority": "critica"}), None)

        assert response["statusCode"] == 409
        assert body_of(response)["error"] == "conflict"
        assert repo.get(ticket_id).priority is Priority.ALTA

    def test_falha_inesperada_responde_500_sem_vazar_detalhes(self, ticket_id):
        class BrokenRepo:
            def get(self, ticket_id):
                raise RuntimeError("segredo interno")

        close = handlers.make_close_handler(BrokenRepo(), clock=lambda: CLOSED_AT)
        response = close(close_event(ticket_id), None)
        assert response["statusCode"] == 500
        assert body_of(response) == {"error": "internal_error", "message": "erro interno"}


LIST_IDS = {
    "baixa": "00000000-0000-4000-8000-000000000001",
    "critica": "00000000-0000-4000-8000-000000000002",
    "media": "00000000-0000-4000-8000-000000000003",
    "alta": "00000000-0000-4000-8000-000000000004",
}


class TestListTickets:
    IDS = LIST_IDS

    @pytest.fixture
    def seeded(self, repo):
        for priority, ticket_id in self.IDS.items():
            create = handlers.make_create_handler(
                repo, clock=lambda: NOW, new_id=lambda ticket_id=ticket_id: ticket_id
            )
            create(post_event({**VALID, "priority": priority}), None)
        return repo

    @pytest.fixture
    def list_(self, repo):
        return handlers.make_list_handler(repo)

    def priorities(self, response):
        return [item["priority"] for item in body_of(response)["items"]]

    @pytest.mark.parametrize("params", [None, {}, {"status": "aberto"}, {"status": "Aberto"}])
    def test_lista_abertos_do_mais_urgente_ao_menos_urgente(self, seeded, list_, params):
        response = list_(list_event(params), None)

        assert response["statusCode"] == 200
        body = body_of(response)
        assert self.priorities(response) == ["critica", "alta", "media", "baixa"]
        assert body["count"] == 4
        assert body["items"][0] == {
            "id": self.IDS["critica"],
            "title": VALID["title"],
            "description": VALID["description"],
            "priority": "critica",
            "status": "aberto",
            "openedAt": "2026-01-10T09:00:00.000Z",
            "slaDueAt": "2026-01-10T13:00:00.000Z",
            "priorityHistory": [],
        }

    def test_filtra_por_prioridade_com_acento(self, seeded, list_):
        response = list_(list_event({"priority": "média"}), None)
        assert response["statusCode"] == 200
        assert self.priorities(response) == ["media"]
        assert body_of(response)["count"] == 1

    def test_respeita_o_limite(self, seeded, list_):
        response = list_(list_event({"limit": "2"}), None)
        assert self.priorities(response) == ["critica", "alta"]
        assert body_of(response)["count"] == 2

    def test_lista_vazia(self, list_):
        response = list_(list_event(), None)
        assert response["statusCode"] == 200
        assert body_of(response) == {"items": [], "count": 0}

    def test_limite_padrao_e_50(self, repo):
        calls = []

        class SpyRepo:
            def list_open(self, *, priority=None, limit, due_before=None):
                calls.append((priority, limit, due_before))
                return []

        handlers.make_list_handler(SpyRepo())(list_event(), None)
        assert calls == [(None, 50, None)]

    def test_lista_fechados_do_mais_recente_ao_mais_antigo(self, seeded, repo, list_):
        for minute, priority in ((5, "baixa"), (1, "critica"), (9, "media")):
            closer = handlers.make_close_handler(
                repo, clock=lambda minute=minute: CLOSED_AT.replace(minute=minute)
            )
            closer(close_event(self.IDS[priority]), None)

        closed = list_(list_event({"status": "fechado"}), None)
        still_open = list_(list_event({"status": "aberto"}), None)

        assert closed["statusCode"] == 200
        assert self.priorities(closed) == ["media", "baixa", "critica"]
        assert {i["status"] for i in body_of(closed)["items"]} == {"fechado"}
        assert self.priorities(still_open) == ["alta"]

    def test_lista_fechados_com_filtro_e_limite(self, seeded, repo, list_):
        for priority in self.IDS:
            handlers.make_close_handler(repo, clock=lambda: CLOSED_AT)(
                close_event(self.IDS[priority]), None
            )
        response = list_(list_event({"status": "Fechado", "priority": "alta", "limit": "1"}), None)
        assert self.priorities(response) == ["alta"]

    @pytest.mark.parametrize("overdue", ["true", "TRUE", " True "])
    def test_lista_so_vencidos_pelo_relogio(self, seeded, repo, overdue):
        # Abertos às 9h: crítica vence às 13h e alta às 17h; às 18h as duas estão vencidas.
        list_ = handlers.make_list_handler(repo, clock=lambda: NOW.replace(hour=18))
        response = list_(list_event({"overdue": overdue}), None)
        assert response["statusCode"] == 200
        assert self.priorities(response) == ["critica", "alta"]

    def test_vencidos_repassa_o_instante_ao_repositorio(self):
        calls = []

        class SpyRepo:
            def list_open(self, *, priority=None, limit, due_before=None):
                calls.append(due_before)
                return []

        handlers.make_list_handler(SpyRepo(), clock=lambda: NOW)(
            list_event({"overdue": "true"}), None
        )
        assert calls == [NOW]

    def test_overdue_false_equivale_a_omitir(self, seeded, repo):
        list_ = handlers.make_list_handler(repo, clock=lambda: NOW.replace(hour=18))
        response = list_(list_event({"overdue": "false"}), None)
        assert self.priorities(response) == ["critica", "alta", "media", "baixa"]

    @pytest.mark.parametrize(
        "params",
        [
            {"status": "pendente"},
            {"overdue": "sim"},
            {"status": "fechado", "overdue": "true"},
            {"priority": "urgentissima"},
            {"limit": "0"},
            {"limit": "101"},
            {"limit": "abc"},
            {"limit": "2.5"},
        ],
        ids=[
            "status-nao-suportado",
            "overdue-invalido",
            "vencidos-entre-fechados",
            "prioridade-desconhecida",
            "limite-zero",
            "limite-acima",
            "limite-texto",
            "limite-decimal",
        ],
    )
    def test_parametro_invalido_responde_400(self, list_, params):
        response = list_(list_event(params), None)
        assert response["statusCode"] == 400
        assert body_of(response)["error"] == "validation_error"

    def test_falha_inesperada_responde_500_sem_vazar_detalhes(self):
        class BrokenRepo:
            def list_open(self, **_kwargs):
                raise RuntimeError("segredo interno")

        response = handlers.make_list_handler(BrokenRepo())(list_event(), None)
        assert response["statusCode"] == 500
        assert body_of(response) == {"error": "internal_error", "message": "erro interno"}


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
                    {"AttributeName": "gsi1pk", "AttributeType": "S"},
                    {"AttributeName": "gsi1sk", "AttributeType": "S"},
                    {"AttributeName": "gsi2pk", "AttributeType": "S"},
                    {"AttributeName": "gsi2sk", "AttributeType": "S"},
                ],
                GlobalSecondaryIndexes=[
                    {
                        "IndexName": index,
                        "KeySchema": [
                            {"AttributeName": f"{index}pk", "KeyType": "HASH"},
                            {"AttributeName": f"{index}sk", "KeyType": "RANGE"},
                        ],
                        "Projection": {"ProjectionType": "ALL"},
                    }
                    for index in ("gsi1", "gsi2")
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

    def test_muda_prioridade_pelo_dynamodb(self, table_env):
        ticket_id = json.loads(handlers.create_ticket(post_event(VALID), None)["body"])["id"]

        changed = handlers.change_ticket_priority(
            patch_event(ticket_id, {"priority": "baixa"}), None
        )

        assert changed["statusCode"] == 200
        fetched = json.loads(handlers.get_ticket(get_event(ticket_id), None)["body"])
        assert fetched["priority"] == "baixa"
        assert [(c["from"], c["to"]) for c in fetched["priorityHistory"]] == [("alta", "baixa")]

    def test_lista_pelo_indice_do_dynamodb(self, table_env):
        for priority in ("baixa", "critica"):
            handlers.create_ticket(post_event({**VALID, "priority": priority}), None)

        listed = handlers.list_tickets(list_event({"status": "aberto"}), None)

        assert listed["statusCode"] == 200
        assert [i["priority"] for i in json.loads(listed["body"])["items"]] == ["critica", "baixa"]

    def test_fecha_pelo_dynamodb_e_lista_fechados(self, table_env):
        ticket_id = json.loads(handlers.create_ticket(post_event(VALID), None)["body"])["id"]

        closed = handlers.close_ticket(close_event(ticket_id, {"resolution": "Ok"}), None)

        assert closed["statusCode"] == 200
        open_items = json.loads(handlers.list_tickets(list_event(), None)["body"])["items"]
        closed_items = json.loads(
            handlers.list_tickets(list_event({"status": "fechado"}), None)["body"]
        )["items"]
        assert open_items == []
        assert [i["id"] for i in closed_items] == [ticket_id]
        assert closed_items[0]["resolution"] == "Ok"
