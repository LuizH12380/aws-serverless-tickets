# Tasks

## 1. Domínio (TDD)

- [x] 1.1 `Ticket.change_priority` recalcula `slaDueAt` a partir da abertura e registra `PriorityChange`, verificado com teste unitário
- [x] 1.2 Mesma prioridade é no-op; limite de 50 mudanças e `reason` até 500 caracteres, verificados com teste unitário
- [x] 1.3 `priorityHistory` na representação pública e reconstrução de itens antigos sem o atributo, verificado com teste unitário

## 2. Persistência

- [x] 2.1 `update_priority` com `UpdateItem` condicional (`priority = :lida`) e `list_append`, verificado com testes unitários (memória e moto), incluindo conflito concorrente

## 3. Handler Lambda

- [x] 3.1 `PATCH /tickets/{id}/priority` (200, 200 idempotente, 400, 404, 409, 500) verificado com teste unitário de handler

## 4. Infraestrutura

- [x] 4.1 Terraform: recurso `/tickets/{id}/priority`, método `PATCH`, Lambda `change-ticket-priority` com só `GetItem`+`UpdateItem` na tabela, verificado com `terraform test` (mock_provider)
- [x] 4.2 Integração `-m integration` na LocalStack: PATCH muda prioridade, recalcula SLA, grava histórico no item e GET devolve o histórico

## 5. Documentação

- [x] 5.1 ADR 0004 (histórico no item × itens de evento) e índice de ADRs atualizados, verificado por revisão
