# Tasks

## 1. Domínio (TDD)

- [ ] 1.1 `Ticket.close` com `closedAt`/`resolution`, rejeitando chamado já fechado e mudança de prioridade em fechado, verificado com teste unitário

## 2. Persistência (TDD)

- [ ] 2.1 `close` remove `gsi1pk`/`gsi1sk`, grava `gsi2pk`/`gsi2sk` num único `UpdateItem` condicional, verificado com testes unitários (memória e moto)
- [ ] 2.2 `list_closed` lista do fechamento mais recente ao mais antigo, com filtro e limite, verificado com testes unitários (memória e moto)
- [ ] 2.3 `list_open(due_before=...)` usa `gsi1sk < :agora` na condição de chave, verificado com teste unitário (moto + espião)
- [ ] 2.4 Mudança de prioridade condicionada a `status = aberto`, verificado com teste unitário

## 3. Handlers Lambda

- [ ] 3.1 `POST /tickets/{id}/close` (200, 404, 409, 400 para `resolution` inválida) verificado com teste unitário de handler
- [ ] 3.2 `GET /tickets` com `status=fechado` e `overdue=true|false` (400 para valores inválidos), verificado com teste unitário de handler

## 4. Infraestrutura

- [ ] 4.1 Terraform: GSI `gsi2`, `POST /tickets/{id}/close`, Lambda `close-ticket` só com `GetItem`+`UpdateItem` e `list-tickets` só com `Query` em `gsi1`/`gsi2`, verificado com `terraform test`
- [ ] 4.2 Integração `-m integration` na LocalStack: fechar, sair dos abertos, aparecer em `status=fechado`, `409` ao fechar de novo e `overdue=true`

## 5. Documentação

- [ ] 5.1 ADR 0006, README (contrato, exemplos, roadmap) e CHANGELOG 0.3.0, verificado por revisão
