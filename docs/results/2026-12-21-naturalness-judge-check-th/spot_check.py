"""PAR-232: a blind check of the naturalness judge against the owner's picks on en→th.

Run from the repository root, with the run folders (git-ignored) present:

    uv run python docs/results/2026-12-21-naturalness-judge-check-th/spot_check.py sample
    # grade runs/naturalness-judge-check/sheet.csv: column `choice` = 1, 2 or tie
    uv run python docs/results/2026-12-21-naturalness-judge-check-th/spot_check.py tags
    uv run python docs/results/2026-12-21-naturalness-judge-check-th/spot_check.py report

The sheet mixes two sources, both the `naturalize` rewrite (B) against the draft it
rewrote (A), en→th, judged by `naturalness.v1` in 3 repeats:

- statute: PAR-221's run on `oic-insurance-acts` v0.3, leaving out the 10 en→th items
  PAR-221's owner already graded;
- general: PAR-233's run on `fleurs-th-en` v0.1.

`sample` draws, per source, a seeded sample of the items the judge compared whose two
texts are both present and different (`naturalness.needs_judging`), then shuffles the
sheet so the sources are interleaved. It writes the sheet, with text, into
`runs/naturalness-judge-check/` (never committed), and `spot_check_key.json` next to this
script: per sheet number the source, item id, which text is B, and the judge's counts.
Ids and numbers only.

`tags` writes `tags.json`: per sheet number the kinds of difference between the two texts
that a rule can see (punctuation only, a trailing mark, digits, Latin script, size of the
edit), with the item id, which `report` checks against the key. Ids and tags only.

`report` reads the graded sheet and writes `spot_check.json`: each choice as A, B or tie
(no text, no note), agreement with the judge per source, per tag and overall, and the
verdict of the rule fixed before grading (README, "Decision rule"). `--rejudged
rejudge-v2` scores a full `rejudge` run instead of the recorded v1 verdicts, against the
same grades, and writes `spot_check-rejudge-v2.json`.

`rejudge` (paid) judges the sheet's items again with another template version, or once
more with `naturalness.v1` to see the judge's reasons, and writes the rows to
`runs/naturalness-judge-check/` (reasons quote text: never committed) and the counts per
sheet number, with the item id, to `rejudge-<version>.json` next to this script. It refuses
to replace either file without `--force`: use `--label` for a run on a few rows.
"""

import argparse
import csv
import difflib
import json
import random
import re
import sys
import threading
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from parlance.config import get_settings
from parlance.eval.experiments import recorded_run_id
from parlance.eval.naturalness import (
    DEFAULT_REPEATS,
    FOLDER_NAME,
    Direction,
    ItemNaturalness,
    NaturalnessJudge,
    PairedItem,
    SideSpec,
    judge_items,
    parse_answer,
    report_name,
)
from parlance.eval.runner import ItemResult
from parlance.eval.scoring_cli import read_manifest, read_results, run_items
from parlance.pipeline.factory import build_chat_model
from parlance.profiles import get_profile
from parlance.translators.base import ChatCompletion, ChatModel

HERE = Path(__file__).resolve().parent
KEY = HERE / "spot_check_key.json"
TAGS = HERE / "tags.json"
OUT = HERE / "spot_check.json"
WORK = Path("runs/naturalness-judge-check")
SHEET = WORK / "sheet.csv"
SEED = 20261221
PAIR = "en->th"
CHOICES = {"1", "2", "tie"}
PAR221_KEY = HERE.parent / "2026-12-20-naturalness-ablation-oic-v0.3" / "spot_check_key.json"
VARIANT = "llm[domain+glossary+register+context+memory+naturalize+stable_prefix]"
JUDGE_SEED = 20261107  # the seed both source reports were judged with

# Decision rule, fixed before any grade was read (README, "Decision rule").
MIN_AGREEMENT = 75.0  # % of the items both the owner and the judge decided
LEAN_BAND = 5.0  # a B rate within 50 ± this leans neither way
# Added after this sheet was scored, for the next one: a judge that nearly always ties must
# not pass on a handful of items. Both prompts meet it here, so it changes no verdict.
MIN_DECIDED_SHARE = 50.0  # % of the sheet's items both sides decided


@dataclass(frozen=True)
class Source:
    name: str
    run_b: str  # the run folder holding B and the judge's rows
    run_a: str  # the run folder holding A (the drafts)
    count: int
    exclude_par221: bool
    genre: str  # as the source report was judged


