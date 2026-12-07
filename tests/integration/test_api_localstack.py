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
    from datetime import datetime, timedelta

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


def test_recursos_tem_tags_padrao(stack, table):
    client = boto3.client("dynamodb", endpoint_url=ENDPOINT, region_name="us-east-1")
    tags = client.list_tags_of_resource(ResourceArn=table.table_arn)["Tags"]
    assert {t["Key"]: t["Value"] for t in tags} == {
        "project": "aws-serverless-tickets",
        "env": ENV_NAME,
        "managed-by": "terraform",
    }
