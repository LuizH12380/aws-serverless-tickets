"""Teste de ponta a ponta: terraform apply na LocalStack + chamadas HTTP reais.

Requer Docker, Terraform no PATH e LocalStack 4.9 em LOCALSTACK_ENDPOINT
(padrão http://localhost:4566). Rode com: uv run pytest -m integration
"""

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

import boto3
import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
INFRA = ROOT / "infra"
ENDPOINT = os.environ.get("LOCALSTACK_ENDPOINT", "http://localhost:4566").rstrip("/")
ENV_NAME = "it"
TF_VARS = ["-var", "use_localstack=true", "-var", f"localstack_endpoint={ENDPOINT}"]
TF_VARS += ["-var", f"env={ENV_NAME}"]


def terraform(*args: str, tmp_state: Path) -> str:
    cmd = ["terraform", f"-chdir={INFRA}", *args]
    env = {**os.environ, "TF_IN_AUTOMATION": "1", "TF_DATA_DIR": str(tmp_state / ".terraform")}
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError(f"{' '.join(cmd)} falhou:\n{result.stdout}\n{result.stderr}")
    return result.stdout


def call(method: str, url: str, body: object | None = None) -> tuple[int, dict, dict]:
    data = None if body is None else (body if isinstance(body, str) else json.dumps(body))
    request = urllib.request.Request(
        url,
        method=method,
        data=None if data is None else data.encode(),
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, dict(response.headers), json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), json.loads(error.read())


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    if shutil.which("terraform") is None:
        pytest.fail("terraform não encontrado no PATH")
    tmp = tmp_path_factory.mktemp("tf")
    state = ["-state", str(tmp / "terraform.tfstate")]
    terraform("init", "-input=false", "-no-color", tmp_state=tmp)
    try:
        terraform(
            "apply", "-auto-approve", "-input=false", "-no-color", *state, *TF_VARS, tmp_state=tmp
        )
        outputs = json.loads(terraform("output", "-json", *state, tmp_state=tmp))
        yield {k: v["value"] for k, v in outputs.items()}
    finally:
        terraform(
            "destroy", "-auto-approve", "-input=false", "-no-color", *state, *TF_VARS, tmp_state=tmp
        )


@pytest.fixture(scope="module")
def api(stack):
    base = stack["localstack_invoke_url"]
    # Primeira chamada pode esperar o cold start da Lambda na LocalStack.
    deadline = time.monotonic() + 120
    while True:
        status, _, _ = call("GET", f"{base}/tickets/00000000-0000-4000-8000-000000000000")
        if status == 404 or time.monotonic() > deadline:
            break
        time.sleep(2)
    return base


@pytest.fixture(scope="module")
def table(stack):
    dynamodb = boto3.resource("dynamodb", endpoint_url=ENDPOINT, region_name="us-east-1")
    return dynamodb.Table(stack["table_name"])


def test_abre_e_consulta_chamado_de_ponta_a_ponta(api, table):
    status, headers, created = call(
        "POST",
        f"{api}/tickets",
        {"title": "Sem rede no 2º andar", "description": "Switch apagado", "priority": "crítica"},
    )

    assert status == 201, created
    assert created["priority"] == "critica"
    assert created["status"] == "aberto"
    location = {k.lower(): v for k, v in headers.items()}["location"]
    assert location == f"/tickets/{created['id']}"

    item = table.get_item(Key={"pk": f"TICKET#{created['id']}", "sk": "TICKET"})["Item"]
    assert item["slaDueAt"] == created["slaDueAt"]

    status, _, fetched = call("GET", f"{api}/tickets/{created['id']}")
    assert status == 200
    assert fetched == created


def test_prazo_de_sla_e_calculado_pela_prioridade(api):
    _, _, created = call(
        "POST", f"{api}/tickets", {"title": "T", "description": "D", "priority": "baixa"}
    )
    opened = datetime.fromisoformat(created["openedAt"].replace("Z", "+00:00"))
    due = datetime.fromisoformat(created["slaDueAt"].replace("Z", "+00:00"))
    assert due - opened == timedelta(hours=72)


@pytest.mark.parametrize(
    "body",
    [
        {"title": "A", "description": "B", "priority": "urgentissima"},
        {"title": "   ", "description": "B", "priority": "alta"},
        '{"title":',
    ],
    ids=["prioridade-desconhecida", "titulo-em-branco", "json-malformado"],
)
def test_entrada_invalida_responde_400(api, table, body):
    before = table.scan(Select="COUNT")["Count"]
    status, _, payload = call("POST", f"{api}/tickets", body)
    assert status == 400
    assert payload["error"] == "validation_error"
    assert table.scan(Select="COUNT")["Count"] == before


def test_chamado_inexistente_responde_404(api):
    status, _, payload = call("GET", f"{api}/tickets/00000000-0000-4000-8000-000000000000")
    assert status == 404
    assert payload["error"] == "not_found"


