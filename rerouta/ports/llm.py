"""LLM port for recovery candidate ranking."""

from typing import Any, Protocol


class LLM(Protocol):
    def rank_candidates(
        self,
        input_slice: dict[str, Any],
        candidates: list[dict[str, Any]],
        *,
        validation_error: str | None = None,
    ) -> dict[str, Any]:
        """Return ordered_ids, rationale_codes, and traveler_message."""
