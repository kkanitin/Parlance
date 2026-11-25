# Glossary extraction fixture (synthetic)

30 English→Thai insurance sentence pairs written for this repository to test
`parlance.glossary.extraction` (PAR-68). **Synthetic**: no customer or public document
went into it. **Unreviewed**: no native speaker has checked the Thai.

| File | Contents |
|---|---|
| `pairs.csv` | 30 pairs in the translation memory format (`origin: synthetic`) |

Planted term pairs (each in 4 to 9 pairs): policyholder, premium, sum insured, claim,
waiting period, grace period, deductible. "claim" has two translations,
การเรียกร้องค่าสินไหมทดแทน (6 pairs) and เคลม (3 pairs), so the less frequent one must
come back as an alternative. "sum" and "insured" only occur inside "sum insured", so
neither may be reported on its own. `tests/unit/test_glossary_extraction.py` relies on
these counts; change the file and the test together.
