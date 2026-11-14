from pathlib import Path

from typer.testing import CliRunner

from parlance import cli

GLOSSARY_CSV = Path(__file__).resolve().parents[2] / "data" / "glossary.csv"


def _dry_run(*extra: str) -> str:
    args = ["translate", "--dry-run", "--glossary-csv", str(GLOSSARY_CSV), *extra]
    result = CliRunner().invoke(cli.app, [*args, "The insured must pay the premium."])
    assert result.exit_code == 0, result.output
    return result.output


def test_dry_run_with_custom_features_shows_only_their_sections() -> None:
    output = _dry_run("--features", "domain,register", "--mode", "full")
    assert "warning: --features overrides --mode full; running llm[domain+register]" in output
    assert "Domain: insurance" in output
    assert "Register:" in output
    assert "Required terminology" not in output


def test_dry_run_leave_one_out_mode_omits_its_section() -> None:
    output = _dry_run("--mode", "full-minus-register")
    assert "Register:" not in output
    assert "Required terminology" in output
    assert "Domain: insurance" in output


def test_unknown_feature_is_a_clean_cli_error() -> None:
    args = ["translate", "--dry-run", "--glossary-csv", str(GLOSSARY_CSV)]
    result = CliRunner().invoke(cli.app, [*args, "--features", "glossary,magic", "Hi."])
    assert result.exit_code == 2
    assert "magic" in result.output
    assert "Traceback" not in result.output


def test_empty_feature_set_is_a_clean_cli_error() -> None:
    args = ["translate", "--dry-run", "--glossary-csv", str(GLOSSARY_CSV)]
    result = CliRunner().invoke(cli.app, [*args, "--features", ",", "Hi."])
    assert result.exit_code == 2
    assert "no features given" in result.output


def test_a_scanned_pdf_is_a_clean_cli_error() -> None:
    scanned = Path(__file__).resolve().parents[1] / "fixtures" / "documents" / "scanned_en.pdf"
    args = ["translate", "--dry-run", "--glossary-csv", str(GLOSSARY_CSV), "--file", str(scanned)]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 2
    assert "no text layer" in result.output
    assert "Traceback" not in result.output
