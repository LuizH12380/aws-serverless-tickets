# Changelog

Todas as mudanças relevantes deste projeto são documentadas aqui.

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto usa
[versionamento semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

## [0.3.0] - 2026-12-09

### Adicionado

- `POST /tickets/{id}/close`: fecha o chamado com `closedAt` e `resolution` opcional (até 1000
  caracteres) num único `UpdateItem` condicional que faz `REMOVE gsi1pk, gsi1sk` (sai do índice
  esparso de abertos) e grava `gsi2pk`/`gsi2sk` (entra no de fechados). Fechar de novo responde
  `409 conflict` ([ADR 0006](docs/adr/0006-fechamento-por-troca-de-indice-esparso.md)).
- `GET /tickets?status=fechado`: lista os fechados do fechamento mais recente ao mais antigo,
  com `priority` e `limit`, via novo GSI esparso `gsi2` (write sharding em 4 partições).
- `GET /tickets?overdue=true`: só os abertos com SLA estourado, com `gsi1sk < agora` na condição
  de chave (sem `FilterExpression`).
- Lambda `close-ticket` (só `GetItem` + `UpdateItem` na tabela), com asserções de menor
  privilégio no `terraform test`.
- Testes unitários (domínio, repositório com moto, handlers) e de integração na LocalStack para
  fechamento, listagem de fechados e vencidos.

### Alterado

- `list-tickets` passa a ter `dynamodb:Query` em `index/gsi1` e `index/gsi2` (continua sem acesso
  à tabela base).
- `GET /tickets?status=fechado` deixa de responder `400`; status desconhecido (ex.: `pendente`)
  continua `400`.
- Mudar a prioridade de chamado fechado responde `409 conflict`; o `UpdateItem` da mudança exige
  `status = aberto` na condição.
- Chamados fechados passam a incluir `closedAt` e `resolution` na resposta.
- Dependabot passa a ignorar majors de `hashicorp/aws`, fixando o provider em `~> 5.x`: os
  waiters do 6.x falham no `apply` na LocalStack 4.9 (PR #5 fechado).

## [0.2.0] - 2026-12-07

### Adicionado

- `PATCH /tickets/{id}/priority`: muda a prioridade, recalcula `slaDueAt` a partir da abertura e
  registra a mudança (`from`, `to`, `changedAt`, `reason`) em `priorityHistory`, numa única
  escrita atômica (`UpdateItem` condicional com `list_append`). Mesma prioridade é idempotente;
  alteração concorrente ou mais de 50 mudanças respondem `409 conflict`
  ([ADR 0004](docs/adr/0004-historico-de-prioridade-no-item.md)).
- `GET /tickets?status=aberto&priority=<p>&limit=<n>`: lista chamados abertos do prazo mais
  próximo ao mais distante, com filtro opcional por prioridade, via GSI esparso `gsi1` com write
  sharding em 4 partições e consulta em leque — sem `Scan`
  ([ADR 0005](docs/adr/0005-gsi-esparso-com-write-sharding.md)).
- Lambdas `change-ticket-priority` (só `GetItem` + `UpdateItem` na tabela) e `list-tickets`
  (só `Query` no índice `gsi1`), com asserções de menor privilégio no `terraform test`.
- Testes unitários (domínio, repositório com moto, handlers) e de integração na LocalStack para
  as duas rotas novas.
- `CHANGELOG.md`, `SECURITY.md`, Dependabot (uv, Terraform, GitHub Actions) e templates de
  issue/PR.

### Alterado

- Respostas de chamado passam a incluir `priorityHistory` (lista vazia na abertura).
- A abertura grava também `gsi1pk`/`gsi1sk` para o índice de chamados abertos.
- Nomes de Lambdas, papéis IAM e log groups passam a vir de um nome explícito por função
  (`create-ticket`, `get-ticket`, `change-ticket-priority`, `list-tickets`).

## [0.1.0] - 2026-12-07

### Adicionado

- `POST /tickets` abre um chamado com prioridade (baixa, média, alta, crítica) e calcula o prazo
  de SLA (4 h, 8 h, 24 h, 72 h corridas); `GET /tickets/{id}` consulta o chamado.
- API Gateway REST + uma Lambda Python 3.12 por rota + DynamoDB on-demand (`pk = TICKET#<id>`,
  `sk = TICKET`), provisionados com Terraform e provider alternável LocalStack ↔ conta real.
- IAM de menor privilégio por função, tags padrão e `terraform test` com `mock_provider`.
- Testes unitários (pytest + moto) e teste de integração com `terraform apply` na LocalStack 4.9.
- CI no GitHub Actions (lint, unitários, Terraform, OpenSpec e integração com LocalStack).
- ADRs 0001–0003 e specs OpenSpec.

[Não lançado]: https://github.com/LuizH12380/aws-serverless-tickets/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/LuizH12380/aws-serverless-tickets/releases/tag/v0.3.0
[0.2.0]: https://github.com/LuizH12380/aws-serverless-tickets/releases/tag/v0.2.0
[0.1.0]: https://github.com/LuizH12380/aws-serverless-tickets/tree/9385bd0
