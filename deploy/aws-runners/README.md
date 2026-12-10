# Vajra runners on AWS that scale with the work

Terraform for runner VMs in AWS Sydney (`ap-southeast-2`, the region of the AWS project; set `region` for another). They start when agents wait for a place, and they shut down when they have run nothing for a while. When nothing is wanted, no VMs run.

```
 platform (app.vajra.ink)                 AWS ap-southeast-2
 ┌──────────────────────┐   every minute  ┌──────────────────────────────┐
 │ GET  /runner/demand  │◄────────────────│ Lambda scaler                │
 │ POST /runner/retire  │                 │  up: agents wait → +VMs      │
 │ POST /runner/enrol   │◄──┐             │  down: VM idle 10 min → end  │
 └──────────────────────┘   │             └──────────────┬───────────────┘
                            │ enrol, report              │ desired / terminate by id
                            │             ┌──────────────▼───────────────┐
                            └─────────────│ Auto Scaling Group, 0..3 VMs │
                                          │ each: runner + agent         │
                                          │ containers (Docker)          │
                                          └──────────────────────────────┘
```

| What happens | When |
|---|---|
| A VM starts | Agents wait for a runner, and the VMs already booting can't take them (`agents_per_vm` each, up to `max_size`) |
| A VM shuts down | It has run no agent for `idle_minutes` and nothing is waiting. A VM running an agent is never ended. |
| A VM is replaced | It started but hasn't reported to the platform within `boot_minutes` |
| The platform forgets a runner | Its VM is gone and it has stopped reporting. Its agents are placed again on the remaining runners. |

The defaults are 0 to 3 VMs, 2 agents per VM per workspace, idle shutdown after 10 minutes, and spot `m7i-flex.large` (2 vCPU, 8 GB), which an account on the AWS free plan may launch. On a paid plan, `m6i.xlarge` (4 vCPU, 16 GB) with 3 agents a VM is set in `example.tfvars`.

Only projects with a GitHub repository start VMs. A project kept on the hub (`local/…`: consulting, decks) is the hub's own work, and runners never take it.

## Cost (Sydney, approximate)

| | Per VM-hour | 3 VMs for 8 h a day, 22 days |
|---|---|---|
| `m7i-flex.large` spot (default) | about $0.04 | about $21 a month |
| `m7i-flex.large` on demand | about $0.12 | about $63 a month |
| `m6i.xlarge` spot (paid plan) | about $0.08 | about $42 a month |

On the free plan, usage comes out of the plan's credits until they run out. On top of that come the 60 GB gp3 disk while a VM exists, and the Lambda and logs (pennies). With nothing to do there are no VMs and no VM cost. A spot VM can be taken back by AWS with 2 minutes' notice. Its runner stops its containers, the agents are placed again, and their work-in-progress is pushed when it can be.

## Set it up

From WSL (Ubuntu), all of it in one go, pausing for the browser sign-in and for typing `apply`:

```bash
curl -fsSL https://raw.githubusercontent.com/mahi80/AgentCollab/main/deploy/aws-runners/wsl-setup.sh | bash
```

Or step by step:

You need the AWS CLI signed in to the account (`aws login --region ap-southeast-2 --profile vajra`) and Terraform 1.5 or later. Terraform can't read an `aws login` session from the profile, so give it the session's keys before each `terraform` command: `eval "$(aws configure export-credentials --profile vajra --format env)"`. The script does this for you, and signs in again when the session has expired.

1. **The runner key, into SSM.** It's the same value as the platform's `AGENTCOLLAB_RUNNER_KEY` (Render → Environment Groups → vajra-runner). Terraform never sees it, so it isn't in Terraform state. Run this yourself and paste the key when asked:

   ```bash
   read -rs KEY && aws ssm put-parameter --region ap-southeast-2 --name /vajra/runner-key \
     --type SecureString --value "$KEY" && unset KEY
   ```

2. **The agents' image.** `.github/workflows/runner-image.yml` builds `ghcr.io/mahi80/agentcollab-runner` on every push to main, and you can also run it by hand from the Actions tab. Make the package public once (GitHub → your profile → Packages → agentcollab-runner → Package settings → Change visibility), so the VMs can pull it without a GitHub token.

3. **Apply.**

   ```bash
   cd deploy/aws-runners
   cp example.tfvars terraform.tfvars    # change what you need
   eval "$(aws configure export-credentials --profile vajra --format env)"
   terraform init
   terraform plan
   terraform apply
   ```

4. **Watch it work.**

   ```bash
   aws logs tail /aws/lambda/vajra-runners-scaler --follow --region ap-southeast-2
   ```

   Each line shows how many agents are wanted and waiting, how many VMs exist, and what was started, ended or retired. Give a workspace a code task: within about 4 minutes a VM appears as `hosted-aws-i-…` under the workspace's machines and takes the agent. About 10 minutes after the work is done, the VM is gone.

## Security

- Nothing comes in: the security group has no inbound rule. VMs only make outbound calls (the platform, GitHub, the model gateway, the image registry).
- There's no SSH. For a shell, use Session Manager (`aws ssm start-session --target i-…`).
- IMDSv2 only, with hop limit 1, so agent containers can't reach the VM's AWS credentials.
- The VM role can read the one key parameter and nothing else. The scaler can only resize or end VMs in this group.
- The key sits in a root-only file that the runner's systemd unit reads. It isn't logged.
- Disks are encrypted. A VM is deleted with its disk, so no clone outlives the VM.
- The runner talks to Docker, which is root on that VM. That's why each VM does nothing but run agents.

## Change or remove

- **A warm VM so the first task starts at once:** set `min_size = 1` (about $30 a month on spot m7i-flex.large).
- **More room:** raise `max_size` or `agents_per_vm`.
- **Remove it all:** `terraform destroy`, then delete the SSM parameter yourself if you no longer need it.
