locals {
  # Endpoint único da LocalStack para todos os serviços usados; null = endpoint padrão da AWS.
  localstack = var.use_localstack ? var.localstack_endpoint : null

  tags = {
    project      = var.project
    env          = var.env
    "managed-by" = "terraform"
  }
}

provider "aws" {
  region = var.aws_region

  # Na LocalStack: credenciais falsas e sem chamadas de validação à AWS.
  access_key                  = var.use_localstack ? "test" : null
  secret_key                  = var.use_localstack ? "test" : null
  skip_credentials_validation = var.use_localstack
  skip_metadata_api_check     = var.use_localstack
  skip_requesting_account_id  = var.use_localstack

  endpoints {
    apigateway     = local.localstack
    cloudwatchlogs = local.localstack
    dynamodb       = local.localstack
    iam            = local.localstack
    lambda         = local.localstack
    sts            = local.localstack
  }

  default_tags {
    tags = local.tags
  }
}
