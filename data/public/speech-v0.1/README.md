# speech v0.1: Thai↔English read-speech sample (FLEURS)

A small sample for measuring transcription and translation apart
(`parlance speech-eval`, PAR-92). Each item is one recording of a person
reading a sentence aloud, with the human transcript of that sentence and a
human translation of it into the other language.

> **Status: published human data, not re-reviewed by us.** The transcript is
> the FLoRes-200 sentence the speaker was asked to read, and the reference is
> the FLoRes-200 human translation of the same sentence. Nobody on this project
> listened to the audio or checked the texts. A speaker who misread a word
> makes the transcript wrong for that recording, and that counts against the
> transcriber. Every item carries this status in its `review_status` field.

## Files

| File | Content |
|---|---|
| `sample.jsonl` | 80 items: 40 th→en (Thai speech) and 40 en→th (English speech). Different sentences in each direction. |

The audio is not in the repository. `uv run parlance speech-eval prepare`
downloads it into the git-ignored `data/raw/fleurs/` and checks each file
against `audio_sha256`.

Fields per line: `id` (`fleurs-test-<sentence id>-<spoken language>`),
`source_lang`, `target_lang`, `audio` (path under the audio directory),
`audio_sha256`, `transcript` (what was read), `reference` (human translation),
`origin`, `review_status`.

## Source

- **Google FLEURS**, `google/fleurs` on Hugging Face, pinned to dataset commit
  `70bb2e84b976b7e960aa89f1c648e09c59f894dd`; subsets `th_th` and `en_us`.
  Licence: CC-BY 4.0. Conneau et al., *FLEURS: Few-shot Learning Evaluation
  of Universal Representations of Speech* (2022).
- The sentences are from **FLoRes-200** (NLLB Team et al., 2022), published
  under CC-BY-SA 4.0. Same sentence id = same sentence in every language,
  which is how the reference translation is found.

## How it was drawn

`src/parlance/eval/speech_sample.py: choose_sample`, deterministic:

- **Test split only.** It shares no sentence with the FLEURS train split
  (checked: 0 overlap for `th_th` and `en_us`). The Thai default model,
  Thonburian Whisper, was fine-tuned on data that includes FLEURS train, so the
  test split keeps the sample held out from it.
- Sentence ids present in both languages, 80 drawn with seed 92: the first
  40 read in Thai, the other 40 read in English.
- The first recording listed for each sentence (FLEURS has several speakers
  per sentence), so one speaker per item.

To rebuild it, delete `sample.jsonl` and run `speech-eval prepare`. A test
(`tests/unit/test_speech_eval.py`) covers the draw on fixed input; the
committed file is what the published results used (sha256 in each run's
`run.json`).

## Limits

- Read speech in a quiet setting, general-domain sentences (news, travel,
  science). Real calls are spontaneous, noisier, and use insurance terms.
- 40 items per direction is enough to see a large gap, not to rank close
  models.
- Numbers written as digits in the transcript and spoken as words (or the
  reverse) count as transcription errors.
