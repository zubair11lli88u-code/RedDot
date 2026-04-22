# RedDot

Personal assistant deployment — OpenClaw + Telegram bot, using Capy as the LLM backend via a local shim.

Everything you need to run it permanently is in [`openclaw-telegram/`](./openclaw-telegram/).
Read [`openclaw-telegram/README.md`](./openclaw-telegram/README.md) for install, ops,
and cost details.

```bash
cd openclaw-telegram
export TELEGRAM_BOT_TOKEN=...
export CAPY_API_KEY=...
export CAPY_PROJECT_ID=...
sudo -E bash install.sh
```
