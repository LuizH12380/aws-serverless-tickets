locals {
  name = "${var.project}-${var.env}"

  # Uma Lambda por rota, cada uma só com a ação DynamoDB que usa (menor privilégio).
  functions = {
    create = {
      name             = "create-ticket"
      handler          = "tickets.handlers.create_ticket"
      dynamodb_actions = ["dynamodb:PutItem"]
      dynamodb_indexes = []
    }
    get = {
      name             = "get-ticket"
      handler          = "tickets.handlers.get_ticket"
      dynamodb_actions = ["dynamodb:GetItem"]
      dynamodb_indexes = []
    }
    change_priority = {
      # GetItem lê openedAt/prioridade; UpdateItem condicional grava tudo de uma vez (ADR 0004).
      name             = "change-ticket-priority"
      handler          = "tickets.handlers.change_ticket_priority"
      dynamodb_actions = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
      dynamodb_indexes = []
    }
    close = {
      # GetItem lê o status; UpdateItem condicional fecha e troca de índice (ADR 0006).
      name             = "close-ticket"
      handler          = "tickets.handlers.close_ticket"
      dynamodb_actions = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
      dynamodb_indexes = []
    }
    list = {
      # Só consulta os índices esparsos; não lê nem escreve na tabela base (ADRs 0005 e 0006).
      name             = "list-tickets"
      handler          = "tickets.handlers.list_tickets"
      dynamodb_actions = ["dynamodb:Query"]
      dynamodb_indexes = ["gsi1", "gsi2"]
    }
  }
}

# --- DynamoDB (desenho de chaves: docs/adr/0003) -------------------------------------------

resource "aws_dynamodb_table" "tickets" {
  name         = "${local.name}-tickets"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "sk"
    type = "S"
  }

  attribute {
    name = "gsi1pk"
    type = "S"
  }

  attribute {
    name = "gsi1sk"
    type = "S"
  }

  attribute {
    name = "gsi2pk"
    type = "S"
  }

  attribute {
    name = "gsi2sk"
    type = "S"
  }

  # Índice esparso de chamados abertos por prazo, com write sharding (docs/adr/0005).
  global_secondary_index {
    name            = "gsi1"
    hash_key        = "gsi1pk"
    range_key       = "gsi1sk"
    projection_type = "ALL"
  }

  # Índice esparso de chamados fechados por data de fechamento (docs/adr/0006).
  global_secondary_index {
    name            = "gsi2"
    hash_key        = "gsi2pk"
    range_key       = "gsi2sk"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = !var.use_localstack
  }

  # Criptografia em repouso: padrão do DynamoDB com chave de propriedade da AWS (sem custo de KMS).
}

# --- Pacote da Lambda (só o código: boto3 já vem no runtime) -------------------------------

data "archive_file" "lambda" {
  type        = "zip"
  output_path = "${path.module}/build/lambda.zip"

  dynamic "source" {
    for_each = fileset("${path.module}/../src/tickets", "*.py")
    content {
      content  = file("${path.module}/../src/tickets/${source.value}")
      filename = "tickets/${source.value}"
    }
  }
}

# --- IAM ----------------------------------------------------------------------------------

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  for_each           = local.functions
  name               = "${local.name}-${each.value.name}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy" "lambda" {
  for_each = local.functions
  name     = "least-privilege"
  role     = aws_iam_role.lambda[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "TicketsTable"
        Effect = "Allow"
        Action = each.value.dynamodb_actions
        Resource = (length(each.value.dynamodb_indexes) == 0
          ? [aws_dynamodb_table.tickets.arn]
          : [for index in each.value.dynamodb_indexes : "${aws_dynamodb_table.tickets.arn}/index/${index}"]
        )
      },
      {
        Sid      = "OwnLogGroup"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${aws_cloudwatch_log_group.lambda[each.key].arn}:*"]
      },
    ]
  })
}

# --- Lambda --------------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "lambda" {
  for_each          = local.functions
  name              = "/aws/lambda/${local.name}-${each.value.name}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  for_each = local.functions

  function_name    = "${local.name}-${each.value.name}"
  role             = aws_iam_role.lambda[each.key].arn
  runtime          = var.lambda_runtime
  handler          = each.value.handler
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  memory_size      = 128
  timeout          = 10
  architectures    = ["x86_64"]

  environment {
    variables = {
      TABLE_NAME = aws_dynamodb_table.tickets.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda, aws_iam_role_policy.lambda]
}
