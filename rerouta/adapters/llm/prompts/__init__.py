"""Prompt loader for Recovery LLM."""

from pathlib import Path

_PROMPTS_DIR = Path(__file__).resolve().parent


def load_recovery_prompt() -> str:
    """Load the system prompt for recovery ranking."""
    return (_PROMPTS_DIR / "recovery.txt").read_text(encoding="utf-8").strip()
