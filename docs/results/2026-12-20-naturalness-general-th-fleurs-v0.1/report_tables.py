"""PAR-233: every table in this folder's README, from the committed files only.

Run from the repository root (no model call, no run folder needed):

    uv run python docs/results/2026-12-20-naturalness-general-th-fleurs-v0.1/report_tables.py

It reads this folder's `th-fleurs-v0.1/` (general Thai, FLEURS, en→th) and, for the
statute comparison, PAR-221's `../2026-12-20-naturalness-ablation-oic-v0.3/th-v0.3/`:
`manifest.json` (naturalize counts), `scorecard.json` (L1 gates, COMET), `speed.json`
(latency, tokens, cost), `scorecards.jsonl` (gate failures per item) and
`naturalness/<B>-vs-draft.json(l)` plus `naturalness/patterns/` (the judge and the pack's
pattern rates; renamed from `eval-naturalness`'s long names, which are too long for a
Windows path). It prints the tables as Markdown and writes `tables.json`. Ids and numbers
only.
"""

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
GENERAL = HERE / "th-fleurs-v0.1"
STATUTE = HERE.parent / "2026-12-20-naturalness-ablation-oic-v0.3" / "th-v0.3"
PAIR = "en->th"
BASE = "domain+glossary+register+context+memory"
SHORT = {
    f"llm[{BASE}+stable_prefix]": "1 baseline",
    f"llm[{BASE}+naturalize+stable_prefix]": "2 +naturalize",
    f"llm[{BASE}+naturalize+language_pack+stable_prefix]": "3 +naturalize+pack",
}
OWN_DRAFT = ("2-vs-draft", "3-vs-draft")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _table(header: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def _f(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def _genre(folder: Path) -> str:
    return "general (FLEURS)" if folder == GENERAL else "statute (PAR-221)"


def naturalness(folder: Path) -> list[dict[str, Any]]:
    """Each rewrite against its own draft, en→th."""
    out = []
    for stem in OWN_DRAFT:
        report = _load(folder / "naturalness" / f"{stem}.json")
        rows = [r for r in _lines(folder / "naturalness" / f"{stem}.jsonl") if r["pair"] == PAIR]
        judged = [r for r in rows if r["judged"]]
        out.extend(
            {
                "genre": _genre(folder),
                "variant": SHORT[report["b"]["variant"]],
                "items": s["items"],
                "judged": s["judged"],
                # identical texts: a tie in every repeat with no call (`judge_item`)
                "identical": sum(
                    1 for r in rows if r["ties"] == r["repeats"] and r["cost_usd"] is None
                ),
                "win_rate": s["b_win_rate"],
                "ci": [s["ci_low"], s["ci_high"]],
                "p": s["p_value"],
                "ties": s["tie_share"],
                "first_won": s["first_preferred_share"],
                "meaning_draft": s["meaning_changed_a"],
                "meaning_rewrite": s["meaning_changed_b"],
                "flagged_draft": sum(
                    1 for r in judged if 2 * r["meaning_changed_a"] >= r["judged"]
                ),
                "flagged_rewrite": sorted(
                    r["item_id"] for r in judged if 2 * r["meaning_changed_b"] >= r["judged"]
                ),
                "verdict": {"b": "rewrite reads more native", "a": "draft reads more native"}.get(
                    s["verdict"], "no difference shown"
                ),
                "cost_usd": s["cost_usd"],
            }
            for s in report["summaries"]
            if s["pair"] == PAIR
        )
    return out


def patterns(folder: Path) -> list[dict[str, Any]]:
    """The Thai pack's pattern hits on each rewrite and its own draft."""
    out = []
    for stem in OWN_DRAFT:
        for rate in _load(folder / "naturalness" / "patterns" / f"{stem}.json"):
            if rate["pair"] != PAIR:
                continue
            out.append(
                {
                    "genre": _genre(folder),
                    "variant": "2 +naturalize" if stem.startswith("2") else "3 +naturalize+pack",
                    "pack": f"{rate['pack']} ({rate['pack_status']})",
                    "items": rate["items"],
                    "english_words": rate["english_words"],
                    "hits_draft": rate["hits_a"],
                    "hits_rewrite": rate["hits_b"],
                    "rate_draft": rate["rate_a"],
                    "rate_rewrite": rate["rate_b"],
                    "by_pattern_draft": {k: v for k, v in rate["by_pattern_a"].items() if v},
                    "by_pattern_rewrite": {k: v for k, v in rate["by_pattern_b"].items() if v},
                }
            )
    return out


def scores(folder: Path) -> list[dict[str, Any]]:
    return [
        {
            "variant": SHORT[s["variant"]],
            "scored": s["scored"],
            "l1_failed": s["l1_failed_items"],
            "adherence": s["terminology_adherence"],
            "consistency": s["terminology_consistency"],
            "comet": s["metric"],
        }
        for s in _load(folder / "scorecard.json")["summary"]
        if s["pair"] == PAIR
    ]


def failed_gates(folder: Path) -> list[dict[str, Any]]:
    return sorted(
        (
            {"variant": SHORT[c["variant"]], "item_id": c["item_id"], "gates": c["failed_gates"]}
            for c in _lines(folder / "scorecards.jsonl")
            if c["pair"] == PAIR and c.get("failed_gates")
        ),
        key=lambda r: (r["variant"], r["item_id"]),
    )


def paired(folder: Path) -> list[dict[str, Any]]:
    """`eval-compare` (compare-2v1.json, compare-3v2.json): B minus A, paired."""
    out = []
    for path in sorted(folder.glob("compare-*.json")):
        out.extend(
            {"comparison": path.stem[8:], **c}
            for c in _load(path)["comparisons"]
            if c["pair"] == PAIR and c["delta"] is not None
        )
    return out


def naturalize(folder: Path) -> list[dict[str, Any]]:
    manifest = _load(folder / "manifest.json")
    speed = {(r["variant"], r["pair"]): r for r in _load(folder / "speed.json")["rows"]}
    out = []
    for variant, short in SHORT.items():
        row = speed.get((variant, PAIR))
        if row is None:
            continue
        counts = next(
            (
                c
                for c in manifest.get("naturalize_counts") or []
                if c["mode"] == variant and c["pair"] == PAIR
            ),
            None,
        )
        out.append(
            {
                "genre": _genre(folder),
                "variant": short,
                "segments": row["segments"],
                "rewritten": None if counts is None else counts["rewritten"],
                "accepted": None if counts is None else counts["accepted"],
                "rejected": None if counts is None else counts["rejected"],
                "reasons": None if counts is None else counts["rejection_reasons"],
                "segment_ms_p50": row["segment_ms_p50"],
                "calls_per_segment": row["model_calls_per_segment"],
                "output_tokens_per_segment": row["output_tokens_per_segment"],
                "cost_usd_per_1k_segments": row["cost_usd_per_1k_segments"],
                "translation_cost_usd": row["cost_usd"],
            }
        )
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # → on Windows
    tables: dict[str, Any] = {
        "naturalness": naturalness(GENERAL) + naturalness(STATUTE),
        "patterns": patterns(GENERAL) + patterns(STATUTE),
        "scores": scores(GENERAL),
        "failed_gates": failed_gates(GENERAL),
        "paired": paired(GENERAL),
        "naturalize": naturalize(GENERAL) + naturalize(STATUTE),
    }
    (HERE / "tables.json").write_text(json.dumps(tables, indent=2) + "\n", encoding="utf-8")

    print("## Naturalness: each rewrite against its own draft, en→th\n")
    print(
        _table(
            ["Genre", "Variant", "Items", "Identical", "Rewrite win rate", "Interval", "p",
             "Ties %", "First shown won %", "Draft meaning %", "Rewrite meaning %", "Verdict",
             "Judge cost"],
            [
                [n["genre"], n["variant"], n["items"], n["identical"], _f(n["win_rate"]),
                 f"[{_f(n['ci'][0])}, {_f(n['ci'][1])}]",
                 "<0.001" if n["p"] < 0.001 else f"{n['p']:.3f}", _f(n["ties"]),
                 _f(n["first_won"]), _f(n["meaning_draft"]), _f(n["meaning_rewrite"]),
                 n["verdict"],
                 "–" if n["cost_usd"] is None else f"${n['cost_usd']:.2f}"]
                for n in tables["naturalness"]
            ],
        )
    )  # fmt: skip
    print("\n## Meaning changes flagged (at least half of the repeats)\n")
    print(
        _table(
            ["Genre", "Variant", "Draft flagged", "Rewrite flagged", "Rewrite items"],
            [
                [n["genre"], n["variant"], n["flagged_draft"], len(n["flagged_rewrite"]),
                 ", ".join(f"`{i}`" for i in n["flagged_rewrite"]) or "–"]
                for n in tables["naturalness"]
            ],
        )
    )  # fmt: skip
    print("\n## Thai pack pattern rate (hits per 1,000 English-side words)\n")
    print(
        _table(
            ["Genre", "Variant", "Pack", "Items", "English words", "Draft", "Rewrite",
             "Draft hits by pattern", "Rewrite hits by pattern"],
            [
                [p["genre"], p["variant"], p["pack"], p["items"], p["english_words"],
                 f"{_f(p['rate_draft'])} ({p['hits_draft']})",
                 f"{_f(p['rate_rewrite'])} ({p['hits_rewrite']})",
                 ", ".join(f"{k} {v}" for k, v in p["by_pattern_draft"].items()) or "–",
                 ", ".join(f"{k} {v}" for k, v in p["by_pattern_rewrite"].items()) or "–"]
                for p in tables["patterns"]
            ],
        )
    )  # fmt: skip
    print("\n## L1 gates and COMET, general en→th (no critic)\n")
    print(
        _table(
            ["Variant", "Scored", "L1 failed", "Adherence", "Consistency", "COMET"],
            [
                [s["variant"], s["scored"], s["l1_failed"], _f(s["adherence"]),
                 _f(s["consistency"]), _f(s["comet"])]
                for s in tables["scores"]
            ],
        )
    )  # fmt: skip
    print("\nFailed gates: " + (
        "; ".join(f"{g['variant']} `{g['item_id']}` ({', '.join(g['gates'])})"
                  for g in tables["failed_gates"]) or "none"
    ))  # fmt: skip
    print("\n## Paired differences, general en→th (B minus A)\n")
    print(
        _table(
            ["Comparison", "Metric", "N", "Δ", "Interval", "p"],
            [
                [c["comparison"], c["metric"], c["n_paired"], _f(c["delta"], 2),
                 f"[{_f(c['ci_low'], 2)}, {_f(c['ci_high'], 2)}]", _f(c["p_value"], 3)]
                for c in tables["paired"]
                if c["metric"] in ("l1_failure_rate", "metric", "overall")
            ],
        )
    )  # fmt: skip
    print("\n## Naturalize pass, speed and cost, en→th\n")
    print(
        _table(
            ["Genre", "Variant", "Segments", "Rewritten", "Accepted", "Rejected", "Reasons",
             "Segment ms p50", "Calls / segment", "Output tokens / segment",
             "USD / 1k segments"],
            [
                [r["genre"], r["variant"], r["segments"],
                 "–" if r["rewritten"] is None else r["rewritten"],
                 "–" if r["accepted"] is None else r["accepted"],
                 "–" if r["rejected"] is None else r["rejected"],
                 ", ".join(f"{k} {v}" for k, v in sorted((r["reasons"] or {}).items(),
                                                         key=lambda kv: -kv[1])) or "–",
                 _f(r["segment_ms_p50"], 0), _f(r["calls_per_segment"], 2),
                 _f(r["output_tokens_per_segment"], 0), _f(r["cost_usd_per_1k_segments"], 2)]
                for r in tables["naturalize"]
            ],
        )
    )  # fmt: skip


if __name__ == "__main__":
    main()
