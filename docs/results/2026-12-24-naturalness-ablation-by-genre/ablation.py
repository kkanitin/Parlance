"""PAR-239: the naturalize steps on Thai by genre, and the go/no-go (README, "Decision rule").

Run from the repository root. Offline; everything but `report` needs the run folders
(git-ignored). HERE is this folder:

    uv run python HERE/ablation.py extra                 # 50 unseen statute items for the sheet
    uv run python HERE/ablation.py steps runs/<id>       # -> runs/<id>-steps
    uv run python HERE/ablation.py sheet --statute runs/<id> --extra runs/<id> --general runs/<id>
    uv run python HERE/ablation.py ranks <ranks.csv>
    uv run python HERE/ablation.py shipped runs/<id>     # formatting, no rewrite -> <id>-shipped
    uv run python HERE/ablation.py shipped runs/<id> --collect            # once it is scored
    uv run python HERE/ablation.py collect <name> runs/<id>   # name: statute, general, extra, ...
    uv run python HERE/ablation.py report

A run translates four variants from one shared draft (`eval --share-answers`). `steps` turns it
into the five steps, each a variant with a short name: the first four take the text as it is
without the meaning check (`NaturalizeReport.unchecked`), the last one the pipeline's output.
"""

import argparse
import csv
import importlib.util
import io
import json
import random
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from parlance.corpus.split import held_out_pool
from parlance.eval.dataset import load_dataset
from parlance.eval.report import write_run
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import run_glossary
from parlance.eval.scoring_cli import read_manifest, read_results, run_items
from parlance.glossary.term_checker import check_terms
from parlance.models import GlossaryTerm, Usage
from parlance.pipeline.factory import build_glossary
from parlance.pipeline.locale_formatting import format_text
from parlance.pipeline.modes import feature_variant
from parlance.profiles import get_profile
from parlance.profiles.translationese import pack_for

HERE = Path(__file__).resolve().parent
TRIAL = HERE.parent / "2026-12-24-genre-conventions-trial-th"
_spec = importlib.util.spec_from_file_location("trial", TRIAL / "trial.py")
assert _spec is not None  # noqa: S101 - a committed file
assert _spec.loader is not None  # noqa: S101
trial = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trial)  # PAR-235's statistics: owner_rate, _mean, _write

KEY, RANKS, TABLES = HERE / "sheet_key.json", HERE / "ranks.json", HERE / "tables.json"
READINGS, EXTRA_IDS = HERE / "readings.json", HERE / "extra_items.json"
WORK = Path("runs/naturalness-ablation-by-genre")
EXTRA_SET = WORK / "extra.jsonl"
V03 = Path("data/public/v0.3")
SEED = 20261225
PER_GENRE = 15
LETTERS = "PQR"

STATUTE = "domain,glossary,register,context,memory,stable_prefix"
BASE = {"statute": STATUTE, "extra": STATUTE, "general": "register,context,stable_prefix"}
BASE |= {"ja": STATUTE, "vi": STATUTE}
GENRE_KEY = {"statute": "legislation", "extra": "legislation", "general": "general_prose"}
# Step -> (features added to the base, the text is the pipeline's output with the check)
STEPS = {
    "base": ("", False),
    "rewrite": (",naturalize", False),
    "genre": (",naturalize,genre_rewrite", False),
    "format": (",naturalize,genre_rewrite,locale_formatting", False),
    "check": (",naturalize,genre_rewrite,locale_formatting", True),
}
GENERALITY_STEPS = {"base": ("", False), "check": (",naturalize", True)}
STEP_NAMES = {
    "base": "Baseline",
    "rewrite": "+ rewrite, no language data",
    "genre": "+ Thai genre data",
    "format": "+ locale formatting",
    "check": "+ meaning check (final)",
    "shipped": "Baseline + locale formatting (on by default)",
}
THAI = ("statute", "general")
SHOWN = ("base", "plain", "final")  # the owner's sheet

# Decision rule, fixed before the run (README, "Decision rule").
GENRE_ABOVE = 55.0
NATIVE_SHARE = 90.0  # % of native items with numbers that use only the genre's digits


