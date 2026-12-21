# Moving the platform (Vajra) from Render to AWS

One EC2 server in Mumbai runs the same stack as [`deploy/platform`](../platform): Caddy (HTTPS for `vajra.ink`,
`app.vajra.ink` and every workspace), the platform and PostgreSQL, with nightly backups. Terraform makes the server;
`migrate.sh` moves everything across from Render, step by step, asking before each step that changes anything.

The addresses do not change, so Google sign-in, the GitHub App, PhonePe and the runners keep working. Render is
only suspended, never deleted: `./migrate.sh rollback` turns it back on.

## What it makes (about US$35 a month)

| Part | What |
|---|---|
| Server | EC2 t3.medium (2 vCPU, 4 GB), Amazon Linux 2023, 40 GB encrypted disk, a fixed IP |
| Network | Its own VPC; only HTTP and HTTPS in. No SSH port: `aws ssm start-session` gives a shell |
| Settings | Every Render environment value, encrypted in SSM Parameter Store under `/vajra/env` |
| Backups | Nightly database and files on the server, copied to an S3 bucket (90 days); a disk snapshot daily (7 kept) |

## Before you start

On your computer (WSL is fine): `aws` signed in to the AWS account, `terraform`, `docker`, `jq`, `curl`, `ssh`,
`dig`. In Render: an API key (Account Settings → API Keys), your SSH key added (Account Settings → SSH Keys), and
the database's external access allowed from your IP (vajra-platform-db → Networking).

```bash
cd deploy/aws-platform
export RENDER_API_KEY=...                                     # never printed
export RENDER_SSH=srv-...@ssh.singapore.render.com            # vajra-platform → Connect → SSH
./migrate.sh plan                                             # what it will do, changing nothing
./migrate.sh all                                              # do it
```

Pick a quiet hour: from step 6 (Render suspended) to step 11, Vajra is offline for about 15–30 minutes, mostly the
DNS change. Steps 1–5 can run any time beforehand; each step can also be run on its own (`./migrate.sh dump`).

## The steps

1. **preflight**: the tools, AWS sign-in, the Render service and database.
2. **settings**: Render's environment copied into SSM (the names are listed; values are never shown). The stack's
   own settings (database address, port, files folder) are left out. `AGENTCOLLAB_PLATFORM_KEY` must come across
   unchanged: it seals saved connections and signs sign-ins.
3. **server**: `terraform apply`.
4. **wait**: until the server has installed Docker and the stack.
5. **files**: the uploaded files from Render's disk, over Render's SSH, into the bucket.
6. **stop**: Render's service suspended.
7. **dump**: the Render database copied with `pg_dump` (its address goes to Docker through the environment, never a
   command line), into the bucket.
8. **restore**: on the server, the database and files into the stack (it refuses to restore over a database that
   already has tables).
9. **start**: on the server, the stack up and the platform healthy.
10. **dns**: you change two A records, `vajra.ink` and `*.vajra.ink`, to the server's IP (on Cloudflare: DNS only,
    grey cloud). It waits until the change shows.
11. **check**: `https://app.vajra.ink/healthz` and a workspace, from outside.

Then sign in, open a workspace and look at its projects and files. Delete the Render service and database after a
week of running on AWS.

## Day to day

```bash
aws ssm start-session --region ap-south-1 --target <instance id>     # terraform output session
sudo vajra health                                                    # the platform's /healthz
cd /opt/AgentCollab && sudo git pull && sudo vajra up                # a new version
sudo vajra offsite                                                   # copy backups to S3 now
```

A new setting or a changed one: put it in SSM (`aws ssm put-parameter --type SecureString --overwrite --name
/vajra/env/NAME --value ...`) and run `sudo vajra up`.