def test_muda_prioridade_recalcula_sla_e_grava_historico_no_item(api, table):
    _, _, created = call(
        "POST",
        f"{api}/tickets",
        {"title": "VPN caiu", "description": "Filial", "priority": "baixa"},
    )
    url = f"{api}/tickets/{created['id']}/priority"

    status, _, changed = call("PATCH", url, {"priority": "crítica", "reason": "Filial parada"})

    assert status == 200, changed
    assert changed["priority"] == "critica"
    assert changed["openedAt"] == created["openedAt"]
    opened = datetime.fromisoformat(created["openedAt"].replace("Z", "+00:00"))
    due = datetime.fromisoformat(changed["slaDueAt"].replace("Z", "+00:00"))
    assert due - opened == timedelta(hours=4)
    assert [(c["from"], c["to"], c["reason"]) for c in changed["priorityHistory"]] == [
        ("baixa", "critica", "Filial parada")
    ]

    status, _, again = call("PATCH", url, {"priority": "media"})
    assert status == 200
    assert [(c["from"], c["to"]) for c in again["priorityHistory"]] == [
        ("baixa", "critica"),
        ("critica", "media"),
    ]

    item = table.get_item(Key={"pk": f"TICKET#{created['id']}", "sk": "TICKET"})["Item"]
    assert item["priority"] == "media"
    assert item["slaDueAt"] == again["slaDueAt"]
    assert len(item["priorityHistory"]) == 2

    status, _, fetched = call("GET", f"{api}/tickets/{created['id']}")
    assert status == 200
    assert fetched == again


def test_mesma_prioridade_e_idempotente(api):
    _, _, created = call(
        "POST", f"{api}/tickets", {"title": "T", "description": "D", "priority": "alta"}
    )
    status, _, body = call("PATCH", f"{api}/tickets/{created['id']}/priority", {"priority": "alta"})
    assert status == 200
    assert body == created


@pytest.mark.parametrize(
    ("ticket_id", "body", "expected"),
    [
        (None, {"priority": "urgentissima"}, (400, "validation_error")),
        (None, '{"priority":', (400, "validation_error")),
        ("00000000-0000-4000-8000-000000000000", {"priority": "alta"}, (404, "not_found")),
    ],
    ids=["prioridade-desconhecida", "json-malformado", "inexistente"],
)
def test_mudanca_de_prioridade_invalida(api, ticket_id, body, expected):
    if ticket_id is None:
        _, _, created = call(
            "POST", f"{api}/tickets", {"title": "T", "description": "D", "priority": "alta"}
        )
        ticket_id = created["id"]
    status, _, payload = call("PATCH", f"{api}/tickets/{ticket_id}/priority", body)
    assert (status, payload["error"]) == expected


def open_ticket(api, priority, title="Listagem"):
    status, _, created = call(
        "POST", f"{api}/tickets", {"title": title, "description": "D", "priority": priority}
    )
    assert status == 201, created
    return created


def listed_ids(api, query=""):
    status, _, body = call("GET", f"{api}/tickets?limit=100{query}")
    assert status == 200, body
    assert body["count"] == len(body["items"])
    return body["items"], [item["id"] for item in body["items"]]


def test_lista_abertos_do_mais_urgente_ao_menos_urgente(api):
    baixa, critica, media = (open_ticket(api, p) for p in ("baixa", "critica", "media"))

    items, ids = listed_ids(api, "&status=aberto")

    due = [item["slaDueAt"] for item in items]
    assert due == sorted(due)
    assert ids.index(critica["id"]) < ids.index(media["id"]) < ids.index(baixa["id"])


def test_lista_filtrada_por_prioridade(api):
    alta = open_ticket(api, "alta")
    items, ids = listed_ids(api, "&priority=alta")
    assert alta["id"] in ids
    assert {item["priority"] for item in items} == {"alta"}


def test_lista_respeita_limite(api):
    open_ticket(api, "media")
    open_ticket(api, "media")
    status, _, body = call("GET", f"{api}/tickets?limit=2")
    assert status == 200
    assert body["count"] == 2


def test_listagem_acompanha_mudanca_de_prioridade(api):
    media = open_ticket(api, "media")
    promoted = open_ticket(api, "baixa")
    _, ids = listed_ids(api)
    assert ids.index(media["id"]) < ids.index(promoted["id"])

    status, _, _ = call(
        "PATCH", f"{api}/tickets/{promoted['id']}/priority", {"priority": "critica"}
    )
    assert status == 200

    _, ids = listed_ids(api)
    assert ids.index(promoted["id"]) < ids.index(media["id"])


@pytest.mark.parametrize(
    "query",
    [
        "status=pendente",
        "priority=urgentissima",
        "limit=0",
        "overdue=sim",
        "status=fechado&overdue=true",
    ],
)
def test_listagem_com_parametro_invalido_responde_400(api, query):
    status, _, payload = call("GET", f"{api}/tickets?{query}")
    assert status == 400
    assert payload["error"] == "validation_error"


