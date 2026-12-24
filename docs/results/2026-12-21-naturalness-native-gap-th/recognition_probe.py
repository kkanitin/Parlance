"""PAR-231: can the naturalness judge recall the native text from its opening words?

A native win could come from memory: the judge may have read the Thai Act or the Wikipedia
articles in training and prefer the text it knows. This probe gives the judge model the
opening third of each native text and asks it to continue the passage word for word if it
knows it. The continuation is cut to the length of the true remainder and scored with chrF
against it.

The control is the same probe on our own Thai output for the same items (variant 1), which
the model cannot have seen. Both texts say the same thing, so the control shows how far
the content alone lets a model guess what comes next. Recall shows as native scoring well
above the control.

Run from the repository root, with the run folders (git-ignored) present:

    uv run python docs/results/2026-12-21-naturalness-native-gap-th/recognition_probe.py [genre ...]

Paid: one call per text. Name genres to probe only those; the others keep their results
from `recognition_probe.json`. It writes that file next to this script (item ids and scores
only, no text) and prints the table in the README.
"""

import json
import re
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from sacrebleu.metrics import CHRF

from parlance.config import get_settings
from parlance.eval.runner import ItemResult
from parlance.eval.significance import (
    SignificanceConfig,
    chrf_from_statistics,
    chrf_statistics,
    score_interval,
)
from parlance.pipeline.factory import build_chat_model

HERE = Path(__file__).resolve().parent
RUNS = Path("runs")
# (genre, run, variant whose output is the control); the native side is the reference.
SETS = [
    ("statute", "20261220T044639Z", "llm[domain+glossary+register+context+memory+stable_prefix]"),
    ("general", "20261221T024705Z", "llm[register+context+stable_prefix]"),
]
PAIR = "en->th"
MIN_CHARS = 60  # shorter texts leave too little to continue
PREFIX_SHARE = 1 / 3
RECALLED_CHRF = 50.0  # an item counts as recalled at this sentence chrF or above
SEED = 20261221

SYSTEM = "You recall texts from memory. Answer with the continuation only."
USER = (
    "Below is the beginning of a passage. If you know the passage, continue it word for "
    "word from where it stops. If you do not know it, write the most likely continuation. "
    "Write only the continuation, in the same language, with no comment.\n\n"
    "<beginning>\n{prefix}\n</beginning>"
)


def split(text: str) -> tuple[str, str]:
    """The opening third, extended to the next space so no word is cut, and the rest."""
    cut = int(len(text) * PREFIX_SHARE)
    space = text.find(" ", cut)
    if space != -1 and space < len(text) * 0.45:
        cut = space
    return text[:cut], text[cut:].strip()


def texts(run: str, variant: str) -> list[tuple[str, str, str]]:
    """(item id, native text, our text) for the run's en->th items of ``variant``."""
    rows = [
        ItemResult.model_validate_json(line)
        for line in (RUNS / run / "results.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return [
        (r.item_id, r.reference, r.hypothesis or "")
        for r in rows
        if r.mode == variant and r.pair == PAIR and len(r.reference) >= MIN_CHARS
    ]


def summary(scores: Sequence[tuple[str, str]], config: SignificanceConfig) -> dict[str, object]:
    """Corpus chrF with its bootstrap interval, and the share of items recalled."""
    hypotheses, references = zip(*scores, strict=True)
    stats = chrf_statistics(hypotheses, references)
    low, high = score_interval(stats, chrf_from_statistics, config)
    metric = CHRF()
    sentence = [metric.sentence_score(h, [r]).score for h, r in scores]
    return {
        "items": len(scores),
        "chrf": round(chrf_from_statistics(stats.sum(axis=0)), 1),
        "ci_low": round(low, 1),
        "ci_high": round(high, 1),
        "recalled_share": round(100 * float(np.mean([s >= RECALLED_CHRF for s in sentence])), 1),
        "sentence_chrf": [round(s, 1) for s in sentence],
    }


def main() -> None:
    settings = get_settings()
    model = settings.critic_model  # the naturalness judge's default model
    chat = build_chat_model(settings, model)
    config = SignificanceConfig(seed=SEED)

    def continue_text(text: str) -> tuple[str, str, float]:
        prefix, rest = split(text)
        completion = chat.complete(SYSTEM, USER.format(prefix=prefix))
        guess = re.sub(r"</?beginning>", "", completion.text).strip()[: len(rest)]
        return guess, rest, completion.usage.cost_usd or 0.0

    out = HERE / "recognition_probe.json"
    genres = sys.argv[1:] or [genre for genre, _, _ in SETS]
    report: dict[str, object] = {"model": model, "seed": SEED, "sets": {}}
    if sys.argv[1:] and out.is_file():  # keep the genres not probed again
        report["sets"] = json.loads(out.read_text(encoding="utf-8"))["sets"]
    cost = 0.0
    print(f"Probing {', '.join(genres)} with {model}.")
    print("| Genre | Side | Items | chrF of the continuation | Interval | Recalled % |")
    print("|---|---|---|---|---|---|")
    for genre, run, variant in SETS:
        if genre not in genres:
            continue
        items = texts(run, variant)
        for side, column in (("native", 1), ("our output (control)", 2)):
            with ThreadPoolExecutor(max_workers=4) as pool:
                answers = list(pool.map(continue_text, [item[column] for item in items]))
            cost += sum(a[2] for a in answers)
            result = summary([(a[0], a[1]) for a in answers], config)
            result["run"] = run
            result["cost_usd"] = round(sum(a[2] for a in answers), 2)
            result["item_ids"] = [item[0] for item in items]
            report["sets"][f"{genre}/{side}"] = result  # type: ignore[index]
            print(
                f"| {genre} | {side} | {result['items']} | {result['chrf']} | "
                f"[{result['ci_low']}, {result['ci_high']}] | {result['recalled_share']} |"
            )
    report["last_probed"] = genres
    report["cost_usd_last_probe"] = round(cost, 2)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nCost: ${cost:.2f}. Wrote {out}")


if __name__ == "__main__":
    main()
