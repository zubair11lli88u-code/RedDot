# OpenClaw + Telegram + Capy — Persistent Deployment

This directory is a **portable deployment** of an OpenClaw personal assistant
that chats on Telegram and uses the Capy API (via a local shim) as its LLM
backend.

The setup that was demoed inside Capy's sandbox VM is intentionally
ephemeral — the sandbox gets reclaimed. Run the contents of this folder on
**your own Linux machine** (or any VPS) to get a genuinely permanent bot.

## Why a proxy?

OpenClaw expects an LLM provider that speaks either the OpenAI or Anthropic
chat-completions dialect. The Capy API **does not** expose chat completions —
it only exposes Captain threads / tasks / projects. So `capy-proxy.py` pretends
to be OpenAI: every incoming `/v1/chat/completions` request becomes a fresh
Capy Captain thread, which is polled until it idles and its assistant message
is returned.

Trade-offs:

- **Pro:** uses your Capy credits, picks up new Capy models automatically.
- **Con:** every OpenClaw LLM call spins up a whole Capy thread — slow (~5–30 s)
  and not cheap. See *Cost* below.

## What gets installed

- `openclaw` — latest npm global, run as a dedicated `openclaw` system user.
- `capy-proxy.py` — Python 3 shim on `127.0.0.1:18800`.
- `systemd` units that auto-restart both services on crash and boot.
- `/etc/openclaw.env` — secrets live here (0600, root:openclaw).

```
 Telegram ──▶ OpenClaw Gateway ──▶ capy-proxy ──▶ https://capy.ai/api/v1
             (Node, port 18789)   (Python, 18800)    (Captain threads)
```

## Prerequisites

- Ubuntu 22.04+, Debian 12+, or any systemd Linux with `apt` (script uses apt).
- `sudo` / root.
- A Telegram bot token (talk to [@BotFather](https://t.me/BotFather), `/newbot`).
- A Capy API token — generate at [capy.ai/settings/tokens](https://capy.ai/settings/tokens).
- A Capy **project UUID** — grab it from `https://capy.ai/api/v1/projects`
  while authenticated (`curl -H "Authorization: Bearer capy_xxx" https://capy.ai/api/v1/projects`).

## Install

```bash
git clone https://github.com/zubair11lli88u-code/RedDot.git
cd RedDot/openclaw-telegram

export TELEGRAM_BOT_TOKEN='123456:ABC...'
export CAPY_API_KEY='capy_xxxx'
export CAPY_PROJECT_ID='7148f33e-a183-419f-8229-34dd71d0768f'
# optional:
export CAPY_DEFAULT_MODEL='claude-opus-4-7'   # or haiku-4-5 / sonnet-4-6 / gpt-5.4

sudo -E bash install.sh
```

On success you'll see `capy-proxy.service` and `openclaw-gateway.service` both
`active (running)`. DM your bot; it will reply.

## Daily ops

```bash
# logs (stream)
journalctl -u capy-proxy -f
journalctl -u openclaw-gateway -f

# restart (e.g. after editing /etc/openclaw.env)
sudo systemctl restart capy-proxy openclaw-gateway

# change the default model
sudo -u openclaw openclaw models set capy/claude-haiku-4-5
sudo systemctl restart openclaw-gateway

# status
systemctl status openclaw-gateway
```

## Where things live

| Path | Contents |
|---|---|
| `/etc/openclaw.env` | secrets (bot token, Capy key, project id, default model) |
| `/opt/openclaw-telegram/capy-proxy.py` | the shim |
| `/etc/systemd/system/capy-proxy.service` | systemd unit for the shim |
| `/etc/systemd/system/openclaw-gateway.service` | systemd unit for OpenClaw |
| `/home/openclaw/.openclaw/openclaw.json` | OpenClaw config |
| `/home/openclaw/.openclaw/workspace/` | agent identity/context files |

## Customising the bot's persona

Edit the workspace files and restart the gateway:

| File | Purpose |
|---|---|
| `workspace/BOOTSTRAP.md` | First-session context injected into system prompt |
| `workspace/IDENTITY.md` | Bot's name, creature, vibe, signature emoji |
| `workspace/USER.md` | Who you are — name, timezone, address style |
| `workspace/SOUL.md` | Long-form behaviour prefs & boundaries |
| `workspace/AGENTS.md` | Hard rules all agents must obey in this workspace |
| `workspace/HEARTBEAT.md` | Instructions for periodic cron wake-ups |

## Cost

Every Telegram DM triggers the OpenClaw agent loop, which makes 1–3 LLM calls,
each of which becomes a fresh Capy thread. You are billed for:

1. Capy thread VM overhead (small fixed cost).
2. The underlying model API cost (opus is ~10× haiku).

Rough per-message estimate on `claude-opus-4-7`: **$0.20–$1.00**.
On `claude-haiku-4-5`: **~$0.02–$0.10**.

Capy Pro includes $20/mo of credit. Swap to haiku for heavy chat use:
`CAPY_DEFAULT_MODEL=claude-haiku-4-5` in `/etc/openclaw.env`, then restart.

## Known limitations

- **No tool use.** The proxy strips OpenClaw's tool calls and only returns
  plain text, because Capy Captain threads can't stream JSON tool-call blocks
  through this shim. So Clawdia can chat but she can't actually read files,
  run shell commands, etc.
- **Latency.** Each message waits for a Capy thread to finish — tens of
  seconds, sometimes more.
- **One bot per install.** Additional Telegram accounts can be added with
  `openclaw channels add --channel telegram --name acct2 --token ...` and
  corresponding config entries.

If you want real tool use, point OpenClaw at a real provider (Anthropic,
OpenAI, OpenRouter, Ollama with a real model) instead of this proxy — OpenClaw
supports all of those natively and `install.sh` can be adapted in 5 minutes.

## Uninstall

```bash
sudo systemctl disable --now capy-proxy openclaw-gateway
sudo rm -f /etc/systemd/system/capy-proxy.service /etc/systemd/system/openclaw-gateway.service
sudo rm -f /etc/openclaw.env
sudo rm -rf /opt/openclaw-telegram
sudo userdel -r openclaw   # also wipes ~/.openclaw
sudo npm uninstall -g openclaw
sudo systemctl daemon-reload
```
