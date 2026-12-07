# ticket-api Specification

## Purpose

Permitir abrir, consultar, reclassificar (mudar a prioridade, com histórico) e listar por prazo
os chamados de suporte por uma API serverless (API Gateway + Lambda + DynamoDB), calculando o
prazo de SLA pela prioridade desde a abertura, com a infraestrutura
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

### Requirement: Mudar prioridade do chamado
O sistema SHALL alterar a prioridade de um chamado existente em `PATCH /tickets/{id}/priority` a partir do campo `priority` (com ou sem acento) e do campo opcional `reason` (até 500 caracteres), MUST recalcular `slaDueAt` somando ao instante de abertura o prazo da nova prioridade e MUST responder `200` com o chamado atualizado.

#### Scenario: Subir prioridade recalcula o prazo a partir da abertura
- **WHEN** um chamado de prioridade `baixa` aberto em 2026-01-10T09:00:00Z recebe `PATCH /tickets/{id}/priority` com prioridade `crítica`
- **THEN** a resposta é `200` com prioridade `critica` e `slaDueAt` igual a 2026-01-10T13:00:00Z

#### Scenario: Mesma prioridade é idempotente
- **WHEN** o cliente envia `PATCH /tickets/{id}/priority` com a prioridade que o chamado já tem
- **THEN** a resposta é `200` com o chamado inalterado e nenhuma entrada nova no histórico

### Requirement: Registrar histórico de mudanças de prioridade
O sistema MUST registrar cada mudança efetiva de prioridade em `priorityHistory` do chamado com a prioridade anterior (`from`), a nova (`to`), o instante da mudança (`changedAt`) e o motivo (`reason`, ou nulo), MUST gravar o histórico na mesma operação atômica que altera a prioridade e o prazo, e SHALL devolver o histórico em `GET /tickets/{id}` (lista vazia para chamados nunca alterados).

#### Scenario: Histórico após duas mudanças
- **WHEN** um chamado `alta` muda para `critica` com motivo "Afeta o andar todo" e depois para `media`
- **THEN** `GET /tickets/{id}` devolve `priorityHistory` com duas entradas, na ordem, `alta`→`critica` com o motivo informado e `critica`→`media` com motivo nulo

#### Scenario: Chamado recém-aberto
- **WHEN** o cliente abre um chamado com `POST /tickets`
- **THEN** a resposta inclui `priorityHistory` igual a uma lista vazia

### Requirement: Rejeitar mudança de prioridade inválida
O sistema MUST responder `400 validation_error` quando o corpo não for um objeto JSON válido, quando a prioridade for desconhecida ou quando `reason` não for texto de até 500 caracteres; MUST responder `404 not_found` quando o chamado não existir ou o id não for UUID; e MUST responder `409 conflict` quando o chamado já tiver 50 mudanças ou quando outra requisição alterar a prioridade entre a leitura e a gravação. Em todos esses casos o sistema SHALL NOT alterar o chamado.

#### Scenario: Prioridade desconhecida
- **WHEN** o cliente envia `PATCH /tickets/{id}/priority` com prioridade `urgentissima`
- **THEN** a resposta é `400` com `error` igual a `validation_error` e o chamado não muda

#### Scenario: Chamado inexistente
- **WHEN** o cliente envia `PATCH /tickets/00000000-0000-4000-8000-000000000000/priority` com prioridade `alta`
- **THEN** a resposta é `404` com `error` igual a `not_found`

#### Scenario: Alteração concorrente
- **WHEN** a prioridade do chamado é alterada por outra requisição depois da leitura e antes da gravação
- **THEN** a resposta é `409` com `error` igual a `conflict` e a alteração da outra requisição é preservada

### Requirement: Menor privilégio da mudança de prioridade
A Lambda de mudança de prioridade MUST ter permissão apenas para `dynamodb:GetItem` e `dynamodb:UpdateItem`, restritas ao ARN da tabela de chamados, e SHALL NOT ter `PutItem`, `DeleteItem`, `Query` ou `Scan`.

#### Scenario: Política da função
- **WHEN** o `terraform test` planeja a infraestrutura com provider simulado
- **THEN** a política da função de mudança de prioridade contém exatamente `dynamodb:GetItem` e `dynamodb:UpdateItem` no ARN da tabela

### Requirement: Listar chamados abertos por prazo de SLA
O sistema SHALL listar em `GET /tickets` os chamados com status `aberto` ordenados por `slaDueAt` crescente, MUST aceitar o filtro opcional `priority` (com ou sem acento) e o parâmetro `limit` entre 1 e 100 (padrão 50), MUST responder `200` com `items` e `count`, e MUST obter os dados por consulta a um índice secundário, SHALL NOT usar `Scan`.

#### Scenario: Mais urgente primeiro
- **WHEN** existem chamados abertos `baixa`, `critica` e `media` abertos no mesmo instante e o cliente envia `GET /tickets?status=aberto`
- **THEN** a resposta é `200` com os chamados na ordem `critica`, `media`, `baixa` e `count` igual a 3

#### Scenario: Filtro por prioridade
- **WHEN** o cliente envia `GET /tickets?priority=alta`
- **THEN** a resposta contém apenas chamados de prioridade `alta`, ordenados por `slaDueAt`

#### Scenario: Limite de itens
- **WHEN** existem cinco chamados abertos e o cliente envia `GET /tickets?limit=2`
- **THEN** a resposta contém os dois chamados com menor `slaDueAt`

#### Scenario: Listagem acompanha a mudança de prioridade
- **WHEN** um chamado `baixa` muda para `critica` por `PATCH /tickets/{id}/priority`
- **THEN** `GET /tickets` passa a listá-lo antes dos chamados com prazo maior

### Requirement: Rejeitar parâmetros de listagem inválidos
O sistema MUST responder `400 validation_error` quando `status` for diferente de `aberto`, quando `priority` for desconhecida ou quando `limit` não for um inteiro entre 1 e 100.

#### Scenario: Status não suportado
- **WHEN** o cliente envia `GET /tickets?status=fechado`
- **THEN** a resposta é `400` com `error` igual a `validation_error`

#### Scenario: Limite fora da faixa
- **WHEN** o cliente envia `GET /tickets?limit=0`
- **THEN** a resposta é `400` com `error` igual a `validation_error`

### Requirement: Índice esparso com escrita distribuída
A tabela MUST ter o índice secundário global `gsi1` com chave de partição `gsi1pk` igual a `STATUS#aberto#<shard>` (shard de 0 a 3 derivado do id) e chave de ordenação `gsi1sk` igual ao `slaDueAt`, o sistema MUST manter `gsi1sk` igual a `slaDueAt` em toda mudança de prioridade, e a Lambda de listagem MUST ter permissão apenas para `dynamodb:Query` no ARN desse índice.

#### Scenario: Item do chamado aberto
- **WHEN** um chamado é aberto
- **THEN** o item tem `gsi1pk` com prefixo `STATUS#aberto#` e `gsi1sk` igual ao `slaDueAt`

#### Scenario: Política da função de listagem
- **WHEN** o `terraform test` planeja a infraestrutura com provider simulado
- **THEN** a política da função de listagem contém só `dynamodb:Query` no ARN `<tabela>/index/gsi1`
