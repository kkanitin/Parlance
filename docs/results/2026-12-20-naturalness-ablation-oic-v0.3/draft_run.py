"""PAR-221: a copy of a run whose naturalize variants hold their own drafts, before the rewrite.

Run from the repository root, with the run folder (git-ignored) present:

    uv run python docs/results/2026-12-20-naturalness-ablation-oic-v0.3/draft_run.py runs/<id>
    uv run parlance eval-naturalness runs/<id> --against runs/<id>-drafts --variant <V> ...

Variant 2 against variant 1 compares two different drafts as well as the rewrite: the
drafts are not identical from run to run, even at temperature 0. Judging each naturalize
variant against its own draft (`TranslationResult.naturalize.draft`) leaves only the
rewrite's effect. Items where the rewrite kept every draft have identical texts, which the
judge counts as a tie without a call.

It writes `runs/<id>-drafts/`: the manifest with `run_id` `<id>-drafts` (so the
naturalness report names it), and `results.jsonl` with each naturalize variant's rows,
the hypothesis replaced by the draft. Rows without a naturalize report keep their text.
"""

import json
import shutil
import sys
from pathlib import Path


def main() -> None:
    run = Path(sys.argv[1])
    out = run.with_name(f"{run.name}-drafts")
    out.mkdir(exist_ok=True)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    manifest["run_id"] = f"{manifest.get('run_id') or run.name}-drafts"
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    kept = replaced = 0
    with (
        (run / "results.jsonl").open(encoding="utf-8") as source,
        (out / "results.jsonl").open("w", encoding="utf-8") as target,
    ):
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            if "naturalize" not in row["mode"]:
                continue
            report = (row.get("result") or {}).get("naturalize")
            if report and report.get("draft") is not None:
                row["hypothesis"] = report["draft"]
                replaced += 1
            else:
                kept += 1
            target.write(json.dumps(row, ensure_ascii=False) + "\n")
    shutil.copy(run / "summary.md", out / "summary.md")
    print(f"Wrote {out}: {replaced} rows hold their draft, {kept} had no naturalize report")


if __name__ == "__main__":
    main()
