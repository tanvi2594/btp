from __future__ import annotations

from pathlib import Path

import pytest

from nshtn.config import CalibrationError, FrozenModel, load_config, resolve_placeholders, todo_report


class Cfg(FrozenModel):
    stands: int
    limits: dict[str, float]
    speeds: list[float]


YAML = """
stands: 10
limits: {wind_kt: {value: 40, todo: "loader wind limit"}, cabin_c: 27}
speeds: [5, {value: 7.5, todo: "tug speed"}]
"""


def write(tmp_path: Path, text: str = YAML) -> Path:
    path = tmp_path / "cfg.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_placeholders_resolved_and_reported(tmp_path: Path) -> None:
    loaded = load_config(write(tmp_path), Cfg)
    assert loaded.cfg.limits == {"wind_kt": 40, "cabin_c": 27}
    assert loaded.cfg.speeds == [5, 7.5]
    assert [(t.path, t.todo) for t in loaded.todos] == [
        ("limits.wind_kt", "loader wind limit"),
        ("speeds[1]", "tug speed"),
    ]
    assert len(todo_report(loaded)) == 2


def test_strict_calibration_refuses_placeholders(tmp_path: Path) -> None:
    with pytest.raises(CalibrationError, match="2 uncalibrated"):
        load_config(write(tmp_path), Cfg, strict_calibration=True)
    clean = write(tmp_path, "stands: 1\nlimits: {}\nspeeds: []\n")
    assert load_config(clean, Cfg, strict_calibration=True).todos == ()


def test_unknown_keys_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        load_config(write(tmp_path, "stands: 1\nlimits: {}\nspeeds: []\nextra: 3\n"), Cfg)


def test_mapping_with_more_keys_is_not_a_placeholder() -> None:
    value, todos = resolve_placeholders({"a": {"value": 1, "todo": "x", "unit": "s"}})
    assert value == {"a": {"value": 1, "todo": "x", "unit": "s"}} and todos == []
