## O que muda

## Por quê

## Como foi testado

- [ ] `uv run ruff check . && uv run ruff format --check .`
- [ ] `uv run pytest` (unitários)
- [ ] `terraform fmt -check -recursive && terraform validate && terraform test` em `infra/`
- [ ] `openspec validate --all --strict`
- [ ] `uv run pytest -m integration` na LocalStack 4.9 (se mexer em infra ou handlers)

## Checklist

- [ ] Change OpenSpec criada/atualizada (e arquivada ao concluir)
- [ ] ADR novo ou atualizado, se houve decisão de arquitetura
- [ ] IAM continua com menor privilégio (sem `*` em Action/Resource)
- [ ] CHANGELOG atualizado
