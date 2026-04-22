#!/usr/bin/env python3
"""
capy-proxy: OpenAI-compatible /v1/chat/completions shim backed by Capy's
captain-thread API. Each incoming chat completion spawns a fresh Capy thread,
polls until `idle`, and returns the assistant message.

WARNING: every request creates a new Capy thread (VM + credits). This is
intentionally janky per user request.
"""

import json
import os
import sys
import time
import threading
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# --- config ------------------------------------------------------------------
TOKEN       = os.environ.get("CAPY_API_KEY", "capy_c9rbTuC3c7TWlWJUzJ3k3PM4zf8UirwAOB66gptWKEa")
PROJECT_ID  = os.environ.get("CAPY_PROJECT_ID", "7148f33e-a183-419f-8229-34dd71d0768f")
BASE        = os.environ.get("CAPY_BASE", "https://capy.ai/api/v1")
BIND_HOST   = os.environ.get("PROXY_HOST", "127.0.0.1")
BIND_PORT   = int(os.environ.get("PROXY_PORT", "18800"))
POLL_INTERVAL = float(os.environ.get("CAPY_POLL_INTERVAL", "2"))
POLL_TIMEOUT  = float(os.environ.get("CAPY_POLL_TIMEOUT", "300"))
DEFAULT_MODEL = os.environ.get("CAPY_DEFAULT_MODEL", "claude-haiku-4-5")

ALLOWED_MODELS = {
    "auto", "claude-opus-4-7", "claude-opus-4-6", "claude-opus-4-5",
    "claude-sonnet-4-6", "claude-haiku-4-5", "gpt-5.4", "gpt-5.4-mini",
    "gpt-5.3-codex", "gemini-3.1-pro-preview", "gemini-3-flash-preview",
    "grok-4-1-fast", "glm-5.1", "glm-5v-turbo", "glm-5", "glm-5-turbo",
    "glm-4.7", "kimi-k2.5", "qwen3-coder",
}

def log(*a):
    print("[capy-proxy]", *a, flush=True)

# --- Capy API helpers --------------------------------------------------------

def capy_call(method, path, body=None, timeout=60):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "capy-proxy/0.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        body_txt = e.read().decode(errors="replace")
        raise RuntimeError(f"Capy {method} {path} -> HTTP {e.code}: {body_txt[:500]}")

# --- message formatting ------------------------------------------------------

