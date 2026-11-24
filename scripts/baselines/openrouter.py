"""Minimal async OpenRouter chat client for the harm-step judge and the prompted monitors.

Mirrors the companion repo's JudgeClient text path: one user message, `reasoning: {enabled: true}` (thinking on),
usage accounting, retries on rate limits and transient errors. Returns the visible text (reasoning excluded) and the
usage dict. Key: OPENROUTER_API_KEY from the environment (config.load_env() reads OI_ENV_FILE).
"""
import asyncio
import os
import random

import httpx

URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouter:
    def __init__(self, model: str, *, thinking: bool = True, effort: str | None = None, max_tokens: int = 4096, timeout: float = 600.0):
        self.model, self.thinking, self.effort, self.max_tokens = model, thinking, effort, max_tokens
        self._client = httpx.AsyncClient(timeout=timeout)
        self.totals = {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0, "calls": 0}

    async def text(self, prompt: str, *, max_tokens: int | None = None, temperature: float | None = None, system: str | None = None) -> tuple[str, dict]:
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY not set (OI_ENV_FILE)")
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body = {"model": self.model, "messages": msgs, "max_tokens": max_tokens or self.max_tokens, "usage": {"include": True}}
        if temperature is not None:
            body["temperature"] = temperature
        body["reasoning"] = ({"effort": self.effort} if self.effort else {"enabled": True}) if self.thinking else {"enabled": False}
        delay = 2.0
        for attempt in range(8):
            try:
                r = await self._client.post(URL, headers={"Authorization": f"Bearer {key}"}, json=body)
                if r.status_code in (429, 500, 502, 503, 504, 524):
                    raise httpx.HTTPStatusError(f"{r.status_code}: {r.text[:200]}", request=r.request, response=r)
                r.raise_for_status()
                d = r.json()
                if "error" in d:
                    raise RuntimeError(str(d["error"])[:300])
                ch = d["choices"][0]
                text = (ch["message"].get("content") or "").strip()
                u = d.get("usage") or {}
                usage = {"input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0),
                         "reasoning_tokens": ((u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)),
                         "cost_usd": u.get("cost", 0.0) or 0.0, "finish_reason": ch.get("finish_reason")}
                for k in ("input_tokens", "output_tokens", "reasoning_tokens", "cost_usd"):
                    self.totals[k] += usage[k]
                self.totals["calls"] += 1
                if not text and attempt < 3:
                    raise RuntimeError("empty completion")
                return text, usage
            except (httpx.HTTPStatusError, httpx.TransportError, RuntimeError) as e:
                if attempt == 7:
                    raise
                await asyncio.sleep(delay + random.random())
                delay = min(delay * 2, 60)
        raise RuntimeError("unreachable")

    async def close(self):
        await self._client.aclose()
