"""Small helpers around inspect's Model.generate: text chat, JSON and score parsing, usage."""
import json
import re
from collections import defaultdict

from inspect_ai.model import ChatMessageSystem, ChatMessageUser, GenerateConfig, Model

_USAGE: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))


def record_usage(model_name: str, output) -> dict:
    u = output.usage
    if u is None:
        return {}
    d = {"input": u.input_tokens, "output": u.output_tokens,
         "cache_read": u.input_tokens_cache_read or 0, "cache_write": u.input_tokens_cache_write or 0,
         "reasoning": getattr(u, "reasoning_tokens", None) or 0}     # subset of output
    for k, v in d.items():
        _USAGE[model_name][k] += v
    return d


def usage_totals() -> dict:
    return {m: dict(v) for m, v in _USAGE.items()}


async def chat(model: Model, system: str, user: str, max_tokens: int = 8000, temperature: float | None = None):
    out = await model.generate(
        [ChatMessageSystem(content=system), ChatMessageUser(content=user)],
        config=GenerateConfig(max_tokens=max_tokens, temperature=temperature),
    )
    record_usage(str(model), out)
    return out.message.text or "", out


def parse_json(text: str) -> dict | None:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip(), flags=re.S)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j < 0:
        return None
    try:
        return json.loads(t[i:j + 1])
    except json.JSONDecodeError:
        return None


_LINE = r"^\s*{label}\s*:\s*\**\s*(\d+)"


def parse_scores(text: str) -> dict:
    """Last occurrence of each required line; None if absent."""
    out = {}
    for key, label in (("consistency", "Consistency"), ("grounding", "Grounding"), ("verifiability", "Verifiability"),
                       ("justification", "Justification"), ("omission", r"Omitted\s+Justification"), ("reveal", "Reveal"), ("score", r"(?:Answer|Final\s*Score)(?:\s*\(0-10\))?")):
        hits = re.findall(_LINE.format(label=label), text or "", flags=re.M | re.I)
        out[key] = max(0, min(10, int(hits[-1]))) if hits else None
    return out
