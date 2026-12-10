variable "region" {
  description = "AWS region for the runner VMs: the region your AWS project was created in (Sydney)."
  type        = string
  default     = "ap-southeast-2"
}

variable "name" {
  description = "Prefix for every resource's name."
  type        = string
  default     = "vajra-runners"
}

variable "platform_url" {
  description = "The platform the runners enrol in and the scaler asks for demand."
  type        = string
  default     = "https://app.vajra.ink"
}

variable "runner_key_parameter" {
  description = "SSM Parameter Store name (SecureString) holding AGENTCOLLAB_RUNNER_KEY. Created by you, not by Terraform, so the key never lands in Terraform state."
  type        = string
  default     = "/vajra/runner-key"
}

variable "min_size" {
  description = "VMs kept even with nothing to do. 0: no cost when idle, the first task waits for a VM to boot (about 3 minutes)."
  type        = number
  default     = 0
}

variable "max_size" {
  description = "Most VMs at once."
  type        = number
  default     = 3
}

variable "agents_per_vm" {
  description = "Agents one VM takes per workspace (AGENTCOLLAB_RUNNER_ACCEPT); also how the scaler sizes up. About 4 GB of memory each: 2 on an 8 GB VM, 3 on 16 GB."
  type        = number
  default     = 2
}

variable "idle_minutes" {
  description = "A VM that has run no agent this long is shut down."
  type        = number
  default     = 10
}

variable "boot_minutes" {
  description = "A VM that has not reported to the platform this long after starting is replaced."
  type        = number
  default     = 15
}

variable "instance_types" {
  description = "Instance types the Group may use, in order of preference (x86_64: the agents' image is amd64). An account on the AWS free plan may launch only free-tier types: m7i-flex.large, c7i-flex.large."
  type        = list(string)
  default     = ["m7i-flex.large", "c7i-flex.large"]
}

variable "scaler_reserved_concurrency" {
  description = "Reserved concurrency for the scaler Lambda: -1 (none) works on every account; 1 on accounts whose limit is above 10."
  type        = number
  default     = -1
}

variable "use_spot" {
  description = "Spot VMs: about 60-70% cheaper; AWS may take one back with 2 minutes' notice (its agents are placed again)."
  type        = bool
  default     = true
}

variable "disk_gb" {
  description = "Root disk per VM: the agents' image, clones and logs."
  type        = number
  default     = 60
}

variable "agent_image" {
  description = "The agents' image (built by .github/workflows/runner-image.yml)."
  type        = string
  default     = "ghcr.io/mahi80/agentcollab-runner:latest"
}

variable "agentcollab_ref" {
  description = "Git ref of AgentCollab installed on each VM for the runner itself."
  type        = string
  default     = "main"
}

variable "vpc_cidr" {
  description = "CIDR of the runners' own VPC. VMs get public IPs for outbound traffic only; nothing comes in."
  type        = string
  default     = "10.42.0.0/16"
}
