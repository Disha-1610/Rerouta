"""CLI for replaying the 3 demo snapshots through the pipeline."""

import argparse
import json
from collections.abc import Sequence

from rerouta import config
from rerouta.pipeline import build_demo_pipeline, run_tick


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Rerouta seed pipeline.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--all",
        action="store_true",
        help="Print the full envelope for all 3 snapshots.",
    )
    mode.add_argument(
        "--step",
        action="store_true",
        help="Print one snapshot envelope at a time, advancing on Enter.",
    )
    args = parser.parse_args(argv)

    clock, adapter, monitor = build_demo_pipeline()

    if args.all:
        envelopes = []
        while True:
            envelopes.append(run_tick(clock, adapter, monitor, config).model_dump(mode="json"))
            if not clock.has_next:
                break
            clock.advance()
        print(json.dumps(envelopes, indent=2))
        return 0

    # --step mode
    while True:
        envelope = run_tick(clock, adapter, monitor, config)
        print(json.dumps(envelope.model_dump(mode="json"), indent=2))
        if not clock.has_next:
            break
        input("Press Enter for next snapshot...")
        clock.advance()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
