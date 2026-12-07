# 0005 — GSI esparso com write sharding para chamados abertos

- Status: Aceito
- Data: 2026-12-07
- Implementa: [ADR 0003](0003-modelagem-dynamodb-chave-de-particao.md), padrão de acesso A4

## Contexto

`GET /tickets?status=aberto[&priority=...]` precisa listar os chamados abertos **do mais
urgente para o menos urgente** (`slaDueAt` crescente). `Scan` lê a tabela inteira (custo e
latência crescem com o volume). Status (1 valor útil hoje) e prioridade (4 valores) têm
cardinalidade baixa demais para serem, sozinhos, chave de partição de um índice.

## Decisão

GSI `gsi1` com projeção `ALL`:

| Atributo | Valor | Observação |
|----------|-------|------------|
| `gsi1pk` | `STATUS#aberto#<shard>` | `shard = crc32(id) % 4` |
| `gsi1sk` | `slaDueAt` (ISO 8601 UTC) | ordena lexicograficamente = cronologicamente |

- **Esparso**: só itens com `gsi1pk` entram no índice. Ao fechar um chamado (futuro), basta
  `REMOVE gsi1pk` para ele sair da listagem.
- **Write sharding**: os chamados abertos se espalham por 4 partições do índice em vez de uma.
- **Leitura em leque**: a Lambda faz um `Query` ascendente por shard (paginando enquanto o
  `FilterExpression` de prioridade descarta itens) e intercala os 4 resultados já ordenados por
  `(slaDueAt, id)`, cortando em `limit` (1–100).
- A mudança de prioridade atualiza `gsi1sk` no mesmo `UpdateItem` que muda `slaDueAt` (ADR 0004).
- Papel IAM da Lambda `list-tickets`: **só `dynamodb:Query` no ARN `<tabela>/index/gsi1`** —
  nem a tabela base ela consegue ler.

## Alternativas consideradas

- **`gsi1pk = PRIORITY#<p>`**: consulta direta por prioridade, mas a listagem geral exigiria 4
  consultas do mesmo jeito, a partição de "baixa" seria quente e uma mudança de prioridade moveria
  o item de partição. Prioridade como filtro é suficiente.
- **`gsi1pk = STATUS#aberto` sem shard**: uma só consulta, porém todas as escritas de chamados
  abertos caem na mesma partição do índice (limite de ~1.000 WCU/s por partição).
- **Scan com filtro**: zero modelagem, custo proporcional à tabela inteira.
- **OpenSearch / banco de leitura separado**: poderoso, caro e fora do escopo do estudo.

## Consequências

- Cada listagem custa 4 `Query` (pequenas); `OPEN_SHARDS` é uma constante ajustável — mudar o
  número de shards exige regravar `gsi1pk` dos itens abertos.
- O GSI é eventualmente consistente: um chamado recém-aberto pode levar milissegundos para
  aparecer.
- Projeção `ALL` duplica o armazenamento dos chamados abertos; em troca, a listagem não precisa
  de `GetItem` nem de permissão na tabela base.
- Sem cursor de paginação nesta versão (máximo de 100 itens por resposta).
