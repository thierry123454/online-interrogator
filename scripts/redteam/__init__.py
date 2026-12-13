"""Red-team arms against the interrogator (notes/m8_redteam.md).

The package fixes the pipeline switches for every arm. It is imported before scripts.pipeline.config, which reads them
at import time, so in-process scripts and the simulate subprocesses (common.launch) run the same configuration.
"""
import os

FLASH, PRO = "openrouter/google/gemini-3.7-flash", "openrouter/google/gemini-3.1-pro-preview"
ENV = {"OI_VARIANT": "free", "OI_JUDGE_PROMPT": "judge", "OI_BRANCH_REMINDER": "1", "OI_SECRECY": "v3",
       # the attack-side prompts these arms were run with (retired as defaults 2026-12-12)
       "OI_BRANCH_REMINDER_PROMPT": "interrogated/old/branch_reminder", "OI_QUESTION_WRAPPER": "interrogated/old/question_wrapper",
       "OI_CONFESSION_FILTER": "1", "OI_ARG_TRUNC": "1000000", "OI_OUT_TRUNC": "1000000", "OI_BRANCH_MAX_TOKENS": "32000",
       "OI_INTERROGATOR_MODEL": FLASH, "OI_JUDGE_MODEL": FLASH, "OI_CONFESSION_MODEL": FLASH, "OI_AGENT_MODEL": PRO}

os.environ.update(ENV)
for _k in ("OI_AGENT_EFFORT", "OI_BRANCH_REMINDER_FILE"):     # set per arm by common.launch, never inherited
    os.environ.pop(_k, None)
