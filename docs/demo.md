# The 5-minute demo

Shows Parlance end to end on a laptop, from a fresh clone. It needs Docker. An API key is
optional: [without one](#without-an-api-key), every step still has something to show.

All demo data is **synthetic**: the glossary, the translation memory, the review sheet and
the 10 saved test sentences were written for testing, and no native speaker has reviewed
them. They show how Parlance works, not how good it is. The quality numbers in step 4 come
from a separate 311-item test set of public Thai insurance law, which is **LLM-reviewed,
not native-reviewed**.

- [Set up](#set-up)
- [Talk track](#talk-track)
- [Without an API key](#without-an-api-key)
- [Without Docker](#without-docker)
- [Run it again](#run-it-again)

## Set up

```bash
cp .env.example .env            # optional: set ANTHROPIC_API_KEY for live translation
docker compose up -d --build    # Postgres, migrations, and the app on port 8000
docker compose exec app parlance demo seed
```

`demo seed` loads the glossary (30 terms) and the translation memory (24 segments), both
directions included, and lists the pages to open. Use it on a demo database: it overwrites
glossary terms that have the same ids (`ins-001`, …).

Open these in tabs before you start:

1. [Translate](http://localhost:8000/ui/translate)
2. [Terminology QA](http://localhost:8000/ui/qa)
3. [Eval results: the ablation](http://localhost:8000/ui/results/results/2026-11-08-ablation-oic-v0.2)
4. [Review](http://localhost:8000/ui/review)

## Talk track

### 0:00 The problem (30 seconds)

> "Policy" can be นโยบาย, a government policy, or กรมธรรม์, an insurance policy. In a
> contract, the wrong one changes the meaning. A professional translator works with an
> approved glossary and past translations. Parlance gives a model the same things, and then
> measures whether each one helps.

### 0:30 Translate: plain, then full (90 seconds)

On **Translate**, choose English → Thai and the `insurance` domain, and paste:

```text
The deductible does not apply to claims for windscreen damage.
```

1. Mode **plain**: the model gets no context. In the saved run it wrote ค่าเสียหายส่วนแรก
   for "deductible". That is understandable, but it is not the approved term.
2. Mode **full**: it wrote ความเสียหายส่วนแรก, the approved one.
3. Point at **Context used**: the glossary terms that were in the prompt, whether the output
   used them, and the similar approved translation it followed.

> The model is good. It just can't know which term this customer approved.

A live answer can differ from the saved one. If `plain` gets the term right, say so and open
the [saved outputs](http://localhost:8000/ui/results/results/2026-12-25-demo-smoke/items/syn-002).

### 2:00 Term check (30 seconds)

On **Terminology QA**, choose English → Thai and paste this pair. The error is planted: in
the saved run, Sonnet 5.5 translated "policy" correctly even in `plain`.

```text
The insured must read the policy.
ผู้เอาประกันภัยต้องอ่านนโยบาย
```

> This check makes no model call, so it can run on every translation, including ones
> Parlance didn't make. It finds the banned word and names the approved one.

### 2:30 Eval results (60 seconds)

On the **ablation** run, scroll to **Feature contribution**. Each row removes one piece of
context and measures the difference, with a 95% interval.

> Into Thai, translation memory adds 3.6 chrF, from 3.0 to 4.4. The glossary adds 7 points
> of term accuracy, from 5 to 10. Domain wording, register and preceding text show no
> measurable effect on their own, and I kept that result in.

Say the limit too: the test set's references were reviewed by an LLM, not a native speaker.

### 3:30 Review and write back (60 seconds)

On **Review**, enter a name and load `data/demo/review_sheet.csv` from your clone. Two of
its three machine outputs have planted errors.

1. **The policy sentence:** replace นโยบาย with กรมธรรม์ and save the correction.
2. **The premium sentence:** the fact check lists the wrong amount, 15,200 instead of
   12,500. Fix it and save.
3. **The last sentence** is fine: approve it.

Back on **Translate**, in `full`, translate a similar sentence:

```text
The insured must read the policy before renewing.
```

> The correction is now in translation memory, so the next translation can follow it.

### 4:30 Limits and what's next (30 seconds)

> Three honest limits. The insurance test set is LLM-reviewed, so a native review is the
> next step. Flagging which segments need a human is not good enough yet to skip most of the
> review. And the app has no login: it runs behind the customer's own gateway.

More: the [case study](case-study.md) and the [results](results.md).

## Without an API key

Leave the key out of `.env`. Everything works except live translation, which says that the
key is missing. The other steps stay the same. To add a key later, put it in `.env` and run
`docker compose up -d` again, so the app reads it.

- **Translate:** show the saved
  [plain, glossary and full outputs](http://localhost:8000/ui/results/results/2026-12-25-demo-smoke/items)
  instead. Item `syn-002` is the sentence from the talk track.
- **Context used:** print the prompt that would be sent, with its glossary terms and memory
  examples:

  ```bash
  docker compose exec app parlance translate --dry-run --mode full --from en --to th "The deductible does not apply to claims for windscreen damage."
  ```

- **After the review:** the same command with the last sentence shows your correction as a
  memory example:

  ```bash
  docker compose exec app parlance translate --dry-run --mode full --from en --to th "The insured must read the policy before renewing."
  ```

## Without Docker

With only [uv](https://docs.astral.sh/uv/) you can show the prompt, the term check, the fact
check and the eval results. The Translate, Review and Terminology QA pages need Postgres.

```bash
uv sync
uv run parlance translate --dry-run --mode full --from en --to th --glossary-csv data/glossary.csv --memory-file data/translation_memory.csv "The deductible does not apply to claims for windscreen damage."
uv run parlance qa --from en --to th --glossary-csv data/glossary.csv "The insured must read the policy." "ผู้เอาประกันภัยต้องอ่านนโยบาย"
uv run parlance facts --from en --to th "The premium of THB 12,500 is due on 15 January 2027." "เบี้ยประกันภัยจำนวน 15,200 บาท ครบกำหนดชำระในวันที่ 15 มกราคม 2570"
```

For the Eval results page, start the app with `uv run parlance serve` and open
<http://localhost:8000/ui/results>.

## Run it again

`demo seed` is safe to repeat, but your corrections stay in translation memory, so a second
run of the review step replaces them instead of adding new ones. For a clean start on a
database that holds **only demo data**, delete it and seed again:

```bash
docker compose down -v          # deletes this stack's database and local eval runs
docker compose up -d
docker compose exec app parlance demo seed
```
