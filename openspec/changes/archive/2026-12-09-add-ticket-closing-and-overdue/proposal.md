# Proposal

## Why

Um chamado só nasce e muda de prioridade: nunca termina. Sem fechamento, a listagem de abertos
cresce para sempre e não há como saber o que já foi resolvido. Além disso, a pergunta "**quais
chamados já estouraram o SLA?**" hoje exige baixar a lista inteira e filtrar no cliente. O
ADR 0005 já previa as duas coisas: `REMOVE gsi1pk` tira o chamado do índice esparso, e
`gsi1sk = slaDueAt` permite pedir só os vencidos na própria condição de chave.

## What Changes

- Nova rota `POST /tickets/{id}/close` com corpo opcional `{"resolution": "..."}` (até 1000
  caracteres): muda o status para `fechado`, grava `closedAt` e `resolution` e responde `200`
  com o chamado. Fechar um chamado já fechado responde `409 conflict`; inexistente, `404`.
- Mudar a prioridade de um chamado fechado responde `409 conflict`.
- O fechamento é um único `UpdateItem` condicional (`status = aberto`) que **remove
  `gsi1pk`/`gsi1sk`** (o chamado sai do índice de abertos) e grava `gsi2pk = STATUS#fechado#<shard>`
  e `gsi2sk = closedAt` (entra num segundo índice esparso, de fechados).
- `GET /tickets?status=fechado` lista os fechados do **fechamento mais recente ao mais antigo**,
  com o mesmo filtro `priority` e `limit`.
- `GET /tickets?overdue=true` lista só os abertos com `slaDueAt` anterior ao instante da
  requisição, usando `gsi1sk < :agora` na condição de chave (não em filtro). `overdue=false` é o
  mesmo que omitir; outros valores, ou `overdue=true` com `status=fechado`, respondem `400`.
- Chamados respondem `closedAt` e `resolution` quando fechados (ausentes enquanto abertos).
- Nova Lambda `close-ticket` (só `GetItem` + `UpdateItem` na tabela); `list-tickets` passa a ter
  `Query` em `index/gsi1` e `index/gsi2` — ainda sem acesso à tabela base.

Fora do escopo: reabrir chamado, paginação com cursor, prazo de SLA "pausado", filtro de
vencidos entre fechados (fechado fora do prazo), notificações de SLA estourado.

## Capabilities

### New Capabilities
<!-- nenhuma -->

### Modified Capabilities
- `ticket-api`: fechamento de chamado, listagem de fechados e filtro de vencidos.

## Impact

- `src/tickets/domain.py`: status `fechado`, `Ticket.close`, `closedAt`/`resolution`,
  `TicketClosedError`.
- `src/tickets/repository.py`: `close`, `list_closed`, `list_open(due_before=...)`, condição de
  status aberto na mudança de prioridade.
- `src/tickets/handlers.py`: `make_close_handler`, entrypoint `close_ticket`, parâmetros
  `status=fechado` e `overdue` na listagem.
- `infra/`: GSI `gsi2`, recurso `/tickets/{id}/close`, Lambda `close-ticket` e IAM.
- ADR 0006 (fechamento por troca de índice esparso e vencidos pela condição de chave).
