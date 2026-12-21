output "server_ip" {
  description = "Point <domain> and *.<domain> here (two A records) when the data is in."
  value       = aws_eip.server.public_ip
}

output "instance_id" {
  value = aws_instance.server.id
}

output "backups_bucket" {
  value = aws_s3_bucket.backups.bucket
}

output "session" {
  description = "A shell on the server, without SSH."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.server.id}"
}
