# 0003 — Modelagem DynamoDB: chave de partição

- Status: Aceito
- Data: 2026-12-07

## Contexto

No DynamoDB o desenho das chaves é feito **a partir dos padrões de acesso**, não das entidades.
Padrões de acesso desta fatia e dos próximos passos do roadmap:

| # | Padrão de acesso | Fatia |
|---|------------------|-------|
| A1 | Gravar um chamado novo (sem sobrescrever) | atual |
| A2 | Buscar um chamado pelo id | atual |
| A3 | Listar histórico/eventos de um chamado (mudança de prioridade, fechamento) | futura |
| A4 | Listar chamados abertos com SLA vencendo/estourado, ordenados por `slaDueAt` | futura |

Os ids são UUID v4 (alta cardinalidade, distribuição uniforme).

## Decisão

Tabela única `tickets` (single-table design) com chaves genéricas:

| Atributo | Tipo | Valor para o chamado |
|----------|------|----------------------|
| `pk` (partition key) | S | `TICKET#<id>` |
| `sk` (sort key) | S | `TICKET` |

Demais atributos: `id`, `title`, `description`, `priority`, `status`, `openedAt`, `slaDueAt`
(ISO 8601 UTC) e `entityType = "Ticket"`.

- **A1**: `PutItem` com `ConditionExpression attribute_not_exists(pk)` — um id duplicado nunca
  sobrescreve um chamado existente.
- **A2**: `GetItem(pk=TICKET#<id>, sk=TICKET)` — leitura por chave, O(1), sem `Scan`.
- **A3 (futuro)**: itens de evento na **mesma partição** (`pk=TICKET#<id>`,
  `sk=EVENT#<timestamp>`), lidos com um único `Query` junto do chamado.
- **A4 (futuro)**: GSI `gsi1` com `gsi1pk = STATUS#aberto#<shard>` e `gsi1sk = <slaDueAt>`,
  com *write sharding* (sufixo 0..N derivado do id) para não concentrar todos os chamados abertos
  numa partição quente; o atributo só existe enquanto o chamado está aberto (índice esparso).

Prefixos (`TICKET#`) e nomes genéricos (`pk`/`sk`) permitem colocar outras entidades na mesma
tabela sem migração de esquema.

## Alternativas consideradas

- **`id` como partition key, sem sort key**: mais simples para A1/A2, mas A3 exigiria outra
  tabela ou mudar a chave (o DynamoDB não permite alterar o esquema de chaves da tabela).
- **Partition key por status ou prioridade**: baixíssima cardinalidade → partições quentes e
  limite de throughput por partição.
- **Partition key por data de abertura**: concentra a escrita do dia numa só partição.
- **Uma tabela por entidade**: modelagem "relacional", exige várias leituras para A3.

## Consequências

- Distribuição uniforme de escrita/leitura (UUID na partition key).
- O código precisa montar/desmontar as chaves (`TicketKey` em `repository.py`) e ignorar
  `pk`/`sk`/`entityType` ao reconstruir o chamado.
- Modo on-demand: sem planejamento de capacidade; custo por requisição.
- O GSI de A4 será criado numa change futura com o `terraform apply` (criação de GSI é online).

## Atualizações

- 2026-12-07: A3 foi implementado com o histórico **dentro do item** em vez de itens `EVENT#`
  — ver [ADR 0004](0004-historico-de-prioridade-no-item.md). A4 foi implementado como planejado,
  com 4 shards — ver [ADR 0005](0005-gsi-esparso-com-write-sharding.md).