def label(name: str, added: str) -> str:
    return feature_variant((BASE[name] + added).split(",")).label


def steps_of(name: str) -> dict[str, tuple[str, bool]]:
    return GENERALITY_STEPS if name in ("ja", "vi") else STEPS


def set_name(manifest: Mapping[str, Any]) -> str:
    """Which of this ablation's sets a run was made on, from its test set."""
    path = manifest["dataset"]
    for part, name in (("v0.3/", "statute"), ("extra", "extra"), ("th-native", "general")):
        if part in path:
            return name
    return "ja" if "ja-v0.1" in path else "vi"


# --- the unseen statute items ----------------------------------------------------------------


def extra(_: argparse.Namespace) -> None:
    """50 en->th items that share no item or text with M (tuning) or the held-out set."""
    full = load_dataset(V03 / "test_set.jsonl")
    used = [i for n in ("m", "held_out") for i in load_dataset(V03 / f"test_set.{n}.jsonl")]
    pool = [i for i in held_out_pool(full, used) if i.target_lang == "th"]
    rng = random.Random(SEED)  # noqa: S311 - a seeded sample, not a secret
    chosen = {i.id for i in rng.sample(pool, 50)}
    lines = (V03 / "test_set.jsonl").read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if line.strip() and json.loads(line)["id"] in chosen]
    WORK.mkdir(parents=True, exist_ok=True)
    EXTRA_SET.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
    trial._write(EXTRA_IDS, {"seed": SEED, "pool": len(pool), "items": sorted(chosen)})
    print(f"{len(kept)} of {len(pool)} unseen items -> {EXTRA_SET}")


# --- the steps -------------------------------------------------------------------------------


def shipped(args: argparse.Namespace) -> None:
    """The baseline against the same draft with locale formatting and no rewrite.

    The steps only have formatting on top of the rewrite. This is what a request gets when
    formatting is on and the rewrite is off; the pipeline formats the draft before the rewrite,
    so the run already holds that text. th->en is kept, unchanged, for the run's glossary check.
    """
    run: Path = args.run
    manifest, results = read_manifest(run), read_results(run)
    name = set_name(manifest)
    by_key = {(r.mode, r.item_id): r for r in results}
    glossary = run_glossary(
        build_glossary(args.glossary_csv), list(run_items(manifest, None).values())
    )
    out_rows, changed = [], 0
    for item in dict.fromkeys(i for _, i in by_key):
        base, full = (by_key[(label(name, STEPS[s][0]), item)] for s in ("base", "format"))
        if base.result is None or full.result is None or full.result.naturalize is None:
            sys.exit(f"{item}: no draft to compare")
        text = full.result.naturalize.draft
        changed += text != base.hypothesis
        for step, hypothesis in (("base", base.hypothesis), ("shipped", text)):
            result = base.result.model_copy(update={"text": hypothesis, "mode": step})
            row = base.model_copy(update={"mode": step, "hypothesis": hypothesis, "result": result})
            out_rows.append(_with_terms(row, glossary))
    manifest |= {
        "run_id": f"{manifest['run_id']}-shipped",
        "modes": ["base", "shipped"],
        "compare": [["shipped", "base"]],
        "feature_sets": {},
        "variant_models": dict.fromkeys(("base", "shipped"), manifest["llm_model"]),
        "variant_prompt_templates": {},
        "consistency": [],
        "derived_from": manifest["run_id"],
    }
    out = run.with_name(f"{run.name}-shipped")
    if args.collect:  # after `eval-score`: its text-free files
        kept = HERE / f"{name}-shipped"
        kept.mkdir(exist_ok=True)
        for file in ("comparisons.json", "scorecard.json", "scorecards.jsonl", "manifest.json"):
            shutil.copy(out / file, kept / file)
        print(f"{out} -> {kept}")
        return
    write_run(out, out_rows, manifest)
    print(f"{out}: {len(out_rows) // 2} items, formatting changed {changed}")


