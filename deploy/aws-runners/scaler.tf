# The scaler: a Lambda run every minute that sizes the Group to what the platform's hubs want running.
data "archive_file" "scaler" {
  type        = "zip"
  source_file = "${path.module}/lambda/scaler.py"
  output_path = "${path.module}/.build/scaler.zip"
}

resource "aws_iam_role" "scaler" {
  name = "${var.name}-scaler"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "scaler" {
  name = "scale-runners"
  role = aws_iam_role.scaler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["autoscaling:DescribeAutoScalingGroups", "ec2:DescribeInstances"], Resource = "*" },
      {
        Effect   = "Allow"
        Action   = ["autoscaling:SetDesiredCapacity", "autoscaling:TerminateInstanceInAutoScalingGroup"]
        Resource = aws_autoscaling_group.runners.arn
      },
      {
        Effect    = "Allow"
        Action    = ["ec2:CreateTags", "ec2:DeleteTags"]
        Resource  = "arn:aws:ec2:${var.region}:${data.aws_caller_identity.me.account_id}:instance/*"
        Condition = { StringEquals = { "aws:ResourceTag/aws:autoscaling:groupName" = var.name } }
      },
      { Effect = "Allow", Action = "ssm:GetParameter", Resource = local.key_arn },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.scaler.arn}:*"
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "scaler" {
  name              = "/aws/lambda/${var.name}-scaler"
  retention_in_days = 14
}

resource "aws_lambda_function" "scaler" {
  function_name    = "${var.name}-scaler"
  role             = aws_iam_role.scaler.arn
  runtime          = "python3.12"
  handler          = "scaler.handler"
  filename         = data.archive_file.scaler.output_path
  source_code_hash = data.archive_file.scaler.output_base64sha256
  timeout          = 50
  memory_size      = 128

  # -1: no reservation. New accounts allow 10 concurrent Lambdas in all and keep 10 unreserved, so reserving even
  # one fails there. A run takes seconds and starts once a minute, so two never overlap in practice.
  reserved_concurrent_executions = var.scaler_reserved_concurrency

  environment {
    variables = {
      ASG_NAME             = aws_autoscaling_group.runners.name
      PLATFORM_URL         = var.platform_url
      RUNNER_KEY_PARAMETER = var.runner_key_parameter
      MIN_SIZE             = tostring(var.min_size)
      MAX_SIZE             = tostring(var.max_size)
      AGENTS_PER_VM        = tostring(var.agents_per_vm)
      IDLE_MINUTES         = tostring(var.idle_minutes)
      BOOT_MINUTES         = tostring(var.boot_minutes)
    }
  }

  depends_on = [aws_cloudwatch_log_group.scaler]
}

resource "aws_cloudwatch_event_rule" "every_minute" {
  name                = "${var.name}-scaler"
  schedule_expression = "rate(1 minute)"
}

resource "aws_cloudwatch_event_target" "scaler" {
  rule = aws_cloudwatch_event_rule.every_minute.name
  arn  = aws_lambda_function.scaler.arn
}

resource "aws_lambda_permission" "events" {
  statement_id  = "every-minute"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.scaler.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.every_minute.arn
}
