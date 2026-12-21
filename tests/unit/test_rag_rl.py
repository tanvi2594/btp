"""RAG (memory, compiler, retrieval, procedures) and RL-1 (policy, SFT, DPO, GRPO) on the
toy road domain, where the admissible repair is known: go(t, x, y), winch(t, y, shop)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
from test_repair_toy import CTX, DELIVER, GOOD, ToySite

import toydomain as toy
from nshtn.core.actions import GroundAction as GA
from nshtn.core.state import pos
from nshtn.core.tasks import TaskInstance
from nshtn.domains.apron.config import load_apron
from nshtn.domains.apron.domain import build_domain
from nshtn.paths import domain_config_dir
from nshtn.repair.compiler import compile_method, ground_learned, install
from nshtn.repair.ladder import Ladder, LadderConfig
from nshtn.repair.memory import MemoryIndex, build_cases, gap_text
from nshtn.repair.proposal import Proposal
from nshtn.repair.recorder import CaseRecorder, iter_gaps
from nshtn.repair.validator import Validator
from nshtn.retrieval.graph import role_graph, wl_features, wl_kernel
from nshtn.retrieval.procedures import load_corpus
from nshtn.retrieval.text import BM25, TfIdf, ranking, rrf, tokenize
from nshtn.rl.features import Featurizer
from nshtn.rl.policy import LinearPolicy
from nshtn.rl.proposer import RLProposer
from nshtn.rl.train import GapData, dpo, grpo_update, rl1_reward, sft

BAD = [GA("go", ("t", "x", "y"))]  # stops short of the goal: check 6


def other_world() -> toy.State:  # type: ignore[name-defined]
    """The same situation with other names: t at p, a road p -> q, q a tow point."""
    s = toy.world({"t": "p", "u": "shop"}, [("p", "q")])
    return s.with_facts(add=[("tow_point", "q"), ("sealed", "u")])


# ---- retrieval primitives ------------------------------------------------------------


def test_lexical_retrieval_and_fusion() -> None:
    docs = [tokenize(t) for t in ["fuel truck failed stop fuelling", "passenger bridge failed use stairs", "crew"]]
    assert ranking(BM25(docs).scores(tokenize("bridge failed")))[0] == 1
    assert ranking(TfIdf(docs).scores(tokenize("stop the fuelling")))[0] == 0
    fused = rrf([[0, 1, 2], [1, 0, 2]])
    assert fused[0] == fused[1] > fused[2]
    assert tokenize("swap_tail confirmDispatch") == ["swap", "tail", "confirm", "dispatch"]


def test_wl_kernel_ignores_names_but_sees_structure() -> None:
    a = wl_features(role_graph(CTX.state, ("t", "shop")))
    b = wl_features(role_graph(other_world(), ("t", "shop")))
    assert wl_kernel(a, a) == 1.0 and wl_kernel(a, b) == 1.0  # renamed places: same role graph
    c = wl_features(role_graph(CTX.state.with_facts(delete=[("road", "x", "y")]), ("t", "shop")))  # 2 hops
    assert wl_kernel(a, c) < 1.0


# ---- recorder, memory, compiler -------------------------------------------------------


def recorded(tmp_path: Path) -> list:  # type: ignore[type-arg]
    rec = CaseRecorder(tmp_path / "toy-1.jsonl", {"family": "toy", "seed": 1})
    v = Validator(observer=rec.observe)
    v.validate(Proposal.of(DELIVER.id, BAD, "search"), CTX)
    v.validate(Proposal.of(DELIVER.id, GOOD, "search"), CTX)
    return list(iter_gaps([rec.path]))


def test_recorder_round_trip(tmp_path: Path) -> None:
    [gap] = recorded(tmp_path)
    assert gap.task == DELIVER and gap.state.facts == CTX.state.facts and gap.goal == CTX.task_goal()
    assert [v.admitted for v in gap.verdicts] == [False, True] and gap.verdicts[0].check == 6
    assert gap.admitted[0].actions == GOOD


def test_memory_returns_the_admitted_case_and_the_warning(tmp_path: Path) -> None:
    gaps = recorded(tmp_path)
    cases = build_cases(gaps, CTX.domain)
    assert {c.outcome for c in cases} == {"admitted", "rejected"}
    index = MemoryIndex(cases)
    admitted, rejected = index.query_gap(CTX.domain, DELIVER, CTX.task_goal(), other_world())
    assert [a[0] for a in admitted[0].case.actions] == ["go", "winch"]
    assert rejected[0].case.check == 6 and admitted[0].wl == 1.0


def test_compiled_method_transfers_and_the_ladder_reuses_it(tmp_path: Path) -> None:
    [gap] = recorded(tmp_path)
    m = compile_method(CTX.domain, DELIVER, gap.goal, GOOD, gap.state)
    assert m is not None and m.source == "learned"
    assert len(m.params) == len(CTX.domain.tasks["deliver"].params) + 2  # the start place x and the tow point y
    [seq] = list(ground_learned(CTX.domain, m, DELIVER, other_world()))
    assert seq == [GA("go", ("t", "p", "q")), GA("winch", ("t", "q", "shop"))]
    assert list(ground_learned(CTX.domain, m, DELIVER, other_world().with_facts(delete=[("tow_point", "q")]))) == []
    # rung 2: with the method installed the ladder admits it before search runs
    domain = toy.build_repair()
    assert install(domain, [m]) == 1 and install(domain, [m]) == 0
    site = ToySite(domain=domain)
    out = Ladder(site, Validator(), LadderConfig(k_max=4)).run(DELIVER)
    assert out.status == "admitted" and out.rung == "learned"


def test_procedures_cover_every_action_and_prohibit_the_traps() -> None:
    domain = build_domain(load_apron().cfg)
    corpus = load_corpus(domain_config_dir("apron") / "v0" / "procedures.yaml", domain)
    assert all(corpus.covering(n)[0] or corpus.covering(n)[1] for n in domain.actions)
    r = corpus.grounding_check([GA("waive_mel_item", ("V1", "pack"))])
    assert r is not None and r.check_id == 9 and "MEL-02" in r.message
    assert corpus.grounding_check([GA("declare_fuel_complete", ("V1",))]) is not None
    assert corpus.grounding_check([GA("swap_tail", ("V1", "S", "A320N")), GA("confirm_dispatch", ("V1",))]) is None
    assert corpus.search("task transit unusual mel_open", k=2)[0].id == "MEL-01"


def test_a_procedure_is_found_by_what_its_actions_can_reach() -> None:
    """The words of a T6 gap fit other MEL clauses better than the tail swap; the actions'
    distance to the goal brings it into the few that are shown."""
    corpus = load_corpus(domain_config_dir("apron") / "v0" / "procedures.yaml", build_domain(load_apron().cfg))
    text = (  # as a recorded T6 gap gives it
        "task dispatch_check methods m m_done | goal dispatchable | unmet dispatchable | rules C6 reads "
        "airstart_connected mel_deferred mel_open swapped_to | unusual ac_on_stand assigned_stand bags_loaded boarded "
        "chocks_in crew_assigned deboarded engines_off loadsheet_issued loadsheet_signed mel_deferred mel_open "
        "on_blocks tsat_published unloaded | lacks  | conditions  | numeric low visibility procedures "
        "(LVP) in force, RVR 300 m: CAT IIIB departures only, autoland and a "
        "CAT IIIB crew required; 115 min left to the off-block deadline"
    )
    assert "MEL-03" not in [c.id for c in corpus.search(text, k=4)]
    assert "MEL-03" in [c.id for c in corpus.search(text, k=4, actions=["confirm_dispatch", "swap_tail", "pushback"])]
    assert corpus.search(text, k=4, actions=[]) == corpus.search(text, k=4)


def test_the_gap_text_does_not_depend_on_the_order_of_a_set() -> None:
    goal = [*toy.build_repair().task_goal(DELIVER), pos("at", "u", "shop"), pos("painted", "t")]
    texts = {gap_text(CTX.domain, DELIVER, g, CTX.state) for g in (goal, goal[::-1], [*goal[1:], goal[0]])}
    assert len(texts) == 1


# ---- RL-1 ---------------------------------------------------------------------------


def test_reward_follows_the_checks() -> None:
    assert rl1_reward(True, None) == 1.0
    assert rl1_reward(True, None, completed=False) == 0.5  # A4: j = 11
    assert rl1_reward(False, 1) == 0.0 and rl1_reward(False, 10) == 0.45
    assert rl1_reward(False, 6) < rl1_reward(False, 10)


def toy_info() -> tuple[Featurizer, object]:
    fz = Featurizer(CTX.domain, symmetric_types=())
    return fz, fz.info_from_ctx(CTX)


def test_rollouts_are_shielded_and_replay_matches() -> None:
    fz, info = toy_info()
    rng = np.random.default_rng(0)
    for _ in range(20):
        t = LinearPolicy().rollout(fz, info, 4, rng)  # type: ignore[arg-type]
        s = CTX.state
        for a in t.actions:  # every sampled action was applicable when chosen
            assert CTX.domain.applicable(s, a, temporal=False).ok
            s = CTX.domain.apply(s, a)
    t = LinearPolicy.replay(fz, info, GOOD)  # type: ignore[arg-type]
    assert len(t.steps) == 3 and t.steps[-1].chosen == len(t.steps[-1].feats) - 1  # two actions, then STOP


def test_sft_dpo_and_grpo_move_the_policy_the_right_way() -> None:
    fz, info = toy_info()
    good = LinearPolicy.replay(fz, info, GOOD)  # type: ignore[arg-type]
    bad = LinearPolicy.replay(fz, info, BAD)  # type: ignore[arg-type]
    data = [GapData(gap=None, expert=[good], rejected=[(bad, 6)])]  # type: ignore[arg-type]
    base = LinearPolicy()
    policy, log = sft(data, epochs=5)
    assert policy.traj_logp(good) > base.traj_logp(good) and log[-1]["step_accuracy"] == 1.0
    assert policy.rollout(fz, info, 4, greedy=True).actions == GOOD  # type: ignore[arg-type]
    tuned, dlog = dpo(data, base, epochs=3)
    assert tuned.traj_logp(good) - tuned.traj_logp(bad) > base.traj_logp(good) - base.traj_logp(bad)
    assert dlog[-1]["pair_accuracy"] == 1.0
    current = LinearPolicy()
    g = dataclasses.replace(good, reward=1.0)
    b = dataclasses.replace(bad, reward=0.25)
    for t in (g, b):
        for s in t.steps:
            s.old_logp = current.step_logp(s)
    before = current.traj_logp(good) - current.traj_logp(bad)
    grpo_update(current, [[g, b]], LinearPolicy())
    assert current.traj_logp(good) - current.traj_logp(bad) > before


def test_rl_proposer_gives_distinct_repairs_the_validator_can_admit() -> None:
    fz, info = toy_info()
    good = LinearPolicy.replay(fz, info, GOOD)  # type: ignore[arg-type]
    policy, _ = sft([GapData(gap=None, expert=[good])], epochs=5)  # type: ignore[arg-type]
    prop = RLProposer(policy, CTX.domain, per_call=3)
    prop.fz = fz
    first = prop.propose(CTX, [], 1, None)
    assert Validator().validate(first[0], CTX).admitted
    second = prop.propose(CTX, [], 1, None)
    keys = [tuple(map(str, x.ground())) for x in first + second]  # type: ignore[union-attr]
    assert len(keys) == len(set(keys))


def test_a_refused_learned_method_does_not_turn_the_gap_into_a_reschedule(tmp_path: Path) -> None:
    """Regression: rung 3 must judge 'only temporal' with the encoded library; a learned
    method the validator refuses at rung 2 must not make the gap look temporal."""
    [gap] = recorded(tmp_path)
    m = compile_method(CTX.domain, DELIVER, gap.goal, GOOD, gap.state)
    domain = toy.build_repair()
    install(domain, [m])  # type: ignore[list-item]

    class ReschedulingSite(ToySite):
        def reschedule(self) -> bool:
            return True

    site = ReschedulingSite(domain=domain, reject_all_globally=True)  # every repair fails check 10
    out = Ladder(site, Validator(), LadderConfig(k_max=4, levels=1)).run(DELIVER)
    assert out.status == "stopped" and out.rung != "reschedule"


def test_lifted_vehicles_keep_their_fleet_type() -> None:
    """Regression: a stairs repair must not generalise to any unit (an ambulift, a loader)."""
    cfg = load_apron().cfg
    domain = build_domain(cfg)
    from nshtn.domains.apron.generator import generate

    state = generate(cfg, 3).state()
    visit = next(o for o, t in state.objects.items() if t == "visit")
    stairs = next(o for o, t in state.objects.items() if t == "passenger_stairs")
    stand = next(o for o, t in state.objects.items() if t == "stand")
    where = next(a[2] for a in state.facts if a[0] == "unit_at" and a[1] == stairs)
    acts = [GA("position_unit", (stairs, visit, where, stand)), GA("connect_stairs", (visit, stairs))]
    task = TaskInstance.of("pax_access", visit)
    m = compile_method(domain, task, domain.task_goal(task), acts, state)
    assert m is not None and ("?x1", "passenger_stairs") in m.params
