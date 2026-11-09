"""Terminology QA: check existing translations against the glossary, with no model call."""

from parlance.terminology_qa.check import (
    PairReport,
    TermFinding,
    TerminologyChecker,
    TerminologyQaRequest,
    check_pair,
)

__all__ = ["PairReport", "TermFinding", "TerminologyChecker", "TerminologyQaRequest", "check_pair"]
