# 0006 — Fechamento por troca de índice esparso e vencidos pela condição de chave

- Status: Aceito
- Data: 2026-12-09
- Complementa: [ADR 0005](0005-gsi-esparso-com-write-sharding.md)

## Contexto

A v0.3.0 introduz o fechamento de chamado e dois novos padrões de acesso:

- **A5** — listar chamados fechados, do fechamento mais recente ao mais antigo
  (`GET /tickets?status=fechado`).
- **A6** — listar só os abertos com SLA estourado (`GET /tickets?overdue=true`).

O `gsi1` só contém abertos porque só eles têm `gsi1pk` (índice esparso). Fechar precisa tirar o
chamado dali sem deixá-lo inalcançável, e sem `Scan`.

## Decisão

1. **Fechar é um único `UpdateItem` condicional** que troca o chamado de índice:

   ```text
   SET    #status = :fechado, closedAt = :at, resolution = :res,
          gsi2pk = "STATUS#fechado#<shard>", gsi2sk = :at
   REMOVE gsi1pk, gsi1sk
   CONDITION attribute_exists(pk) AND #status = :aberto
   ```

   Sem `gsi1pk`, o DynamoDB remove o item do `gsi1`; com `gsi2pk`, ele entra no `gsi2`. Como é
   uma só escrita, não existe instante em que o chamado esteja nos dois índices (nem em nenhum,
   do ponto de vista da tabela base). A condição de status transforma o fechamento repetido ou
   concorrente em `409`.

2. **Segundo GSI esparso `gsi2`** (`gsi2pk = STATUS#fechado#<shard>`, `gsi2sk = closedAt`,
   projeção ALL), com o mesmo write sharding em 4 partições e consulta em leque descendente.

3. **Vencidos na condição de chave**: `gsi1pk = :pk AND gsi1sk < :agora`. Como `gsi1sk` é o
   `slaDueAt` em ISO 8601 UTC com milissegundos, a comparação de strings é cronológica e o
   DynamoDB lê só os itens vencidos — o custo de leitura é proporcional ao resultado, não ao
   total de abertos (diferente de um `FilterExpression`, que cobra o que lê e descarta).

4. **Mudança de prioridade passa a exigir `#status = :aberto`** na condição: se o chamado for
   fechado entre a leitura e a gravação, o `SET gsi1sk` não recria metade da chave do índice.

5. **IAM**: `close-ticket` só com `GetItem` + `UpdateItem` na tabela; `list-tickets` só com
   `Query` em `index/gsi1` e `index/gsi2`.

## Alternativas consideradas

- **Reaproveitar o `gsi1` com `gsi1pk = STATUS#fechado#<shard>`**: um índice só (menos
  armazenamento), mas `gsi1sk` passaria a significar prazo para uns itens e fechamento para
  outros, e o índice deixaria de ser "só abertos" — premissa do ADR 0005 e da consulta de
  vencidos. Rejeitada por clareza; reconsiderar se o custo de armazenamento importar.
- **`DeleteItem` + `PutItem` (mover o chamado para outra entidade)**: duas escritas, exigiria
  transação (`TransactWriteItems`, custo dobrado) e mudaria a chave do chamado.
- **Listar fechados com `Scan` + filtro**: zero índice novo, custo proporcional à tabela.
- **Vencidos com `FilterExpression slaDueAt < :agora`**: funciona, mas paga a leitura de todos
  os abertos e complica o `limit` (já precisamos paginar além do filtro de prioridade).

## Consequências

- Mais um GSI: armazenamento dos fechados duplicado (projeção ALL) e cada escrita de
  fechamento atualiza dois índices (sai de um, entra no outro).
- Fechados ficam no `gsi2` para sempre; uma política de retenção (TTL ou arquivamento) fica para
  uma versão futura.
- A listagem de fechados também é em leque (4 `Query`), intercalada por `(closedAt, id)`
  decrescente.
- O "agora" do filtro de vencidos vem do relógio da Lambda (injetável nos testes).