def _less(usage: Usage, part: Usage) -> Usage:
    names = ("input_tokens", "output_tokens", "cache_read_input_tokens")
    names += ("cache_creation_input_tokens",)
    changed: dict[str, Any] = {n: getattr(usage, n) - getattr(part, n) for n in names}
    changed["cost_usd"] = (usage.cost_usd or 0) - (part.cost_usd or 0)
    return usage.model_copy(update=changed)


def _step(row: ItemResult, step: str, checked: bool, times: Mapping[str, float]) -> ItemResult:
    result = row.result
    if result is None:
        return row.model_copy(update={"mode": step})
    text, usage, report = result.text, result.usage, result.naturalize
    elapsed = times["translate"] + times["other"]
    if report is not None:
        elapsed += times["naturalize"]
        if not checked and report.unchecked is not None:
            text, usage = report.unchecked, _less(usage, report.meaning_usage)
    return row.model_copy(
        update={
            "mode": step,
            "hypothesis": text,
            "elapsed_ms": elapsed,
            "result": result.model_copy(update={"text": text, "usage": usage, "mode": step}),
        }
    )


def steps(args: argparse.Namespace) -> None:
    run: Path = args.run
    manifest, results = read_manifest(run), read_results(run)
    if not manifest["share_answers"]:
        sys.exit(f"{run} was made without --share-answers: its variants have their own drafts")
    name = set_name(manifest)
    by_key = {(r.mode, r.item_id): r for r in results}
    ids = list(dict.fromkeys(r.item_id for r in results))
    items = list(run_items(manifest, None).values())
    glossary = run_glossary(build_glossary(args.glossary_csv), items)
    out_rows = []
    for step, (added, checked) in steps_of(name).items():
        for item in ids:
            row = by_key[(label(name, added), item)]
            row = _step(row, step, checked, _times(name, by_key, row))
            out_rows.append(_with_terms(row, glossary))
    drafts = _check_drafts(name, by_key, ids)
    order = list(steps_of(name))
    manifest |= {
        "run_id": f"{manifest['run_id']}-steps",
        "modes": order,
        "compare": [[s, "base"] for s in order[1:]] + [["genre", "rewrite"]] * ("genre" in order),
        "feature_sets": {},
        "variant_models": dict.fromkeys(order, manifest["llm_model"]),
        "variant_prompt_templates": {},
        "consistency": [],
        "derived_from": manifest["run_id"],
    }
    out = run.with_name(f"{run.name}-steps")
    write_run(out, out_rows, manifest)
    print(f"{out}: {len(ids)} items, {len(order)} steps; {drafts}")


def _times(
    name: str, by_key: Mapping[tuple[str, str], ItemResult], row: ItemResult
) -> dict[str, float]:
    """The item's stage times with shared answers undone: a shared call takes no time, so each
    stage gets the longest time any variant that could share it took."""

    def stages(row: ItemResult | None) -> Mapping[str, float]:
        timings = row.result.timings if row is not None and row.result is not None else None
        return dict(timings.stages_ms) if timings is not None else {}

    variants = {label(name, added) for added, _ in steps_of(name).values()}
    rows = {v: stages(by_key.get((v, row.item_id))) for v in variants}
    own = rows[row.mode]
    sharing = [
        r for v, r in rows.items() if ("genre_rewrite" in v) == ("genre_rewrite" in row.mode)
    ]
    if row.pair.endswith("->en"):  # English has no genre entry: every rewrite prompt is the same
        sharing = list(rows.values())
    return {
        "translate": max(r.get("translate", 0.0) for r in rows.values()),
        "naturalize": max(r.get("naturalize", 0.0) for r in sharing),
        "other": sum(ms for stage, ms in own.items() if stage not in ("translate", "naturalize")),
    }


def _with_terms(row: ItemResult, glossary: Sequence[GlossaryTerm]) -> ItemResult:
    """The labelled terms checked again on the step's own text."""
    old = row.expected_terms
    ids = [*old.hit, *old.missed]
    if not ids or row.hypothesis is None:
        return row
    direction = row.pair.split("->")
    same = [t for t in glossary if [t.source_lang, t.target_lang] == direction]
    terms = [t for t in same if t.term_id in ids]
    report = check_terms(terms, row.hypothesis, get_profile(direction[1]), glossary=same)
    return row.model_copy(update={"expected_terms": report})