def close_ticket(api, ticket_id, body=None):
    return call("POST", f"{api}/tickets/{ticket_id}/close", body)


def test_fecha_chamado_e_troca_de_indice(api, table):
    ticket = open_ticket(api, "alta", title="Fechamento")

    status, _, closed = close_ticket(api, ticket["id"], {"resolution": "Cabo trocado"})

    assert status == 200, closed
    assert closed["status"] == "fechado"
    assert closed["resolution"] == "Cabo trocado"
    assert closed["closedAt"] >= closed["openedAt"]
    assert {k: v for k, v in closed.items() if k not in ("status", "closedAt", "resolution")} == {
        k: v for k, v in ticket.items() if k != "status"
    }

    item = table.get_item(Key={"pk": f"TICKET#{ticket['id']}", "sk": "TICKET"})["Item"]
    assert "gsi1pk" not in item and "gsi1sk" not in item
    assert item["gsi2pk"].startswith("STATUS#fechado#")
    assert item["gsi2sk"] == closed["closedAt"]

    status, _, fetched = call("GET", f"{api}/tickets/{ticket['id']}")
    assert status == 200
    assert fetched == closed


def test_fechado_sai_dos_abertos_e_entra_nos_fechados(api):
    first, second = open_ticket(api, "media"), open_ticket(api, "baixa")
    assert close_ticket(api, first["id"])[0] == 200
    assert close_ticket(api, second["id"])[0] == 200

    _, open_ids = listed_ids(api)
    closed_items, closed_ids = listed_ids(api, "&status=fechado")

    assert first["id"] not in open_ids and second["id"] not in open_ids
    assert closed_ids.index(second["id"]) < closed_ids.index(first["id"])
    assert {item["status"] for item in closed_items} == {"fechado"}
    closed_at = [item["closedAt"] for item in closed_items]
    assert closed_at == sorted(closed_at, reverse=True)


def test_fechar_de_novo_responde_409_e_preserva_o_fechamento(api):
    ticket = open_ticket(api, "alta")
    _, _, closed = close_ticket(api, ticket["id"], {"resolution": "Primeira"})

    status, _, payload = close_ticket(api, ticket["id"], {"resolution": "Segunda"})

    assert (status, payload["error"]) == (409, "conflict")
    _, _, fetched = call("GET", f"{api}/tickets/{ticket['id']}")
    assert fetched == closed


def test_nao_muda_prioridade_de_chamado_fechado(api):
    ticket = open_ticket(api, "baixa")
    close_ticket(api, ticket["id"])
    status, _, payload = call(
        "PATCH", f"{api}/tickets/{ticket['id']}/priority", {"priority": "critica"}
    )
    assert (status, payload["error"]) == (409, "conflict")


@pytest.mark.parametrize(
    ("ticket_id", "body", "expected"),
    [
        ("00000000-0000-4000-8000-000000000000", None, (404, "not_found")),
        (None, {"resolution": "x" * 1001}, (400, "validation_error")),
    ],
    ids=["inexistente", "resolucao-longa"],
)
def test_fechamento_invalido(api, ticket_id, body, expected):
    if ticket_id is None:
        ticket_id = open_ticket(api, "alta")["id"]
    status, _, payload = close_ticket(api, ticket_id, body)
    assert (status, payload["error"]) == expected


def test_lista_so_vencidos(api, table):
    overdue = open_ticket(api, "critica", title="Vencido")
    on_time = open_ticket(api, "critica", title="No prazo")
    # Recua a abertura e o prazo direto no item (sem esperar 4 h): prazo já passou.
    past = "2026-01-01T13:00:00.000Z"
    table.update_item(
        Key={"pk": f"TICKET#{overdue['id']}", "sk": "TICKET"},
        UpdateExpression="SET openedAt = :opened, slaDueAt = :due, gsi1sk = :due",
        ExpressionAttributeValues={":opened": "2026-01-01T09:00:00.000Z", ":due": past},
    )

    items, ids = listed_ids(api, "&overdue=true")

    assert overdue["id"] in ids
    assert on_time["id"] not in ids
    now = datetime.now(UTC).isoformat()
    assert all(item["slaDueAt"] < now for item in items)
    _, all_ids = listed_ids(api, "&overdue=false")
    assert on_time["id"] in all_ids and overdue["id"] in all_ids


def test_recursos_tem_tags_padrao(stack, table):
    client = boto3.client("dynamodb", endpoint_url=ENDPOINT, region_name="us-east-1")
    tags = client.list_tags_of_resource(ResourceArn=table.table_arn)["Tags"]
    assert {t["Key"]: t["Value"] for t in tags} == {
        "project": "aws-serverless-tickets",
        "env": ENV_NAME,
        "managed-by": "terraform",
    }
