# The platform on a server of your own

**Moving from Render to AWS?** [`deploy/aws-platform`](../aws-platform) does all of this for you: Terraform
makes the server, and `migrate.sh` moves the settings, files and database across, step by step.

This runs the hosted platform (Vajra) on one Linux server with Docker: AWS Lightsail or EC2, an Azure VM, or any
other. It has four parts:

| Part | What it does |
|---|---|
| **caddy** | Answers on ports 80 and 443 for `vajra.ink`, `app.vajra.ink` and every workspace's `<name>.vajra.ink`. It gets each address its HTTPS certificate from Let's Encrypt the first time it is visited, and only for addresses the platform says are its own. |
| **platform** | The app, on a private network with no ports of its own. |
| **postgres** | PostgreSQL 18. Every workspace has its own schema in one database. |
| **backup** | Every night: the database and the uploaded files, into `./backups`, kept for 14 days. |

The addresses do not change: consultants, Google sign-in, the GitHub App and PhonePe all keep working. Only the DNS
changes.

## What it costs

A server with 2 GB of memory is enough to start: about $12 a month on AWS Lightsail (2 GB, Mumbai), or a small
Azure VM (B1ms or B2s in Central India). Add disk snapshots or a bucket for copies of the backups.

## 1. Make the server

**AWS Lightsail:** Create instance → Linux, Ubuntu 24.04 LTS → Mumbai (ap-south-1) → the 2 GB plan. Under
Networking: attach a static IP, and add HTTPS (443) to the IPv4 firewall (SSH and HTTP are open already).

**Azure:** Create a virtual machine → Ubuntu 24.04 LTS → Central India → B2s (or B1ms) → allow SSH, HTTP and
HTTPS. Under its public IP address, set the assignment to Static.

## 2. Install Docker and the stack

```bash
ssh ubuntu@<server-ip>          # azureuser@ on Azure
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && exit     # then ssh in again
git clone https://github.com/mahi80/AgentCollab.git && cd AgentCollab/deploy/platform
cp .env.example .env && chmod 600 .env
nano .env                       # fill it in: see step 3
```

## 3. Settings

Copy every value from Render (vajra-platform → Environment) into `.env`, with the same names. Two things matter:

- **`AGENTCOLLAB_PLATFORM_KEY` must be exactly the same.** It seals each workspace's saved connections and signs
  sign-ins. With a new key, saved connections can no longer be opened.
- `POSTGRES_PASSWORD` is new: make one with `openssl rand -hex 24`.

## 4. Move the data (the night of the switch)

On Render, suspend the vajra-platform service (its Settings → Suspend Web Service), so nothing
changes while you copy. Then, on the new server:

```bash
# the database: Render → vajra-platform-db → Connect → External Database URL
docker run --rm -v "$PWD:/out" postgres:18 pg_dump "<external-database-url>" -Fc --no-owner --no-acl -f /out/render.dump
docker compose up -d postgres
docker compose cp render.dump postgres:/tmp/render.dump
docker compose exec postgres pg_restore -U vajra -d vajra --no-owner --role=vajra /tmp/render.dump

# the files: Render's disk at /data/files, over Render's SSH (add your SSH key in Render's account settings first;
# the service's Connect → SSH shows the address)
ssh <service-ssh-address> 'tar -C /data -czf - files' > files.tar.gz
docker compose up -d --no-start platform
docker run --rm -v platform_platform-files:/data -v "$PWD:/in" alpine sh -c 'tar -C /data -xzf /in/files.tar.gz'
```

## 5. Start, then point the DNS

```bash
docker compose up -d --build
docker compose ps               # all running; platform "healthy"
```

At your domain's DNS provider, change two A records to the server's static IP:

| Name | Type | Value |
|---|---|---|
| `vajra.ink` (or `@`) | A | the server's IP |
| `*.vajra.ink` (or `*`) | A | the server's IP |

Within a few minutes `https://app.vajra.ink` opens from the new server. The first visit to each address takes a
second or two longer while its certificate is fetched. Check it at `https://app.vajra.ink/healthz`, then open a
workspace and look at its projects. When everything is there, delete the Render service and database.

## Day to day

```bash
docker compose logs -f platform           # what it is doing
git pull && docker compose up -d --build  # a new version
docker compose exec backup sh /backup.sh now    # a backup now
```

Copy `./backups` off the server as well, for example with `aws s3 sync backups s3://<bucket>/vajra` or
`azcopy sync backups "<blob container URL>"`. A backup kept on the same disk does not survive losing the disk.
Lightsail and Azure can also snapshot the whole disk on a schedule.

**Restoring:** `docker compose exec postgres pg_restore -U vajra -d vajra --clean --no-owner /backups/vajra-<day>.dump`,
with the files from `backups/files-<day>.tar.gz` unpacked into the `platform-files` volume as in step 4.
