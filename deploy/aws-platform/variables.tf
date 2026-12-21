variable "region" {
  description = "Where the platform runs. Mumbai is closest to its users."
  type        = string
  default     = "ap-south-1"
}

variable "name" {
  type    = string
  default = "vajra-platform"
}

variable "domain" {
  description = "Workspaces are <name>.<domain>; app.<domain> is the platform."
  type        = string
  default     = "vajra.ink"
}

variable "instance_type" {
  description = "One server runs Caddy, the platform and PostgreSQL. 4 GB leaves room for both and a build."
  type        = string
  default     = "t3.medium"
}

variable "disk_gb" {
  description = "The server's disk: the database, uploaded files and 14 days of backups."
  type        = number
  default     = 40
}

variable "agentcollab_ref" {
  description = "Git ref of AgentCollab the server builds."
  type        = string
  default     = "main"
}

variable "ssm_prefix" {
  description = "Where the platform's settings are kept in SSM Parameter Store (migrate.sh puts them there)."
  type        = string
  default     = "/vajra/env"
}

variable "vpc_cidr" {
  type    = string
  default = "10.42.0.0/16"
}
