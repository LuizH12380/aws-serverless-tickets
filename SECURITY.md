# Política de segurança

Este é um projeto de **portfólio/estudo**: o domínio é fictício e nenhum recurso é publicado
numa conta AWS real (tudo roda na LocalStack). Ainda assim, relatos de problemas de segurança
são bem-vindos.

## Versões suportadas

Só a versão mais recente da branch `main` recebe correções.

## Como relatar uma vulnerabilidade

- **Não** abra uma issue pública.
- Use o [relato privado de vulnerabilidades do GitHub](https://github.com/LuizH12380/aws-serverless-tickets/security/advisories/new)
  com a descrição, os passos para reproduzir e o impacto esperado.
- A resposta é feita no melhor esforço, normalmente em até 7 dias.

## Boas práticas adotadas

- IAM de menor privilégio por Lambda (verificado com `terraform test`).
- Nenhum segredo no repositório; credenciais da LocalStack são as falsas `test`/`test`.
- Dependências atualizadas semanalmente pelo Dependabot (Python, Terraform e GitHub Actions).