def _check_drafts(name: str, by_key: Mapping[tuple[str, str], ItemResult], ids: list[str]) -> str:
    """Every variant without formatting must have the baseline's text as its draft."""
    differ = 0
    for added, _ in steps_of(name).values():
        for item in ids:
            row, base = by_key[(label(name, added), item)], by_key[(label(name, ""), item)]
            if "naturalize" in added and "locale" not in added and row.result and base.result:
                assert row.result.naturalize is not None  # noqa: S101
                differ += row.result.naturalize.draft != base.result.text
    return f"{differ} drafts differ from the baseline"


# --- the blind sheet ----------------------------------------------------------------------------


def _shown_texts(run: Path, name: str) -> dict[str, dict[str, str]]:
    """Per item, the source and the three texts, all in the genre's digits and list endings."""
    thai = get_profile("th")
    pack = pack_for(thai)
    assert pack is not None  # noqa: S101
    entry, words = pack.genres[GENRE_KEY[name]], thai.function_words()
    rows = {(r.mode, r.item_id): r for r in read_results(run) if r.pair == "en->th"}
    texts = {}
    for item in dict.fromkeys(i for _, i in rows):
        plain = rows[(label(name, STEPS["rewrite"][0]), item)].result
        final = rows[(label(name, STEPS["check"][0]), item)].result
        if plain is None or final is None or final.naturalize is None:
            continue
        texts[item] = {
            "source": rows[(label(name, ""), item)].source,
            "base": final.naturalize.draft.strip(),
            "plain": format_text(plain.text, entry, words).text.strip(),
            "final": final.text.strip(),
        }
    return texts


def sheet(args: argparse.Namespace) -> None:
    if KEY.exists() and not args.force:
        sys.exit(f"{KEY} exists; a new draw would replace the graded one (--force)")
    seen = {
        i["item_id"] for i in json.loads((TRIAL / "sheet_key.json").read_text("utf-8"))["items"]
    }
    rng = random.Random(SEED)  # noqa: S311 - a seeded sample, not a secret
    drawn, pools = [], {}
    for genre, runs in (("statute", [args.statute, args.extra]), ("general", [args.general])):
        texts: dict[str, dict[str, str]] = {}
        for run in runs:
            texts |= _shown_texts(run, set_name(read_manifest(run)))
        changed = {i for i, t in texts.items() if t["final"] != t["base"]}
        pool = sorted(changed - seen)
        pools[genre] = {"items": len(texts), "changed": len(changed), "pool": len(pool)}
        pools[genre]["runs"] = [r.name for r in runs]
        drawn += [(genre, i, texts[i]) for i in rng.sample(pool, min(PER_GENRE, len(pool)))]
    rng.shuffle(drawn)
    key, body = [], []
    for number, (genre, item, entry) in enumerate(drawn, 1):
        distinct = list(dict.fromkeys(entry[v] for v in SHOWN))
        rng.shuffle(distinct)
        letters = {text: LETTERS[n] for n, text in enumerate(distinct)}
        chosen = {v: letters[entry[v]] for v in SHOWN}
        key.append({"number": number, "genre": genre, "item_id": item, "letters": chosen})
        body.append(trial._item_html(number, genre, entry["source"], distinct))
    WORK.mkdir(parents=True, exist_ok=True)
    page = (HERE / "sheet_template.html").read_text(encoding="utf-8")
    out = WORK / "sheet.html"
    out.write_text(page.replace("__ITEMS__", "\n".join(body)), encoding="utf-8", newline="\n")
    trial._write(KEY, {"seed": SEED, "sources": pools, "items": key})
    print(f"{len(key)} items, pools {pools} -> {out.resolve()}")


