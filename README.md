# RedDot

The simplest possible tmux-like web app: a browser page where you type a shell command, hit Enter, and the command runs on the server. stdout, stderr, and exit code come back to the page.

## Stack

- Node.js (>= 18) + a single dependency: Express
- One static HTML file for the UI, no build step

## Run it

```bash
npm install
npm start
```

Then open [http://localhost:3000](http://localhost:3000).

Use a different port with `PORT=4000 npm start`.

## How it works

- `server.js` serves `public/` and exposes `POST /run` which accepts `{ "command": "..." }` and runs it via `child_process.exec` on `/bin/sh` with a 30s timeout and a 5 MB output buffer. It responds with `{ stdout, stderr, code }`.
- `public/index.html` is the UI: an output pane and an input line. Up/Down cycles through history, Ctrl+L clears the screen.

## Try it from curl

```bash
curl -s -X POST http://localhost:3000/run \
  -H 'Content-Type: application/json' \
  -d '{"command":"echo hello"}'
```

## Security warning

This server intentionally executes arbitrary shell commands sent from the browser. It has **no authentication, no sandboxing, and no command filtering**. Anyone who can reach the port can run anything your user can run.

Run it **only locally, on a trusted machine, on a trusted network**. Do not deploy it to a public host.
