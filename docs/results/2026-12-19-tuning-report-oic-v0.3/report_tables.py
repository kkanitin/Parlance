"""PAR-213: baselines against tuned Parlance on one scorer (scoring method version 3).

Each system is one or more scored runs of one variant. For each run there are two folders:
the committed one, scored when the run was made, and a copy re-scored on version 3 with
`eval-score --no-critic` (no model call). The layers are put together as PAR-212's
`compare_held_out.py` does:

- L1 gates, L2 terminology and COMET come from the re-scored copy. Each re-scored row
  must carry the committed row's metric: `eval-score` falls back to chrF without the
  `comet` extra, or on an item where COMET fails.
- MQM and its error counts come from the committed scorecard. The PAR-224 and PAR-225
  fixes did not touch the critic.
- Each item's overall is the committed overall shifted by the change in its item-level
  layers:

      overall_new = overall_old + linear(new layers) - linear(old layers)

  When the committed item failed a gate, its overall was capped and cannot be shifted;
  the new overall is then linear(new layers). Either way it is capped when a gate still
  fails, as the scorer caps the item. The scorer's overall is a word-weighted mean over
  scoring units, so the shift misses a change inside one unit that leaves the item's
  layers as they were. PAR-212 reports one such case: version 3 lowers held-out th->en
  overall by about 1.2.

Per system and direction, the script reports:

- L1 failed items, per run;
- adherence and consistency, from the re-scored `scorecard.json` summary;
- COMET;
- MQM major and minor errors per 500 English-side words;
- overall.

A system with several runs gives each figure per run and averages items over runs for
the paired comparison.

`--compare A:B` gives A - B per direction for overall, MQM and COMET. It is a paired
percentile bootstrap over the items both systems translated: 10,000 resamples, seed
20261206.

Usage:
    python report_tables.py OUT.json \
        --system NAME=COMMITTED_DIR::RESCORED_DIR::VARIANT [--system ...] \
        [--compare A:B ...]
A NAME given more than once adds a run to that system.
"""

import argparse
import json
import random
import statistics
import sys
from pathlib import Path
from typing import Any

WEIGHTS = {"mqm": 0.5, "terminology": 0.3, "metric": 0.2}
RESAMPLES = 10_000
SEED = 20261206
PAIRS = ("en->th", "th->en")


def load(folder: Path, variant: str) -> dict[str, dict[str, Any]]:
    path = folder / "scorecards.jsonl"
    with path.open(encoding="utf-8") as handle:
        found = [json.loads(line) for line in handle if line.strip()]
    chosen = {r["item_id"]: r for r in found if r["variant"] == variant and r["scored"]}
    if not chosen:
        sys.exit(f"no scored rows for {variant!r} in {path}")
    return chosen


def config(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "scorecard.json").read_text(encoding="utf-8"))


def linear(row: dict[str, Any]) -> float:
    present = {k: row[k] for k in WEIGHTS if row[k] is not None}
    return sum(WEIGHTS[k] * v for k, v in present.items()) / sum(WEIGHTS[k] for k in present)


def merged(old: Path, new: Path, variant: str) -> dict[str, dict[str, Any]]:
    """Rows on version 3: new L1/L2/COMET, old MQM, overall shifted (compare_held_out.py)."""
    if config(new).get("scoring_method_version") != 3:
        sys.exit(f"{new} is not scored on scoring method version 3")
    cap = config(old)["critical_cap"]
    before, after = load(old, variant), load(new, variant)
    out: dict[str, dict[str, Any]] = {}
    for item_id, o in before.items():
        if item_id not in after:
            sys.exit(f"{item_id} {variant} is not scored in {new}")
        n = dict(after[item_id])
        if n["metric_name"] != o["metric_name"]:
            sys.exit(
                f"{item_id} {variant}: {new} has metric {n['metric_name']!r}, the committed "
                f"run {o['metric_name']!r}; re-score with `uv run --extra comet`"
            )
        for key in ("mqm", "mqm_errors"):
            n[key] = o[key]
        # A committed overall that a gate capped has nothing to shift from.
        overall = linear(n) if o["failed_gates"] else o["overall"] + linear(n) - linear(o)
        n["overall"] = min(overall, cap) if n["failed_gates"] else overall
        out[item_id] = n
    return out


def summary(folder: Path, variant: str, pair: str) -> dict[str, Any]:
    for s in config(folder)["summary"]:
        if s["variant"] == variant and s["pair"] == pair:
            return dict(s)
    sys.exit(f"no summary for {variant} {pair} in {folder}")