def ranks(args: argparse.Namespace) -> None:
    """Check the owner's file against the key; write ranks per variant, no text or notes."""
    key = json.loads(KEY.read_text(encoding="utf-8"))
    with args.path.open(encoding="utf-8-sig", newline="") as handle:
        rows = {(int(r["item"]), r["text"]): r for r in csv.DictReader(handle)}
    problems, items = [], []
    for entry in key["items"]:
        shown = sorted(set(entry["letters"].values()))
        given = {}
        for letter in shown:
            row = rows.get((entry["number"], letter))
            if row is None or row["rank"] not in {str(n + 1) for n in range(len(shown))}:
                problems.append(f"item {entry['number']} text {letter}: no rank")
            else:
                given[letter] = (int(row["rank"]), row["wrong_meaning"] == "yes")
        if len(given) == len(shown):
            chosen = {v: given[letter] for v, letter in entry["letters"].items()}
            items.append(
                {k: entry[k] for k in ("number", "genre", "item_id")}
                | {"rank": {v: c[0] for v, c in chosen.items()}}
                | {"wrong_meaning": [v for v, c in chosen.items() if c[1]]}
            )
    if problems:
        sys.exit("\n".join(problems))
    trial._write(RANKS, {"grader": "owner (self-review)", "items": items})
    print(f"{len(items)} items ranked -> {RANKS}")


# --- the runs' text-free files -------------------------------------------------------------------


def _digit_share(texts: Sequence[str], digits: str) -> dict[str, float]:
    """Of the texts with numbers, the % written only in ``digits``; and the % ending in ";"."""
    numbers = [t for t in texts if re.search(r"\d", t)]
    only = [t for t in numbers if set(re.findall(r"\d", t)) <= set(digits)]
    ends = sum(bool(re.search(r"[;；]\s*$", t, re.MULTILINE)) for t in texts)
    return {
        "items": len(texts),
        "with_numbers": len(numbers),
        "genre_digits_only": 100 * len(only) / len(numbers) if numbers else 0.0,
        "semicolon_line_end": 100 * ends / len(texts),
    }


def _effort(rows: Sequence[ItemResult]) -> dict[str, dict[str, dict[str, float]]]:
    """Per direction and step: segments, cost, time and what the rewrite did."""
    out: dict[str, dict[str, dict[str, float]]] = {}
    for row in rows:
        if row.result is None:
            continue
        start = {"segments": 0, "cost_usd": 0.0, "elapsed_ms": 0.0}
        total = out.setdefault(row.pair, {}).setdefault(row.mode, dict(start))
        total["segments"] += row.result.segments
        total["cost_usd"] += row.result.usage.cost_usd or 0
        total["elapsed_ms"] += row.elapsed_ms or 0
        if (rewrite := row.result.naturalize) is not None:
            by_meaning = sum(
                s.reasons[0].startswith("meaning") for s in rewrite.segments if s.reasons
            )
            kept = rewrite.accepted if row.mode == "check" else rewrite.accepted + by_meaning
            for name, value in (("rewritten", rewrite.rewritten), ("kept", kept)):
                total[name] = total.get(name, 0) + value
            total["held_by_meaning"] = total.get("held_by_meaning", 0) + by_meaning
    return out


