"""Stored schedules: equal problems share an answer, different problems never do."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from nshtn.schedule.cpsat import Schedule, ScheduleSpec, SolverParams, solve
from nshtn.schedule.store import SolveStore

SPEC = ScheduleSpec(steps=(0, 1), durations={0: 60, 1: 30}, edges=((0, 1, 0),), targets={1: (50, 1)})


def test_a_stored_schedule_is_the_solved_one(tmp_path: Path) -> None:
    store, params = SolveStore(tmp_path, "roads"), SolverParams(deterministic_time=1.0)
    solved = solve(SPEC, lambda a, b: 0, params)
    key = store.key(SPEC, params, None)
    assert store.get(key) is None
    store.put(key, solved, 1.5)
    assert store.get(key) == (solved, 1.5)


def test_the_key_covers_everything_the_answer_depends_on(tmp_path: Path) -> None:
    store, params = SolveStore(tmp_path, "roads"), SolverParams()
    key = store.key(SPEC, params, None)
    assert store.key(replace(SPEC, durations={1: 30, 0: 60}), params, None) == key  # order of a mapping
    others = [
        store.key(replace(SPEC, durations={0: 61, 1: 30}), params, None),
        store.key(replace(SPEC, now=5), params, None),
        store.key(SPEC, SolverParams(seed=1), None),
        store.key(SPEC, SolverParams(deterministic_time=1.0), None),
        store.key(SPEC, params, Schedule("FEASIBLE", start={0: 0, 1: 60})),
        SolveStore(tmp_path, "other roads").key(SPEC, params, None),
    ]
    assert len({key, *others}) == 7
