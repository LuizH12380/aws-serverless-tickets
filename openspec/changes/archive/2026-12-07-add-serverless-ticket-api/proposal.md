# Proposal

## Why

O domínio de chamados de suporte já existe como servidor Fastify no repositório
`support-tickets-api`. Esta change entrega a **mesma primeira fatia** numa arquitetura
serverless (API Gateway + Lambda + DynamoDB, provisionada com Terraform) para praticar
serverless, IaC e modelagem DynamoDB sem depender de uma conta AWS real (LocalStack).

## What Changes

- `POST /tickets` abre um chamado com título, descrição e prioridade (`baixa`, `media`, `alta`,
  `critica`, com ou sem acento) e responde `201` com `id`, `status: "aberto"`, `openedAt`,
  `slaDueAt` e header `Location`.
- `GET /tickets/{id}` consulta um chamado (`200`) ou responde `404 not_found`.
- Entrada inválida (JSON malformado, campo ausente/vazio/longo demais, prioridade desconhecida)
  responde `400 validation_error` sem gravar nada.
- Política de SLA por prioridade: crítica 4h, alta 8h, média 24h, baixa 72h (horas corridas).
- Persistência em DynamoDB com chave `pk=TICKET#<id>`, `sk=TICKET` (ADR 0003) e escrita
  condicional (nunca sobrescreve).
- Terraform em `infra/` com provider configurável (`use_localstack`), IAM de menor privilégio
  por função e tags padrão; teste de integração faz `terraform apply` na LocalStack.

Fora do escopo: mudar prioridade, fechar chamado, SLA estourado/listagens (GSI), autenticação,
domínio customizado, eventos de domínio publicados (EventBridge), calendário de horas úteis.

## Capabilities

### New Capabilities
- `ticket-api`: abertura e consulta de chamados via API serverless com cálculo de prazo de SLA
  e persistência em DynamoDB.

### Modified Capabilities
<!-- nenhuma -->

## Impact

- Novo pacote Python `src/tickets` (domínio, repositório, handlers).
- Nova infraestrutura `infra/` (API Gateway REST, 2 Lambdas, tabela DynamoDB, IAM, logs).
- CI com job de unitários + lint + OpenSpec e job de integração com LocalStack 4.9.
