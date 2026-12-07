# 0002 — LocalStack em vez de conta AWS real

- Status: Aceito
- Data: 2026-12-07

## Contexto

O projeto é de portfólio e **não deve criar recursos numa conta AWS real** (sem conta, sem
credenciais, sem risco de cobrança). Ainda assim, a infraestrutura precisa ser exercitada de
verdade (`terraform apply` + chamadas HTTP) e ficar pronta para ser publicada numa conta real.

## Decisão

- Desenvolvimento local e CI usam **LocalStack fixada em `localstack/localstack:4.9`**
  (a tag `latest` exige token pago; a 4.9 sobe sem token) com credenciais falsas
  `test`/`test` e região `us-east-1`.
- O provider AWS do Terraform é configurável pela variável **`use_localstack`**: quando `true`,
  aponta os endpoints dos serviços usados para `localstack_endpoint` e desliga validações de
  credencial/conta; quando `false` (padrão), usa a cadeia normal de credenciais da AWS.
- O teste de integração (`pytest -m integration`) faz `terraform init/apply` na LocalStack,
  chama a API de ponta a ponta e faz `terraform destroy` no final.
- Recursos não suportados pela LocalStack gratuita não são usados nesta fatia; o plano do
  Terraform é verificado também com `terraform test` + `mock_provider` (sem rede).

## Alternativas consideradas

- **Conta real no nível gratuito**: fidelidade total, mas exige conta/cartão e pode gerar custo
  por engano — descartada por decisão do usuário.
- **Só `moto` / mocks**: não exercita o Terraform nem a integração API Gateway → Lambda → DynamoDB.
- **LocalStack `latest`/Pro**: requer token pago.

## Consequências

- Há diferenças de fidelidade (ex.: IAM não é imposto por padrão na LocalStack, URLs do
  API Gateway têm outro formato). O formato local da URL fica isolado no output
  `localstack_invoke_url`.
- Publicar numa conta real é só `terraform apply` com `use_localstack=false` (ver README,
  seção "Publicar numa conta real").
- O CI precisa de Docker (a LocalStack cria containers para executar as Lambdas).
