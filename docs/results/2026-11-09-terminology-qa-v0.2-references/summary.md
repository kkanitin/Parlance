# Terminology QA

> Pairs: `data/public/v0.2/test_set.jsonl` · glossary: `data/public/v0.2/glossary.csv`
> A term counts as missed only against the approved glossary: a legitimate synonym in the target shows up as a miss.

- Pairs checked: 622 (387 contain glossary terms)
- Glossary terms found in sources: 856
- Term accuracy: 95.2% (815 hit, 41 missed; micro-averaged)
- Forbidden variants found: 0 (in 0 pairs)

## By direction

| Direction | Pairs | Terms found | Term accuracy | Forbidden |
| --- | ---: | ---: | ---: | ---: |
| en-GB->th-TH | 311 | 418 | 97.1% | 0 |
| th-TH->en-GB | 311 | 438 | 93.4% | 0 |

## Terms missed most often

| Term | Source term | Approved target | Missed |
| --- | --- | --- | ---: |
| pub-010~rev | ใบอนุญาต | license | 14 |
| pub-006~rev | นายหน้าประกันชีวิต | life insurance broker | 4 |
| pub-007 | life insurance business | ธุรกิจประกันชีวิต | 4 |
| pub-021~rev | งบการเงิน | financial statement | 4 |
| pub-001 | insured | ผู้เอาประกันภัย | 2 |
| pub-017 | actuary | นักคณิตศาสตร์ประกันภัย | 2 |
| pub-026~rev | ล้มละลาย | bankrupt | 2 |
| pub-008 | life insurance contract | สัญญาประกันชีวิต | 1 |
| pub-009 | Registrar | นายทะเบียน | 1 |
| pub-013 | capital fund | เงินกองทุน | 1 |

## Forbidden variants found

None.
