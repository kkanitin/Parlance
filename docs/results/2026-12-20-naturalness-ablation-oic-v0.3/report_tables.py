"""PAR-221: every table in this folder's README, from the committed files only.

Run from the repository root (no model call, no run folder needed):

    uv run python docs/results/2026-12-20-naturalness-ablation-oic-v0.3/report_tables.py

It reads, per set folder (`th-v0.3`, `ja-v0.1`, `vi-v0.1`): `manifest.json`
(naturalize counts), `scorecard.json` and `scorecards.jsonl` (L1, L2, COMET, MQM, critic
cost), `speed.json` (latency, tokens, cost), `compare-*.json` (`eval-compare`, paired) and
`naturalness/<B>-vs-<A>.json(l)` (the judge; renamed from `eval-naturalness`'s
long names, which are too long for a Windows path here). It prints the tables as Markdown and writes
`tables.json`. Ids and numbers only.
"""

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SETS = ("th-v0.3", "ja-v0.1", "vi-v0.1")
BASE = "domain+glossary+register+context+memory"
SHORT = {
    f"llm[{BASE}+stable_prefix]": "1 baseline",
    f"llm[{BASE}+naturalize+stable_prefix]": "2 +naturalize",
    f"llm[{BASE}+naturalize+language_pack+stable_prefix]": "3 +naturalize+pack",
}
PAIRS = ("en->th", "th->en", "en->ja", "ja->en", "en->vi", "vi->en")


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


