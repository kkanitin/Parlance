"""PAR-235: genre conventions in the translate prompt (A) against in the rewrite (B), en→th.

Run from the repository root. Offline; `paired`, `sheet` and `collect` need the run folders
(git-ignored):

    uv run python docs/results/2026-12-24-genre-conventions-trial-th/trial.py paired runs/<id>
    uv run python docs/results/2026-12-24-genre-conventions-trial-th/trial.py sheet \
        --statute runs/<id>-paired --general runs/<id>-paired
    # rank every item in runs/genre-conventions-trial/sheet.html, save ranks.csv
    uv run python docs/results/2026-12-24-genre-conventions-trial-th/trial.py ranks <ranks.csv>
    uv run python docs/results/2026-12-24-genre-conventions-trial-th/trial.py collect
    uv run python docs/results/2026-12-24-genre-conventions-trial-th/trial.py report

`paired` copies a run to `runs/<id>-paired/`, where the baseline's text is B's own draft and
A's text is A+B's own draft (README, "Shared drafts"), and counts how often two drafts from the
same prompt differ. Everything after it reads the paired copy.

`sheet` draws, per genre, a seeded sample of the items where A or B changed the baseline's text,
and writes one offline HTML page with the source and the variants' texts in random order. Texts
that are the same are shown once. The page stays in `runs/` (it holds text); `sheet_key.json`,
next to this script, holds item ids and which letter is which variant.

`ranks` checks a saved ranks file against the key and writes `ranks.json`: per item, each
variant's rank and whether the owner marked its meaning as wrong. No text and no notes.

`collect` copies the runs' text-free files into this folder, under short names, and adds up
each variant's own cost, time and rewrites (`effort.json`).

`report` applies the decision rule (README, "Decision rule") to the committed files, prints the
tables as Markdown and writes `tables.json`.
"""

import argparse
import csv
import html
import io
import json
import random
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from parlance.eval.scoring_cli import read_results
from parlance.pipeline.modes import feature_variant

HERE = Path(__file__).resolve().parent
KEY, RANKS, TABLES = HERE / "sheet_key.json", HERE / "ranks.json", HERE / "tables.json"
READINGS = HERE / "readings.json"  # L1 failures and meaning flags read by hand, by item id
WORK = Path("runs/genre-conventions-trial")
SEED = 20261224
PER_GENRE = 12
LETTERS = "PQRS"
RESAMPLES = 10000

BASE = {
    "statute": "domain,glossary,register,context,memory,stable_prefix,locale_formatting",
    "general": "register,context,stable_prefix,locale_formatting",
}
ADDED = {
    "base": "",
    "A": ",genre_conventions",
    "B": ",naturalize,genre_rewrite",
    "AB": ",genre_conventions,naturalize,genre_rewrite",
}
NAMES = {"base": "baseline", "A": "A, translate prompt", "B": "B, rewrite", "AB": "A+B"}
TRIED = ("A", "B", "AB")

# Decision rule, fixed before the run (README, "Decision rule").
GAIN_ABOVE = 55.0  # the owner's pooled rate against the baseline, ties half


def label(genre: str, variant: str) -> str:
    """The run's label of ``variant``: ``llm[...]``."""
    return feature_variant((BASE[genre] + ADDED[variant]).split(",")).label


# --- shared drafts ------------------------------------------------------------------------

DRAFT_OF = {"base": "B", "A": "AB"}  # whose own draft gives this variant's text


