"""Deterministic source-target checks of numbers, amounts, IDs and dates (PAR-156).

The report's models (`FactReport`, `FactIssue`, `FactMention`) are in `parlance.models`.
"""

from parlance.fact_check.check import check_facts, compare_facts

__all__ = ["check_facts", "compare_facts"]
