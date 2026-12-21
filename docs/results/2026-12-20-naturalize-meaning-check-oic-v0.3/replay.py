"""PAR-237: replay PAR-221's accepted naturalize rewrites through candidate meaning checks.

Run from the repository root, with PAR-221's run folder (git-ignored) present:

    uv run python docs/results/2026-12-20-naturalize-meaning-check-oic-v0.3/replay.py \
        extract runs/20261220T044639Z
    uv run python .../replay.py check runs/20261220T044639Z meaning@anthropic/claude-sonnet-5-5
    uv run python .../replay.py check runs/20261220T044639Z critic@anthropic/claude-opus-5-5
    uv run python .../replay.py report runs/20261220T044639Z

Re-running the rewrite would not bring back PAR-221's rewrites (the drafts differ from run
to run even at temperature 0), so this replays what that run recorded. Only the segments
the guard accepted are checked: the rest already kept their draft.

`extract` rebuilds, per accepted segment, the source (`segment_signals[i].source`), the
rewrite (`segment_signals[i].translation`) and the draft. The run keeps only the whole
draft text (`naturalize.draft`), so the draft is cut back into segments: segments whose
rewrite was not kept are the same in draft and output and anchor the cut; a run of
neighbouring accepted segments is split at the separators that make each piece most like
its rewrite (`aligned` in the output marks those).

`check` sends each item's accepted segments in one call, as the pipeline does (one call
per request), and caches every answer in `runs/<id>-meaning/<candidate>.jsonl`, so a re-run
pays only for what is missing. Candidates:

- `meaning@<model>`: `parlance.naturalize.meaning.MeaningChecker` (meaning_check.v1).
- `critic@<model>`: the MQM critic (critique.v2) on the drafts and on the rewrites, two
  calls per item. A segment is rejected when its rewrite has more major or critical
  accuracy errors than its draft (PAR-221's option "the existing critic on rewritten
  segments only").

`report` writes `verdicts-<candidate>.jsonl` (ids, reasons and numbers only, no text) and
`tables.json` next to this file, and prints recall on the five items PAR-221 read as meaning
changes, the rejections to read by hand, and the cost per checked segment.
"""

import argparse
import difflib
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from parlance.config import Settings
from parlance.naturalize.meaning import (
    MEANING,
    MEANING_CHECK_ERROR,
    MeaningChecker,
    MeaningItem,
    parse_verdicts,
)
from parlance.pipeline.factory import build_chat_model
from parlance.profiles.registry import get_profile
from parlance.refine.critic import MqmCritic

HERE = Path(__file__).parent
SEVERE = {"major", "critical"}

# PAR-221's meaning changes read by hand: (item, variant), and a phrase of the rewrite that
# shows the change, to find its segment.
MUST_REJECT = {
    ("life-act-s27.4-th-en", "v2"): "except",
    ("life-act-s70.1-th-en", "v2"): "severally",
    ("life-act-s86.2-i07-th-en", "v2"): "politically exposed",
    ("life-act-s87-th-en", "v2"): "appointment",
    ("life-act-s115-i03-th-en", "v3"): "same penalty",
}


def variant_of(mode: str) -> str | None:
    if "naturalize" not in mode:
        return None
    return "v3" if "language_pack" in mode else "v2"


def extract(run: Path) -> list[dict[str, Any]]:
    """Every accepted rewrite of the run's naturalize variants, with its source and draft."""
    out: list[dict[str, Any]] = []
    for line in (run / "results.jsonl").open(encoding="utf-8"):
        row = json.loads(line)
        variant = variant_of(row["mode"])
        result = row.get("result") or {}
        report = result.get("naturalize")
        if variant is None or not report or not report.get("draft"):
            continue
        accepted = {s["index"] for s in report["segments"] if s["accepted"]}
        if not accepted:
            continue
        signals = result["segment_signals"]
        finals = [s["translation"] for s in signals]
        drafts, aligned = _cut_draft(report["draft"], finals, accepted, result["text"])
        out.extend(
            {
                "item_id": row["item_id"],
                "variant": variant,
                "pair": row["pair"],
                "domain": result.get("domain"),
                "index": index,
                "source": signals[index]["source"],
                "draft": drafts[index],
                "rewrite": finals[index],
                "aligned": index in aligned,
            }
            for index in sorted(accepted)
        )
    return out


def _separators(text: str, parts: list[str]) -> list[str]:
    """The separator after each part but the last, as found in the assembled ``text``."""
    seps: list[str] = []
    position = 0
    for i, part in enumerate(parts):
        start = text.index(part.strip(), position)
        position = start + len(part.strip())
        if i < len(parts) - 1:
            following = text.index(parts[i + 1].strip(), position)
            seps.append(text[position:following])
            position = following
    return seps


