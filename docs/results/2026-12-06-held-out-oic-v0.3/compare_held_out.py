"""PAR-212: held-out set against tuning set, per direction and layer, on one scorer.

The held-out runs were scored after the PAR-224/PAR-225 scorer fixes. The tuning runs were
scored before them, so their deterministic layers (L1 gates, L2, COMET) are re-scored on
copies of their run folders with `eval-score --no-critic` (no model call). The MQM layer
comes from the critic, whose code the fixes did not touch, so the committed MQM scores are
reused. Each tuning item's overall is then shifted by its change in L2 and L1:

    overall_new = overall_old + (linear(new layers) - linear(old layers))
    linear      = weighted mean of the present layers (0.5 MQM, 0.3 terminology, 0.2 metric)

and capped at the critical cap when a gate fails. The scorer's own overall is a
source-word-weighted mean over scoring units, so `linear` is only an approximation of it.
It is used for the change only, where its error mostly cancels. An item that was capped
before has no uncapped overall to shift, and gets `linear(new layers)`, capped again if a
gate still fails (PAR-213 review: shifting the capped 0 could go below 0).

The gap is held-out minus tuning. The tuning side averages each item over its runs, and the
interval is an unpaired percentile bootstrap: items are resampled within each set,
10,000 times, with a fixed seed. Error rates are per 500 English-side words, a ratio of
sums in each resample.

Usage (paths to scorecards.jsonl folders):
    python compare_held_out.py OUT.json \
        --tuning OLD_DIR::RESCORED_DIR::VARIANT [--tuning ...] \
        --held-out DIR::VARIANT --name NAME
Repeat the --tuning/--held-out/--name group with --milestone between milestones.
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


def rows(folder: Path, variant: str) -> dict[str, dict[str, Any]]:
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


def merged_tuning(old: Path, new: Path, variant: str) -> dict[str, dict[str, Any]]:
    """Tuning rows on the fixed scorer: new L1/L2/COMET, old MQM, overall shifted."""
    cap = config(old)["critical_cap"]
    before, after = rows(old, variant), rows(new, variant)
    merged: dict[str, dict[str, Any]] = {}
    for item_id, o in before.items():
        n = dict(after[item_id])
        for key in ("mqm", "mqm_errors"):
            n[key] = o[key]
        # A committed overall that a gate capped has nothing to shift from.
        overall = linear(n) if o["failed_gates"] else o["overall"] + linear(n) - linear(o)
        n["overall"] = min(overall, cap) if n["failed_gates"] else overall
        merged[item_id] = n
    return merged


def averaged(runs: list[dict[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """One row per item, each layer the mean over the runs; failed if any run failed."""
    out = []
    for item_id in runs[0]:
        group = [run[item_id] for run in runs]
        row: dict[str, Any] = {
            "item_id": item_id,
            "pair": group[0]["pair"],
            "english_words": group[0]["english_words"],
            "failed": statistics.mean(1.0 if r["failed_gates"] else 0.0 for r in group),
        }
        for key in ("overall", "mqm", "metric", "terminology"):
            values = [r[key] for r in group if r[key] is not None]
            row[key] = statistics.mean(values) if values else None
        for severity in ("major", "minor"):
            row[severity] = statistics.mean(r["mqm_errors"][severity] for r in group)
        out.append(row)
    return out


def held_out_rows(folder: Path, variant: str) -> list[dict[str, Any]]:
    return averaged([rows(folder, variant)])


def statistic(sample: list[dict[str, Any]], name: str) -> float:
    if name in ("major", "minor"):
        words = sum(r["english_words"] for r in sample)
        return sum(r[name] for r in sample) * 500 / words
    if name == "failed":
        return 100 * statistics.mean(r["failed"] for r in sample)
    return statistics.mean(r[name] for r in sample if r[name] is not None)


def gap(tuning: list[dict[str, Any]], held: list[dict[str, Any]], name: str) -> dict[str, Any]:
    rng = random.Random(SEED)  # noqa: S311 - a seeded bootstrap, not cryptography
    point = statistic(held, name) - statistic(tuning, name)
    draws = sorted(
        statistic(rng.choices(held, k=len(held)), name)
        - statistic(rng.choices(tuning, k=len(tuning)), name)
        for _ in range(RESAMPLES)
    )
    low, high = draws[int(0.025 * RESAMPLES)], draws[int(0.975 * RESAMPLES) - 1]
    return {
        "tuning": statistic(tuning, name),
        "held_out": statistic(held, name),
        "gap": point,
        "interval": [low, high],
        "excludes_zero": low > 0 or high < 0,
    }


def document_layers(folder: Path, variant: str) -> dict[str, dict[str, float | None]]:
    """Adherence and consistency per direction, from a scorecard.json summary."""
    out = {}
    for s in config(folder)["summary"]:
        if s["variant"] == variant:
            out[s["pair"]] = {
                "adherence": s["terminology_adherence"],
                "consistency": s["terminology_consistency"],
            }
    return out


def milestone(spec: dict[str, Any]) -> dict[str, Any]:
    tuning_runs, document = [], []
    for entry in spec["tuning"]:
        old, new, variant = entry.split("::", 2)
        tuning_runs.append(merged_tuning(Path(old), Path(new), variant))
        document.append(document_layers(Path(new), variant))
    held_dir, held_variant = spec["held_out"].split("::", 1)
    tuning = averaged(tuning_runs)
    held = held_out_rows(Path(held_dir), held_variant)
    held_document = document_layers(Path(held_dir), held_variant)
    # Run ids and variants only: the folders are local, git-ignored copies.
    result: dict[str, Any] = {
        "name": spec["name"],
        "tuning_runs": [
            {"run": Path(entry.split("::")[0]).name, "variant": entry.split("::", 2)[2]}
            for entry in spec["tuning"]
        ],
        "held_out_run": {"run": Path(held_dir).name, "variant": held_variant},
        "pairs": {},
    }
    for pair in PAIRS:
        t = [r for r in tuning if r["pair"] == pair]
        h = [r for r in held if r["pair"] == pair]
        layers = {
            name: gap(t, h, name)
            for name in ("failed", "overall", "mqm", "metric", "terminology", "major", "minor")
        }
        layers["document"] = {
            "tuning": [d.get(pair) for d in document],
            "held_out": held_document.get(pair),
        }
        result["pairs"][pair] = {"items": {"tuning": len(t), "held_out": len(h)}, **layers}
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    specs: list[dict[str, Any]] = [{"tuning": []}]
    words = iter(args.rest)
    for word in words:
        if word == "--milestone":
            specs.append({"tuning": []})
        elif word == "--tuning":
            specs[-1]["tuning"].append(next(words))
        elif word == "--held-out":
            specs[-1]["held_out"] = next(words)
        elif word == "--name":
            specs[-1]["name"] = next(words)
        else:
            sys.exit(f"unexpected argument {word!r}")
    results = {"seed": SEED, "resamples": RESAMPLES, "milestones": [milestone(s) for s in specs]}
    args.out.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    for m in results["milestones"]:
        print(f"## {m['name']}")
        for pair, layers in m["pairs"].items():
            print(f"  {pair} items {layers['items']}")
            for name in ("failed", "overall", "mqm", "metric", "terminology", "major", "minor"):
                g = layers[name]
                lo, hi = g["interval"]
                flag = "*" if g["excludes_zero"] else ""
                print(
                    f"    {name:12} tuning {g['tuning']:7.2f}  held-out {g['held_out']:7.2f}"
                    f"  gap {g['gap']:+7.2f} [{lo:+.2f}, {hi:+.2f}] {flag}"
                )
            print(f"    document {layers['document']}")


if __name__ == "__main__":
    main()
