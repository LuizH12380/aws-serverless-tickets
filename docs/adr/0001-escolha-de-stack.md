# 0001 — Escolha de stack

- Status: Aceito
- Data: 2026-12-07

## Contexto

O repositório [support-tickets-api](https://github.com/LuizH12380/support-tickets-api) já
modela o domínio fictício de chamados de suporte (abrir chamado com prioridade e prazo de SLA)
num servidor Fastify em TypeScript. Este projeto existe para praticar **serverless**, **IaC** e
**modelagem DynamoDB** com o mesmo domínio, de modo que a comparação entre as duas versões fique
evidente. Não há conta AWS: tudo precisa rodar localmente e no CI (ver [ADR 0002](0002-localstack-vs-conta-real.md)).

## Decisão

- **API Gateway REST (v1)** com integração `AWS_PROXY`: é o serviço mais documentado, suportado
  pela LocalStack gratuita e permite evoluir para validação de requisição, chaves de API e planos
  de uso.
- **AWS Lambda em Python 3.12** com `boto3` (já presente no runtime, então o pacote é só o
  código). Uma função por rota (`create-ticket`, `get-ticket`) para dar a cada uma a política IAM
  mínima.
- **DynamoDB on-demand** (`PAY_PER_REQUEST`), desenho de chaves descrito no
  [ADR 0003](0003-modelagem-dynamodb-chave-de-particao.md).
- **Terraform** (>= 1.9, provider `hashicorp/aws` 5.x, `hashicorp/archive` para empacotar a
  Lambda) com `terraform test` + `mock_provider` para testes de plano sem nuvem.
- **uv + pytest + moto + ruff**: unitários com dublês (repositório em memória, relógio fixo) e
  `moto` para o adaptador DynamoDB; integração marcada `-m integration` contra a LocalStack.
  Nos testes, a AWS é acessada com **boto3/urllib** — nenhuma AWS CLI é necessária.

O domínio (`src/tickets/domain.py`) não importa `boto3` nem conhece eventos do API Gateway;
os handlers fazem a tradução HTTP ↔ domínio e o repositório faz a tradução domínio ↔ item.

## Alternativas consideradas

- **API Gateway HTTP API (v2)**: mais barata e simples, mas o suporte da LocalStack gratuita é
  mais limitado; fica no roadmap.
- **Uma Lambda "monolítica" com roteador interno**: menos recursos, porém IAM mais amplo
  (Get + Put na mesma função) e cold start compartilhado.
- **AWS SAM / Serverless Framework / CDK**: ótimos, mas o objetivo aqui é praticar Terraform puro.
- **Node.js na Lambda**: reaproveitaria o código do outro repo, mas Python exercita outro
  ecossistema e tem `boto3` embutido no runtime.

## Consequências

- Deploy = `terraform apply`; o pacote da Lambda é gerado pelo próprio Terraform (`archive_file`).
- Duas funções duplicam um pouco de configuração (resolvido com `for_each`).
- Testes unitários rodam em milissegundos sem Docker; a integração exige Docker + LocalStack.