SOURCES = (
    Source(
        "statute",
        "20261220T044639Z",
        "20261220T044639Z-drafts",
        15,
        True,
        "insurance legislation",
    ),
    Source(
        "general",
        "20261220T134934Z",
        "20261220T134934Z-drafts",
        15,
        False,
        "informational prose (news, travel guides, encyclopedia)",
    ),
)


def _texts(run: Path) -> dict[str, ItemResult]:
    return {r.item_id: r for r in read_results(run) if r.mode == VARIANT and r.pair == PAIR}


def _judge_rows(runs: Path, source: Source) -> list[ItemNaturalness]:
    side_a = SideSpec(
        run_id=recorded_run_id(runs / source.run_a, read_manifest(runs / source.run_a)),
        variant=VARIANT,
    )
    path = runs / source.run_b / FOLDER_NAME / f"{report_name(VARIANT, side_a)}.jsonl"
    if not path.is_file():
        sys.exit(f"no judge rows for {source.name}: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ItemNaturalness.model_validate_json(line) for line in lines if line.strip()]


def _text(result: ItemResult | None) -> str:
    return ((result.hypothesis if result else None) or "").strip()


def _par221_graded() -> set[str]:
    key = json.loads(PAR221_KEY.read_text(encoding="utf-8"))
    return {i["item_id"] for i in key["items"] if i["pair"] == PAIR}


def sample(args: argparse.Namespace) -> None:
    if KEY.exists() and not args.force:
        sys.exit(f"{KEY} exists; a new sample would replace the graded one (--force)")
    runs: Path = args.runs
    rng = random.Random(args.seed)  # noqa: S311 - a seeded sample, not a secret
    excluded = _par221_graded()
    drawn: list[tuple[Source, ItemNaturalness, ItemResult, ItemResult]] = []
    pools: dict[str, int] = {}
    for source in SOURCES:
        b_texts, a_texts = _texts(runs / source.run_b), _texts(runs / source.run_a)
        pool = sorted(
            (
                r
                for r in _judge_rows(runs, source)
                if r.pair == PAIR
                and r.judged
                and not (source.exclude_par221 and r.item_id in excluded)
                and _text(a_texts.get(r.item_id))
                and _text(b_texts.get(r.item_id))
                and _text(a_texts.get(r.item_id)) != _text(b_texts.get(r.item_id))
            ),
            key=lambda r: r.item_id,
        )
        pools[source.name] = len(pool)
        drawn.extend(
            (source, row, a_texts[row.item_id], b_texts[row.item_id])
            for row in rng.sample(pool, min(source.count, len(pool)))
        )
    rng.shuffle(drawn)
    key, sheet = [], []
    for number, (source, row, a, b) in enumerate(drawn, start=1):
        b_first = rng.random() < 0.5
        first, second = (b, a) if b_first else (a, b)
        sheet.append(
            {
                "number": number,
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
                "source": source.name,
                "item_id": row.item_id,
                "b_is": "text_1" if b_first else "text_2",
                "judge": {
                    k: getattr(row, k)
                    for k in (
                        *("judged", "b_wins", "a_wins", "ties"),
                        *("meaning_changed_a", "meaning_changed_b"),
                    )
                },
            }
        )
    WORK.mkdir(parents=True, exist_ok=True)
    with SHEET.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(sheet[0]))
        writer.writeheader()
        writer.writerows(sheet)
    meta = {
        "pair": PAIR,
        "variant": VARIANT,
        "seed": args.seed,
        "sources": [
            {
                "name": s.name,
                "b": f"{s.run_b}:{VARIANT}",
                "a": f"{s.run_a}:{VARIANT}",
                "drawn": s.count,
                "pool": pools[s.name],
                "excludes_par221_graded": s.exclude_par221,
            }
            for s in SOURCES
        ],
    }
    KEY.write_text(json.dumps({**meta, "items": key}, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {SHEET} ({len(sheet)} rows) and {KEY}; pools {pools}")


# --- kinds of difference a rule can see -------------------------------------------------


def _is_punct(char: str) -> bool:
    return unicodedata.category(char).startswith("P")


def _strip_punct(text: str) -> str:
    return "".join(c for c in text if not _is_punct(c) and not c.isspace())


def difference_tags(a: str, b: str) -> list[str]:
    """Rule-visible kinds of difference between two texts, in a fixed order."""
    a, b = a.strip(), b.strip()
    tags = []
    if "".join(a.split()) == "".join(b.split()):
        tags.append("whitespace_only")
    elif _strip_punct(a) == _strip_punct(b):
        tags.append("punctuation_only")
    end_a = a[-1] if a and _is_punct(a[-1]) else ""
    end_b = b[-1] if b and _is_punct(b[-1]) else ""
    if end_a != end_b:
        tags.append("trailing_mark")
    arabic = (sum(c in "0123456789" for c in a), sum(c in "0123456789" for c in b))
    thai = (sum("๐" <= c <= "๙" for c in a), sum("๐" <= c <= "๙" for c in b))
    if arabic[0] != arabic[1] or thai[0] != thai[1]:
        tags.append("digits")
    latin = (len(re.findall(r"[A-Za-z]+", a)), len(re.findall(r"[A-Za-z]+", b)))
    if latin[0] != latin[1]:
        tags.append("latin_words")
    changed = 1 - difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    tags.append("edit_small" if changed < 0.1 else "edit_medium" if changed < 0.3 else "edit_large")
    longer = (len(b) - len(a)) / max(len(a), 1)
    if abs(longer) > 0.15:
        tags.append("b_longer" if longer > 0 else "b_shorter")
    return tags


def _sheet_rows() -> dict[int, dict[str, str]]:
    with SHEET.open(encoding="utf-8-sig", newline="") as handle:
        return {int(r["number"]): r for r in csv.DictReader(handle)}


def tags(_: argparse.Namespace) -> None:
    key = json.loads(KEY.read_text(encoding="utf-8"))
    rows = _sheet_rows()
    out = {}
    for entry in key["items"]:
        row = rows[entry["number"]]
        b_first = entry["b_is"] == "text_1"
        b, a = (row["text_1"], row["text_2"]) if b_first else (row["text_2"], row["text_1"])
        out[str(entry["number"])] = {
            "item_id": entry["item_id"],
            "tags": difference_tags(a, b),
        }
    TAGS.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {TAGS}")


# --- report --------------------------------------------------------------------------------


def judge_score(counts: dict[str, int]) -> float:
    """B's share of the judge's repeats, a tie counting half."""
    return (counts["b_wins"] + 0.5 * counts["ties"]) / counts["judged"]


def prefers(score: float) -> str:
    return "B" if score > 0.5 else "A" if score < 0.5 else "tie"


def lean(b_rate: float) -> str:
    return "B" if b_rate > 50 + LEAN_BAND else "A" if b_rate < 50 - LEAN_BAND else "none"


def agreement(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    both = [i for i in rows if i["reviewer"] != "tie" and i["judge"] != "tie"]
    n = len(rows)
    reviewer_b = 100 * sum({"B": 1.0, "tie": 0.5}.get(i["reviewer"], 0.0) for i in rows) / n
    judge_b = 100 * sum(i["judge_score"] for i in rows) / n
    agree_both = sum(i["reviewer"] == i["judge"] for i in both)
    return {
        "items": n,
        "agree": sum(i["reviewer"] == i["judge"] for i in rows),
        "both_decided": len(both),
        "agree_both_decided": agree_both,
        "agreement_both_decided": 100 * agree_both / len(both) if both else None,
        "reviewer_b_rate": reviewer_b,
        "judge_b_rate": judge_b,
        "reviewer_lean": lean(reviewer_b),
        "judge_lean": lean(judge_b),
        "reviewer": {c: sum(i["reviewer"] == c for i in rows) for c in ("B", "A", "tie")},
        "judge": {c: sum(i["judge"] == c for i in rows) for c in ("B", "A", "tie")},
    }


def verdict(summary: dict[str, Any]) -> dict[str, Any]:
    share = summary["agreement_both_decided"]
    enough = share is not None and share >= MIN_AGREEMENT
    decided = 100 * summary["both_decided"] / summary["items"] >= MIN_DECIDED_SHARE
    same_lean = summary["reviewer_lean"] == summary["judge_lean"]
    return {
        "min_agreement": MIN_AGREEMENT,
        "min_decided_share": MIN_DECIDED_SHARE,
        "lean_band": LEAN_BAND,
        "agreement_ok": enough,
        "decided_ok": decided,
        "lean_ok": same_lean,
        "trusted": enough and decided and same_lean,
    }


def graded_items(key: dict[str, Any], choices: dict[int, str]) -> list[dict[str, Any]]:
    items = []
    for entry in key["items"]:
        choice = choices.get(entry["number"], "")
        if choice not in CHOICES:
            sys.exit(f"sheet row {entry['number']}: choice {choice!r} is not 1, 2 or tie")
        reviewer = "tie" if choice == "tie" else "B" if f"text_{choice}" == entry["b_is"] else "A"
        score = judge_score(entry["judge"])
        items.append(
            {
                "number": entry["number"],
                "source": entry["source"],
                "item_id": entry["item_id"],
                "reviewer": reviewer,
                "judge": prefers(score),
                "judge_score": score,
            }
        )
    return items


def _groups(
    items: Sequence[dict[str, Any]], tag_map: dict[str, list[str]]
) -> Iterable[tuple[str, list[dict[str, Any]]]]:
    yield "all", list(items)
    for source in SOURCES:
        yield f"source:{source.name}", [i for i in items if i["source"] == source.name]
    for tag in sorted({t for ts in tag_map.values() for t in ts}):
        yield f"tag:{tag}", [i for i in items if tag in tag_map.get(str(i["number"]), [])]


def _for_this_sheet(
    key: dict[str, Any], rows: dict[str, dict[str, Any]], name: str
) -> dict[str, dict[str, Any]]:
    """``rows`` (per sheet number), refused unless each names the key's item: a file made
    for an earlier sheet has the same numbers."""
    for entry in key["items"]:
        row = rows.get(str(entry["number"]))
        if row is None:
            sys.exit(f"sheet row {entry['number']}: not in {name}")
        if row.get("item_id") != entry["item_id"]:
            sys.exit(f"sheet row {entry['number']}: {name} was made for another sheet")
    return rows


def report(args: argparse.Namespace) -> None:
    key = json.loads(KEY.read_text(encoding="utf-8"))
    out = OUT
    if args.rejudged:
        name = f"{args.rejudged}.json"
        counts = json.loads((HERE / name).read_text(encoding="utf-8"))["items"]
        counts = _for_this_sheet(key, counts, name)
        for entry in key["items"]:
            entry["judge"] = counts[str(entry["number"])]
            if not entry["judge"]["judged"]:
                sys.exit(f"sheet row {entry['number']}: {args.rejudged} has no usable answer")
        out = HERE / f"spot_check-{args.rejudged}.json"
    choices = {n: r["choice"].strip().lower() for n, r in _sheet_rows().items()}
    items = graded_items(key, choices)
    tag_map: dict[str, list[str]] = {}
    if TAGS.exists():
        tagged = json.loads(TAGS.read_text(encoding="utf-8"))
        tag_map = {n: r["tags"] for n, r in _for_this_sheet(key, tagged, TAGS.name).items()}
    summary = {name: agreement(rows) for name, rows in _groups(items, tag_map) if rows}
    result = {
        "grader": args.grader,
        "summary": summary,
        "verdict": verdict(summary["all"]),
        "items": [{**i, "tags": tag_map.get(str(i["number"]), [])} for i in items],
    }
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, s in summary.items():
        share = s["agreement_both_decided"]
        print(
            f"{name:28} agree {s['agree']}/{s['items']}; both decided "
            f"{s['agree_both_decided']}/{s['both_decided']}"
            f"{'' if share is None else f' ({share:.0f}%)'}; B rate owner "
            f"{s['reviewer_b_rate']:.1f} vs judge {s['judge_b_rate']:.1f}"
        )
    print(f"verdict: {result['verdict']}")
    print(f"Wrote {out}")


# --- rejudge (paid) -------------------------------------------------------------------------


class RecordingChat:
    """A chat model that keeps every prompt and answer, to read the judge's reasons."""

    def __init__(self, chat: ChatModel) -> None:
        self._chat = chat
        self.name = chat.name
        self.calls: list[tuple[str, str]] = []
        self._lock = threading.Lock()

    def complete(self, system: str, user: str) -> ChatCompletion:
        completion = self._chat.complete(system, user)
        with self._lock:
            self.calls.append((user, completion.text))
        return completion


def _paired(runs: Path, source: Source, ids: set[str]) -> list[PairedItem]:
    manifest = read_manifest(runs / source.run_b)
    items = run_items(manifest, None)
    b_texts, a_texts = _texts(runs / source.run_b), _texts(runs / source.run_a)
    paired = []
    for item_id in sorted(ids):
        item = items[item_id]
        paired.append(
            PairedItem(
                item_id=item_id,
                pair=PAIR,
                source=b_texts[item_id].source,
                a=a_texts[item_id].hypothesis,
                b=b_texts[item_id].hypothesis,
                direction=Direction(
                    source_lang=item.source_lang,
                    target_lang=item.target_lang,
                    source_locale=item.source_locale
                    or get_profile(item.source_lang).default_locale,
                    target_locale=item.target_locale
                    or get_profile(item.target_lang).default_locale,
                    genre=source.genre,
                ),
            )
        )
    return paired


def _reason(text: str) -> str | None:
    """The ``reason`` of an answer, read as JSON: it often holds escaped quotes."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        reason = json.loads(match.group(0)).get("reason") if match else None
    except ValueError:
        return None
    return reason if isinstance(reason, str) else None


def _shown(first: str, second: str) -> str:
    """The two texts as `naturalness.<version>.md` shows them, whole."""
    return f"Text 1:\n<<<\n{first}\n>>>\n\nText 2:\n<<<\n{second}\n>>>"


def _reasons(
    calls: Sequence[tuple[str, str]], paired: Sequence[PairedItem]
) -> list[dict[str, Any]]:
    """Each call's answer, told as A or B: which text came first is read from the prompt.

    The raw answer is kept too, so a paid call is never lost to a parsing mistake.
    """
    out = []
    for user, text in calls:
        for item in paired:
            a, b = (item.a or "").strip(), (item.b or "").strip()
            b_first = _shown(b, a) in user
            if (b_first or _shown(a, b) in user) and item.source.strip() in user:
                answer = parse_answer(text)
                shown = {"1": "B" if b_first else "A", "2": "A" if b_first else "B"}
                out.append(
                    {
                        "item_id": item.item_id,
                        "b_first": b_first,
                        "more_native": None
                        if answer is None
                        else "tie"
                        if answer.more_native == "tie"
                        else shown[answer.more_native],
                        "reason": _reason(text),
                        "answer": text,
                    }
                )
                break
        else:
            out.append({"item_id": None, "answer": text})
    return out


def rejudge(args: argparse.Namespace) -> None:
    stem = f"rejudge-{args.version}{'-' + args.label if args.label else ''}"
    counts_path, reasons_path = HERE / f"{stem}.json", WORK / f"{stem}-reasons.jsonl"
    existing = [str(p) for p in (counts_path, reasons_path) if p.exists()]
    if existing and not args.force:  # before any paid call
        sys.exit(f"{', '.join(existing)} exists; name this run with --label, or use --force")
    key = json.loads(KEY.read_text(encoding="utf-8"))
    settings = get_settings()
    model = args.model or settings.critic_model
    chat = RecordingChat(build_chat_model(settings, model))
    judge = NaturalnessJudge(chat, settings.prompt_templates, args.version)
    wanted = set(args.number) if args.number else {e["number"] for e in key["items"]}
    entries = [e for e in key["items"] if e["number"] in wanted]
    print(
        f"{judge.template_id} on {len(entries)} items x {args.repeats} repeats: up to "
        f"{len(entries) * args.repeats} paid calls to {model}",
        file=sys.stderr,
    )
    rows: dict[str, ItemNaturalness] = {}
    paired_all: list[PairedItem] = []
    for source in SOURCES:
        ids = {e["item_id"] for e in entries if e["source"] == source.name}
        if not ids:
            continue
        paired = _paired(args.runs, source, ids)
        paired_all += paired
        for row in judge_items(
            judge, paired, repeats=args.repeats, seed=JUDGE_SEED, concurrency=args.concurrency
        ):
            rows[row.item_id] = row
    WORK.mkdir(parents=True, exist_ok=True)
    reasons = _reasons(chat.calls, paired_all)
    reasons_path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in reasons), encoding="utf-8"
    )
    counts = {
        str(e["number"]): {"item_id": e["item_id"]}
        | {
            k: getattr(rows[e["item_id"]], k)
            for k in (
                *("judged", "b_wins", "a_wins", "ties"),
                *("meaning_changed_a", "meaning_changed_b", "unparsed", "failed_repeats"),
            )
        }
        for e in entries
    }
    cost = [r.cost_usd for r in rows.values()]
    counts_path.write_text(
        json.dumps(
            {
                "judge_model": model,
                "judge_template": judge.template_id,
                "repeats": args.repeats,
                "seed": JUDGE_SEED,
                "cost_usd": None if None in cost else sum(c or 0.0 for c in cost),
                "items": counts,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {counts_path} and {reasons_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("sample")
    p.add_argument("--runs", type=Path, default=Path("runs"))
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=sample)
    t = sub.add_parser("tags")
    t.set_defaults(func=tags)
    r = sub.add_parser("report")
    r.add_argument("--grader", default="owner (self-review)")
    r.add_argument("--rejudged", default="", help="score rejudge output, e.g. rejudge-v2")
    r.set_defaults(func=report)
    j = sub.add_parser("rejudge")
    j.add_argument("--version", default="v1", help="naturalness.<version>.md")
    j.add_argument("--number", type=int, action="append", help="sheet rows (default: all)")
    j.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    j.add_argument("--label", default="", help="added to the output names")
    j.add_argument("--force", action="store_true", help="replace an earlier run's files")
    j.add_argument("--model", default=None, help="default: the critic model")
    j.add_argument("--concurrency", type=int, default=4)
    j.add_argument("--runs", type=Path, default=Path("runs"))
    j.set_defaults(func=rejudge)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
