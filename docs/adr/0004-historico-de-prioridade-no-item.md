# 0004 — Histórico de prioridade no próprio item

- Status: Aceito
- Data: 2026-12-07
- Revisa: [ADR 0003](0003-modelagem-dynamodb-chave-de-particao.md), padrão de acesso A3

## Contexto

`PATCH /tickets/{id}/priority` precisa, numa mesma operação, (1) trocar a prioridade,
(2) recalcular `slaDueAt` e (3) registrar a mudança (`from`, `to`, `changedAt`, `reason`).
Os três dados **nunca** podem divergir: um histórico que diz "crítica" com prazo de "baixa" é
pior que nenhum histórico. A Lambda deve ter o menor papel IAM possível.

O ADR 0003 previa o histórico como itens separados na mesma partição
(`pk=TICKET#<id>`, `sk=EVENT#<timestamp>`), o padrão clássico de *single-table design*.

## Decisão

Guardar o histórico como uma **lista `priorityHistory` dentro do item do chamado**, anexada com
`list_append` no **mesmo `UpdateItem`** que altera `priority` e `slaDueAt`:

```text
UpdateItem  Key = {pk: TICKET#<id>, sk: TICKET}
  SET priority = :to, slaDueAt = :sla, gsi1sk = :sla,
      priorityHistory = list_append(if_not_exists(priorityHistory, :vazia), :entrada)
  CONDITION attribute_exists(pk) AND priority = :from
```

- A condição `priority = :from` faz **concorrência otimista** sem atributo de versão: `openedAt`
  é imutável, então se a prioridade lida ainda é a atual, o prazo calculado continua correto.
  Falha da condição → `409 conflict`.
- A Lambda faz `GetItem` antes porque o prazo depende de `openedAt` e o DynamoDB não faz
  aritmética de datas ISO numa expressão. Papel IAM: **só `GetItem` + `UpdateItem`, só no ARN da
  tabela**.
- Limite de **50 mudanças** por chamado (validado no domínio) para o item ficar muito abaixo do
  limite de 400 KB.

## Alternativas consideradas

- **Itens `EVENT#<timestamp>` na mesma partição (single-table, plano do ADR 0003)**: escala
  sem limite e permite ler o histórico paginado com `Query`. Mas exige `TransactWriteItems`
  (Update do chamado + Put do evento) para manter a atomicidade, o que acrescenta `PutItem` ao
  papel da função, custa o dobro em unidades de escrita (transações cobram 2×) e obriga o
  `GET /tickets/{id}` a virar um `Query` (mais permissões e mais código). Fica como evolução
  natural se o histórico passar a registrar muitos tipos de evento (status, responsável,
  comentários).
- **Duas escritas sem transação** (Update + Put): mais simples, mas uma falha no meio deixa
  histórico e prioridade divergentes.
- **DynamoDB Streams gerando o histórico**: desacopla, mas é eventualmente consistente, exige
  outra Lambda e não é suportado igualmente bem na LocalStack gratuita.
- **Só `UpdateItem` (sem `GetItem`)** guardando datas em epoch numérico e somando na expressão:
  funcionaria para o prazo, mas o `from` do histórico seria desconhecido no momento da escrita
  e o formato do item mudaria só para economizar uma leitura.

## Consequências

- Uma escrita atômica por mudança; o `GET` continua um único `GetItem` e já devolve o histórico.
- O histórico é limitado (50) e lido sempre inteiro junto com o chamado.
- Migrar para itens `EVENT#` no futuro é possível sem mudar a chave da tabela (é por isso que
  `pk`/`sk` são genéricos).