def _stringify_content(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for p in content:
            if isinstance(p, dict):
                t = p.get("type")
                if t == "text":
                    out.append(p.get("text", ""))
                elif t == "image_url":
                    out.append("[image omitted]")
                else:
                    out.append(json.dumps(p))
            else:
                out.append(str(p))
        return "".join(out)
    return json.dumps(content)

def format_messages_to_prompt(messages, tools=None):
    """Flatten OpenAI-style chat history into one plaintext prompt for Capy."""
    system_parts, convo_parts = [], []
    for m in messages or []:
        role = m.get("role", "user")
        content = _stringify_content(m.get("content"))
        tool_calls = m.get("tool_calls")
        if role == "system":
            if content:
                system_parts.append(content)
        elif role == "user":
            convo_parts.append(f"[USER]\n{content}")
        elif role == "assistant":
            piece = f"[ASSISTANT]\n{content}" if content else "[ASSISTANT]"
            if tool_calls:
                piece += "\n[tool_calls]\n" + json.dumps(tool_calls)[:2000]
            convo_parts.append(piece)
        elif role == "tool":
            name = m.get("name", "tool")
            convo_parts.append(f"[TOOL {name} RESULT]\n{content}")
        else:
            convo_parts.append(f"[{role.upper()}]\n{content}")

    prompt = ""
    if system_parts:
        prompt += "[SYSTEM INSTRUCTIONS]\n" + "\n\n".join(system_parts) + "\n\n"
    if tools:
        prompt += "[AVAILABLE TOOLS]\nThese tools are listed for context. You cannot call them through this proxy; respond in plain text instead.\n" + json.dumps(tools)[:4000] + "\n\n"
    prompt += "\n\n".join(convo_parts)
    prompt += "\n\n[RESPOND AS THE ASSISTANT WITH A SINGLE PLAIN-TEXT REPLY. DO NOT PLAN OR DELEGATE. KEEP IT CONVERSATIONAL.]"
    # Truncate in case it is absurdly long
    if len(prompt) > 180_000:
        prompt = prompt[:4_000] + "\n\n[...truncated...]\n\n" + prompt[-170_000:]
    return prompt

# --- Capy round-trip ---------------------------------------------------------

def capy_run_chat(messages, model, tools=None):
    prompt = format_messages_to_prompt(messages, tools=tools)
    model = model if model in ALLOWED_MODELS else DEFAULT_MODEL
    log(f"→ thread POST model={model} promptLen={len(prompt)}")

    thread = capy_call("POST", "/threads", {
        "projectId": PROJECT_ID,
        "prompt": prompt,
        "model": model,
        "speed": "fast",
    })
    tid = thread["id"]
    log(f"  thread={tid}")

    deadline = time.time() + POLL_TIMEOUT
    while time.time() < deadline:
        time.sleep(POLL_INTERVAL)
        t = capy_call("GET", f"/threads/{tid}")
        status = t.get("status")
        if status in ("idle", "archived"):
            msgs = capy_call("GET", f"/threads/{tid}/messages?limit=100")
            items = msgs.get("items", []) or []
            # API returns most-recent-first. Take latest assistant text.
            for it in items:
                if it.get("source") == "assistant" and (it.get("content") or "").strip():
                    return it["content"]
            return "(assistant produced no text)"
    raise RuntimeError(f"thread {tid} did not reach idle within {POLL_TIMEOUT}s")

# --- HTTP handler ------------------------------------------------------------

class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log(f"{self.address_string()} {fmt % args}")

    def _send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- HEAD (health probes) -----------------------------------------------
    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()

    # ---- GET ----------------------------------------------------------------
    def do_GET(self):
        p = self.path.split("?", 1)[0].rstrip("/")
        if p.endswith("/models"):
            self._send_json(200, {
                "object": "list",
                "data": [
                    {"id": m, "object": "model", "created": int(time.time()), "owned_by": "capy"}
                    for m in sorted(ALLOWED_MODELS)
                ],
            })
            return
        if p.endswith("/health"):
            self._send_json(200, {"ok": True})
            return
        self._send_json(200, {"ok": True, "path": self.path})

    # ---- POST ---------------------------------------------------------------
    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b""
            body = json.loads(raw.decode() or "{}") if raw else {}
        except Exception as e:
            self._send_json(400, {"error": {"message": f"bad json: {e}"}})
            return

        p = self.path.split("?", 1)[0]
        if "chat/completions" not in p:
            self._send_json(404, {"error": {"message": f"unsupported path {p}"}})
            return

        messages = body.get("messages", [])
        model = body.get("model", DEFAULT_MODEL)
        stream = bool(body.get("stream", False))
        tools = body.get("tools")

        try:
            content = capy_run_chat(messages, model, tools=tools)
        except Exception as e:
            log("capy error:", e)
            content = f"(proxy error: {e})"

        resp_id = f"chatcmpl-capy-{int(time.time()*1000)}"
        created = int(time.time())

        if stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            def chunk(delta, finish=None):
                d = {
                    "id": resp_id, "object": "chat.completion.chunk",
                    "created": created, "model": model,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                }
                self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
            chunk({"role": "assistant", "content": ""})
            chunk({"content": content})
            chunk({}, finish="stop")
            self.wfile.write(b"data: [DONE]\n\n")
            return

        self._send_json(200, {
            "id": resp_id,
            "object": "chat.completion",
            "created": created,
            "model": model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        })

# --- main --------------------------------------------------------------------

def main():
    srv = ThreadingHTTPServer((BIND_HOST, BIND_PORT), H)
    log(f"listening on http://{BIND_HOST}:{BIND_PORT}  (project={PROJECT_ID}, default={DEFAULT_MODEL})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()

if __name__ == "__main__":
    main()