def per_500(rows: list[dict[str, Any]], severity: str) -> float:
    words = sum(r["english_words"] for r in rows)
    return sum(r["mqm_errors"][severity] for r in rows) * 500 / words


def mean(rows: list[dict[str, Any]], key: str) -> float:
    return statistics.mean(r[key] for r in rows if r[key] is not None)


def run_figures(run: dict[str, Any], pair: str) -> dict[str, Any]:
    rows = [r for r in run["rows"].values() if r["pair"] == pair]
    rescored = summary(run["rescored"], run["variant"], pair)
    return {
        "items": len(rows),
        "l1_failed_items": sum(1 for r in rows if r["failed_gates"]),
        "terminology_adherence": rescored["terminology_adherence"],
        "terminology_consistency": rescored["terminology_consistency"],
        "metric": mean(rows, "metric"),
        "mqm": mean(rows, "mqm"),
        "mqm_major_per_500_words": per_500(rows, "major"),
        "mqm_minor_per_500_words": per_500(rows, "minor"),
        "mqm_critical_items": sum(1 for r in rows if r["mqm_errors"].get("critical", 0) >= 0.5),
        "overall": mean(rows, "overall"),
    }


def item_means(runs: list[dict[str, Any]], pair: str) -> dict[str, dict[str, float]]:
    """Per item, each compared layer averaged over the system's runs."""
    out: dict[str, dict[str, float]] = {}
    for item_id, first in runs[0]["rows"].items():
        if first["pair"] != pair:
            continue
        group = [run["rows"][item_id] for run in runs]
        out[item_id] = {
            key: statistics.mean(r[key] for r in group)
            for key in ("overall", "mqm", "metric")
            if all(r[key] is not None for r in group)
        }
    return out


def paired(a: dict[str, dict[str, float]], b: dict[str, dict[str, float]], key: str) -> Any:
    shared = sorted(i for i in a.keys() & b.keys() if key in a[i] and key in b[i])
    diffs = [a[i][key] - b[i][key] for i in shared]
    rng = random.Random(SEED)  # noqa: S311 - a seeded bootstrap, not cryptography
    draws = sorted(statistics.mean(rng.choices(diffs, k=len(diffs))) for _ in range(RESAMPLES))
    low, high = draws[int(0.025 * RESAMPLES)], draws[int(0.975 * RESAMPLES) - 1]
    return {
        "items": len(shared),
        "difference": statistics.mean(diffs),
        "interval": [low, high],
        "excludes_zero": low > 0 or high < 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--system", action="append", required=True)
    parser.add_argument("--compare", action="append", default=[])
    args = parser.parse_args()
    systems: dict[str, list[dict[str, Any]]] = {}
    for spec in args.system:
        name, _, rest = spec.partition("=")
        old, new, variant = rest.split("::")
        systems.setdefault(name, []).append(
            {
                "committed": Path(old).as_posix(),
                "rescored": Path(new),
                "variant": variant,
                "rows": merged(Path(old), Path(new), variant),
            }
        )
    result: dict[str, Any] = {"scoring_method_version": 3, "systems": {}, "comparisons": {}}
    for name, runs in systems.items():
        result["systems"][name] = {
            "variant": runs[0]["variant"],
            "runs": [run["committed"] for run in runs],
            "by_pair": {pair: [run_figures(run, pair) for run in runs] for pair in PAIRS},
        }
    for spec in args.compare:
        a, b = spec.split(":")
        result["comparisons"][spec] = {
            pair: {
                key: paired(item_means(systems[a], pair), item_means(systems[b], pair), key)
                for key in ("overall", "mqm", "metric")
            }
            for pair in PAIRS
        }
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, system in result["systems"].items():
        for pair, figures in system["by_pair"].items():
            cells = " / ".join(
                f"L1 {f['l1_failed_items']} adh {f['terminology_adherence']:.1f} "
                f"cons {f['terminology_consistency']:.1f} COMET {f['metric']:.1f} "
                f"maj {f['mqm_major_per_500_words']:.2f} min {f['mqm_minor_per_500_words']:.2f} "
                f"crit {f['mqm_critical_items']} overall {f['overall']:.1f}"
                for f in figures
            )
            print(f"{name:14} {pair}  {cells}")
    for spec, by_pair in result["comparisons"].items():
        for pair, by_key in by_pair.items():
            cells = "  ".join(
                f"{key} {v['difference']:+.2f} [{v['interval'][0]:+.2f}, {v['interval'][1]:+.2f}]"
                for key, v in by_key.items()
            )
            print(f"{spec:22} {pair}  {cells}")


if __name__ == "__main__":
    main()
