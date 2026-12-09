# Design

## Context

O índice `gsi1` (ADR 0005) só contém chamados abertos porque só eles têm `gsi1pk`. Fechar é,
portanto, tirar o item do índice. Listar fechados exige outro caminho de leitura; listar
vencidos é um recorte por prazo dentro dos abertos.

## Goals / Non-Goals

**Goals:**
- Fechamento atômico e condicional: status, `closedAt`, `resolution` e troca de índice numa só
  escrita, sem janela em que o chamado esteja nos dois índices ou em nenhum.
- Vencidos sem `FilterExpression`: só os itens vencidos são lidos (e cobrados).
- Lambda de listagem continua sem acesso à tabela base.

**Non-Goals:**
- Reabertura, cursor de paginação, SLA de fechados.

## Decisions

- **Fechar = `UpdateItem` condicional**:
  `SET #status = :fechado, closedAt = :at, resolution = :res, gsi2pk = :pk2, gsi2sk = :at
  REMOVE gsi1pk, gsi1sk` com `ConditionExpression attribute_exists(pk) AND #status = :aberto`.
  `status` é palavra reservada do DynamoDB, daí `ExpressionAttributeNames`. Condição falhou →
  `ConcurrentModificationError` → `409`.
- **Segundo índice esparso `gsi2`** para fechados: `gsi2pk = STATUS#fechado#<shard>` (mesmo
  `crc32(id) % 4`), `gsi2sk = closedAt`. Consulta descendente (`ScanIndexForward=false`) em
  leque, intercalada por `(closedAt, id)` decrescente.
- **Por que não reaproveitar o `gsi1` com `STATUS#fechado#<shard>`?** Funcionaria com um índice
  só, mas o `gsi1sk` dos fechados precisaria mudar de significado (prazo → fechamento) e o
  índice deixaria de ser "só abertos" — a consulta de vencidos e o raciocínio de custo do
  ADR 0005 ficariam condicionados ao prefixo. Dois índices de propósito único são mais
  legíveis; o custo extra é o armazenamento do `gsi2` (só fechados, projeção ALL). Registrado
  no ADR 0006.
- **Vencidos**: `KeyConditionExpression = gsi1pk = :pk AND gsi1sk < :agora`, com `:agora` no
  mesmo formato ISO 8601 UTC com milissegundos de `slaDueAt` (ordem lexicográfica =
  cronológica). O "agora" vem do relógio injetado no handler.
- **Mudança de prioridade**: o domínio rejeita chamado fechado (`TicketClosedError` → `409`) e
  o `UpdateItem` ganha `#status = :aberto` na condição, cobrindo a corrida "fechou entre a
  leitura e a gravação" (sem isso, o `SET gsi1sk` recriaria metade da chave do índice).
- **Resposta**: `closedAt`/`resolution` só aparecem em chamados fechados, para não mudar o
  corpo dos abertos.
- **HTTP**: `POST /tickets/{id}/close` (ação de domínio, não edição genérica de campo); corpo
  vazio ou `{}` é válido. `overdue` aceita `true`/`false` (sem diferenciar caixa).
- **IAM**: `close-ticket` com `GetItem` + `UpdateItem` na tabela; `list-tickets` com `Query` em
  `index/gsi1` e `index/gsi2`.

## Risks / Trade-offs

- [GSI eventualmente consistente] → um chamado recém-fechado pode aparecer por milissegundos
  ainda na listagem de abertos.
- [Novo GSI numa tabela existente] → numa conta real o `gsi2` é criado online (backfill); os
  itens antigos já fechados não existem (não havia fechamento antes).
- [`overdue` depende do relógio da Lambda] → aceitável; o prazo é calculado no mesmo relógio.
