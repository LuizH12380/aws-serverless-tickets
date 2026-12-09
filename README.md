# aws-serverless-tickets

[![CI](https://github.com/LuizH12380/aws-serverless-tickets/actions/workflows/ci.yml/badge.svg)](https://github.com/LuizH12380/aws-serverless-tickets/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/LuizH12380/aws-serverless-tickets)](https://github.com/LuizH12380/aws-serverless-tickets/releases)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)](.python-version)
[![Terraform >= 1.9](https://img.shields.io/badge/terraform-%E2%89%A5%201.9-7B42BC?logo=terraform&logoColor=white)](infra/versions.tf)
[![LocalStack 4.9](https://img.shields.io/badge/LocalStack-4.9-1E2A4A)](.github/workflows/ci.yml)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

API **serverless** de chamados de suporte: abrir um chamado com prioridade (baixa, média, alta,
crítica), saber já na abertura o **prazo de SLA**, reclassificar a prioridade com histórico,
fechar o chamado e listar os abertos do mais urgente ao menos urgente, só os vencidos ou os
fechados. É a versão AWS (API Gateway + Lambda +
DynamoDB, provisionada com Terraform) do domínio do repositório
[support-tickets-api](https://github.com/LuizH12380/support-tickets-api), com a mesma linguagem
ubíqua, a mesma política de SLA e o mesmo contrato HTTP.

> Domínio 100% fictício, para estudo. **Nenhum recurso é criado numa conta AWS real**: tudo roda
> na [LocalStack](https://github.com/localstack/localstack) 4.9, localmente e no CI.

## Destaques

- **5 rotas, 5 Lambdas, 5 papéis IAM**: cada função só tem a ação DynamoDB que usa — a listagem
  nem enxerga a tabela base, só `dynamodb:Query` nos índices `gsi1`/`gsi2` (verificado no
  `terraform test`).
- **Fechar = trocar de índice esparso**: um único `UpdateItem` condicional faz `REMOVE gsi1pk`
  (sai dos abertos) e grava `gsi2pk` (entra nos fechados); fechar duas vezes responde `409`.
- **Vencidos sem filtro**: `?overdue=true` corta por `gsi1sk < agora` na **condição de chave**,
  então o DynamoDB só lê (e cobra) os chamados vencidos.
- **Mudança de prioridade atômica**: prioridade, novo prazo de SLA e histórico gravados num único
  `UpdateItem` condicional, com concorrência otimista (`409` em vez de "last write wins").
- **Modelagem DynamoDB guiada por padrões de acesso**: chave `TICKET#<id>`, GSI **esparso com
  write sharding** e consulta em leque, sem nenhum `Scan` ([ADRs](docs/adr/README.md)).
- **Infra testada de verdade sem conta AWS**: `terraform apply` + HTTP de ponta a ponta na
  LocalStack 4.9 no CI, e o mesmo Terraform pronto para uma conta real.
- **TDD + Spec-Driven Development**: commits `test:` antes de `feat:` e specs vivas em
  [OpenSpec](openspec/specs/ticket-api/spec.md).

## Por que existe

Projeto de portfólio para exercitar:

- **Serverless** — uma Lambda por rota, integração `AWS_PROXY`, composição de dependências fora
  do handler (reaproveitada entre invocações) e domínio sem nenhuma dependência de AWS.
- **Infraestrutura como código** — Terraform com provider alternável LocalStack ↔ conta real,
  IAM de menor privilégio, tags padrão e `terraform test` com `mock_provider`.
- **Modelagem DynamoDB** — desenho de chaves a partir dos padrões de acesso
  (`pk = TICKET#<id>`, `sk = TICKET`), escrita condicional, `list_append` atômico e GSI esparso
  com write sharding ([ADR 0003](docs/adr/0003-modelagem-dynamodb-chave-de-particao.md),
  [0004](docs/adr/0004-historico-de-prioridade-no-item.md),
  [0005](docs/adr/0005-gsi-esparso-com-write-sharding.md),
  [0006](docs/adr/0006-fechamento-por-troca-de-indice-esparso.md)).
- **TDD + Spec-Driven Development** — testes escritos antes do código, comportamento descrito
  em [OpenSpec](openspec/).

## Arquitetura

```mermaid
flowchart LR
    client([Cliente HTTP]) --> apigw["API Gateway REST<br/>stage v1"]
    apigw -->|"POST /tickets"| create[Lambda<br/>create-ticket]
    apigw -->|"GET /tickets/{id}"| get[Lambda<br/>get-ticket]
    apigw -->|"PATCH /tickets/{id}/priority"| change[Lambda<br/>change-ticket-priority]
    apigw -->|"POST /tickets/{id}/close"| close[Lambda<br/>close-ticket]
    apigw -->|"GET /tickets?status&priority&overdue"| list[Lambda<br/>list-tickets]

    subgraph ddb [DynamoDB — tabela tickets]
        table[("tabela base<br/>pk / sk")]
        gsi[("GSI esparso gsi1<br/>STATUS#aberto#0..3 / slaDueAt")]
        gsi2[("GSI esparso gsi2<br/>STATUS#fechado#0..3 / closedAt")]
        table -. projeção ALL .-> gsi
        table -. projeção ALL .-> gsi2
    end

    create -->|PutItem condicional| table
    get -->|GetItem| table
    change -->|"GetItem + UpdateItem condicional<br/>(prioridade + prazo + histórico)"| table
    close -->|"GetItem + UpdateItem condicional<br/>(REMOVE gsi1pk, SET gsi2pk)"| table
    list -->|"Query × 4 shards<br/>(overdue: gsi1sk < agora)"| gsi
    list -->|"Query × 4 shards, desc"| gsi2
    create & get & change & close & list -.-> logs[CloudWatch Logs]

    subgraph code ["Código Python 3.12 — src/tickets"]
        handlers[handlers.py<br/>HTTP ↔ domínio] --> domain[domain.py<br/>Ticket, Priority, SLA]
        handlers --> repo[repository.py<br/>domínio ↔ item]
    end
```

Cada Lambda tem um papel IAM próprio, com logs só no próprio log group:

| Lambda | Ações DynamoDB | Recurso |
|--------|----------------|---------|
| `create-ticket` | `PutItem` | tabela |
| `get-ticket` | `GetItem` | tabela |
| `change-ticket-priority` | `GetItem`, `UpdateItem` | tabela |
| `close-ticket` | `GetItem`, `UpdateItem` | tabela |
| `list-tickets` | `Query` | `tabela/index/gsi1`, `tabela/index/gsi2` |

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
temporário), chama a API de ponta a ponta (abertura, consulta, mudança de prioridade com
histórico, fechamento com troca de índice, listagem de abertos/fechados/vencidos, erros
400/404/409 e tags na tabela) e faz `terraform destroy`
no final.

## Exemplo de uso (na LocalStack)

```bash
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test
cd infra
terraform init
terraform apply -var use_localstack=true -var localstack_endpoint=http://localhost:4566
API=$(terraform output -raw localstack_invoke_url)

curl -X POST "$API/tickets" -H 'content-type: application/json' \
  -d '{"title":"VPN da filial caiu","description":"Ninguém da filial acessa o sistema","priority":"baixa"}'
# 201 + header Location: /tickets/<id>
```

```json
{"id": "66cf3226-8ca5-4559-b026-4716c2765355", "title": "VPN da filial caiu", "description": "Ninguém da filial acessa o sistema", "priority": "baixa", "status": "aberto", "openedAt": "2026-12-07T17:53:41.111Z", "slaDueAt": "2026-12-10T17:53:41.111Z", "priorityHistory": []}
```

```bash
curl "$API/tickets/66cf3226-8ca5-4559-b026-4716c2765355"          # 200, mesmo corpo

curl -X POST "$API/tickets" -H 'content-type: application/json' \
  -d '{"title":"Impressora não imprime","description":"Fila travada desde cedo","priority":"média"}'

curl -X POST "$API/tickets" -H 'content-type: application/json' \
  -d '{"title":"A","description":"B","priority":"urgentissima"}'
# 400 {"error": "validation_error", "message": "prioridade inválida: 'urgentissima' (use baixa, media, alta, critica)"}

curl "$API/tickets/00000000-0000-4000-8000-000000000000"
# 404 {"error": "not_found", "message": "chamado '00000000-0000-4000-8000-000000000000' não encontrado"}
```

#### Mudar a prioridade (recalcula o SLA e guarda o histórico)

As saídas abaixo são de uma execução real na LocalStack 4.9 (headers irrelevantes omitidos). O chamado foi
aberto como `baixa` (prazo de 72 h) e reclassificado como `crítica`: o prazo passa a ser
**4 h a partir da abertura** e a mudança fica registrada no próprio item.

```bash
curl -i -X PATCH "$API/tickets/66cf3226-8ca5-4559-b026-4716c2765355/priority" \
  -H 'content-type: application/json' \
  -d '{"priority":"crítica","reason":"Filial inteira parada"}'
```

```http
HTTP/1.1 200 OK
Content-Type: application/json; charset=utf-8

{"id": "66cf3226-8ca5-4559-b026-4716c2765355", "title": "VPN da filial caiu", "description": "Ninguém da filial acessa o sistema", "priority": "critica", "status": "aberto", "openedAt": "2026-12-07T17:53:41.111Z", "slaDueAt": "2026-12-07T21:53:41.111Z", "priorityHistory": [{"from": "baixa", "to": "critica", "changedAt": "2026-12-07T17:53:42.190Z", "reason": "Filial inteira parada"}]}
```

Repetir o mesmo `PATCH` responde `200` sem nova entrada no histórico (idempotente); prioridade
desconhecida responde `400 validation_error`.

#### Listar abertos do mais urgente ao menos urgente

```bash
curl "$API/tickets?status=aberto"
```

```json
{
    "items": [
        {
            "id": "66cf3226-8ca5-4559-b026-4716c2765355",
            "title": "VPN da filial caiu",
            "description": "Ninguém da filial acessa o sistema",
            "priority": "critica",
            "status": "aberto",
            "openedAt": "2026-12-07T17:53:41.111Z",
            "slaDueAt": "2026-12-07T21:53:41.111Z",
            "priorityHistory": [
                {
                    "from": "baixa",
                    "to": "critica",
                    "changedAt": "2026-12-07T17:53:42.190Z",
                    "reason": "Filial inteira parada"
                }
            ]
        },
        {
            "id": "009dff0a-7601-4586-a540-af25029eb660",
            "title": "Impressora não imprime",
            "description": "Fila travada desde cedo",
            "priority": "media",
            "status": "aberto",
            "openedAt": "2026-12-07T17:53:41.215Z",
            "slaDueAt": "2026-12-08T17:53:41.215Z",
            "priorityHistory": []
        }
    ],
    "count": 2
}
```

```bash
curl "$API/tickets?priority=media&limit=1"   # só a impressora (count 1)
curl "$API/tickets?status=pendente"
# 400 {"error": "validation_error", "message": "status 'pendente' não suportado (use aberto ou fechado)"}
```

#### Fechar um chamado (sai do índice de abertos, entra no de fechados)

Execução real na LocalStack 4.9 (outra sessão, ids diferentes dos exemplos acima):

```bash
curl -i -X POST "$API/tickets/5237ce12-e4e1-4b5f-a0ea-25858e8b75f1/close" \
  -H 'content-type: application/json' \
  -d '{"resolution":"Link da operadora restabelecido"}'
```

```http
HTTP/1.1 200 OK
Content-Type: application/json; charset=utf-8

{"id": "5237ce12-e4e1-4b5f-a0ea-25858e8b75f1", "title": "VPN da filial caiu", "description": "Ninguém da filial acessa o sistema", "priority": "critica", "status": "fechado", "openedAt": "2026-12-09T17:15:56.485Z", "slaDueAt": "2026-12-09T21:15:56.485Z", "priorityHistory": [], "closedAt": "2026-12-09T17:16:06.866Z", "resolution": "Link da operadora restabelecido"}
```

O corpo é opcional (`resolution` até 1000 caracteres). Depois disso:

```bash
curl -X POST "$API/tickets/5237ce12-e4e1-4b5f-a0ea-25858e8b75f1/close"
# 409 {"error": "conflict", "message": "chamado '5237ce12-e4e1-4b5f-a0ea-25858e8b75f1' já está fechado"}

curl "$API/tickets?status=fechado"   # o chamado fechado, do fechamento mais recente ao mais antigo
curl "$API/tickets"                  # não lista mais a VPN: o item não tem gsi1pk
```

`PATCH /tickets/{id}/priority` num chamado fechado também responde `409 conflict`.

#### Só os vencidos

`overdue=true` devolve os abertos com `slaDueAt` anterior ao instante da requisição. No exemplo
abaixo o prazo da impressora foi recuado direto no item (para não esperar 24 h); o chamado
aberto em seguida, ainda no prazo, não aparece:

```bash
curl "$API/tickets?overdue=true"
```

```json
{"items": [{"id": "24ed26d5-79e2-48c4-8829-62cd80843e88", "title": "Impressora não imprime", "description": "Fila travada desde cedo", "priority": "media", "status": "aberto", "openedAt": "2026-12-08T09:00:00.000Z", "slaDueAt": "2026-12-09T09:00:00.000Z", "priorityHistory": []}], "count": 1}
```

```bash
curl "$API/tickets?status=fechado&overdue=true"
# 400 {"error": "validation_error", "message": "overdue=true só vale para chamados abertos"}

terraform destroy -var use_localstack=true -var localstack_endpoint=http://localhost:4566
```

### Contrato

| Método | Rota | Sucesso | Erros |
|--------|------|---------|-------|
| `POST` | `/tickets` | `201` + header `Location` | `400 validation_error` |
| `GET` | `/tickets/{id}` | `200` | `404 not_found` (inexistente ou id que não é UUID) |
| `PATCH` | `/tickets/{id}/priority` | `200` (também quando a prioridade já é a pedida) | `400 validation_error`, `404 not_found`, `409 conflict` (alteração concorrente ou 50 mudanças) |
| `POST` | `/tickets/{id}/close` | `200` com `status: fechado`, `closedAt` e `resolution` | `400 validation_error`, `404 not_found`, `409 conflict` (já fechado) |
| `GET` | `/tickets?status=<aberto\|fechado>&priority=<p>&limit=<n>&overdue=<true\|false>` | `200 {"items": [...], "count": n}` — abertos por `slaDueAt` crescente, fechados por `closedAt` decrescente | `400 validation_error` (status desconhecido, prioridade desconhecida, `limit` fora de 1–100, `overdue` inválido ou com `status=fechado`) |

Corpo do `POST`: `title` (1–120 caracteres), `description` (1–5000) e `priority`
(`baixa`, `media`, `alta`, `critica`; formas com acento aceitas). Corpo do `PATCH`: `priority` e
`reason` opcional (até 500 caracteres); `409` também se o chamado estiver fechado. Corpo do
fechamento: `resolution` opcional (até 1000). Todo chamado devolve `priorityHistory`; `closedAt`
e `resolution` aparecem só nos fechados. Datas em ISO 8601 UTC. Na listagem, `status` é opcional
(padrão `aberto`), `limit` tem padrão 50 e `overdue=true` só vale para abertos.

### Política de SLA

| Prioridade | Prazo (horas corridas a partir da abertura) |
|------------|------|
| crítica | 4 h |
| alta | 8 h |
| média | 24 h |
| baixa | 72 h |

Ao mudar a prioridade, o prazo é recalculado **a partir da abertura** (não do instante da
mudança): subir a prioridade de um chamado antigo pode deixá-lo imediatamente vencido.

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
(25 GB de armazenamento gratuitos; requisições custam centavos por milhão; o GSI `gsi1` com
projeção ALL duplica o armazenamento dos abertos, o `gsi2` o dos fechados, e cada listagem faz
4 `Query`) e API Gateway REST
(1 milhão de chamadas/mês nos primeiros 12 meses da conta; depois ~US$ 3,50 por milhão).
Logs com retenção de 14 dias. O stage tem throttling baixo (10 req/s, rajada 20) para limitar
custos em caso de abuso. A API é pública e sem autenticação: não a deixe no ar.

**Diferenças em relação à LocalStack:** a LocalStack não impõe IAM por padrão (o menor privilégio
é verificado no `terraform test`) e a URL tem outro formato (output `localstack_invoke_url`).
O point-in-time recovery da tabela só é ligado fora da LocalStack.

## Estrutura de pastas

```text
src/tickets/
  domain.py        # Priority, política de SLA, Ticket (abrir, reclassificar, fechar) — puro, sem boto3
  repository.py    # porta TicketRepository, adaptadores em memória e DynamoDB (ADRs 0003–0006)
  handlers.py      # handlers Lambda (eventos do API Gateway) + composition root
tests/
  unit/            # domínio, repositório (moto), handlers (dublês)
  integration/     # terraform apply na LocalStack + HTTP de ponta a ponta (-m integration)
infra/
  *.tf             # API Gateway, Lambdas, IAM, logs, DynamoDB, provider alternável
  tests/           # terraform test com mock_provider
docs/adr/          # decisões de arquitetura
openspec/          # specs vivas e changes (Spec-Driven Development)
.github/           # CI, Dependabot, templates de issue/PR
CHANGELOG.md       # histórico de versões (Keep a Changelog)
SECURITY.md        # como relatar vulnerabilidades
```

## Documentação

- ADRs: [`docs/adr/`](docs/adr/README.md) — [0001 Stack](docs/adr/0001-escolha-de-stack.md),
  [0002 LocalStack vs conta real](docs/adr/0002-localstack-vs-conta-real.md),
  [0003 Chave de partição DynamoDB](docs/adr/0003-modelagem-dynamodb-chave-de-particao.md),
  [0004 Histórico de prioridade no item](docs/adr/0004-historico-de-prioridade-no-item.md),
  [0005 GSI esparso com write sharding](docs/adr/0005-gsi-esparso-com-write-sharding.md),
  [0006 Fechamento por troca de índice esparso](docs/adr/0006-fechamento-por-troca-de-indice-esparso.md)
- Mudanças por versão: [`CHANGELOG.md`](CHANGELOG.md)
- OpenSpec: [`openspec/specs/`](openspec/specs/) (specs vivas) e
  [`openspec/changes/`](openspec/changes/) (histórico de changes)
- Linguagem ubíqua: [glossário do support-tickets-api](https://github.com/LuizH12380/support-tickets-api/blob/main/docs/ddd/glossario.md)

## Roadmap

- [x] Abrir e consultar chamado com prazo de SLA (v0.1.0)
- [x] Mudar prioridade com recálculo de SLA e histórico atômico (v0.2.0)
- [x] Listar abertos por prazo com filtro por prioridade via GSI esparso (v0.2.0)
- [x] Fechar chamado — `REMOVE gsi1pk` tira o chamado do índice; `status=fechado` na listagem (v0.3.0)
- [x] Só vencidos — `GET /tickets?overdue=true` com `gsi1sk < agora` na condição de chave (v0.3.0)
- [ ] Reabrir chamado e política de retenção dos fechados (TTL ou arquivamento).
- [ ] Paginação com cursor (`nextToken`) na listagem em leque.
- [ ] Evento `TicketOpened`/`TicketPriorityChanged` no EventBridge (ou via DynamoDB Streams).
- [ ] Migrar para API Gateway HTTP API (v2) e comparar custo/latência.
- [ ] Backend remoto de estado e deploy por OIDC do GitHub (validado só com `mock_provider`).

## Licença

[MIT](LICENSE) © 2026 Luiz Henrique de Jesus