def _cut_draft(
    draft: str, finals: list[str], accepted: set[int], text: str
) -> tuple[list[str], set[int]]:
    """The draft per segment: unchanged segments anchor the cut, runs are aligned."""
    seps = _separators(text, finals)
    drafts = list(finals)
    aligned: set[int] = set()
    position = 0
    i = 0
    n = len(finals)
    while i < n:
        if i not in accepted:
            literal = finals[i].strip()
            start = draft.index(literal, position)
            if start != position:
                raise ValueError(f"unexpected text before segment {i}")
            position = start + len(literal) + (len(seps[i]) if i < n - 1 else 0)
            i += 1
            continue
        run = [i]
        while run[-1] + 1 < n and run[-1] + 1 in accepted:
            run.append(run[-1] + 1)
        end_index = run[-1] + 1
        if end_index < n:
            anchor = finals[end_index].strip()
            end = draft.index(seps[run[-1]] + anchor, position)
            span = draft[position:end]
            position = end + len(seps[run[-1]])
        else:
            span = draft[position:]
            position = len(draft)
        pieces = _split_span(span, [finals[j] for j in run], [seps[j] for j in run[:-1]])
        for j, piece in zip(run, pieces, strict=True):
            drafts[j] = piece
        if len(run) > 1:
            aligned.update(run)
        i = end_index
    return drafts, aligned


def _split_span(span: str, rewrites: list[str], seps: list[str]) -> list[str]:
    """Cut ``span`` into ``len(rewrites)`` pieces at separators, most like the rewrites."""
    # One cut at a time, left to right. Candidates are the separator's positions near where
    # the rewrites' lengths put the cut; each is scored by how much the text just before it
    # looks like the end of this rewrite and the text after it like the start of the next.
    window = 40
    pieces: list[str] = []
    start = 0
    for j in range(len(rewrites) - 1):
        sep = seps[j]
        remaining = len(span) - start
        expected = start + remaining * len(rewrites[j]) / sum(len(r) for r in rewrites[j:])
        candidates = [
            p
            for p in range(start + 1, len(span))
            if span.startswith(sep, p) and abs(p - expected) <= max(60, 0.5 * remaining)
        ]
        if not candidates:
            raise ValueError("no cut found")

        def score(cut: int, j: int = j, sep: str = sep, start: int = start) -> float:
            before = span[max(start, cut - window) : cut]
            after = span[cut + len(sep) : cut + len(sep) + window]
            return (
                difflib.SequenceMatcher(None, before, rewrites[j][-window:]).ratio()
                + difflib.SequenceMatcher(None, after, rewrites[j + 1][:window]).ratio()
            )

        cut = max(candidates, key=score)
        pieces.append(span[start:cut].strip())
        start = cut + len(sep)
    pieces.append(span[start:].strip())
    return pieces


def _cache(run: Path, candidate: str, template_id: str, repeat: int) -> Path:
    """The candidate's answers, one file per model, prompt version (its hash) and repeat."""
    folder = run.with_name(f"{run.name}-meaning")
    folder.mkdir(exist_ok=True)
    name = f"{candidate}@{template_id}".replace("/", "_").replace("@", "-")
    return folder / (f"{name}.jsonl" if repeat == 1 else f"{name}.repeat{repeat}.jsonl")


