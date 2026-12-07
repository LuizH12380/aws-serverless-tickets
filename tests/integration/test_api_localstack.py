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
from datetime import datetime, timedelta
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


@pytest.mark.parametrize("query", ["status=fechado", "priority=urgentissima", "limit=0"])
def test_listagem_com_parametro_invalido_responde_400(api, query):
    status, _, payload = call("GET", f"{api}/tickets?{query}")
    assert status == 400
    assert payload["error"] == "validation_error"


def test_recursos_tem_tags_padrao(stack, table):
    client = boto3.client("dynamodb", endpoint_url=ENDPOINT, region_name="us-east-1")
    tags = client.list_tags_of_resource(ResourceArn=table.table_arn)["Tags"]
    assert {t["Key"]: t["Value"] for t in tags} == {
        "project": "aws-serverless-tickets",
        "env": ENV_NAME,
        "managed-by": "terraform",
    }
