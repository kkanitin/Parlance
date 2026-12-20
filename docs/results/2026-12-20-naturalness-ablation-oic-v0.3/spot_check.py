"""PAR-221: a blind spot check of the naturalness judge's preference, by a person.

Run from the repository root, with the run folder (git-ignored) present:

    uv run python docs/results/2026-12-20-naturalness-ablation-oic-v0.3/spot_check.py \
        sample runs/<id> --variant-a <A> --variant-b <B> --per-direction 10
    # grade runs/<id>/naturalness-spot-check-sheet.csv: column `choice` = 1, 2 or tie
    uv run python docs/results/2026-12-20-naturalness-ablation-oic-v0.3/spot_check.py \
        report runs/<id> --grader 'en->th=<name>' --grader 'th->en=<name>'

`sample` draws, per direction, a seeded sample of the items the judge compared (both texts
present and different) from the judge's per-item rows for B against A
(`naturalness/<B>__vs__<run>-<A>.jsonl`). It writes:

- the sheet, with text, into the run folder (never committed): per row a sheet number,
  the direction, the source and the two texts in a seeded order, and blank `choice` and
  `note` columns;
- `spot_check_key.json` next to this script: per sheet number the item id, which text is
  B, and the judge's counts. Ids and numbers only.

The committed key was drawn before `sample` dropped pairs of identical texts (the judge
counts those as judged ties without a call), from a pool of 50 per direction that held 6
of them; none was drawn. With the smaller pool, the same seed now draws a different sheet,
so do not re-run `sample` on that run: the committed key is the graded one.

`report` reads the graded sheet and writes `spot_check.json` next to this script: each
choice as A, B or tie (no text, no note), and per direction the agreement with the judge.
The judge prefers B when its score (B's share of its repeats, a tie counting half) is
above 0.5, A when below, and neither at 0.5.
"""

import argparse
import csv
import json
import random
import sys
from pathlib import Path

from parlance.eval.experiments import recorded_run_id
from parlance.eval.naturalness import FOLDER_NAME, ItemNaturalness, SideSpec, report_name
from parlance.eval.runner import ItemResult
from parlance.eval.scoring_cli import read_manifest, read_results

HERE = Path(__file__).resolve().parent
KEY = HERE / "spot_check_key.json"
OUT = HERE / "spot_check.json"
SHEET_NAME = "naturalness-spot-check-sheet.csv"
SEED = 20261220
CHOICES = {"1", "2", "tie"}


