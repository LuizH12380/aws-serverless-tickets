# Proposal

## Why

Na primeira fatia a prioridade de um chamado é definida só na abertura. Na prática o
atendimento reclassifica chamados (um problema "baixa" que passa a afetar um andar inteiro vira
"crítica") e, quando isso acontece, o prazo de SLA precisa acompanhar. Também é preciso saber
**quem mudou o quê e quando** para auditar o cumprimento do SLA. Esta change entrega essa
operação como fatia vertical (domínio → DynamoDB → Lambda → API Gateway → Terraform).

## What Changes

- Nova rota `PATCH /tickets/{id}/priority` com corpo `{"priority": "...", "reason": "..."}`
  (`reason` opcional, até 500 caracteres).
- O prazo de SLA é **recalculado a partir da abertura** com a nova prioridade.
- Cada mudança é registrada no histórico `priorityHistory` do próprio item do chamado
  (`from`, `to`, `changedAt`, `reason`), gravado de forma **atômica** junto com a nova
  prioridade (um único `UpdateItem`). Limite de 50 mudanças por chamado.
- Mesma prioridade = operação idempotente: `200` sem gravar nem criar entrada no histórico.
- Concorrência otimista: a escrita é condicionada à prioridade lida; se outra requisição mudou
  o chamado no meio do caminho, a resposta é `409 conflict`.
- `GET /tickets/{id}` e `POST /tickets` passam a devolver `priorityHistory` (lista vazia na
  abertura).
- Nova Lambda `change-ticket-priority` com papel IAM próprio: só `dynamodb:GetItem` e
  `dynamodb:UpdateItem`, só no ARN da tabela.

Fora do escopo: listagem por prioridade/status (change `add-open-tickets-listing`), autenticação
e autoria da mudança (não há usuário autenticado ainda), eventos publicados (EventBridge),
fechamento de chamado.

## Capabilities

### New Capabilities
<!-- nenhuma -->

### Modified Capabilities
- `ticket-api`: nova operação de mudança de prioridade com recálculo de SLA e histórico.

## Impact

- `src/tickets/domain.py`: `PriorityChange`, `Ticket.change_priority`, `priorityHistory` na
  representação.
- `src/tickets/repository.py`: `update_priority` com `UpdateItem` condicional e `list_append`.
- `src/tickets/handlers.py`: `make_change_priority_handler` e entrypoint `change_ticket_priority`.
- `infra/`: recurso `/tickets/{id}/priority`, método `PATCH`, Lambda, papel IAM e log group.
- ADR 0004 (histórico no próprio item × itens de evento single-table).
