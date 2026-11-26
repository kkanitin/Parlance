"""Exact Claude token counts of translate.v2's stable prefix (PAR-175).

Sends each direction's prefix (the v2 system message built by `measure.py`, public
test-set text only) to Anthropic's free ``/v1/messages/count_tokens`` endpoint; no
generation, no cost. The key comes from ``ANTHROPIC_API_KEY`` (or ``.env``) and is never
printed. Adds ``prefix_tokens_claude`` to ``prefix_lengths.json``.

Run from the repository root:
``uv run python docs/results/2026-11-26-stable-prefix-length/count_tokens.py``
"""

import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).parent))
import measure  # sibling script

MODELS = ("claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5")
URL = "https://api.anthropic.com/v1/messages/count_tokens"


def main() -> None:
    load_dotenv()
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY is not set (environment or .env)")
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    out = Path(__file__).with_name("prefix_lengths.json")
    result = json.loads(out.read_text(encoding="utf-8"))
    for name, folder in measure.SETS.items():
        for row, system in zip(result["sets"][name], measure.prefixes(folder), strict=True):
            counts = {}
            for model in MODELS:
                body = {
                    "model": model,
                    "system": system,
                    "messages": [{"role": "user", "content": "x"}],
                }
                response = httpx.post(URL, headers=headers, json=body, timeout=30)
                response.raise_for_status()
                # The request also counts the one-word user message and message framing.
                counts[model] = response.json()["input_tokens"]
            row["prefix_tokens_claude"] = counts
            print(name, row["direction"], counts)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
