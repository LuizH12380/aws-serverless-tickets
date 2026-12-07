## ADDED Requirements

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
