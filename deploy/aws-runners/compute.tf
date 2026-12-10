data "aws_caller_identity" "me" {}

data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

locals {
  key_arn = "arn:aws:ssm:${var.region}:${data.aws_caller_identity.me.account_id}:parameter/${trimprefix(var.runner_key_parameter, "/")}"
}

# ----- the VMs' own permissions: read the runner key, and Session Manager for a shell (no SSH, no open port) -----
resource "aws_iam_role" "vm" {
  name = "${var.name}-vm"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "vm_key" {
  name = "read-runner-key"
  role = aws_iam_role.vm.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "ssm:GetParameter", Resource = local.key_arn }]
  })
}

resource "aws_iam_role_policy_attachment" "vm_ssm" {
  role       = aws_iam_role.vm.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "vm" {
  name = "${var.name}-vm"
  role = aws_iam_role.vm.name
}

resource "aws_launch_template" "vm" {
  name_prefix   = "${var.name}-"
  image_id      = data.aws_ssm_parameter.al2023.value
  instance_type = var.instance_types[0]

  iam_instance_profile { arn = aws_iam_instance_profile.vm.arn }
  vpc_security_group_ids = [aws_security_group.runner.id]

  metadata_options {
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 1          # containers cannot reach the VM's credentials
  }

  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_size           = var.disk_gb
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  user_data = base64encode(templatefile("${path.module}/vm.sh.tftpl", {
    region               = var.region
    platform_url         = var.platform_url
    runner_key_parameter = var.runner_key_parameter
    agent_image          = var.agent_image
    agents_per_vm        = var.agents_per_vm
    agentcollab_ref      = var.agentcollab_ref
  }))

  tag_specifications {
    resource_type = "instance"
    tags          = { Name = "${var.name}-vm" }
  }
}

resource "aws_autoscaling_group" "runners" {
  name                  = var.name
  min_size              = var.min_size
  max_size              = var.max_size
  desired_capacity      = var.min_size
  vpc_zone_identifier   = aws_subnet.public[*].id
  health_check_type     = "EC2"
  protect_from_scale_in = true # only the scaler ends VMs, one by one, and never a busy one
  capacity_rebalance    = var.use_spot

  mixed_instances_policy {
    instances_distribution {
      on_demand_base_capacity                  = 0
      on_demand_percentage_above_base_capacity = var.use_spot ? 0 : 100
      spot_allocation_strategy                 = "price-capacity-optimized"
    }
    launch_template {
      launch_template_specification {
        launch_template_id = aws_launch_template.vm.id
        version            = "$Latest"
      }
      dynamic "override" {
        for_each = var.instance_types
        content { instance_type = override.value }
      }
    }
  }

  lifecycle {
    ignore_changes = [desired_capacity] # the scaler owns it
  }
}
