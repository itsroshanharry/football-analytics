from pathlib import Path

import pytest
from typer.testing import CliRunner

import faa
from faa.cli import app
from faa.config import WC2022_COMPETITION_ID, WC2022_SEASON_ID, Settings


def test_package_imports() -> None:
    assert faa.__version__


def test_cli_version() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert faa.__version__ in result.stdout


def test_settings_defaults_and_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAA_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("FAA_LLM_MODEL", raising=False)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.llm_model.startswith("prime:")
    assert s.llm_max_tokens > 0
    assert s.analyst_db_path == tmp_path / "analyst.duckdb"
    assert s.training_db_path == tmp_path / "training.duckdb"
    assert s.raw_dir == tmp_path / "raw"


def test_product_scope_constants() -> None:
    assert (WC2022_COMPETITION_ID, WC2022_SEASON_ID) == (43, 106)
