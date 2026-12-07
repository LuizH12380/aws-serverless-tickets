# Design

## Context

Reimplementação serverless da fatia "abrir e consultar chamado" do `support-tickets-api`,
mantendo a linguagem ubíqua (chamado, prioridade, prazo de SLA) e o contrato HTTP.
Sem conta AWS: LocalStack 4.9 localmente e no CI.

## Goals / Non-Goals

**Goals:**
- Fatia ponta a ponta API Gateway → Lambda → DynamoDB provisionada só com Terraform.
- Domínio puro e testável sem AWS; handlers testáveis sem AWS (dublês).
- Infra pronta para conta real trocando só `use_localstack`.

**Non-Goals:**
- Listagens, GSI, autenticação, observabilidade avançada (X-Ray, alarmes).

## Decisions

- **Camadas em Python**: `domain.py` (Priority, `sla_due_at`, `Ticket.open` — puro),
  `repository.py` (porta `TicketRepository`, `InMemoryTicketRepository`,
  `DynamoDbTicketRepository`), `handlers.py` (`make_create_handler`/`make_get_handler`
  recebem repositório, relógio e gerador de id; os handlers exportados para a Lambda montam as
  dependências reais de forma preguiçosa a partir de `TABLE_NAME`).
- **Uma Lambda por rota** com a mesma imagem de código e políticas IAM distintas
  (`dynamodb:PutItem` × `dynamodb:GetItem`, só no ARN da tabela; logs só no log group da função).
- **Chaves DynamoDB**: `pk=TICKET#<id>`, `sk=TICKET`, `attribute_not_exists(pk)` no put (ADR 0003).
- **Erros**: corpo `{"error": "validation_error"|"not_found", "message": "..."}`; ids que não são
  UUID respondem `404` sem consultar a tabela.
- **Provider configurável**: `use_localstack` + `localstack_endpoint` preenchem `endpoints` e
  desligam validações de credencial; `default_tags` aplica `project`, `env`, `managed-by`.
- **Testes**: pytest unitário (domínio, handlers com repositório em memória, adaptador DynamoDB
  com `moto`); `terraform test` com `mock_provider` para o plano; integração `-m integration`
  que faz `terraform apply` na LocalStack e chama a API via `urllib`.

## Risks / Trade-offs

- [Fidelidade da LocalStack] IAM não é imposto e a URL da API difere → output
  `localstack_invoke_url` separado de `invoke_url`; menor privilégio verificado no `terraform test`.
- [Cold start de Lambda na LocalStack] primeira chamada lenta → timeouts generosos no teste de integração.
- [Duas Lambdas] mais recursos para gerenciar → `for_each` sobre um mapa de funções.