def check(run: Path, candidate: str, concurrency: int, repeat: int = 1) -> None:
    """``repeat`` > 1: call again for the `MUST_REJECT` items only, into its own file."""
    kind, model = candidate.split("@", 1)
    segments = extract(run)
    by_item: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for segment in segments:
        if repeat == 1 or (segment["item_id"], segment["variant"]) in MUST_REJECT:
            by_item[(segment["item_id"], segment["variant"])].append(segment)
    settings = Settings()
    chat = build_chat_model(settings, model)
    checker = MeaningChecker(settings.prompt_templates)
    critic = MqmCritic(chat, settings.prompt_templates, "v2")
    template = checker.template_id if kind == "meaning" else critic.template_id
    path = _cache(run, candidate, template, repeat)
    done = set()
    if path.exists():
        for line in path.open(encoding="utf-8"):
            record = json.loads(line)
            done.add((record["item_id"], record["variant"]))
    todo = [key for key in by_item if key not in done]
    print(f"{path.name}: {len(by_item)} items, {len(todo)} to call", file=sys.stderr)

    def call(key: tuple[str, str]) -> dict[str, Any]:
        items = by_item[key]
        source_code, target_code = items[0]["pair"].split("->")
        source, target = get_profile(source_code), get_profile(target_code)
        locales = {
            "source_locale": source.default_locale,
            # PAR-221 ran English targets as en-US.
            "target_locale": "en-US" if target_code == "en" else target.default_locale,
        }
        record: dict[str, Any] = {
            "item_id": key[0],
            "variant": key[1],
            "indices": [s["index"] for s in items],
        }
        if kind == "meaning":
            answer = checker.check(
                chat,
                [MeaningItem(s["index"], s["source"], s["draft"], s["rewrite"]) for s in items],
                source,
                target,
                # The pipeline's genre is the document summary, else the domain; the run
                # does not record the summary, so the domain stands in for it.
                genre=items[0]["domain"],
                **locales,
            )
            record["reasons"] = [v.reason for v in answer.verdicts]
            record["usage"] = [answer.usage.model_dump()]
            record["raw"] = answer.raw
        else:
            counts = []
            usages = []
            for side in ("draft", "rewrite"):
                critique = critic.critique(
                    [(s["source"], s[side]) for s in items], source, target, **locales
                )
                usages.append(critique.usage.model_dump())
                counts.append(
                    [
                        sum(1 for e in errors if e.severity in SEVERE and e.category == "accuracy")
                        for errors in critique.errors
                    ]
                    if critique.parsed
                    else None
                )
            record["severe_accuracy"] = counts
            record["usage"] = usages
            if counts[0] is None or counts[1] is None:
                record["reasons"] = ["critic_error"] * len(items)
            else:
                record["reasons"] = [
                    "critic:accuracy" if after > before else None
                    for before, after in zip(counts[0], counts[1], strict=True)
                ]
        return record

    with ThreadPoolExecutor(concurrency) as pool, path.open("a", encoding="utf-8") as cache:
        for record in pool.map(call, todo):
            cache.write(json.dumps(record, ensure_ascii=False) + "\n")
            cache.flush()


def _runs(indices: list[int]) -> list[list[int]]:
    """``indices`` (sorted) grouped into runs of neighbouring segments."""
    runs: list[list[int]] = []
    for index in indices:
        if runs and index == runs[-1][-1] + 1:
            runs[-1].append(index)
        else:
            runs.append([index])
    return runs


def _verdicts(record: dict[str, Any]) -> list[str | None]:
    """The record's reasons; a meaning check's answer is parsed again, by today's parser."""
    if record.get("raw") is not None:
        parsed = parse_verdicts(record["raw"], len(record["indices"]))
        if parsed is None:
            return [MEANING_CHECK_ERROR] * len(record["indices"])
        return [v.reason for v in parsed]
    reasons: list[str | None] = record["reasons"]
    return reasons


def _caught(verdicts: list[dict[str, Any]], key: dict[Any, Any]) -> dict[str, bool]:
    """Per `MUST_REJECT` item in the run: was the segment with the change rejected?"""
    must = {}
    for (item, variant), phrase in MUST_REJECT.items():
        hits = [
            v
            for v in verdicts
            if v["item_id"] == item
            and v["variant"] == variant
            and phrase in key[(item, variant, v["index"])]["rewrite"]
        ]
        if hits:
            must[item] = all(v["reason"] for v in hits)
    return must


def _flag_rate(verdicts: list[dict[str, Any]], key: dict[Any, Any], *, aligned: bool) -> str:
    """Flagged / checked over the segments whose draft was (or was not) cut by alignment."""
    chosen = [
        v for v in verdicts if key[(v["item_id"], v["variant"], v["index"])]["aligned"] is aligned
    ]
    return f"{sum(1 for v in chosen if v['reason'])}/{len(chosen)}"


