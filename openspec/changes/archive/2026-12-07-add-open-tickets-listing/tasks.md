# Tasks

## 1. Persistência (TDD)

- [x] 1.1 Abertura grava `gsi1pk = STATUS#aberto#<shard>` e `gsi1sk = slaDueAt`; `open_shard` determinístico em 0..3, verificado com teste unitário (moto)
- [x] 1.2 `list_open` consulta os shards do `gsi1`, ordena por prazo, filtra por prioridade e respeita `limit` mesmo com filtro, verificado com testes unitários (memória e moto)
- [x] 1.3 Mudança de prioridade atualiza `gsi1sk` e a ordem da listagem, verificado com teste unitário (moto)

## 2. Handler Lambda

- [x] 2.1 `GET /tickets` (200 ordenado, filtro por prioridade, padrão `status=aberto`, 400 para status/prioridade/limit inválidos) verificado com teste unitário de handler

## 3. Infraestrutura

- [x] 3.1 Terraform: GSI `gsi1`, método `GET /tickets`, Lambda `list-tickets` só com `dynamodb:Query` no ARN do índice, verificado com `terraform test` (mock_provider)
- [x] 3.2 Integração `-m integration` na LocalStack: lista ordenada por prazo, filtro por prioridade e reordenação após `PATCH`

## 4. Documentação

- [x] 4.1 ADR 0005 (GSI esparso com write sharding) e índice de ADRs atualizados, verificado por revisão
