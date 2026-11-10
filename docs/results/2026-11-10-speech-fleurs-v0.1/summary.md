# Speech eval: transcription and translation measured apart

- Sample: `data/public/speech-v0.1/sample.jsonl` (published human data, not re-reviewed by us: transcript = the FLoRes sentence the speaker read; reference = the FLoRes human translation of the same sentence)
- Transcriber: faster-whisper | models: {'en': 'large-v3-turbo', 'th': 'Vinxscribe/biodatlab-whisper-th-medium-faster'}
- Translation: mode `plain`, model `ollama_chat/qwen3:8b`

| Direction | Items | CER | WER | chrF (human transcript) | chrF (model transcript) | Lost to transcription | Repeated-text segments | Untranslated cues | Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| en->th | 40 | 2.3% | 5.1% | 50.4 | 49.8 | 0.5 | 0 | 0 | $0.0000 |
| th->en | 40 | 9.7% | 21.0% | 54.0 | 49.0 | 5.1 | 1 | 0 | $0.0000 |

CER/WER: model transcript vs the human transcript (micro-averaged, punctuation removed, CER without spaces). chrF: translation vs the human reference. 'Lost to transcription' = chrF from the human transcript minus chrF from the model transcript.
