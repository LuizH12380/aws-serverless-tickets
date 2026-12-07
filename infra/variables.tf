variable "project" {
  description = "Nome do projeto (prefixo dos recursos e tag `project`)."
  type        = string
  default     = "aws-serverless-tickets"
}

variable "env" {
  description = "Ambiente (tag `env` e sufixo dos recursos)."
  type        = string
  default     = "dev"

  validation {
    condition     = can(regex("^[a-z0-9-]{2,12}$", var.env))
    error_message = "env deve ter de 2 a 12 caracteres [a-z0-9-]."
  }
}

variable "aws_region" {
  description = "Região AWS."
  type        = string
  default     = "us-east-1"
}

variable "use_localstack" {
  description = "true = aponta o provider para a LocalStack (credenciais falsas). false = conta AWS real."
  type        = bool
  default     = false
}

variable "localstack_endpoint" {
  description = "URL da LocalStack quando use_localstack = true."
  type        = string
  default     = "http://localhost:4566"
}

variable "log_retention_days" {
  description = "Retenção dos logs das Lambdas no CloudWatch (dias)."
  type        = number
  default     = 14
}

variable "lambda_runtime" {
  description = "Runtime Python das Lambdas."
  type        = string
  default     = "python3.12"
}
