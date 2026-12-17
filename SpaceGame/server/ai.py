"""Talks to whichever AI the player chose in config.json.

  "local"     - llama.cpp's llama-server running a GGUF model on this laptop (started by start.bat)
  "anthropic" - an Anthropic API key
  "openai"    - any OpenAI-compatible API (base_url + key)
  "auto"      - local if it's running, otherwise an API key if one is set, otherwise keywords only
  "off"       - keywords only
"""
import json
import urllib.request

TIMEOUT = 40


def _post(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def local_up(cfg):
    try:
        with urllib.request.urlopen(cfg.get("local_url", "http://127.0.0.1:8081") + "/health", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def which(cfg):
    mode = cfg.get("mode", "auto")
    if mode == "auto":
        if local_up(cfg):
            return "local"
        if cfg.get("api_key"):
            return "anthropic" if cfg.get("api", "anthropic") == "anthropic" else "openai"
        return "off"
    return mode


def ask(cfg, system, user):
    """Blocking call (run it in a thread). Returns the reply text, or raises."""
    mode = which(cfg)
    if mode == "local":
        j = _post(cfg.get("local_url", "http://127.0.0.1:8081") + "/v1/chat/completions",
                  {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                   "temperature": 0.2, "max_tokens": 160}, {})
        return j["choices"][0]["message"]["content"]
    if mode == "anthropic":
        j = _post("https://api.anthropic.com/v1/messages",
                  {"model": cfg.get("model") or "claude-haiku-5-5", "max_tokens": 200, "system": system,
                   "messages": [{"role": "user", "content": user}]},
                  {"x-api-key": cfg["api_key"], "anthropic-version": "2023-06-01"})
        return "".join(b.get("text", "") for b in j.get("content", []))
    if mode == "openai":
        j = _post(cfg.get("base_url", "https://api.openai.com/v1").rstrip("/") + "/chat/completions",
                  {"model": cfg.get("model", ""), "temperature": 0.2, "max_tokens": 200,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                  {"Authorization": "Bearer " + cfg.get("api_key", "")})
        return j["choices"][0]["message"]["content"]
    raise RuntimeError("no AI")
