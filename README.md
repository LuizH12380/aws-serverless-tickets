# aws-serverless-tickets

[![CI](https://github.com/LuizH12380/aws-serverless-tickets/actions/workflows/ci.yml/badge.svg)](https://github.com/LuizH12380/aws-serverless-tickets/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)

API **serverless** de chamados de suporte: abrir um chamado com prioridade (baixa, média, alta,
crítica) e saber, já na abertura, o **prazo de SLA**. É a versão AWS (API Gateway + Lambda +
DynamoDB, provisionada com Terraform) do domínio do repositório
[support-tickets-api](https://github.com/LuizH12380/support-tickets-api), com a mesma linguagem
ubíqua, a mesma política de SLA e o mesmo contrato HTTP.

> Domínio 100% fictício, para estudo. **Nenhum recurso é criado numa conta AWS real**: tudo roda
> na [LocalStack](https://github.com/localstack/localstack) 4.9, localmente e no CI.

## Por que existe

Projeto de portfólio para exercitar:

- **Serverless** — uma Lambda por rota, integração `AWS_PROXY`, composição de dependências fora
  do handler (reaproveitada entre invocações) e domínio sem nenhuma dependência de AWS.
- **Infraestrutura como código** — Terraform com provider alternável LocalStack ↔ conta real,
  IAM de menor privilégio, tags padrão e `terraform test` com `mock_provider`.
- **Modelagem DynamoDB** — desenho de chaves a partir dos padrões de acesso
  (`pk = TICKET#<id>`, `sk = TICKET`), escrita condicional e plano para GSI esparso
  ([ADR 0003](docs/adr/0003-modelagem-dynamodb-chave-de-particao.md)).
- **TDD + Spec-Driven Development** — testes escritos antes do código, comportamento descrito
  em [OpenSpec](openspec/).

## Arquitetura

```mermaid
flowchart LR
    client([Cliente HTTP]) -->|"POST /tickets<br/>GET /tickets/{id}"| apigw["API Gateway REST<br/>stage v1"]
    apigw -->|AWS_PROXY| create[Lambda<br/>create-ticket]
    apigw -->|AWS_PROXY| get[Lambda<br/>get-ticket]
    create -->|PutItem condicional| ddb[(DynamoDB<br/>tickets<br/>pk / sk)]
    get -->|GetItem| ddb
    create -.-> logs[CloudWatch Logs]
    get -.-> logs

    subgraph code ["Código Python 3.12 — src/tickets"]
        handlers[handlers.py<br/>HTTP ↔ domínio] --> domain[domain.py<br/>Ticket, Priority, SLA]
        handlers --> repo[repository.py<br/>domínio ↔ item]
    end
```

Cada Lambda tem um papel IAM próprio: `create-ticket` só pode `dynamodb:PutItem` e
`get-ticket` só `dynamodb:GetItem`, ambos restritos ao ARN da tabela; logs só no próprio log group.

## Requisitos

- [uv](https://docs.astral.sh/uv/) (instala o Python 3.12 do projeto)
- Terraform >= 1.9 (testado com 1.17)
- Docker (para a LocalStack e para executar as Lambdas dentro dela)
- Opcional: Node 22 + `npm i -g @fission-ai/openspec@2.2.0` para validar as specs

Nenhuma AWS CLI é necessária: os testes falam com a AWS/LocalStack via **boto3** e `urllib`.

## Instalar e testar

```bash
uv sync

uv run ruff check . && uv run ruff format --check .   # lint
uv run pytest                                          # unitários (domínio, handlers, DynamoDB via moto)

cd infra && terraform init -backend=false && terraform validate && terraform test && cd ..
openspec validate --all --strict
```

### Teste de integração (LocalStack)

```bash
docker run -d --name localstack -p 127.0.0.1:4566:4566 \
  -v /var/run/docker.sock:/var/run/docker.sock localstack/localstack:4.9

LOCALSTACK_ENDPOINT=http://localhost:4566 uv run pytest -m integration -v

docker stop localstack && docker rm localstack
```

O teste faz `terraform init` + `apply` (com `use_localstack=true`, estado num diretório
temporário), chama a API de ponta a ponta (201, 200, 400, 404, tags na tabela) e faz
`terraform destroy` no final.

## Exemplo de uso (na LocalStack)

```bash
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test
cd infra
terraform init
terraform apply -var use_localstack=true -var localstack_endpoint=http://localhost:4566
API=$(terraform output -raw localstack_invoke_url)

curl -i -X POST "$API/tickets" -H 'content-type: application/json' \
  -d '{"title":"Impressora não imprime","description":"Fila travada desde cedo","priority":"crítica"}'
```

```http
HTTP/1.1 201 CREATED
Content-Type: application/json; charset=utf-8
Location: /tickets/c48c777f-cffa-4b80-a9f1-a8b3646bc0d2

{"id": "c48c777f-cffa-4b80-a9f1-a8b3646bc0d2", "title": "Impressora não imprime", "description": "Fila travada desde cedo", "priority": "critica", "status": "aberto", "openedAt": "2026-12-07T15:47:32.560Z", "slaDueAt": "2026-12-07T19:47:32.560Z"}
```

```bash
curl "$API/tickets/c48c777f-cffa-4b80-a9f1-a8b3646bc0d2"          # 200, mesmo corpo

curl -X POST "$API/tickets" -H 'content-type: application/json' \
  -d '{"title":"A","description":"B","priority":"urgentissima"}'
# 400 {"error": "validation_error", "message": "prioridade inválida: 'urgentissima' (use baixa, media, alta, critica)"}

curl "$API/tickets/00000000-0000-4000-8000-000000000000"
# 404 {"error": "not_found", "message": "chamado '00000000-0000-4000-8000-000000000000' não encontrado"}

terraform destroy -var use_localstack=true -var localstack_endpoint=http://localhost:4566
```

### Contrato

| Método | Rota | Sucesso | Erros |
|--------|------|---------|-------|
| `POST` | `/tickets` | `201` + header `Location` | `400 validation_error` |
| `GET` | `/tickets/{id}` | `200` | `404 not_found` (inexistente ou id que não é UUID) |

Corpo do `POST`: `title` (1–120 caracteres), `description` (1–5000) e `priority`
(`baixa`, `media`, `alta`, `critica`; formas com acento aceitas). Datas em ISO 8601 UTC.

### Política de SLA

| Prioridade | Prazo (horas corridas a partir da abertura) |
|------------|------|
| crítica | 4 h |
| alta | 8 h |
| média | 24 h |
| baixa | 72 h |

## Publicar numa conta real

> **Não foi feito neste repositório** — documentado para quem quiser reproduzir na própria conta.

**Pré-requisitos:** conta AWS própria, usuário/role com permissão para criar IAM, Lambda,
API Gateway, DynamoDB e CloudWatch Logs, credenciais configuradas (`aws configure` ou variáveis
`AWS_PROFILE`/`AWS_ACCESS_KEY_ID`), Terraform >= 1.9.

**Antes de tudo, crie um alerta de orçamento** (AWS Budgets → "Zero spend budget" ou um
orçamento mensal de US$ 1 com e-mail de alerta). Para uso contínuo, configure também um backend
remoto de estado (S3 com versionamento) em vez do estado local.

```bash
cd infra
terraform init
terraform plan  -var env=dev          # use_localstack=false é o padrão
terraform apply -var env=dev
curl -X POST "$(terraform output -raw invoke_url)/tickets" -H 'content-type: application/json' \
  -d '{"title":"Teste","description":"Primeiro chamado","priority":"alta"}'

terraform destroy -var env=dev        # remova tudo ao terminar
```

**Custo estimado:** para tráfego de estudo (algumas centenas de requisições), **US$ 0** dentro do
nível gratuito — Lambda (1 milhão de requisições/mês sempre gratuitas), DynamoDB on-demand
(25 GB de armazenamento gratuitos; requisições custam centavos por milhão) e API Gateway REST
(1 milhão de chamadas/mês nos primeiros 12 meses da conta; depois ~US$ 3,50 por milhão).
Logs com retenção de 14 dias. O stage tem throttling baixo (10 req/s, rajada 20) para limitar
custos em caso de abuso. A API é pública e sem autenticação: não a deixe no ar.

**Diferenças em relação à LocalStack:** a LocalStack não impõe IAM por padrão (o menor privilégio
é verificado no `terraform test`) e a URL tem outro formato (output `localstack_invoke_url`).
O point-in-time recovery da tabela só é ligado fora da LocalStack.

## Estrutura de pastas

```text
src/tickets/
  domain.py        # Priority, política de SLA, Ticket — puro, sem boto3
  repository.py    # porta TicketRepository, adaptador em memória e DynamoDB (chaves do ADR 0003)
  handlers.py      # handlers Lambda (eventos do API Gateway) + composition root
tests/
  unit/            # domínio, repositório (moto), handlers (dublês)
  integration/     # terraform apply na LocalStack + HTTP de ponta a ponta (-m integration)
infra/
  *.tf             # API Gateway, Lambdas, IAM, logs, DynamoDB, provider alternável
  tests/           # terraform test com mock_provider
docs/adr/          # decisões de arquitetura
openspec/          # specs vivas e changes (Spec-Driven Development)
.github/workflows/ # CI: unitários + lint + terraform test + openspec; integração com LocalStack
```

## Documentação

- ADRs: [`docs/adr/`](docs/adr/README.md) — [0001 Stack](docs/adr/0001-escolha-de-stack.md),
  [0002 LocalStack vs conta real](docs/adr/0002-localstack-vs-conta-real.md),
  [0003 Chave de partição DynamoDB](docs/adr/0003-modelagem-dynamodb-chave-de-particao.md)
- OpenSpec: [`openspec/specs/`](openspec/specs/) (specs vivas) e
  [`openspec/changes/`](openspec/changes/) (histórico de changes)
- Linguagem ubíqua: [glossário do support-tickets-api](https://github.com/LuizH12380/support-tickets-api/blob/main/docs/ddd/glossario.md)

## Roadmap

1. **Mudar prioridade** — `PATCH /tickets/{id}/priority` recalcula `slaDueAt`; histórico na mesma
   partição (`sk = EVENT#<timestamp>`).
2. **SLA estourado** — GSI esparso `gsi1` (`STATUS#aberto#<shard>` / `slaDueAt`) para listar
   chamados abertos por prazo.
3. **Evento `TicketOpened`** publicado no EventBridge (ou via DynamoDB Streams).
4. Migrar para API Gateway HTTP API (v2) e comparar custo/latência.
5. Backend remoto de estado e deploy por OIDC do GitHub (validado só com `mock_provider`).

## Licença

[MIT](LICENSE) © 2026 Luiz Henrique de Jesus
