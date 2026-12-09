resource "aws_api_gateway_rest_api" "this" {
  name        = "${local.name}-api"
  description = "API de chamados de suporte (fictícia)"

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

resource "aws_api_gateway_resource" "tickets" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_rest_api.this.root_resource_id
  path_part   = "tickets"
}

resource "aws_api_gateway_resource" "ticket" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_resource.tickets.id
  path_part   = "{id}"
}

resource "aws_api_gateway_resource" "priority" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_resource.ticket.id
  path_part   = "priority"
}

resource "aws_api_gateway_resource" "close" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_resource.ticket.id
  path_part   = "close"
}

locals {
  routes = {
    create = {
      resource_id = aws_api_gateway_resource.tickets.id
      method      = "POST"
      params      = {}
      source_path = "POST/tickets"
    }
    get = {
      resource_id = aws_api_gateway_resource.ticket.id
      method      = "GET"
      params      = { "method.request.path.id" = true }
      source_path = "GET/tickets/*"
    }
    list = {
      resource_id = aws_api_gateway_resource.tickets.id
      method      = "GET"
      params = {
        "method.request.querystring.status"   = false
        "method.request.querystring.priority" = false
        "method.request.querystring.limit"    = false
        "method.request.querystring.overdue"  = false
      }
      source_path = "GET/tickets"
    }
    change_priority = {
      resource_id = aws_api_gateway_resource.priority.id
      method      = "PATCH"
      params      = { "method.request.path.id" = true }
      source_path = "PATCH/tickets/*/priority"
    }
    close = {
      resource_id = aws_api_gateway_resource.close.id
      method      = "POST"
      params      = { "method.request.path.id" = true }
      source_path = "POST/tickets/*/close"
    }
  }
}

resource "aws_api_gateway_method" "this" {
  for_each           = local.routes
  rest_api_id        = aws_api_gateway_rest_api.this.id
  resource_id        = each.value.resource_id
  http_method        = each.value.method
  authorization      = "NONE"
  request_parameters = each.value.params
}

resource "aws_api_gateway_integration" "this" {
  for_each                = local.routes
  rest_api_id             = aws_api_gateway_rest_api.this.id
  resource_id             = each.value.resource_id
  http_method             = aws_api_gateway_method.this[each.key].http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST"
  uri                     = aws_lambda_function.this[each.key].invoke_arn
}

resource "aws_lambda_permission" "api" {
  for_each      = local.routes
  statement_id  = "AllowApiGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.this[each.key].function_name
  principal     = "apigateway.amazonaws.com"
  # Só esta rota desta API pode invocar a função.
  source_arn = "${aws_api_gateway_rest_api.this.execution_arn}/*/${each.value.source_path}"
}

resource "aws_api_gateway_deployment" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id

  triggers = {
    redeployment = sha1(jsonencode([
      aws_api_gateway_resource.tickets.id,
      aws_api_gateway_resource.ticket.id,
      aws_api_gateway_resource.priority.id,
      aws_api_gateway_resource.close.id,
      [for m in aws_api_gateway_method.this : m.id],
      [for i in aws_api_gateway_integration.this : i.id],
    ]))
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_api_gateway_stage" "v1" {
  rest_api_id   = aws_api_gateway_rest_api.this.id
  deployment_id = aws_api_gateway_deployment.this.id
  stage_name    = "v1"
}

resource "aws_api_gateway_method_settings" "v1" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.v1.stage_name
  method_path = "*/*"

  settings {
    # Limites baixos de propósito: protegem o orçamento numa conta real.
    throttling_burst_limit = 20
    throttling_rate_limit  = 10
  }
}
