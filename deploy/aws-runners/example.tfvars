# cp example.tfvars terraform.tfvars, then change what you need (terraform.tfvars is not committed).
region        = "ap-southeast-2"
platform_url  = "https://app.vajra.ink"
min_size      = 0
max_size      = 3
agents_per_vm = 3
idle_minutes  = 10
use_spot      = true
