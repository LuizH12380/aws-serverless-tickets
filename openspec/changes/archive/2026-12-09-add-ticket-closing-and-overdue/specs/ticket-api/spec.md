## ADDED Requirements

### Requirement: Fechar chamado
O sistema SHALL fechar um chamado aberto em `POST /tickets/{id}/close` com o campo opcional `resolution` (até 1000 caracteres), MUST mudar o status para `fechado`, MUST registrar `closedAt` (instante do fechamento, ISO 8601 UTC) e `resolution` (ou nulo), MUST tirar o chamado do índice de abertos e colocá-lo no índice de fechados na mesma operação atômica, e MUST responder `200` com o chamado fechado.

#### Scenario: Fechar chamado aberto
- **WHEN** o cliente envia `POST /tickets/{id}/close` com `resolution` "Cabo trocado" para um chamado aberto
- **THEN** a resposta é `200` com `status` igual a `fechado`, `closedAt` preenchido e `resolution` igual a "Cabo trocado"

#### Scenario: Chamado fechado sai da listagem de abertos
- **WHEN** um chamado aberto é fechado
- **THEN** `GET /tickets?status=aberto` deixa de listá-lo e o item não tem mais `gsi1pk` nem `gsi1sk`

### Requirement: Rejeitar fechamento inválido
O sistema MUST responder `404 not_found` ao fechar chamado inexistente ou id que não seja UUID, MUST responder `400 validation_error` quando o corpo não for um objeto JSON válido ou `resolution` não for texto de até 1000 caracteres, e MUST responder `409 conflict` quando o chamado já estiver fechado (inclusive se outra requisição o fechar entre a leitura e a gravação). Em todos esses casos o sistema SHALL NOT alterar o chamado.

#### Scenario: Fechar duas vezes
- **WHEN** o cliente envia `POST /tickets/{id}/close` para um chamado já fechado
- **THEN** a resposta é `409` com `error` igual a `conflict` e `closedAt` não muda

#### Scenario: Fechar chamado inexistente
- **WHEN** o cliente envia `POST /tickets/00000000-0000-4000-8000-000000000000/close`
- **THEN** a resposta é `404` com `error` igual a `not_found`

### Requirement: Listar chamados fechados
O sistema SHALL listar em `GET /tickets?status=fechado` os chamados fechados ordenados por `closedAt` decrescente (o fechamento mais recente primeiro), MUST aceitar os mesmos `priority` e `limit` da listagem de abertos, e MUST obter os dados por consulta ao índice esparso de fechados, SHALL NOT usar `Scan`.

#### Scenario: Fechamento mais recente primeiro
- **WHEN** dois chamados são fechados em sequência e o cliente envia `GET /tickets?status=fechado`
- **THEN** a resposta é `200` com o último chamado fechado antes do primeiro, ambos com `status` igual a `fechado`

### Requirement: Listar só chamados vencidos
O sistema SHALL, em `GET /tickets?overdue=true`, listar apenas os chamados abertos com `slaDueAt` anterior ao instante da requisição, na mesma ordem e com os mesmos filtros da listagem de abertos, e MUST aplicar o corte de prazo na condição de chave do índice (`gsi1sk < agora`), SHALL NOT aplicá-lo como filtro após a leitura. `overdue=false` MUST equivaler a omitir o parâmetro.

#### Scenario: Só vencidos
- **WHEN** existe um chamado aberto com prazo já passado e outro com prazo futuro e o cliente envia `GET /tickets?overdue=true`
- **THEN** a resposta contém só o chamado com prazo passado

#### Scenario: Corte na condição de chave
- **WHEN** o repositório consulta os vencidos
- **THEN** cada `Query` no `gsi1` usa `gsi1pk = :pk AND gsi1sk < :agora` como `KeyConditionExpression`

### Requirement: Menor privilégio do fechamento
A Lambda de fechamento MUST ter permissão apenas para `dynamodb:GetItem` e `dynamodb:UpdateItem`, restritas ao ARN da tabela de chamados, e SHALL NOT ter `PutItem`, `DeleteItem`, `Query` ou `Scan`.

#### Scenario: Política da função de fechamento
- **WHEN** o `terraform test` planeja a infraestrutura com provider simulado
- **THEN** a política da função de fechamento contém exatamente `dynamodb:GetItem` e `dynamodb:UpdateItem` no ARN da tabela

### Requirement: Índice esparso de chamados fechados
A tabela MUST ter o índice secundário global `gsi2` com chave de partição `gsi2pk` igual a `STATUS#fechado#<shard>` e chave de ordenação `gsi2sk` igual ao `closedAt`, e o sistema MUST manter cada chamado em exatamente um dos índices `gsi1` (abertos) e `gsi2` (fechados) conforme o status.

#### Scenario: Item do chamado fechado
- **WHEN** um chamado é fechado
- **THEN** o item tem `gsi2pk` com prefixo `STATUS#fechado#` e `gsi2sk` igual ao `closedAt`, e não tem `gsi1pk`

### Requirement: Não mudar a prioridade de chamado fechado
O sistema MUST responder `409 conflict` a `PATCH /tickets/{id}/priority` quando o chamado estiver fechado, inclusive se ele for fechado entre a leitura e a gravação, e SHALL NOT alterar o chamado.

#### Scenario: Chamado fechado
- **WHEN** o cliente envia `PATCH /tickets/{id}/priority` para um chamado fechado
- **THEN** a resposta é `409` com `error` igual a `conflict` e a prioridade não muda

## MODIFIED Requirements

### Requirement: Rejeitar parâmetros de listagem inválidos
O sistema MUST responder `400 validation_error` quando `status` for diferente de `aberto` e `fechado`, quando `priority` for desconhecida, quando `limit` não for um inteiro entre 1 e 100, quando `overdue` for diferente de `true` e `false`, ou quando `overdue=true` for combinado com `status=fechado`.

#### Scenario: Status não suportado
- **WHEN** o cliente envia `GET /tickets?status=pendente`
- **THEN** a resposta é `400` com `error` igual a `validation_error`

#### Scenario: Limite fora da faixa
- **WHEN** o cliente envia `GET /tickets?limit=0`
- **THEN** a resposta é `400` com `error` igual a `validation_error`

#### Scenario: Vencidos entre fechados
- **WHEN** o cliente envia `GET /tickets?status=fechado&overdue=true`
- **THEN** a resposta é `400` com `error` igual a `validation_error`

### Requirement: Índice esparso com escrita distribuída
A tabela MUST ter o índice secundário global `gsi1` com chave de partição `gsi1pk` igual a `STATUS#aberto#<shard>` (shard de 0 a 3 derivado do id) e chave de ordenação `gsi1sk` igual ao `slaDueAt`, o sistema MUST manter `gsi1sk` igual a `slaDueAt` em toda mudança de prioridade, e a Lambda de listagem MUST ter permissão apenas para `dynamodb:Query` nos ARNs dos índices `gsi1` e `gsi2`.

#### Scenario: Item do chamado aberto
- **WHEN** um chamado é aberto
- **THEN** o item tem `gsi1pk` com prefixo `STATUS#aberto#` e `gsi1sk` igual ao `slaDueAt`, e não tem `gsi2pk`

#### Scenario: Política da função de listagem
- **WHEN** o `terraform test` planeja a infraestrutura com provider simulado
- **THEN** a política da função de listagem contém só `dynamodb:Query` nos ARNs `<tabela>/index/gsi1` e `<tabela>/index/gsi2`