def paired(args: argparse.Namespace) -> None:
    run: Path = args.run
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    genre = {"legislation": "statute", "general_prose": "general"}[manifest["genre"]]
    lines = (run / "results.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    drafts = {
        (row["mode"], row["item_id"]): row["result"]["naturalize"]["draft"]
        for row in rows
        if row["result"] and row["result"].get("naturalize")
    }
    redrafts: dict[str, Any] = {}
    for variant, source in DRAFT_OF.items():
        changed = missing = items = 0
        for row in rows:
            if row["mode"] != label(genre, variant):
                continue
            items += 1
            draft = drafts.get((label(genre, source), row["item_id"]))
            if draft is None:  # no draft to share: the pair keeps two separate drafts
                missing += 1
                continue
            changed += draft != row["hypothesis"]
            row["hypothesis"] = draft
        redrafts[variant] = {"items": items, "drafts_differ": changed, "no_draft": missing}
    out = run.with_name(f"{run.name}-paired")
    out.mkdir(exist_ok=True)
    for name in RUN_FILES:
        shutil.copy(run / name, out / name)
    manifest["run_id"] = f"{manifest.get('run_id') or run.name}-paired"
    _write(out / "manifest.json", manifest)
    _write(out / "redrafts.json", redrafts)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (out / "results.jsonl").write_text(text, encoding="utf-8", newline="\n")
    print(f"{out}: {redrafts}")


# --- the blind sheet ----------------------------------------------------------------------


def _texts(run: Path, genre: str) -> dict[str, dict[str, str]]:
    """Per item: its source and each variant's output."""
    by_label = {label(genre, v): v for v in ADDED}
    items: dict[str, dict[str, str]] = {}
    for row in read_results(run):
        entry = items.setdefault(row.item_id, {"source": row.source})
        if row.mode in by_label and row.hypothesis and row.hypothesis.strip():
            entry[by_label[row.mode]] = row.hypothesis.strip()
    return {i: e for i, e in items.items() if set(ADDED) <= set(e)}


def sheet(args: argparse.Namespace) -> None:
    if KEY.exists() and not args.force:
        sys.exit(f"{KEY} exists; a new draw would replace the graded one (--force)")
    rng = random.Random(SEED)  # noqa: S311 - a seeded sample, not a secret
    drawn: list[tuple[str, str, dict[str, str]]] = []
    pools = {}
    for genre, run in (("statute", args.statute), ("general", args.general)):
        texts = _texts(run, genre)
        pool = sorted(i for i, e in texts.items() if not e["base"] == e["A"] == e["B"])
        pools[genre] = {"items": len(texts), "pool": len(pool), "run": run.name}
        chosen = rng.sample(pool, min(args.count, len(pool)))
        drawn += [(genre, item, texts[item]) for item in chosen]
    rng.shuffle(drawn)
    key, body = [], []
    for number, (genre, item, entry) in enumerate(drawn, 1):
        distinct = list(dict.fromkeys(entry[v] for v in ADDED))
        rng.shuffle(distinct)
        letters = {text: LETTERS[n] for n, text in enumerate(distinct)}
        key.append(
            {
                "number": number,
                "genre": genre,
                "item_id": item,
                "letters": {v: letters[entry[v]] for v in ADDED},
            }
        )
        body.append(_item_html(number, genre, entry["source"], distinct))
    WORK.mkdir(parents=True, exist_ok=True)
    page = (HERE / "sheet_template.html").read_text(encoding="utf-8")
    out = WORK / "sheet.html"
    out.write_text(page.replace("__ITEMS__", "\n".join(body)), encoding="utf-8", newline="\n")
    _write(KEY, {"seed": SEED, "sources": pools, "items": key})
    print(f"{len(key)} items, pools {pools} -> {out.resolve()}")


def _item_html(number: int, genre: str, source: str, texts: Sequence[str]) -> str:
    esc = html.escape
    kind = {"statute": "Legislation", "general": "Encyclopedia article"}[genre]
    cards = []
    for letter, text in zip(LETTERS, texts, strict=False):
        name = f"{number}-{letter}"
        ranks = "".join(
            f'<label><input type="radio" name="{name}" value="{r}"><span>{r}</span></label>'
            for r in range(1, len(texts) + 1)
        )
        cards.append(
            f'<section data-text="{letter}"><p lang="th">{esc(text)}</p><div class="row">'
            f'<fieldset><legend>Rank</legend>{ranks}</fieldset><label class="wrong">'
            f'<input type="checkbox">Wrong meaning</label></div></section>'
        )
    return (
        f'<article data-item="{number}"><h2>{number}. {kind}</h2>'
        f'<details><summary>English source</summary><p lang="en">{esc(source)}</p></details>'
        f'{"".join(cards)}<label class="note">Note (optional)<textarea rows="1"></textarea>'
        "</label></article>"
    )


