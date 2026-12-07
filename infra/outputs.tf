output "invoke_url" {
  description = "URL base da API numa conta AWS real."
  value       = aws_api_gateway_stage.v1.invoke_url
}

output "localstack_invoke_url" {
  description = "URL base da API na LocalStack (null fora dela)."
  value = (var.use_localstack
    ? "${var.localstack_endpoint}/restapis/${aws_api_gateway_rest_api.this.id}/${aws_api_gateway_stage.v1.stage_name}/_user_request_"
  : null)
}

output "table_name" {
  description = "Tabela DynamoDB de chamados."
  value       = aws_dynamodb_table.tickets.name
}

output "function_names" {
  description = "Nomes das Lambdas por rota."
  value       = { for k, f in aws_lambda_function.this : k => f.function_name }
}

output "common_tags" {
  description = "Tags padrão aplicadas a todos os recursos (default_tags)."
  value       = local.tags
}