def _rows(run: Path, variant_a: str, variant_b: str) -> list[ItemNaturalness]:
    side_a = SideSpec(run_id=recorded_run_id(run, read_manifest(run)), variant=variant_a)
    path = run / FOLDER_NAME / f"{report_name(variant_b, side_a, 'kept')}.jsonl"
    if not path.is_file():
        sys.exit(f"no judge rows for B={variant_b!r} against A={variant_a!r}: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ItemNaturalness.model_validate_json(line) for line in lines if line.strip()]


def _judge_prefers(row: dict[str, int]) -> str:
    score = (row["b_wins"] + 0.5 * row["ties"]) / row["judged"]
    return "B" if score > 0.5 else "A" if score < 0.5 else "tie"


def _differ(
    texts: dict[tuple[str, str], ItemResult], item_id: str, variant_a: str, variant_b: str
) -> bool:
    """Both texts present and different, the rule of `naturalness.needs_judging`.

    The judge counts identical texts as tied in every repeat without a call, so `judged`
    alone would put pairs of identical texts on the sheet.
    """
    a, b = (texts.get((item_id, v)) for v in (variant_a, variant_b))
    text_a = ((a.hypothesis if a else None) or "").strip()
    text_b = ((b.hypothesis if b else None) or "").strip()
    return bool(text_a and text_b) and text_a != text_b


def sample(args: argparse.Namespace) -> None:
    if KEY.exists() and not args.force:
        sys.exit(f"{KEY} exists; a new sample would replace the graded one (--force)")
    run: Path = args.run
    results = read_results(run)
    texts = {(r.item_id, r.mode): r for r in results}
    judged = [
        r
        for r in _rows(run, args.variant_a, args.variant_b)
        if r.judged and _differ(texts, r.item_id, args.variant_a, args.variant_b)
    ]
    rng = random.Random(args.seed)  # noqa: S311 - a seeded sample, not a secret
    chosen: list[ItemNaturalness] = []
    for pair in sorted({r.pair for r in judged}):
        pool = sorted((r for r in judged if r.pair == pair), key=lambda r: r.item_id)
        chosen += sorted(
            rng.sample(pool, min(args.per_direction, len(pool))), key=lambda r: r.item_id
        )
    key, sheet = [], []
    for number, row in enumerate(chosen, start=1):
        a, b = texts[(row.item_id, args.variant_a)], texts[(row.item_id, args.variant_b)]
        b_first = rng.random() < 0.5
        first, second = (b, a) if b_first else (a, b)
        sheet.append(
            {
                "number": number,
                "pair": row.pair,
                "source": a.source,
                "text_1": first.hypothesis,
                "text_2": second.hypothesis,
                "choice": "",
                "note": "",
            }
        )
        key.append(
            {
                "number": number,
                "item_id": row.item_id,
                "pair": row.pair,
                "b_is": "text_1" if b_first else "text_2",
                "judge": {k: getattr(row, k) for k in ("judged", "b_wins", "a_wins", "ties")},
            }
        )
    with (run / SHEET_NAME).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(sheet[0]))
        writer.writeheader()
        writer.writerows(sheet)
    KEY.write_text(
        json.dumps(
            {
                "run": run.name,
                "variant_a": args.variant_a,
                "variant_b": args.variant_b,
                "seed": args.seed,
                "per_direction": args.per_direction,
                "pool": {
                    p: sum(r.pair == p for r in judged) for p in sorted({r.pair for r in judged})
                },
                "items": key,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {run / SHEET_NAME} ({len(sheet)} rows) and {KEY}")


def report(args: argparse.Namespace) -> None:
    key = json.loads(KEY.read_text(encoding="utf-8"))
    graders = dict(g.split("=", 1) for g in args.grader)
    with (args.run / SHEET_NAME).open(encoding="utf-8-sig", newline="") as handle:
        graded = {int(r["number"]): r["choice"].strip().lower() for r in csv.DictReader(handle)}
    items, summary = [], {}
    for entry in key["items"]:
        choice = graded.get(entry["number"], "")
        if choice not in CHOICES:
            sys.exit(f"sheet row {entry['number']}: choice {choice!r} is not 1, 2 or tie")
        b_chosen = f"text_{choice}" == entry["b_is"]
        reviewer = "tie" if choice == "tie" else "B" if b_chosen else "A"
        items.append(
            {
                "number": entry["number"],
                "item_id": entry["item_id"],
                "pair": entry["pair"],
                "reviewer": reviewer,
                "judge": _judge_prefers(entry["judge"]),
            }
        )
    for pair in sorted({i["pair"] for i in items}):
        rows = [i for i in items if i["pair"] == pair]
        both = [i for i in rows if i["reviewer"] != "tie" and i["judge"] != "tie"]
        summary[pair] = {
            "grader": graders.get(pair),
            "items": len(rows),
            "agree": sum(i["reviewer"] == i["judge"] for i in rows),
            "both_decided": len(both),
            "agree_both_decided": sum(i["reviewer"] == i["judge"] for i in both),
            "reviewer_b_rate": 100
            * sum(1 if i["reviewer"] == "B" else 0.5 if i["reviewer"] == "tie" else 0 for i in rows)
            / len(rows),
            "judge_b_rate": 100
            * sum(
                (e["judge"]["b_wins"] + 0.5 * e["judge"]["ties"]) / e["judge"]["judged"]
                for e in key["items"]
                if e["pair"] == pair
            )
            / len(rows),
            "reviewer": {c: sum(i["reviewer"] == c for i in rows) for c in ("B", "A", "tie")},
            "judge": {c: sum(i["judge"] == c for i in rows) for c in ("B", "A", "tie")},
        }
    OUT.write_text(
        json.dumps({"summary": summary, "items": items}, indent=2) + "\n", encoding="utf-8"
    )
    for pair, s in summary.items():
        print(
            f"{pair} ({s['grader']}): agree {s['agree']}/{s['items']}; both decided "
            f"{s['agree_both_decided']}/{s['both_decided']}; B rate reviewer "
            f"{s['reviewer_b_rate']:.1f} vs judge {s['judge_b_rate']:.1f}"
        )
    print(f"Wrote {OUT}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("sample")
    p.add_argument("run", type=Path)
    p.add_argument("--variant-a", required=True)
    p.add_argument("--variant-b", required=True)
    p.add_argument("--per-direction", type=int, default=10)
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=sample)
    r = sub.add_parser("report")
    r.add_argument("run", type=Path)
    r.add_argument("--grader", action="append", default=[], help="'<pair>=<name>'")
    r.set_defaults(func=report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
