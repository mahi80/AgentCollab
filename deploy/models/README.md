# Open models for the platform

One GPU server runs everything the platform's own model calls need, all of it open source:

| Piece | What it does |
|---|---|
| [vLLM](https://github.com/vllm-project/vllm) | serves an open model (by default NVIDIA's Nemotron 3 Super, 120B with 12B active) on OpenAI's API |
| [SearXNG](https://github.com/searxng/searxng) | web search for researched decks, asking several engines at once; no search key |
| [Caddy](https://caddyserver.com) | HTTPS, and a password in front of the search |

The prompts and the client material in them stay on this server.

## Run it

1. A GPU server (RunPod, Lambda, E2E Networks in India, or your own) with Docker and the NVIDIA Container Toolkit:
   two H100 80 GB for the FP8 model, or one RTX Pro 6000 96 GB for the NVFP4 one.
2. Point a DNS name at it (e.g. `models.vajra.ink`, an A record).
3. `cp .env.example .env` and fill it in, then `docker compose up -d`. The first start downloads the model
   (about 120 GB) and takes a while: `docker compose logs -f vllm` until it says it is serving.

## Tell the platform

On the platform's server (Render → vajra-platform → Environment):

```
AGENTCOLLAB_GATEWAY_OPEN_URL=https://models.vajra.ink
AGENTCOLLAB_GATEWAY_OPEN_KEY=<VLLM_API_KEY>
AGENTCOLLAB_GATEWAY_RESEARCH_MODEL=nemotron-3-super
AGENTCOLLAB_GATEWAY_SEARXNG_URL=https://search:<the search password>@models.vajra.ink
```

Then the coach, researched decks, campaign drafts and the launch simulation run on it, counted per workspace like
any model use. Agents reach it at `https://<workspace>.vajra.ink/llm/open/v1`; Hermes on a hosted runner uses it
with `hermes_via = "open"` and `hermes_model = "nemotron-3-super"` in the runner's `[[workspace]]`.

## A smaller start

The same works with a smaller open model on one cheaper GPU (set `MODEL`, `GPUS=1`, `SERVED_AS`), or with
[Ollama](https://ollama.com) on a laptop for trying it out: `AGENTCOLLAB_GATEWAY_OPEN_URL=http://<laptop>:11434`
(Ollama serves OpenAI's API at `/v1` too). A small model writes weaker decks; the gateway and the rest stay the
same, so the model can be changed later without changing anything else.
