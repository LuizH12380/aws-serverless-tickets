# Design

## Context

O chamado está num único item DynamoDB (`pk=TICKET#<id>`, `sk=TICKET`, ADR 0003). O ADR 0003
previa o histórico como itens `EVENT#<timestamp>` na mesma partição. Ao implementar, a
restrição de **menor privilégio** e a necessidade de **atomicidade** (prioridade, prazo e
histórico nunca podem divergir) levaram a rever essa escolha — registrada no ADR 0004.

## Goals / Non-Goals

**Goals:**
- Mudar a prioridade, recalcular `slaDueAt` e registrar o histórico numa única escrita atômica.
- Não perder atualizações concorrentes (sem "last write wins" silencioso).
- Papel IAM da nova Lambda sem `PutItem`, `DeleteItem`, `Query` ou `Scan`.

**Non-Goals:**
- Auditoria de autoria (não há autenticação), histórico de outros campos, paginação do histórico.

## Decisions

- **Domínio puro**: `Ticket.change_priority(new, *, changed_at, reason)` devolve um novo `Ticket`
  (imutável) com prioridade nova, `sla_due_at = opened_at + SLA[new]` e uma `PriorityChange`
  anexada a `priority_history`. Mesma prioridade devolve o próprio chamado (no-op).
  Limite `MAX_PRIORITY_CHANGES = 50` (`HistoryLimitError`) para o item nunca se aproximar do
  limite de 400 KB do DynamoDB.
- **SLA a partir da abertura**, não do instante da mudança: o relógio do cliente começou a
  correr quando ele abriu o chamado. Subir a prioridade pode deixar o chamado imediatamente
  vencido — é o comportamento esperado e fica visível em `slaDueAt`.
- **Persistência**: `GetItem` para ler o estado atual (o prazo depende de `openedAt`, e o
  DynamoDB não faz aritmética de datas numa expressão) seguido de **um** `UpdateItem`:
  `SET priority, slaDueAt, priorityHistory = list_append(if_not_exists(priorityHistory, []), [entrada])`
  com `ConditionExpression attribute_exists(pk) AND priority = :prioridadeLida`.
  A condição implementa concorrência otimista sem atributo de versão: como `openedAt` é imutável,
  se a prioridade continua a mesma o resultado calculado continua correto (o caso ABA é inofensivo).
  `ConditionalCheckFailedException` vira `ConcurrentModificationError` → `409 conflict`.
- **Histórico no item (lista)** em vez de itens `EVENT#` (ADR 0004): uma escrita só, sem
  `TransactWriteItems`, sem `PutItem` no papel IAM, e o `GET` continua sendo um `GetItem`.
- **HTTP**: ordem de validação `id` (404 se não for UUID) → corpo (400) → existência (404) →
  histórico cheio (409) → gravação (409 em conflito). Resposta `200` com o chamado completo.
- **IAM**: `change-ticket-priority` recebe `dynamodb:GetItem` + `dynamodb:UpdateItem` só no ARN
  da tabela; verificado no `terraform test`.

## Risks / Trade-offs

- [Item cresce com o histórico] → limite de 50 entradas; cada entrada tem < 1 KB.
- [Duas chamadas DynamoDB por PATCH] → latência extra de um `GetItem` (milissegundos), aceitável
  pela simplicidade e pelo IAM menor que uma transação exigiria.
- [Conflito devolvido ao cliente] → o cliente pode repetir o `PATCH`; a operação é idempotente.
