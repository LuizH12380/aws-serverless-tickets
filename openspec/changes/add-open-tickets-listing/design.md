# Design

## Context

Padrão de acesso A4 do ADR 0003: listar chamados abertos ordenados pelo prazo de SLA. Status e
prioridade têm cardinalidade baixíssima (1 e 4 valores), então usá-los diretamente como chave
de partição de um índice concentraria todas as escritas de chamados abertos numa partição.

## Goals / Non-Goals

**Goals:**
- Listagem por `Query` em índice, ordenada pelo prazo, sem `Scan`.
- Índice esparso: só chamados abertos ocupam o GSI (quando houver fechamento, basta `REMOVE gsi1pk`).
- Papel IAM da Lambda de listagem restrito a `Query` no índice.

**Non-Goals:**
- Paginação com cursor entre shards; consultas por intervalo de datas.

## Decisions

- **Chaves do índice**: `gsi1pk = "STATUS#aberto#<shard>"`, `gsi1sk = slaDueAt` (ISO 8601 UTC,
  ordena lexicograficamente). `shard = crc32(id) % 4` — determinístico e estável.
- **Por que não `PRIORITY#<p>` como partição?** Prioridade vira filtro; ordenar por prazo é o
  que importa, e um chamado que muda de prioridade não precisaria mudar de partição. Com
  `FilterExpression priority = :p` a consulta continua lendo só chamados abertos.
- **Consulta em leque (scatter-gather)**: para cada shard, `Query` ascendente paginando até
  obter `limit` itens que passam no filtro (ou acabar); depois intercala por
  `(slaDueAt, id)` e corta em `limit`. Como cada shard já vem ordenado, o resultado é exato.
- **`limit` × `FilterExpression`**: o `Limit` do DynamoDB é aplicado antes do filtro, então o
  código pagina com `ExclusiveStartKey` em vez de confiar num único `Query`.
- **Projeção ALL** no GSI: devolve o chamado completo sem `GetItem` extra (o custo é armazenar
  o item duas vezes; itens pequenos).
- **Mudança de prioridade**: o mesmo `UpdateItem` atualiza `slaDueAt` e `gsi1sk`, então a
  ordem do índice acompanha o novo prazo (consistência eventual do GSI).
- **HTTP**: `queryStringParameters` pode ser `null`; `status` padrão `aberto`; `limit` inteiro
  entre 1 e 100. Erros `400 validation_error`.
- **IAM**: `list-tickets` só com `dynamodb:Query` em `<arn-da-tabela>/index/gsi1`.

## Risks / Trade-offs

- [4 consultas por listagem] → custo e latência multiplicados por 4; aceitável no volume de
  estudo e configurável pela constante `OPEN_SHARDS`.
- [GSI eventualmente consistente] → um chamado recém-aberto ou recém-alterado pode demorar
  milissegundos para aparecer na ordem nova; documentado.
- [Sem cursor de paginação] → no máximo 100 itens por chamada; cursor fica no roadmap.
