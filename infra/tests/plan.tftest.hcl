# Testes do plano sem nuvem: o provider AWS é simulado (mock_provider).

mock_provider "aws" {
  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }

  # ARNs válidos para passar nas validações do provider.
  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/mock"
    }
  }

  mock_resource "aws_dynamodb_table" {
    defaults = {
      arn = "arn:aws:dynamodb:us-east-1:123456789012:table/mock"
    }
  }

  mock_resource "aws_cloudwatch_log_group" {
    defaults = {
      arn = "arn:aws:logs:us-east-1:123456789012:log-group:mock"
    }
  }

  mock_resource "aws_lambda_function" {
    defaults = {
      arn        = "arn:aws:lambda:us-east-1:123456789012:function:mock"
      invoke_arn = "arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-1:123456789012:function:mock/invocations"
    }
  }

  mock_resource "aws_api_gateway_rest_api" {
    defaults = {
      execution_arn = "arn:aws:execute-api:us-east-1:123456789012:mockapi"
    }
  }
}

variables {
  env = "test"
}

run "menor_privilegio_por_funcao" {
  command = apply

  assert {
    condition     = jsondecode(aws_iam_role_policy.lambda["create"].policy).Statement[0].Action == ["dynamodb:PutItem"]
    error_message = "A Lambda de criação deve ter só dynamodb:PutItem."
  }

  assert {
    condition     = jsondecode(aws_iam_role_policy.lambda["get"].policy).Statement[0].Action == ["dynamodb:GetItem"]
    error_message = "A Lambda de consulta deve ter só dynamodb:GetItem."
  }

  assert {
    condition = alltrue(flatten([
      for p in aws_iam_role_policy.lambda : [
        for s in jsondecode(p.policy).Statement : [
          for r in s.Resource : r != "*"
        ]
      ]
    ]))
    error_message = "Nenhuma política pode usar Resource \"*\"."
  }

  assert {
    condition     = jsondecode(aws_iam_role_policy.lambda["create"].policy).Statement[0].Resource == [aws_dynamodb_table.tickets.arn]
    error_message = "A política deve apontar só para a tabela de chamados."
  }
}

run "tabela_segue_adr_0003" {
  command = plan

  assert {
    condition     = aws_dynamodb_table.tickets.hash_key == "pk" && aws_dynamodb_table.tickets.range_key == "sk"
    error_message = "A tabela deve usar pk/sk genéricos (ADR 0003)."
  }

  assert {
    condition     = aws_dynamodb_table.tickets.billing_mode == "PAY_PER_REQUEST"
    error_message = "A tabela deve ser on-demand."
  }
}

run "tags_padrao" {
  command = plan

  assert {
    condition     = output.common_tags == { project = "aws-serverless-tickets", env = "test", "managed-by" = "terraform" }
    error_message = "Tags padrão incorretas."
  }
}

run "lambdas_python_com_tabela_no_ambiente" {
  command = plan

  assert {
    condition     = alltrue([for f in aws_lambda_function.this : f.runtime == "python3.12" && f.environment[0].variables.TABLE_NAME == "aws-serverless-tickets-test-tickets"])
    error_message = "As Lambdas devem usar python3.12 e receber TABLE_NAME."
  }

  assert {
    condition     = aws_lambda_function.this["create"].handler == "tickets.handlers.create_ticket" && aws_lambda_function.this["get"].handler == "tickets.handlers.get_ticket"
    error_message = "Handlers incorretos."
  }
}

run "localstack_url_so_quando_ativada" {
  command = plan

  assert {
    condition     = output.localstack_invoke_url == null
    error_message = "Fora da LocalStack não deve haver URL local."
  }
}
