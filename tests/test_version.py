"""Version consistency and CLI --version tests."""

from __future__ import annotations

import tomllib
from pathlib import Path

from photo_recycle import __app_name__, __version__
from photo_recycle.main import main


def test_version_matches_pyproject_and_cli_flag(capsys) -> None:
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    assert data["project"]["version"] == __version__

    rc = main(["--version"])
    assert rc == 0
    captured = capsys.readouterr()
    assert f"{__app_name__} {__version__}" in captured.out
