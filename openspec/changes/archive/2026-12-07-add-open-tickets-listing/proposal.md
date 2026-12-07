# Proposal

## Why

Até aqui só é possível consultar um chamado pelo id. A pergunta mais comum de quem atende é
"**quais chamados abertos vencem primeiro?**", opcionalmente filtrando por prioridade. Responder
isso com `Scan` seria caro e lento; o ADR 0003 já previa um GSI esparso para esse padrão de
acesso (A4). Esta change o implementa de ponta a ponta.

## What Changes

- Nova rota `GET /tickets?status=aberto[&priority=<p>][&limit=<n>]` que lista chamados abertos
  **ordenados por `slaDueAt` crescente** (o mais urgente primeiro), com filtro opcional por
  prioridade e `limit` de 1 a 100 (padrão 50). Resposta `200 {"items": [...], "count": n}`.
- `status` é opcional (padrão `aberto`); qualquer outro status, prioridade desconhecida ou
  `limit` inválido respondem `400 validation_error`.
- Novo GSI esparso `gsi1` na tabela: `gsi1pk = STATUS#aberto#<shard>` (shard 0..3, derivado do id)
  e `gsi1sk = slaDueAt`. A abertura grava os atributos; a mudança de prioridade atualiza
  `gsi1sk` junto com `slaDueAt` (mesmo `UpdateItem`).
- A listagem consulta os 4 shards (`Query`, nunca `Scan`) e intercala os resultados.
- Nova Lambda `list-tickets` com papel IAM próprio: só `dynamodb:Query`, só no ARN do índice.

Fora do escopo: paginação com cursor (`nextToken`), outros status (não há fechamento ainda),
ordenação diferente de `slaDueAt`, filtro "só vencidos".

## Capabilities

### New Capabilities
<!-- nenhuma -->

### Modified Capabilities
- `ticket-api`: listagem de chamados abertos por prazo de SLA com filtro por prioridade.

## Impact

- `src/tickets/repository.py`: atributos `gsi1pk`/`gsi1sk`, `open_shard`, `list_open`.
- `src/tickets/handlers.py`: `make_list_handler` e entrypoint `list_tickets`.
- `infra/`: GSI `gsi1` (projeção ALL), método `GET /tickets`, Lambda `list-tickets` e IAM.
- ADR 0005 (GSI esparso com write sharding e consulta em leque).
