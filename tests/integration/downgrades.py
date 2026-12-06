"""Opt-in for migration downgrade tests: they drop tables, and every row in them.

The integration tests run against the database ``PARLANCE_DATABASE_URL`` names, by default
the app's own Postgres. A downgrade test drops the tables of every later migration (0005's
scorecards, 0006's recorded experiments) before upgrading again, so it runs only when
``PARLANCE_TEST_DOWNGRADES=1`` says the database is a throwaway one (CI sets it).
"""

import os

import pytest

DOWNGRADES_VARIABLE = "PARLANCE_TEST_DOWNGRADES"

drops_tables = pytest.mark.skipif(
    os.environ.get(DOWNGRADES_VARIABLE) != "1",
    reason=f"drops tables and their rows; set {DOWNGRADES_VARIABLE}=1 on a throwaway database",
)
