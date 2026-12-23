# The Thai translationese pack: the owner's review (PAR-238)

PAR-219 shipped the Thai pack `unreviewed`, and PAR-234 added its genre entries the same
way. PAR-238 (epic PAR-230) has a native speaker decide on every entry.

> **Scope.** This is the project owner's **self-review**: a native Thai speaker who also
> built the pipeline, not an independent linguist. It says whether the entries are right. It
> does not measure whether the pack improves a translation.

## Method

1. `review_sheet.py build` wrote one HTML page from `th.v2@a1466149` with 44 entries:
   10 patterns, their 10 before/after pairs, 12 set phrases, 9 native excerpts and 3 digit or
   list-ending conventions. `entries.json` lists their ids.
2. Beside each pattern with a counting rule, the page listed what the rule matches in native
   Thai: 48 Wikipedia paragraphs (`th-native-general-v0.1`) and 50 passages of the Life
   Insurance Act (`v0.3` tuning references). It suggested no answer.
3. The owner chose keep, fix or drop for every entry on 2026-12-23. `review_sheet.py check`
   refuses a file with a missing, repeated or unknown entry. The answers are in
   `decisions.csv`.

## Result

**43 kept, 0 fixed, 1 dropped.** The pack is now `th.v3`, status `self-reviewed`, reviewer
"project owner".

- **Dropped:** the pair of `literal_label`, รายละเอียดของผู้ถือกรมธรรม์ → ข้อมูลผู้เอาประกันภัย.
  The pattern was kept and needs a pair, so the owner chose a replacement from three
  proposed by Claude: วันที่ของการเกิด → วันเดือนปีเกิด (Date of Birth). The English label
  named in the pattern's text changed with it.
- **A note on a kept entry:** for the pair of `padding_verb` (ทำการตรวจสอบ → ตรวจสอบ) the
  owner wrote "Both are fine actually". The padded form is acceptable Thai to this reader,
  so a hit of that pattern is weak evidence of translation.

## Limits

- **The counting rules still match native text.** All were kept, and they match 28 times in
  the 48 Wikipedia paragraphs: `western_punctuation` 19, `nominal_chain` 5, `passive_thuk` 4.
  The 19 are all commas between the items of a list. The pattern rate stays a rough proxy,
  and on general text it does not show translationese (PAR-231).
- **One reader.** There is no second opinion and no agreement figure.
- **Earlier results are unchanged.** Runs that name `th.v1` or `th.v2` used the unreviewed
  pack. Nothing was re-run with `th.v3`.
