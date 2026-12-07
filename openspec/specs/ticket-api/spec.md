# ticket-api Specification

## Purpose

Permitir abrir e consultar chamados de suporte por uma API serverless (API Gateway + Lambda +
DynamoDB), calculando o prazo de SLA pela prioridade desde a abertura, com a infraestrutura
declarada em Terraform e executável na LocalStack ou numa conta AWS real.

## Requirements

### Requirement: Abrir chamado via API
O sistema SHALL abrir um chamado em `POST /tickets` a partir de título, descrição e prioridade, atribuindo um identificador UUID, status `aberto` e o instante de abertura, MUST persisti-lo no DynamoDB e MUST responder `201` com os dados do chamado e o header `Location` apontando para `/tickets/{id}`.

#### Scenario: Abrir chamado válido
- **WHEN** o cliente envia `POST /tickets` com título "Impressora não imprime", descrição "Fila travada desde cedo" e prioridade `alta`
- **THEN** a resposta é `201` com um `id`, `status` igual a `aberto`, prioridade `alta`, `openedAt` igual ao instante atual e header `Location` igual a `/tickets/{id}`

#### Scenario: Prioridade informada com acento
- **WHEN** o cliente envia `POST /tickets` com prioridade `crítica`
- **THEN** a resposta é `201` e a prioridade retornada é `critica`

### Requirement: Calcular prazo de SLA pela prioridade
O sistema MUST calcular `slaDueAt` somando ao instante de abertura o prazo da política de SLA: crítica 4 horas, alta 8 horas, média 24 horas e baixa 72 horas (horas corridas).

#### Scenario: Chamado crítico
- **WHEN** um chamado de prioridade `critica` é aberto em 2026-01-10T09:00:00Z
- **THEN** o `slaDueAt` é 2026-01-10T13:00:00Z

#### Scenario: Chamado de prioridade baixa
- **WHEN** um chamado de prioridade `baixa` é aberto em 2026-01-10T09:00:00Z
- **THEN** o `slaDueAt` é 2026-01-13T09:00:00Z

### Requirement: Rejeitar entrada inválida
O sistema MUST responder `400` com `error` igual a `validation_error` quando o corpo não for um objeto JSON válido, quando título (1 a 120 caracteres) ou descrição (1 a 5000 caracteres) estiverem ausentes, vazios ou acima do limite, ou quando a prioridade não for conhecida, e SHALL NOT gravar o chamado.

#### Scenario: Prioridade desconhecida
- **WHEN** o cliente envia `POST /tickets` com prioridade `urgentissima`
- **THEN** a resposta é `400` com `error` igual a `validation_error` e nada é gravado na tabela

#### Scenario: Título em branco
- **WHEN** o cliente envia `POST /tickets` com título composto só de espaços
- **THEN** a resposta é `400` com `error` igual a `validation_error`

#### Scenario: JSON malformado
- **WHEN** o cliente envia `POST /tickets` com corpo `{"title":`
- **THEN** a resposta é `400` com `error` igual a `validation_error`

### Requirement: Consultar chamado via API
O sistema SHALL retornar `200` com os dados do chamado em `GET /tickets/{id}` quando ele existir, e MUST responder `404` com `error` igual a `not_found` quando não existir ou quando o id não for um UUID.

#### Scenario: Consultar chamado existente
- **WHEN** o cliente abre um chamado e em seguida envia `GET /tickets/{id}` com o id retornado
- **THEN** a resposta é `200` com o mesmo título, prioridade, status e `slaDueAt`

#### Scenario: Consultar chamado inexistente
- **WHEN** o cliente envia `GET /tickets/00000000-0000-4000-8000-000000000000`
- **THEN** a resposta é `404` com `error` igual a `not_found`

### Requirement: Infraestrutura como código pronta para LocalStack e conta real
A infraestrutura MUST ser declarada em Terraform, SHALL aplicar as tags `project`, `env` e `managed-by=terraform` em todos os recursos, MUST conceder a cada Lambda apenas as ações DynamoDB e de logs que ela usa, e SHALL alternar entre LocalStack e AWS real apenas pela variável `use_localstack`.

#### Scenario: Apply na LocalStack
- **WHEN** o teste de integração executa `terraform apply` com `use_localstack=true` contra a LocalStack 4.9
- **THEN** a API responde `201` ao `POST /tickets` e `200` ao `GET /tickets/{id}` do chamado criado

#### Scenario: Menor privilégio
- **WHEN** o `terraform test` planeja a infraestrutura com provider simulado
- **THEN** a política da função de criação contém só `dynamodb:PutItem` e a da consulta só `dynamodb:GetItem` na tabela de chamados