def ranks(args: argparse.Namespace) -> None:
    """Check the owner's file against the key; write ranks per variant."""
    key = json.loads(KEY.read_text(encoding="utf-8"))
    with args.path.open(encoding="utf-8-sig", newline="") as handle:
        rows = {(int(r["item"]), r["text"]): r for r in csv.DictReader(handle)}
    problems, items = [], []
    for entry in key["items"]:
        shown = sorted(set(entry["letters"].values()))
        given: dict[str, dict[str, Any]] = {}
        for letter in shown:
            row = rows.get((entry["number"], letter))
            if row is None or row["rank"] not in {str(n + 1) for n in range(len(shown))}:
                problems.append(f"item {entry['number']} text {letter}: no rank")
            else:
                given[letter] = {"rank": int(row["rank"]), "wrong": row["wrong_meaning"] == "yes"}
        if len(given) == len(shown):
            chosen = {v: given[letter] for v, letter in entry["letters"].items()}
            items.append(
                {k: entry[k] for k in ("number", "genre", "item_id")}
                | {"rank": {v: c["rank"] for v, c in chosen.items()}}
                | {"wrong_meaning": [v for v, c in chosen.items() if c["wrong"]]}
            )
    if problems:
        sys.exit("\n".join(problems))
    _write(RANKS, {"grader": "owner (self-review)", "items": items})
    print(f"{len(items)} items ranked -> {RANKS}")


# --- the runs' text-free files -------------------------------------------------------------

RUN_FILES = ("manifest.json", "summary.md", "comparisons.json", "speed.json")
SCORE_FILES = ("scorecard.json", "scorecards.jsonl", "redrafts.json")


def _effort(run: Path, genre: str) -> dict[str, dict[str, float]]:
    """Per variant: segments, cost, time and what the rewrite did, from its own calls."""
    by_label = {label(genre, v): v for v in ADDED}
    out: dict[str, dict[str, float]] = {}
    for row in read_results(run):
        if row.result is None:
            continue
        total = out.setdefault(by_label[row.mode], {"segments": 0, "cost_usd": 0, "elapsed_ms": 0})
        total["segments"] += row.result.segments
        total["cost_usd"] += row.result.usage.cost_usd or 0
        total["elapsed_ms"] += row.elapsed_ms or 0
        if (rewrite := row.result.naturalize) is not None:
            for name in ("sent", "rewritten", "accepted", "rejected"):
                total[name] = total.get(name, 0) + getattr(rewrite, name)
            by_meaning = sum(d for r, d in rewrite.rejection_reasons.items() if "meaning" in r)
            total["rejected_by_meaning"] = total.get("rejected_by_meaning", 0) + by_meaning
    return out


def collect(_: argparse.Namespace) -> None:
    key = json.loads(KEY.read_text(encoding="utf-8"))
    for genre, source in key["sources"].items():
        run, out = Path("runs") / source["run"], HERE / genre
        (out / "naturalness").mkdir(parents=True, exist_ok=True)
        for name in (*RUN_FILES, *SCORE_FILES):
            shutil.copy(run / name, out / name)
        _write(out / "effort.json", _effort(run, genre))
        variants = {label(genre, v): v for v in ADDED}
        for path in sorted((run / "naturalness").glob("*.json")):
            report = json.loads(path.read_text(encoding="utf-8"))
            b, a = variants[report["b"]["variant"]], report["a"]["variant"]
            stem = f"{b}-vs-{'native' if a is None else variants[a]}"
            shutil.copy(path, out / "naturalness" / f"{stem}.json")
            shutil.copy(path.with_suffix(".jsonl"), out / "naturalness" / f"{stem}.jsonl")
        print(f"{run} -> {out}")


# --- the report ----------------------------------------------------------------------------


