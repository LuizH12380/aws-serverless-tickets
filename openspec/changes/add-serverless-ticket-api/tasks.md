# Tasks

## 1. Domínio (TDD)

- [ ] 1.1 `Priority.parse` (com/sem acento, rejeita desconhecida) verificado com teste unitário
- [ ] 1.2 Política de SLA 4h/8h/24h/72h verificada com teste unitário por prioridade
- [ ] 1.3 `Ticket.open` com invariantes de título/descrição e status `aberto`, verificado com teste unitário

## 2. Persistência

- [ ] 2.1 `InMemoryTicketRepository` e `DynamoDbTicketRepository` (chave `TICKET#<id>`/`TICKET`, put condicional) verificados com testes unitários (moto)

## 3. Handlers Lambda

- [ ] 3.1 `POST /tickets` (201 + Location, 400 para JSON inválido/campos inválidos) verificado com teste unitário de handler
- [ ] 3.2 `GET /tickets/{id}` (200/404) verificado com teste unitário de handler

## 4. Infraestrutura

- [ ] 4.1 Terraform: DynamoDB, 2 Lambdas, IAM mínimo, log groups, API Gateway REST e tags padrão, verificado com `terraform validate` e `terraform test` (mock_provider)
- [ ] 4.2 Teste de integração `-m integration`: `terraform apply` na LocalStack, POST/GET/400/404 de ponta a ponta e `terraform destroy`

## 5. Entrega

- [ ] 5.1 CI (unitários + lint + openspec; integração com LocalStack) verde no GitHub Actions
- [ ] 5.2 README com diagrama mermaid, exemplo de uso e seção "Publicar numa conta real", verificado executando o exemplo contra a LocalStack
