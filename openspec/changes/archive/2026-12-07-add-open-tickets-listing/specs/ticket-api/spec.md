## ADDED Requirements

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
