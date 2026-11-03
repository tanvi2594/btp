"""STRIPS regression is the exact weakest precondition:
s ⊨ R(G, a1..ak)  iff  a1..ak is executable from s and G holds afterwards."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from nshtn.core.actions import ActionSchema, GroundedAction
from nshtn.core.regression import regress, regress_through
from nshtn.core.state import Atom, Literal, State

ATOMS: list[Atom] = [("p", str(i)) for i in range(5)]

literal = st.builds(Literal, st.sampled_from(ATOMS), st.booleans())
atom_set = st.sets(st.sampled_from(ATOMS), max_size=3)


@st.composite
def action(draw: st.DrawFn) -> GroundedAction:
    schema = ActionSchema(
        f"a{draw(st.integers(0, 10**6))}",
        (),
        pre=tuple(draw(st.sets(literal, max_size=3))),
        add=tuple(draw(atom_set)),
        delete=tuple(draw(atom_set)),
    )
    return schema.ground(())


def run(state: State, actions: list[GroundedAction]) -> State | None:
    for a in actions:
        if not state.holds_all(a.pre):
            return None
        state = state.apply(a)
    return state


@settings(max_examples=400, deadline=None)
@given(
    actions=st.lists(action(), max_size=4),
    goal=st.sets(literal, max_size=3),
    facts=st.sets(st.sampled_from(ATOMS)),
)
def test_regression_is_exact_weakest_precondition(
    actions: list[GroundedAction], goal: set[Literal], facts: set[Atom]
) -> None:
    state = State.build({}, facts)
    pre = regress_through(goal, actions)
    end = run(state, actions)
    achieved = end is not None and end.holds_all(goal)
    satisfied = pre is not None and state.holds_all(pre)
    assert satisfied == achieved


def test_regress_examples() -> None:
    a = ActionSchema("a", (), pre=(Literal(("q",)),), add=(("g",),), delete=(("h",),)).ground(())
    assert regress({Literal(("g",))}, a) == {Literal(("q",))}
    assert regress({Literal(("h",))}, a) is None  # destroys the goal
    assert regress({Literal(("h",), False)}, a) == {Literal(("q",))}  # achieves the negative goal
    assert regress({Literal(("q",), False)}, a) is None  # needs q before and not-q kept
    assert regress_through({Literal(("g",)), Literal(("g",), False)}, []) is None