def collect(args: argparse.Namespace) -> None:
    run, out = args.run.with_name(f"{args.run.name}-steps"), HERE / args.name
    out.mkdir(exist_ok=True)
    for name in ("comparisons.json", "scorecard.json", "scorecards.jsonl", "manifest.json"):
        shutil.copy(run / name, out / name)
    rows = read_results(run)
    trial._write(out / "effort.json", _effort(rows))
    if args.name in GENRE_KEY:
        pack = pack_for(get_profile("th"))
        assert pack is not None  # noqa: S101
        digits = pack.genres[GENRE_KEY[args.name]].digits or ""
        thai = [r for r in rows if r.pair == "en->th"]
        texts = {s: [r.hypothesis or "" for r in thai if r.mode == s] for s in STEPS}
        texts["native"] = [r.reference for r in thai if r.mode == "base"]
        shares = {s: _digit_share(t, digits) for s, t in texts.items()}
        trial._write(out / "formatting.json", shares)
    for path in sorted((run / "naturalness").glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        side = report["a"]["variant"] or "native"
        [summary] = report["summaries"] if report["pair"] else [{"pair": "all"}]
        stem = f"{summary['pair'].replace('->', '-')}-{report['b']['variant']}-vs-{side}"
        (out / "naturalness").mkdir(exist_ok=True)
        shutil.copy(path, out / "naturalness" / f"{stem}.json")
        shutil.copy(path.with_suffix(".jsonl"), out / "naturalness" / f"{stem}.jsonl")
    print(f"{run} -> {out}")


# --- the report ----------------------------------------------------------------------------------


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def judged(name: str) -> dict[str, dict[str, Any]]:
    """Per direction, "<b>-vs-<a>": the win rate and the paired rise in meaning flags."""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted((HERE / name / "naturalness").glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        rows = _jsonl(path.with_suffix(".jsonl"))
        b, a = report["b"]["variant"], report["a"]["variant"] or "native"
        for summary in report["summaries"]:
            mine = [r for r in rows if r["pair"] == summary["pair"]]
            rise = [100.0 * (trial._flagged(r, "b") - trial._flagged(r, "a")) for r in mine]
            out.setdefault(summary["pair"], {})[f"{b}-vs-{a}"] = {
                "win_rate": summary["b_win_rate"],
                "interval": [summary["ci_low"], summary["ci_high"]],
                "p": summary["p_value"],
                "verdict": summary["verdict"],
                "items": len(mine),
                "flags": [
                    sum(trial._flagged(r, "b") for r in mine),
                    sum(trial._flagged(r, "a") for r in mine),
                ],
                "flagged_b": [r["item_id"] for r in mine if trial._flagged(r, "b")],
                "rise": trial._mean(rise),
                "scores": {r["item_id"]: s for r in mine if (s := trial._score(r)) is not None},
                "cost_usd": summary["cost_usd"],
            }
    for rows_by_stem in out.values():  # no text changed, so the same pairs were not paid twice
        if "genre-vs-base" in rows_by_stem and "format-vs-base" not in rows_by_stem:
            rows_by_stem["format-vs-base"] = rows_by_stem["genre-vs-base"] | {"cost_usd": 0.0}
    return out


def accuracy(name: str) -> dict[str, dict[str, Any]]:
    """Per direction and step: L1 failures, L2, COMET and chrF, against the baseline."""
    cards: dict[str, dict[str, dict[str, Any]]] = {}
    for row in _jsonl(HERE / name / "scorecards.jsonl"):
        cards.setdefault(row["pair"], {}).setdefault(row["variant"], {})[row["item_id"]] = row
    chrf = json.loads((HERE / name / "comparisons.json").read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for pair, by_step in cards.items():
        for step, rows in by_step.items():
            base = by_step["base"]
            entry: dict[str, Any] = {"items": len(rows)}
            failed = {i: r["failed_gates"] for i, r in rows.items() if r["failed_gates"]}
            entry["l1_failed"] = failed
            entry["l1_new"] = sorted(i for i in failed if not base[i]["failed_gates"])
            for field, key in (("terminology", "l2"), ("metric", "metric")):
                known = [r[field] for r in rows.values() if r[field] is not None]
                entry[key] = float(np.mean(known)) if known else None
                pairs = [(r[field], base[i][field]) for i, r in rows.items()]
                both = [x - y for x, y in pairs if x is not None and y is not None]
                entry[f"{key}_difference"] = trial._mean(both)
            entry["metric_name"] = next(iter(rows.values()))["metric_name"]
            scores = [s for s in chrf["scores"] if s["metric"] == "chrf" and s["pair"] == pair]
            entry["chrf"] = next((s["score"] for s in scores if s["mode"] == step), None)
            entry["chrf_difference"] = next(
                (
                    {k: c[k] for k in ("delta", "ci_low", "ci_high", "p_adjusted", "significant")}
                    for c in chrf["comparisons"]
                    if (c["pair"], c["metric"], c["mode"], c["baseline"])
                    == (pair, "chrf", step, "base")
                ),
                None,
            )
            out.setdefault(pair, {})[step] = entry
    return out


def owner_tables(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    groups = {"pooled": list(items)} | {g: [i for i in items if i["genre"] == g] for g in THAI}
    pairs = (("final", "base"), ("plain", "base"), ("final", "plain"))
    return {
        name: {f"{x}-vs-{y}": trial.owner_rate(group, x, y) for x, y in pairs}
        for name, group in groups.items()
    }


def _safety(
    name: str, sets: Mapping[str, Any], judge: Mapping[str, Any], step: str
) -> dict[str, Any]:
    """New L1 failures (statute: the unseen items too), an L2 drop, a rise in meaning flags."""
    readings = json.loads(READINGS.read_text(encoding="utf-8")) if READINGS.exists() else {}
    false_positives = readings.get("l1_false_positives", {})
    names = ["statute", "extra"] if name == "statute" else [name]
    cards = {n: sets[n]["en->th"][step] for n in names}
    new_l1 = [i for c in cards.values() for i in c["l1_new"] if i not in false_positives]
    drops = [
        n
        for n, c in cards.items()
        if (d := c["l2_difference"]["interval"]) is not None and d[1] < 0
    ]
    rise = judge[name]["en->th"][f"{step}-vs-base"]["rise"]
    rises = rise["interval"][0] > 0
    return {
        "new_l1": new_l1,
        "l2_drop": drops,
        "meaning_rise": rises,
        "safe": not (new_l1 or drops or rises),
    }


def decide(owner: Mapping[str, Any], judge: Mapping[str, Any], sets: Mapping[str, Any]) -> Any:
    """README, "Decision rule"."""
    pooled = owner["pooled"]["final-vs-base"]
    plain_better = owner["pooled"]["final-vs-plain"]["mean"] < 100 - GENRE_ABOVE
    rewrite, formatting = {}, {}
    for genre in THAI:
        safety = _safety(genre, sets, judge, "check")
        conditions = {
            "owner_pooled_above_50": pooled["interval"][0] > 50,
            "owner_genre_above_55": owner[genre]["final-vs-base"]["mean"] > GENRE_ABOVE,
            "judge_not_against": judge[genre]["en->th"]["check-vs-base"]["verdict"] != "a",
            "plain_rewrite_not_better": not plain_better,
            "safe": safety["safe"],
        }
        rewrite[genre] = {"on": all(conditions.values()), **conditions, "safety": safety}
        names = ["statute", "extra"] if genre == "statute" else [genre]
        shares = [json.loads((HERE / n / "formatting.json").read_text("utf-8")) for n in names]
        cards = [sets[n]["en->th"] for n in names]
        checks = {
            "native_text_follows_it": min(s["native"]["genre_digits_only"] for s in shares)
            >= NATIVE_SHARE,
            "changes_output": any(s["format"] != s["genre"] for s in shares),
            "new_l1_against_unformatted": [
                i
                for c in cards
                for i in c["format"]["l1_failed"]
                if i not in c["genre"]["l1_failed"]
            ],
        }
        formatting[genre] = {
            "on": bool(checks["native_text_follows_it"])
            and not checks["new_l1_against_unformatted"],
            **checks,
        }
    return {"rewrite": rewrite, "locale_formatting": formatting}


def report(_: argparse.Namespace) -> None:
    names = [n for n in BASE if (HERE / n / "scorecards.jsonl").exists()]
    shipped_names = [f"{n}-shipped" for n in BASE if (HERE / f"{n}-shipped").exists()]
    sets = {n: accuracy(n) for n in names}
    judge = {n: judged(n) for n in names if (HERE / n / "naturalness").exists()}
    effort = {n: json.loads((HERE / n / "effort.json").read_text("utf-8")) for n in names}
    scored = sets | {n: accuracy(n) for n in shipped_names}
    tables: dict[str, Any] = {"judge": judge, "accuracy": scored, "effort": effort}
    if RANKS.exists():
        items = json.loads(RANKS.read_text(encoding="utf-8"))["items"]
        tables["owner"] = owner_tables(items)
        tables["owner_wrong_meaning"] = {
            v: [i["item_id"] for i in items if v in i["wrong_meaning"]] for v in SHOWN
        }
        tables["decision"] = decide(tables["owner"], judge, sets)
    trial._write(TABLES, tables)
    _print(tables)


def _print(tables: Mapping[str, Any]) -> None:
    span = trial._range
    print("| Set | Pair | Comparison | Items | Win rate | p | Meaning flags B / A |")
    print("|---|---|---|---|---|---|---|")
    for name, by_pair in tables["judge"].items():
        for pair, rows in by_pair.items():
            for stem, r in rows.items():
                flags = f"{r['flags'][0]} / {r['flags'][1]}"
                rate = span(r, "win_rate")
                print(
                    f"| {name} | {pair} | {stem} | {r['items']} | {rate} | {r['p']:.3f} | {flags} |"
                )
    print(
        "\n| Set | Pair | Step | L1 failed (new) | L2 | Metric | Difference | chrF | Difference |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    for name, by_pair in tables["accuracy"].items():
        for pair, by_step in by_pair.items():
            for step, r in by_step.items():
                l2 = "–" if r["l2"] is None else f"{r['l2']:.1f}"
                metric = "–" if r["metric"] is None else f"{r['metric']:.1f}"
                d, c = r["metric_difference"], r["chrf_difference"]
                low, high = d["interval"] or (0.0, 0.0)
                delta = "–" if step == "base" else f"{d['mean']:+.2f} [{low:+.2f}, {high:+.2f}]"
                chrf = "–" if r["chrf"] is None else f"{r['chrf']:.1f}"
                star = "*" if c and c["significant"] else ""
                change = (
                    f"{c['delta']:+.1f} [{c['ci_low']:+.1f}, {c['ci_high']:+.1f}]{star}"
                    if c
                    else "–"
                )
                failed = f"{len(r['l1_failed'])} ({len(r['l1_new'])})"
                cells = [name, pair, STEP_NAMES[step], failed, l2, metric, delta, chrf, change]
                print(f"| {' | '.join(cells)} |")
    print("\n| Set | Pair | Step | USD / 1,000 segments | ms / segment | Rewritten | Kept |")
    print("|---|---|---|---|---|---|---|")
    for name, by_pair in tables["effort"].items():
        for pair, by_step in by_pair.items():
            for step, t in by_step.items():
                n = t["segments"]
                cost, time = 1000 * t["cost_usd"] / n, t["elapsed_ms"] / n
                kept = [str(t.get("rewritten", "–")), str(t.get("kept", "–"))]
                cells = [name, pair, STEP_NAMES[step], f"{cost:.2f}", f"{time:,.0f}", *kept]
                print(f"| {' | '.join(cells)} |")
    for name in ("owner", "owner_wrong_meaning", "decision"):
        if name in tables:
            print(f"\n{name}:", json.dumps(tables[name], indent=2, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(required=True)
    commands.add_parser("extra", help="draw the unseen items").set_defaults(func=extra)
    split = commands.add_parser("steps", help="a run's five steps")
    split.add_argument("run", type=Path)
    split.add_argument("--glossary-csv", type=Path, default=V03 / "glossary.csv")
    split.set_defaults(func=steps)
    only = commands.add_parser("shipped", help="the baseline with formatting and no rewrite")
    only.add_argument("run", type=Path)
    only.add_argument("--glossary-csv", type=Path, default=V03 / "glossary.csv")
    only.add_argument("--collect", action="store_true", help="copy the scored run's files here")
    only.set_defaults(func=shipped)
    draw = commands.add_parser("sheet", help="draw the items and write the blind sheet")
    for name in ("statute", "extra", "general"):
        draw.add_argument(f"--{name}", type=Path, required=True)
    draw.add_argument("--force", action="store_true")
    draw.set_defaults(func=sheet)
    read = commands.add_parser("ranks", help="check the owner's ranks file")
    read.add_argument("path", type=Path)
    read.set_defaults(func=ranks)
    copy = commands.add_parser("collect", help="copy a run's text-free files")
    copy.add_argument("name", choices=list(BASE))
    copy.add_argument("run", type=Path)
    copy.set_defaults(func=collect)
    commands.add_parser("report", help="tables and the decision").set_defaults(func=report)
    if isinstance(sys.stdout, io.TextIOWrapper):  # Thai on a Windows console
        sys.stdout.reconfigure(encoding="utf-8")
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