def report(run: Path) -> None:
    segments = extract(run)
    key = {(s["item_id"], s["variant"], s["index"]): s for s in segments}
    tables: dict[str, Any] = {
        "segments": Counter(f"{s['variant']} {s['pair']}" for s in segments),
        "aligned": sum(s["aligned"] for s in segments),
    }
    folder = run.with_name(f"{run.name}-meaning")
    for path in sorted(folder.glob("*.jsonl")):
        if ".repeat" in path.name:
            continue
        candidate = path.stem
        verdicts = []
        cost = 0.0
        calls = 0
        tokens: Counter[str] = Counter()
        sheet: list[str] = []
        for line in path.open(encoding="utf-8"):
            record = json.loads(line)
            for usage in record["usage"]:
                calls += 1
                cost += usage.get("cost_usd") or 0.0
                tokens["input"] += usage["input_tokens"]
                tokens["output"] += usage["output_tokens"]
            reasons = dict(zip(record["indices"], _verdicts(record), strict=True))
            notes = {}
            if record.get("raw") is not None:
                parsed = parse_verdicts(record["raw"], len(record["indices"])) or []
                notes = {i: v.note for i, v in zip(record["indices"], parsed, strict=True)}
            # A rejected segment takes its accepted neighbours with it (the pipeline's rule):
            # the rewrite may have moved wording between them.
            for group in _runs(sorted(reasons)):
                flagged = [i for i in group if reasons[i]]
                for index in group:
                    verdicts.append(
                        {
                            "item_id": record["item_id"],
                            "variant": record["variant"],
                            "index": index,
                            "reason": reasons[index],
                            "with_neighbours": reasons[index]
                            or (f"{MEANING}:neighbour" if flagged else None),
                        }
                    )
                    if reasons[index]:
                        s = key[(record["item_id"], record["variant"], index)]
                        sheet.append(
                            f"### {s['pair']} {s['item_id']} {s['variant']} seg{index} "
                            f"{reasons[index]}\nNOTE: {notes.get(index)}\nSRC: {s['source']}\n"
                            f"DRF: {s['draft']}\nREW: {s['rewrite']}\n"
                        )
        must = _caught(verdicts, key)
        # The same check repeated on the must-reject items: caught in k of n calls.
        runs_of_must = [must]
        for repeat in sorted(folder.glob(f"{candidate}.repeat*.jsonl")):
            again = []
            for line in repeat.open(encoding="utf-8"):
                record = json.loads(line)
                again.extend(
                    {
                        "item_id": record["item_id"],
                        "variant": record["variant"],
                        "index": i,
                        "reason": reason,
                    }
                    for i, reason in zip(record["indices"], _verdicts(record), strict=True)
                )
            runs_of_must.append(_caught(again, key))
        flagged_by: Counter[str] = Counter()
        dropped_by: Counter[str] = Counter()
        for v in verdicts:
            group = f"{v['variant']} {key[(v['item_id'], v['variant'], v['index'])]['pair']}"
            flagged_by[group] += v["reason"] is not None
            dropped_by[group] += v["with_neighbours"] is not None
        n = len(verdicts)
        tables[candidate] = {
            "checked": n,
            "calls": calls,
            "must_reject_caught": must,
            "recall": f"{sum(must.values())}/{len(must)}" if must else None,
            "must_reject_caught_in_repeats": {
                item: f"{sum(run[item] for run in runs_of_must)}/{len(runs_of_must)}"
                for item in must
            }
            if len(runs_of_must) > 1
            else None,
            # The draft cut back into segments by alignment, or not: flag rate per kind.
            "aligned": _flag_rate(verdicts, key, aligned=True),
            "not_aligned": _flag_rate(verdicts, key, aligned=False),
            "flagged": dict(flagged_by),
            "rejected_with_neighbours": dict(dropped_by),
            "reasons": dict(Counter(v["reason"] for v in verdicts if v["reason"])),
            "usd": round(cost, 4),
            "usd_per_1k_segments": round(1000 * cost / n, 3) if n else None,
            "tokens_per_segment": {k: round(t / n, 1) for k, t in tokens.items()} if n else None,
        }
        out = HERE / f"verdicts-{run.name}-{candidate}.jsonl"
        with out.open("w", encoding="utf-8") as handle:
            for v in verdicts:
                handle.write(json.dumps(v) + "\n")
        # The text to read by hand stays in the git-ignored run folder.
        (folder / f"{candidate}.sheet.md").write_text("\n".join(sheet), encoding="utf-8")
    tables_path = HERE / f"tables-{run.name}.json"
    tables_path.write_text(json.dumps(tables, indent=2, default=dict) + "\n", encoding="utf-8")
    print(json.dumps(tables, indent=2, default=dict))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["extract", "check", "report"])
    parser.add_argument("run", type=Path)
    parser.add_argument("candidate", nargs="?")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--repeat", type=int, default=1, help="> 1: must-reject items only")
    args = parser.parse_args()
    if args.command == "extract":
        segments = extract(args.run)
        counts = Counter(f"{s['variant']} {s['pair']}" for s in segments)
        aligned = sum(s["aligned"] for s in segments)
        print(json.dumps({"segments": counts, "aligned": aligned}, indent=2))
    elif args.command == "check":
        check(args.run, args.candidate, args.concurrency, args.repeat)
    else:
        report(args.run)


if __name__ == "__main__":
    main()
