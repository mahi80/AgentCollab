output "asg_name" {
  description = "The runner VMs' Auto Scaling Group."
  value       = aws_autoscaling_group.runners.name
}

output "scaler_logs" {
  description = "Where each minute's decision is written (wanted, waiting, VMs, desired, terminated, retired)."
  value       = aws_cloudwatch_log_group.scaler.name
}

output "watch" {
  description = "Follow the scaler."
  value       = "aws logs tail ${aws_cloudwatch_log_group.scaler.name} --follow --region ${var.region}"
}
