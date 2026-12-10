#!/usr/bin/env bash
# Vajra runners on AWS, from WSL (Ubuntu): AWS CLI, sign-in, the runner key into SSM, Terraform, plan, apply.
#
#   curl -fsSL https://raw.githubusercontent.com/mahi80/AgentCollab/main/deploy/aws-runners/wsl-setup.sh | bash
#
# Safe to run again: each step checks what is already there. Two steps wait for a person:
#   * step 2, the AWS sign-in in a browser (Google account), and
#   * step 7, typing "apply" after reading the plan (it creates AWS resources that cost money while VMs run).
# The runner key is read from ~/vajra-runner/key (made by deploy/runner/wsl-test.sh) or pasted hidden; it is never
# printed, put on a command line or written to Terraform state.
set -euo pipefail

PROFILE="${AWS_PROFILE_NAME:-vajra}"
REGION="${AWS_REGION_NAME:-ap-southeast-2}"
PARAM="/vajra/runner-key"
DIR="$HOME/vajra-aws"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
export PATH="$HOME/.local/bin:$PATH"
# Terraform cannot read an `aws login` session from the profile: it gets the session's short-lived keys as
# environment variables, fresh before each Terraform step (never printed)
creds() {
  local out
  out="$(aws configure export-credentials --profile "$PROFILE" --format env 2>/dev/null)" || {
    echo "The AWS sign-in has expired. Sign in again:"; aws login --region "$REGION" --profile "$PROFILE" </dev/tty
    out="$(aws configure export-credentials --profile "$PROFILE" --format env)"; }
  eval "$out"
}

say "1/8 AWS CLI"
if ! command -v aws >/dev/null; then
  command -v unzip >/dev/null || { sudo apt-get update -qq && sudo apt-get install -y -qq unzip curl; }
  curl -fsSL 'https://awscli.amazonaws.com/v2/install.sh' | bash
  grep -q '.local/bin' ~/.bashrc || echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
fi
aws --version

say "2/8 Sign in to AWS (profile $PROFILE, region $REGION)"
if aws sts get-caller-identity --profile "$PROFILE" >/dev/null 2>&1; then
  echo "already signed in"
else
  aws configure set region "$REGION" --profile "$PROFILE"
  echo "A browser sign-in starts now. If no browser opens, copy the link below into a browser and sign in"
  echo "with the Google account of the AWS project. Leave this running until it says you are signed in."
  aws login --region "$REGION" --profile "$PROFILE" </dev/tty
fi

say "3/8 Who we are in AWS"
aws sts get-caller-identity --profile "$PROFILE" --query '{Account:Account,Arn:Arn}' --output table
export AWS_PROFILE="$PROFILE" AWS_REGION="$REGION"

say "4/8 The runner key into SSM ($PARAM, SecureString)"
if aws ssm get-parameter --name "$PARAM" --query Parameter.Name --output text >/dev/null 2>&1; then
  echo "already there (not shown)"
else
  KEYFILE="$HOME/vajra-runner/key"
  if [ ! -s "$KEYFILE" ]; then
    mkdir -p "$HOME/vajra-runner" && chmod 700 "$HOME/vajra-runner"
    echo "Paste AGENTCOLLAB_RUNNER_KEY (Render -> Environment Groups -> vajra-runner), then Enter. It is not shown:"
    read -rs KEY </dev/tty
    [ -n "$KEY" ] || { echo "no key given"; exit 1; }
    (umask 077 && printf %s "$KEY" > "$KEYFILE"); unset KEY
  fi
  aws ssm put-parameter --name "$PARAM" --type SecureString --value "file://$KEYFILE" \
    --query Version --output text >/dev/null
  echo "stored (not shown)"
fi

say "5/8 Terraform"
if ! command -v terraform >/dev/null; then
  sudo apt-get update -qq && sudo apt-get install -y -qq gnupg software-properties-common curl
  curl -fsSL https://apt.releases.hashicorp.com/gpg | sudo gpg --dearmor --yes -o /usr/share/keyrings/hashicorp.gpg
  echo "deb [signed-by=/usr/share/keyrings/hashicorp.gpg] https://apt.releases.hashicorp.com $(lsb_release -cs) main" \
    | sudo tee /etc/apt/sources.list.d/hashicorp.list >/dev/null
  sudo apt-get update -qq && sudo apt-get install -y -qq terraform
fi
terraform version | head -1

say "6/8 The module"
if [ -d "$DIR/src/.git" ]; then git -C "$DIR/src" pull -q --ff-only; else
  mkdir -p "$DIR" && git clone -q --depth 1 https://github.com/mahi80/AgentCollab "$DIR/src"; fi
cd "$DIR/src/deploy/aws-runners"
[ -f terraform.tfvars ] || sed "s/^region .*/region        = \"$REGION\"/" example.tfvars > terraform.tfvars
creds
terraform init -input=false -no-color | tail -1
terraform plan -input=false -no-color -out=tfplan | tail -25

say "7/8 Apply"
echo "This creates: a VPC, a security group with no inbound rule, an Auto Scaling Group of 0..3 VMs (0 now),"
echo "a Lambda that runs every minute, and IAM roles. VMs cost money only while they run (spot, about \$0.08/hour)."
read -rp 'Type "apply" to create them, anything else to stop here: ' OK </dev/tty
if [ "$OK" != "apply" ]; then echo "stopped; nothing created. Run this again to apply."; exit 0; fi
creds
terraform apply -input=false -no-color tfplan | tail -8

say "8/8 Check"
sleep 75
creds
terraform output -raw asg_name; echo
aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names "$(terraform output -raw asg_name)" \
  --query 'AutoScalingGroups[0].{Min:MinSize,Max:MaxSize,Desired:DesiredCapacity,VMs:length(Instances)}' --output table
echo "The scaler's last decisions:"
aws logs tail "$(terraform output -raw scaler_logs)" --since 5m --format short | grep -E '"wanted"|error' | tail -3 \
  || echo "(none yet: it runs every minute)"
say "Done. Follow it: aws logs tail $(terraform output -raw scaler_logs) --follow --profile $PROFILE --region $REGION"
