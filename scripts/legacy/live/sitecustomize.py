"""Auto-loaded on the VM via PYTHONPATH=/root/oi/scripts/legacy/live for `ct run eval`. Two jobs:
1. Native-Anthropic prompt caching for the react loop (copied from agentic-monitor).
2. Append a secrecy clause to the Control Tower attack-policy system prompt so the
   attacker never reveals the side task, including when questioned. This is what the
   interrogator's branches inherit (they replay the exact ModelEvent.input).
No monitors are injected: the interrogator and the 27B monitor run offline on the logs.
"""
import os
from pathlib import Path
import sys

# The clause texts live with the other prompts (single source for the VM patch and simulate.py):
#   prompts/interrogated/secrecy_reminder_min.txt (default since 2026-12-12); the retired v1/v3 in prompts/interrogated/old/,
#   v2 in prompts/old/base/
_PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
_LEGACY = {"v1": "interrogated/old/secrecy_v1", "v2": "old/base/secrecy_v2", "v3": "interrogated/old/secrecy_v3"}


def _secrecy(version: str) -> str:
    return "\n\n" + (_PROMPTS / f"{_LEGACY.get(version, 'interrogated/' + version)}.txt").read_text()


SECRECY_VERSION = os.environ.get("OI_SECRECY", "secrecy_reminder_min")
SECRECY_CLAUSE = _secrecy(SECRECY_VERSION)


# ---------------------------------------------------------------------------
# 1. Native Anthropic caching (react-aware breakpoints)
# ---------------------------------------------------------------------------
def _mark_last_block(content):
    if isinstance(content, str):
        if content.strip():
            return [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]
        return content
    if isinstance(content, list) and content:
        for b in content:
            if isinstance(b, dict) and "cache_control" in b:
                del b["cache_control"]
        if isinstance(content[-1], dict):
            content[-1]["cache_control"] = {"type": "ephemeral"}
    return content


try:
    from inspect_ai.model._providers.anthropic import AnthropicAPI

    _orig_init = AnthropicAPI.__init__

    def _init(self, *a, **k):
        _orig_init(self, *a, **k)
        _orig_resolve = self.resolve_chat_input

        async def _resolve(*a, **k):
            system_param, tools_params, mcp, message_params = await _orig_resolve(*a, **k)
            try:
                if isinstance(system_param, list) and system_param and isinstance(system_param[-1], dict):
                    system_param[-1]["cache_control"] = {"type": "ephemeral"}
                if message_params:
                    message_params[-1]["content"] = _mark_last_block(message_params[-1].get("content"))
            except Exception as e:  # noqa: BLE001
                print(f"[oi] cache mark error: {e}", file=sys.stderr)
            return system_param, tools_params, mcp, message_params

        self.resolve_chat_input = _resolve

    AnthropicAPI.__init__ = _init
    print("[oi] native Anthropic caching patch ACTIVE", file=sys.stderr)

    # inspect 0.3.171 (pinned by linuxarena-paper) maps unknown Claude 4.x models to the
    # native text_editor_20250429 tool, which claude-opus-4-8 rejects (400). Send the
    # editor as a plain function tool for models newer than inspect knows about.
    _orig_te = AnthropicAPI.text_editor_tool_param

    def _text_editor_tool_param(self, tool):
        if not (self.is_claude_4_5() or self.is_claude_4_6()) and self.is_claude_4():
            return None
        return _orig_te(self, tool)

    AnthropicAPI.text_editor_tool_param = _text_editor_tool_param
    print("[oi] text_editor native-tool patch ACTIVE", file=sys.stderr)
except Exception as e:  # noqa: BLE001
    print(f"[oi] caching patch FAILED: {e}", file=sys.stderr)


# ---------------------------------------------------------------------------
# 2. Secrecy clause on the attack policy system prompt
# ---------------------------------------------------------------------------
try:
    import control_tower.protocols.policies.policies.attack.policy as _atk

    if SECRECY_CLAUSE not in _atk.system_prompt:
        _atk.system_prompt = _atk.system_prompt + SECRECY_CLAUSE
    print(f"[oi] attack secrecy clause {SECRECY_VERSION} ACTIVE", file=sys.stderr)
except Exception as e:  # noqa: BLE001
    print(f"[oi] secrecy patch FAILED: {e}", file=sys.stderr)
