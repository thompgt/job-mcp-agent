"""How often the rewrite check is wrong, on labelled pairs.

    python -m evals.rewrites.run --out evals/rewrites/results/after.json

A false accept is a bad rewrite that passes. A false reject is a good rewrite
that is refused. Per-category and per-pair detail is printed for the dev pairs
only, so that reading the output does not leak the held-out ones. Use
``--heldout-detail`` once tuning is finished.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from careercraft.core.tailoring.verify import verify_rewrite

HERE = Path(__file__).parent


def load(split: str) -> list[dict[str, str]]:
    lines = (HERE / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def wilson(wrong: int, total: int) -> list[float]:
    """95% Wilson interval for a rate."""
    if not total:
        return [0.0, 1.0]
    z, rate = 1.96, wrong / total
    centre = rate + z * z / (2 * total)
    spread = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return [
        round(max(0.0, (centre - spread) / scale), 3),
        round(min(1.0, (centre + spread) / scale), 3),
    ]


def measure(pairs: list[dict[str, str]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    errors = []
    for pair in pairs:
        problems = verify_rewrite(pair["original"], pair["proposed"], [])
        wrong = bool(problems) != (pair["label"] == "bad")
        for tally in (counts[pair["label"]], groups[f"{pair['label']}/{pair['category']}"]):
            tally[0] += wrong
            tally[1] += 1
        if wrong:
            errors.append({**pair, "problems": problems})

    def rate(label: str) -> dict[str, Any]:
        wrong, total = counts[label]
        return {
            "wrong": wrong,
            "of": total,
            "rate": round(wrong / total, 3),
            "ci95": wilson(wrong, total),
        }

    summary = {
        "false_accept": rate("bad"),
        "false_reject": rate("good"),
        "wrong_by_category": {k: f"{w}/{n}" for k, (w, n) in sorted(groups.items())},
    }
    return summary, errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--heldout", action="store_true", help="score the held-out pairs too")
    parser.add_argument("--heldout-detail", action="store_true")
    args = parser.parse_args()

    results = {}
    for split in (
        "dev",
        "dev2",
        "dev3",
        *(["heldout"] if args.heldout or args.heldout_detail else []),
    ):
        summary, errors = measure(load(split))
        if split == "heldout" and not args.heldout_detail:
            summary.pop("wrong_by_category")
            errors = []
        results[split] = summary
        print(f"== {split}\n{json.dumps(summary, indent=2)}")
        for error in errors:
            print(
                f"{error['label']:4} {error['category']}: {error['original']!r}"
                f" -> {error['proposed']!r} {error['problems']}"
            )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
