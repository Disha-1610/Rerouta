"""Fake LLM adapter for Step 7 (deterministic ranking by arrives_at, then price_inr)."""

from typing import Any

from rerouta.ports.llm import LLM


class FakeRecoveryLLM(LLM):
    """Ranks surviving candidates by arrival time, then price."""

    def __init__(self) -> None:
        self.calls: int = 0

    def rank_candidates(
        self,
        input_slice: dict[str, Any],
        candidates: list[dict[str, Any]],
        *,
        validation_error: str | None = None,
    ) -> dict[str, Any]:
        _ = validation_error
        self.calls += 1
        sorted_candidates = sorted(
            candidates,
            key=lambda item: (item["arrives_at"], item["price_inr"]),
        )
        ordered_ids = [item["id"] for item in sorted_candidates]
        mode = input_slice.get("mode", "PREPARE")
        confidence = input_slice.get("confidence_level", "LOW")

        rationale_codes = ["EARLIEST_ARRIVAL_FIRST"]
        if mode == "COMMIT" and confidence != "LOW":
            message = (
                f"Recommended primary option {ordered_ids[0]} with backup alternatives; "
                "all options verified reachable."
            )
        else:
            message = (
                "Confidence is low or mode is prepare; review the ranked options before committing."
            )

        return {
            "ordered_ids": ordered_ids,
            "rationale_codes": rationale_codes,
            "traveler_message": message,
        }