def _write(path: Path, content: Mapping[str, Any]) -> None:
    text = json.dumps(content, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _interval(values: Sequence[float]) -> list[float]:
    """The mean's 95% bootstrap interval over items."""
    data = np.asarray(values, dtype=float)
    rng = np.random.default_rng(SEED)
    means = data[rng.integers(0, len(data), (RESAMPLES, len(data)))].mean(axis=1)
    return [float(x) for x in np.percentile(means, [2.5, 97.5])]


def _mean(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {"items": 0, "mean": None, "interval": None}
    return {"items": len(values), "mean": float(np.mean(values)), "interval": _interval(values)}


def owner_rate(items: Sequence[Mapping[str, Any]], x: str, y: str) -> dict[str, Any]:
    """How often the owner ranked ``x`` above ``y``, a tie counting half, in %."""
    scores = [
        100.0 if i["rank"][x] < i["rank"][y] else 50.0 if i["rank"][x] == i["rank"][y] else 0.0
        for i in items
    ]
    return _mean(scores) | {
        "better": scores.count(100.0),
        "tie": scores.count(50.0),
        "worse": scores.count(0.0),
    }


def _judged(genre: str, stem: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    folder = HERE / genre / "naturalness"
    report = json.loads((folder / f"{stem}.json").read_text(encoding="utf-8"))
    lines = (folder / f"{stem}.jsonl").read_text(encoding="utf-8").splitlines()
    [summary] = report["summaries"]
    return summary, [json.loads(line) for line in lines if line.strip()]


def _score(row: Mapping[str, Any]) -> float | None:
    if not row["judged"]:
        return None
    return float(100 * (row["b_wins"] + 0.5 * row["ties"]) / row["judged"])


def _flagged(row: Mapping[str, Any], side: str) -> bool:
    """The judge said this side changed the meaning, in at least half of its repeats."""
    return bool(row["judged"]) and 2 * row[f"meaning_changed_{side}"] >= row["judged"]


def judge_table(genre: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for variant in TRIED:
        summary, rows = _judged(genre, f"{variant}-vs-base")
        extra = [100.0 * (_flagged(r, "b") - _flagged(r, "a")) for r in rows]
        out[variant] = {
            "win_rate": summary["b_win_rate"],
            "interval": [summary["ci_low"], summary["ci_high"]],
            "p": summary["p_value"],
            "verdict": summary["verdict"],
            "scores": {r["item_id"]: s for r in rows if (s := _score(r)) is not None},
            "meaning_flags": {
                "variant": [r["item_id"] for r in rows if _flagged(r, "b")],
                "baseline": [r["item_id"] for r in rows if _flagged(r, "a")],
                "difference": _mean(extra),
            },
            "cost_usd": summary["cost_usd"],
        }
    return out


def native_table(genre: str) -> dict[str, Any]:
    out = {}
    for variant in ADDED:
        summary, _ = _judged(genre, f"{variant}-vs-native")
        out[variant] = {
            "win_rate": summary["b_win_rate"],
            "interval": [summary["ci_low"], summary["ci_high"]],
            "cost_usd": summary["cost_usd"],
        }
    return out


def _scorecards(genre: str) -> dict[str, dict[str, dict[str, Any]]]:
    path = HERE / genre / "scorecards.jsonl"
    by_label = {label(genre, v): v for v in ADDED}
    out: dict[str, dict[str, dict[str, Any]]] = {v: {} for v in ADDED}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            out[by_label[row["variant"]]][row["item_id"]] = row
    return out


def accuracy_table(genre: str) -> dict[str, Any]:
    cards = _scorecards(genre)
    out: dict[str, Any] = {}
    for variant in ADDED:
        failed = {i for i, r in cards[variant].items() if r["failed_gates"]}
        base_failed = {i for i, r in cards["base"].items() if r["failed_gates"]}
        paired = [
            row["terminology"] - base["terminology"]
            for item, row in cards[variant].items()
            if (base := cards["base"].get(item)) is not None
            and row["terminology"] is not None
            and base["terminology"] is not None
        ]
        known = [r["terminology"] for r in cards[variant].values() if r["terminology"] is not None]
        out[variant] = {
            "items": len(cards[variant]),
            "l1_failed": sorted(failed),
            "l1_new": sorted(failed - base_failed),
            "adherence": float(np.mean(known)) if known else None,
            "adherence_difference": _mean(paired),
        }
    return out


def _agreement(
    items: Sequence[Mapping[str, Any]], judge: Mapping[str, Any], variant: str
) -> dict[str, int]:
    """On the sheet's items that both decided: how often owner and judge chose the same side."""
    counts = {"same": 0, "opposite": 0}
    for item in items:
        score = judge[item["genre"]][variant]["scores"].get(item["item_id"])
        owner = item["rank"]["base"] - item["rank"][variant]
        if score is not None and score != 50 and owner:
            counts["same" if (score > 50) == (owner > 0) else "opposite"] += 1
    return counts


def decide(owner: Mapping[str, Any], judge: Mapping[str, Any], l12: Mapping[str, Any]) -> Any:
    """README, "Decision rule", applied to every variant."""
    readings = json.loads(READINGS.read_text(encoding="utf-8")) if READINGS.exists() else {}
    false_l1 = readings.get("l1_false_positives", {})
    out: dict[str, Any] = {}
    for variant in TRIED:
        verdicts = {g: judge[g][variant]["verdict"] for g in BASE}
        gains = (
            owner["pooled"][variant]["mean"] > GAIN_ABOVE
            and "b" in verdicts.values()
            and "a" not in verdicts.values()
        )
        new_l1 = [
            i for g in BASE for i in l12[g][variant]["l1_new"] if i not in false_l1.get(variant, [])
        ]
        drops = [
            g
            for g in BASE
            if (d := l12[g][variant]["adherence_difference"]["interval"]) and d[1] < 0
        ]
        rises = [
            g for g in BASE if judge[g][variant]["meaning_flags"]["difference"]["interval"][0] > 0
        ]
        out[variant] = {
            "gains": gains,
            "judge_verdicts": verdicts,
            "new_l1_failures": new_l1,
            "l2_drop": drops,
            "meaning_rise": rises,
            "safe": not (new_l1 or drops or rises),
        }
    return out


def report(_: argparse.Namespace) -> None:
    items = json.loads(RANKS.read_text(encoding="utf-8"))["items"]
    pairs = [(x, y) for n, x in enumerate(TRIED) for y in ("base", *TRIED[:n])]
    owner: dict[str, Any] = {"pooled": {}, **{g: {} for g in BASE}}
    for x, y in pairs:
        name = x if y == "base" else f"{x}-vs-{y}"
        owner["pooled"][name] = owner_rate(items, x, y)
        for genre in BASE:
            owner[genre][name] = owner_rate([i for i in items if i["genre"] == genre], x, y)
    judge = {g: judge_table(g) for g in BASE}
    l12 = {g: accuracy_table(g) for g in BASE}
    between = {}
    for x, y in pairs:
        if y != "base":
            differences = [
                s - judge[g][y]["scores"][i]
                for g in BASE
                for i, s in judge[g][x]["scores"].items()
                if i in judge[g][y]["scores"]
            ]
            between[f"{x}-vs-{y}"] = _mean(differences)
    letters = {i["item_id"]: i["letters"] for i in json.loads(KEY.read_text("utf-8"))["items"]}
    unchanged = {
        g: sum(
            letters[i["item_id"]]["B"] == letters[i["item_id"]]["base"]
            for i in items
            if i["genre"] == g
        )
        for g in BASE
    }
    tables = {
        "owner": owner,
        "sheet_items_b_left_unchanged": unchanged,
        "owner_judge_agreement": {v: _agreement(items, judge, v) for v in TRIED},
        "owner_wrong_meaning": {
            v: [i["item_id"] for i in items if v in i["wrong_meaning"]] for v in ADDED
        },
        "judge": judge,
        "judge_between": between,
        "native": {g: native_table(g) for g in BASE},
        "accuracy": l12,
        "effort": {
            g: json.loads((HERE / g / "effort.json").read_text(encoding="utf-8")) for g in BASE
        },
        "decision": decide(owner, judge, l12),
    }
    _write(TABLES, tables)
    _print(tables)


def _range(entry: Mapping[str, Any], key: str = "mean") -> str:
    if entry[key] is None:
        return "–"
    low, high = entry["interval"]
    return f"{entry[key]:.1f} [{low:.1f}, {high:.1f}]"


def _print(tables: Mapping[str, Any]) -> None:
    print(
        "| Comparison | Pooled | Statute | General | Better / tie / worse |\n|---|---|---|---|---|"
    )
    for name, pooled in tables["owner"]["pooled"].items():
        cells = [_range(pooled), *(_range(tables["owner"][g][name]) for g in BASE)]
        counts = f"{pooled['better']} / {pooled['tie']} / {pooled['worse']}"
        print(f"| {name} | {' | '.join(cells)} | {counts} |")
    print("\n| Genre | Variant | Judge vs baseline | p | vs native | Meaning flags | L1 | L2 |")
    print("|---|---|---|---|---|---|---|---|")
    for genre in BASE:
        for variant in ADDED:
            accuracy = tables["accuracy"][genre][variant]
            native = _range(tables["native"][genre][variant], "win_rate")
            adherence = accuracy["adherence"]
            judged = tables["judge"][genre].get(variant)
            row = ["–", "–", native, "–"]
            if judged:
                flags = judged["meaning_flags"]
                row = [
                    _range(judged, "win_rate"),
                    f"{judged['p']:.3f}",
                    native,
                    f"{len(flags['variant'])} (baseline {len(flags['baseline'])})",
                ]
            row += [
                str(len(accuracy["l1_failed"])),
                "–" if adherence is None else f"{adherence:.1f}",
            ]
            print(f"| {genre} | {NAMES[variant]} | {' | '.join(row)} |")
    print("\n| Genre | Variant | USD / 1,000 segments | ms / segment | Rewritten | Kept |")
    print("|---|---|---|---|---|---|")
    for genre in BASE:
        for variant, total in tables["effort"][genre].items():
            count = total["segments"]
            cost, time = 1000 * total["cost_usd"] / count, total["elapsed_ms"] / count
            row = [f"{cost:.2f}", f"{time:,.0f}", "–", "–"]
            if "sent" in total:
                row[2:] = [f"{total['rewritten']} of {total['sent']}", str(total["accepted"])]
            print(f"| {genre} | {NAMES[variant]} | {' | '.join(row)} |")
    print("\nOwner and judge, same sheet items:", json.dumps(tables["owner_judge_agreement"]))
    print("Sheet items B left unchanged:", json.dumps(tables["sheet_items_b_left_unchanged"]))
    print("\nJudge, variant against variant:", json.dumps(tables["judge_between"], indent=2))
    print("\nDecision:", json.dumps(tables["decision"], indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(required=True)
    pair = commands.add_parser("paired", help="copy a run with shared drafts")
    pair.add_argument("run", type=Path)
    pair.set_defaults(func=paired)
    draw = commands.add_parser("sheet", help="draw the items and write the blind sheet")
    draw.add_argument("--statute", type=Path, required=True)
    draw.add_argument("--general", type=Path, required=True)
    draw.add_argument("--count", type=int, default=PER_GENRE)
    draw.add_argument("--force", action="store_true")
    draw.set_defaults(func=sheet)
    read = commands.add_parser("ranks", help="check the owner's ranks file")
    read.add_argument("path", type=Path)
    read.set_defaults(func=ranks)
    commands.add_parser("collect", help="copy the text-free files").set_defaults(func=collect)
    commands.add_parser("report", help="tables and the decision").set_defaults(func=report)
    if isinstance(sys.stdout, io.TextIOWrapper):  # Thai on a Windows console
        sys.stdout.reconfigure(encoding="utf-8")
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
