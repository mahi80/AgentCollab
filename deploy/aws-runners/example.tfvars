# cp example.tfvars terraform.tfvars, then change what you need (terraform.tfvars is not committed).
region        = "ap-southeast-2"
platform_url  = "https://app.vajra.ink"
min_size      = 0
max_size      = 3
agents_per_vm = 2
idle_minutes  = 10
use_spot      = true

# Free-plan accounts may launch only free-tier types (the default). On a paid plan, for 3 agents a VM:
# instance_types = ["m6i.xlarge", "m6a.xlarge", "m5.xlarge"]
# agents_per_vm  = 3