def naturalness(folder: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted((folder / "naturalness").glob("*.json")):
        report = _load(path)
        a = (
            "own draft"
            if report["a"]["run_id"].endswith("-drafts")
            else SHORT[report["a"]["variant"]]
        )
        out.extend(
            {
                "set": folder.name,
                "b": SHORT[report["b"]["variant"]],
                "a": a,
                "pair": s["pair"],
                "judged": s["judged"],
                "items": s["items"],
                "win_rate": s["b_win_rate"],
                "ci": [s["ci_low"], s["ci_high"]],
                "p": s["p_value"],
                "ties": s["tie_share"],
                "first_won": s["first_preferred_share"],
                "meaning_a": s["meaning_changed_a"],
                "meaning_b": s["meaning_changed_b"],
                "verdict": {"b": "B reads more native", "a": "A reads more native"}.get(
                    s["verdict"], "no difference shown"
                ),
                "cost_usd": s["cost_usd"],
            }
            for s in report["summaries"]
        )
    return out


def scores(folder: Path) -> list[dict[str, Any]]:
    cards = _lines(folder / "scorecards.jsonl")
    out = []
    for s in _load(folder / "scorecard.json")["summary"]:
        mine = [c for c in cards if c["variant"] == s["variant"] and c["pair"] == s["pair"]]
        critical = sum(1 for c in mine if (c.get("mqm_errors") or {}).get("critical", 0) >= 0.5)
        out.append(
            {
                "set": folder.name,
                "variant": SHORT[s["variant"]],
                "pair": s["pair"],
                "scored": s["scored"],
                "l1_failed": s["l1_failed_items"],
                "adherence": s["terminology_adherence"],
                "consistency": s["terminology_consistency"],
                "comet": s["metric"],
                "mqm": s.get("mqm"),
                "major": s.get("mqm_major_per_500_words"),
                "minor": s.get("mqm_minor_per_500_words"),
                "critical_items": critical if s.get("mqm") is not None else None,
                "overall": s.get("overall"),
                "critic_cost_usd": s.get("cost_usd"),
            }
        )
    return sorted(out, key=lambda r: (PAIRS.index(r["pair"]), r["variant"]))


def paired(folder: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(folder.glob("compare-*.json")):
        out.extend(
            {"set": folder.name, "comparison": path.stem[8:], **c}
            for c in _load(path)["comparisons"]
        )
    return out


def naturalize(folder: Path) -> list[dict[str, Any]]:
    manifest = _load(folder / "manifest.json")
    speed = {(r["variant"], r["pair"]): r for r in _load(folder / "speed.json")["rows"]}
    out = []
    for variant, short in SHORT.items():
        for pair in PAIRS:
            row = speed.get((variant, pair))
            if row is None:
                continue
            counts = next(
                (
                    c
                    for c in manifest.get("naturalize_counts") or []
                    if c["mode"] == variant and c["pair"] == pair
                ),
                None,
            )
            out.append(
                {
                    "set": folder.name,
                    "variant": short,
                    "pair": pair,
                    "segments": row["segments"],
                    "rewritten": None if counts is None else counts["rewritten"],
                    "accepted": None if counts is None else counts["accepted"],
                    "rejected": None if counts is None else counts["rejected"],
                    "reasons": None if counts is None else counts["rejection_reasons"],
                    "fallbacks": None if counts is None else counts["fallbacks"],
                    "rewrite_cost_usd": None if counts is None else counts["cost_usd"],
                    "segment_ms_p50": row["segment_ms_p50"],
                    "item_ms_p50": row["item_ms_p50"],
                    "calls_per_segment": row["model_calls_per_segment"],
                    "output_tokens_per_segment": row["output_tokens_per_segment"],
                    "cost_usd_per_1k_segments": row["cost_usd_per_1k_segments"],
                    "translation_cost_usd": row["cost_usd"],
                }
            )
    return out


def meaning_flags(folder: Path) -> list[dict[str, Any]]:
    """Items the judge says variant 2 changed the meaning of, against what scoring saw."""
    cards = {(c["item_id"], SHORT[c["variant"]]): c for c in _lines(folder / "scorecards.jsonl")}
    path = folder / "naturalness" / "2-vs-1.jsonl"
    out = []
    for pair in PAIRS:
        rows = [r for r in _lines(path) if r["pair"] == pair and r["judged"]]
        if not rows:
            continue
        flagged = [r for r in rows if 2 * r["meaning_changed_b"] >= r["judged"]]
        critic = [cards.get((r["item_id"], "2 +naturalize"), {}) for r in flagged]
        out.append(
            {
                "set": folder.name,
                "pair": pair,
                "judged": len(rows),
                "flagged_b": len(flagged),
                "flagged_a": sum(1 for r in rows if 2 * r["meaning_changed_a"] >= r["judged"]),
                "flagged_with_l1_failure": sum(1 for c in critic if c.get("failed_gates")),
                "flagged_with_major_or_critical": sum(
                    1
                    for c in critic
                    if (c.get("mqm_errors") or {}).get("major", 0)
                    + (c.get("mqm_errors") or {}).get("critical", 0)
                    >= 0.5
                ),
                "flagged_critic_scored": sum(1 for c in critic if c.get("mqm") is not None),
                "items": sorted(r["item_id"] for r in flagged),
            }
        )
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # Δ on Windows
    tables: dict[str, list[dict[str, Any]]] = {
        "naturalness": [],
        "scores": [],
        "paired": [],
        "naturalize": [],
        "meaning_flags": [],
    }
    for name in SETS:
        folder = HERE / name
        tables["naturalness"] += naturalness(folder)
        tables["scores"] += scores(folder)
        tables["paired"] += paired(folder)
        tables["naturalize"] += naturalize(folder)
        tables["meaning_flags"] += meaning_flags(folder)
    (HERE / "tables.json").write_text(json.dumps(tables, indent=2) + "\n", encoding="utf-8")

    print("## Naturalness (B against A)\n")
    print(
        _table(
            ["Set", "Pair", "B", "A", "Judged", "B win rate", "Interval", "p", "Ties %",
             "First won %", "A meaning %", "B meaning %", "Verdict", "Cost"],
            [
                [n["set"], n["pair"], n["b"], n["a"], f"{n['judged']}/{n['items']}",
                 _f(n["win_rate"]), f"[{_f(n['ci'][0])}, {_f(n['ci'][1])}]",
                 "<0.001" if n["p"] < 0.001 else f"{n['p']:.3f}", _f(n["ties"]),
                 _f(n["first_won"]), _f(n["meaning_a"]), _f(n["meaning_b"]), n["verdict"],
                 f"${n['cost_usd']:.2f}"]
                for n in sorted(
                    tables["naturalness"],
                    key=lambda n: (SETS.index(n["set"]), n["a"] == "own draft", n["b"],
                                   PAIRS.index(n["pair"])),
                )
            ],
        )
    )  # fmt: skip
    print("\n## Scores per variant\n")
    print(
        _table(
            ["Set", "Pair", "Variant", "L1 failed", "Adherence", "Consistency", "COMET", "MQM",
             "Major /500w", "Minor /500w", "Critical items", "Overall", "Critic cost"],
            [
                [s["set"], s["pair"], s["variant"], s["l1_failed"], _f(s["adherence"]),
                 _f(s["consistency"]), _f(s["comet"]), _f(s["mqm"]), _f(s["major"], 2),
                 _f(s["minor"], 2), "–" if s["critical_items"] is None else s["critical_items"],
                 _f(s["overall"]),
                 "–" if s["critic_cost_usd"] is None else f"${s['critic_cost_usd']:.2f}"]
                for s in tables["scores"]
            ],
        )
    )  # fmt: skip
    print("\n## Paired differences (B minus A)\n")
    shown = ("l1_failure_rate", "terminology_adherence", "metric", "mqm",
             "mqm_major_per_500_words", "mqm_minor_per_500_words", "overall")  # fmt: skip
    print(
        _table(
            ["Set", "Comparison", "Pair", "Metric", "N", "Δ", "Interval", "p"],
            [
                [c["set"], c["comparison"], c["pair"], c["metric"], c["n_paired"],
                 _f(c["delta"], 2), f"[{_f(c['ci_low'], 2)}, {_f(c['ci_high'], 2)}]",
                 _f(c["p_value"], 3)]
                for c in tables["paired"]
                if c["metric"] in shown and c["delta"] is not None
            ],
        )
    )  # fmt: skip
    print("\n## Naturalize pass, speed and cost\n")
    print(
        _table(
            ["Set", "Pair", "Variant", "Segments", "Rewritten", "Accepted", "Rejected",
             "Reasons", "Fallbacks", "Segment ms p50", "Calls / segment",
             "Output tokens / segment", "USD / 1k segments"],
            [
                [r["set"], r["pair"], r["variant"], r["segments"],
                 "–" if r["rewritten"] is None else r["rewritten"],
                 "–" if r["accepted"] is None else r["accepted"],
                 "–" if r["rejected"] is None else r["rejected"],
                 ", ".join(f"{k} {v}" for k, v in sorted((r["reasons"] or {}).items(),
                                                         key=lambda kv: -kv[1])) or "–",
                 "–" if r["fallbacks"] is None else r["fallbacks"],
                 _f(r["segment_ms_p50"], 0), _f(r["calls_per_segment"], 2),
                 _f(r["output_tokens_per_segment"], 0), _f(r["cost_usd_per_1k_segments"], 2)]
                for r in sorted(tables["naturalize"],
                                key=lambda r: (SETS.index(r["set"]), PAIRS.index(r["pair"])))
            ],
        )
    )  # fmt: skip
    print("\n## Meaning changes the judge flagged in variant 2 (against variant 1)\n")
    print(
        _table(
            ["Set", "Pair", "Judged", "Variant 2 flagged", "Variant 1 flagged",
             "Flagged with an L1 failure", "Flagged with MQM major or critical"],
            [
                [m["set"], m["pair"], m["judged"], m["flagged_b"], m["flagged_a"],
                 m["flagged_with_l1_failure"],
                 f"{m['flagged_with_major_or_critical']}/{m['flagged_critic_scored']}"
                 if m["flagged_critic_scored"] else "– (no critic)"]
                for m in tables["meaning_flags"]
            ],
        )
    )  # fmt: skip


if __name__ == "__main__":
    main()
