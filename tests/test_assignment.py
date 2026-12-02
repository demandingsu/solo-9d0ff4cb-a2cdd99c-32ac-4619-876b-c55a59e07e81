"""Tests for the two-segment headphone allocation solver."""
import itertools
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
import assignment  # noqa: E402
import engine  # noqa: E402


# The built-in demo roster mirrored by static/app.js (ASSIGN_DEMO_PEOPLE).
DEMO_PEOPLE = [
    {"id": "P1", "name": "林岚", "segments": [1, 2],
     "requirements": {"1": {"must": ["Vocal"], "forbid": ["Kick"]},
                     "2": {"must": ["Vocal"], "forbid": ["Bass"]}}},
    {"id": "P2", "name": "阿鼓", "segments": [1, 2],
     "requirements": {"1": {"must": ["Click"], "forbid": ["Bass"]},
                     "2": {"must": ["Bass"], "forbid": []}}},
    {"id": "P3", "name": "小弦", "segments": [1, 2],
     "requirements": {"1": {"must": ["Vocal"], "forbid": []},
                     "2": {"must": ["Vocal"], "forbid": []}}},
    {"id": "P4", "name": "阿键", "segments": [2],
     "requirements": {"2": {"must": ["Kick"], "forbid": []}}},
    {"id": "P5", "name": "阿和", "segments": [1],
     "requirements": {"1": {"must": ["Click"], "forbid": []}}},
]


def sample_state():
    return engine.parse_state(app_module.SAMPLE)


def parse_demo(issued=None):
    payload = {"people": DEMO_PEOPLE, "issued": issued or {}}
    people = assignment.parse_people(payload)
    return people, assignment.parse_issued(payload, people,
                                          list(sample_state().headphones))


def brute_optimum(state, people, issued=None):
    """Independent exhaustive reference: enumerate every segment injection."""
    issued = issued or {}
    pool = list(state.headphones.keys())
    heard = assignment.heard_by_headphone(state)

    def edges(person, seg):
        req = person.req[seg]
        base = [h for h in pool
                if assignment.matches(req, heard[h])]
        if person.id in issued and seg == 1:
            locked = issued[person.id]
            return [locked] if locked in base else []
        return base

    p1 = [p for p in people if 1 in p.segments]
    p2 = [p for p in people if 2 in p.segments]

    def injections(ps, seg):
        option_lists = [[(p.id, h) for h in edges(p, seg)] for p in ps]
        for combo in itertools.product(*option_lists):
            hids = [h for _, h in combo]
            if len(set(hids)) == len(hids):
                yield dict(combo)

    best = None
    for a1 in injections(p1, 1):
        for a2 in injections(p2, 2):
            cost = sum(
                1 for p in people
                if set(p.segments) == {1, 2}
                and a1.get(p.id) != a2.get(p.id))
            key = (cost, tuple(
                (p.id, a1.get(p.id, ""), a2.get(p.id, "")) for p in people))
            if best is None or key < best[0]:
                best = (key, a1, a2)
    return best


# ---------------------------------------------------------------------------
# Demo scenario and optimality
# ---------------------------------------------------------------------------

def test_demo_cross_segment_allocation_is_exact():
    state = sample_state()
    people, issued = parse_demo()
    result = assignment.solve_assignment(state, people, issued)

    assert result.feasible, result.reason
    assert result.dual_count == 3
    assert result.swap_count == 1  # only 阿鼓's candidate sets are disjoint
    brute = brute_optimum(state, people, issued)
    assert brute is not None and result.swap_count == brute[0][0]

    by_id = {r["person_id"]: r for r in result.rows}
    assert (by_id["P1"]["seg1"]["headphone"],
            by_id["P1"]["seg2"]["headphone"]) == ("Guitarist", "Guitarist")
    assert by_id["P1"]["swapped"] is False
    assert (by_id["P2"]["seg1"]["headphone"],
            by_id["P2"]["seg2"]["headphone"]) == ("Singer", "Bassist")
    assert by_id["P2"]["swapped"] is True
    assert (by_id["P3"]["seg1"]["headphone"],
            by_id["P3"]["seg2"]["headphone"]) == ("Drummer", "Drummer")
    assert by_id["P4"]["seg1"] is None
    assert by_id["P4"]["seg2"]["headphone"] == "Singer"  # only Kick feed
    assert by_id["P5"]["seg1"]["headphone"] == "Bassist"
    assert by_id["P5"]["seg2"] is None

    # Every emitted assignment is a verified match against open lines and
    # each segment is an injective headphone->person mapping.
    heard = assignment.heard_by_headphone(state)
    for seg in ("1", "2"):
        entries = result.segments[seg]
        hps = [e["headphone"] for e in entries]
        assert len(hps) == len(set(hps))
        for e in entries:
            assert e["ok"] is True
            assert e["missing"] == [] and e["leaking"] == []
            assert e["heard"] == heard[e["headphone"]]


def test_solver_is_deterministic():
    state = sample_state()
    people, issued = parse_demo()
    first = assignment.solve_assignment(state, people, issued).as_dict()
    second = assignment.solve_assignment(state, people, issued).as_dict()
    assert first["rows"] == second["rows"]


def test_tie_break_prefers_lexicographically_smallest_keep():
    # One dual person with empty lists: every headphone matches; cost 0 is
    # achieved by keeping the same pair, and H1/H1 wins the tie-break.
    state = engine.parse_state({
        "lines": [{"id": "L1", "source": "A", "targets": ["H1", "H2"]}],
        "headphones": [{"id": "H1", "must": [], "forbid": []},
                       {"id": "H2", "must": [], "forbid": []}],
    })
    people = assignment.parse_people({"people": [{
        "id": "P1", "name": "甲", "segments": [1, 2],
        "requirements": {"1": {"must": [], "forbid": []},
                        "2": {"must": [], "forbid": []}}}]})
    result = assignment.solve_assignment(state, people, {})
    assert result.feasible and result.swap_count == 0
    row = result.rows[0]
    assert row["seg1"]["headphone"] == "H1"
    assert row["seg2"]["headphone"] == "H1"


# ---------------------------------------------------------------------------
# Issuance records / re-arrangement
# ---------------------------------------------------------------------------

def test_registered_issuance_locks_seg1_and_triggers_rearrange():
    state = sample_state()
    people, _ = parse_demo()
    issued = {"P2": "Guitarist"}  # a valid but non-suggested handout
    result = assignment.solve_assignment(state, people, issued)

    assert result.feasible, result.reason
    assert result.swap_count == 3
    brute = brute_optimum(state, people, issued)
    assert brute is not None and result.swap_count == brute[0][0]

    by_id = {r["person_id"]: r for r in result.rows}
    assert by_id["P2"]["seg1"]["headphone"] == "Guitarist"
    assert by_id["P2"]["issued_seg1"] is True
    # The lock reshuffles the whole seg-1 board and raises the minimum swaps.
    seg1 = {e["person_id"]: e["headphone"] for e in result.segments["1"]}
    assert seg1 == {"P1": "Drummer", "P2": "Guitarist",
                    "P3": "Singer", "P5": "Bassist"}
    assert result.issued == {"P2": "Guitarist"}


def test_consistent_issuance_preserves_optimum_table():
    state = sample_state()
    people, _ = parse_demo()
    issued = {"P1": "Guitarist"}  # exactly the optimizer's seg-1 pick
    result = assignment.solve_assignment(state, people, issued)
    assert result.feasible and result.swap_count == 1
    by_id = {r["person_id"]: r for r in result.rows}
    assert by_id["P1"]["seg1"]["headphone"] == "Guitarist"
    assert by_id["P1"]["issued_seg1"] is True
    assert by_id["P2"]["swapped"] is True


def test_incompatible_issued_pair_is_infeasible_but_record_echoed():
    state = sample_state()
    people, _ = parse_demo()
    issued = {"P1": "Singer"}  # Singer still carries forbidden Kick on L2
    result = assignment.solve_assignment(state, people, issued)

    assert not result.feasible
    assert any("已发记录不符合首段名单" in f and "Kick" in f
               for f in result.failures)
    # The registered record is preserved in the response.
    assert result.issued == {"P1": "Singer"}
    assert result.people and result.people[0]["id"] == "P1"


def test_duplicate_issued_headphone_is_rejected_as_impossible():
    state = sample_state()
    people, _ = parse_demo()
    issued = {"P1": "Guitarist", "P3": "Guitarist"}
    result = assignment.solve_assignment(state, people, issued)
    assert not result.feasible
    assert any("Guitarist" in f and "两人" in f for f in result.failures)
    assert result.issued == {"P1": "Guitarist", "P3": "Guitarist"}


def test_issued_for_person_absent_from_seg1_is_reported():
    state = sample_state()
    people, _ = parse_demo()  # P4 only attends segment 2
    result = assignment.solve_assignment(state, people, {"P4": "Singer"})
    assert not result.feasible
    assert any("没有勾选首段进棚" in f for f in result.failures)
    assert result.issued == {"P4": "Singer"}


def test_issued_accepts_list_shape():
    state = sample_state()
    people = assignment.parse_people({"people": DEMO_PEOPLE})
    issued = assignment.parse_issued(
        {"issued": [{"person_id": "P2", "headphone_id": "Bassist"}]},
        people, list(state.headphones))
    assert issued == {"P2": "Bassist"}


# ---------------------------------------------------------------------------
# Infeasibility evidence and capacity
# ---------------------------------------------------------------------------

def test_no_matching_headphone_gives_line_level_evidence():
    state = engine.parse_state({
        "lines": [{"id": "L1", "source": "A", "targets": ["H1"]}],
        "headphones": [{"id": "H1", "must": [], "forbid": []}],
    })
    people = assignment.parse_people({"people": [{
        "id": "P1", "name": "甲", "segments": [1],
        "requirements": {"1": {"must": ["B"], "forbid": ["A"]}}}]})
    result = assignment.solve_assignment(state, people, {})
    assert not result.feasible
    assert any("P1" in f or "甲" in f for f in result.failures)
    assert any("缺必听 B" in f and "串入禁听 A" in f for f in result.failures)


def test_segment_headcount_over_pool_is_reported():
    state = engine.parse_state({
        "lines": [],
        "headphones": [{"id": f"H{i}", "must": [], "forbid": []}
                       for i in range(2)],
    })
    roster = [
        {"id": f"P{i}", "name": f"人{i}", "segments": [1],
         "requirements": {"1": {"must": [], "forbid": []}}}
        for i in range(3)
    ]
    people = assignment.parse_people({"people": roster})
    result = assignment.solve_assignment(state, people, {})
    assert not result.feasible
    assert any("3 人进棚" in f and "2 副耳机" in f for f in result.failures)


def test_hall_conflict_names_people_and_shared_headphone():
    state = engine.parse_state({
        "lines": [{"id": "L1", "source": "B", "targets": ["H1"]}],
        "headphones": [{"id": "H1", "must": [], "forbid": []},
                       {"id": "H2", "must": [], "forbid": []}],
    })
    roster = [
        {"id": "P1", "name": "甲", "segments": [1],
         "requirements": {"1": {"must": ["B"], "forbid": []}}},
        {"id": "P2", "name": "乙", "segments": [1],
         "requirements": {"1": {"must": ["B"], "forbid": []}}},
    ]
    people = assignment.parse_people({"people": roster})
    result = assignment.solve_assignment(state, people, {})
    assert not result.feasible
    assert any("甲、乙" in f and "H1" in f and "分不过来" in f
               for f in result.failures)


def test_closed_lines_are_not_checked():
    state = engine.parse_state({
        "lines": [
            {"id": "L1", "source": "A", "targets": ["H1"]},
            {"id": "L2", "source": "B", "targets": ["H1"], "closed": True},
        ],
        "headphones": [{"id": "H1", "must": [], "forbid": []}],
    })
    people = assignment.parse_people({"people": [{
        "id": "P1", "name": "甲", "segments": [1],
        "requirements": {"1": {"must": ["B"], "forbid": []}}}]})
    result = assignment.solve_assignment(state, people, {})
    assert not result.feasible
    assert any("没有符合名单的耳机" in f for f in result.failures)
    assert any("缺必听 B" in f for f in result.failures)


# ---------------------------------------------------------------------------
# Validation / caps
# ---------------------------------------------------------------------------

def test_more_than_six_people_rejected():
    payload = {"people": [
        {"id": f"P{i}", "name": f"人{i}", "segments": [1],
         "requirements": {"1": {"must": [], "forbid": []}}}
        for i in range(7)]}
    with pytest.raises(engine.ValidationError, match="6 人"):
        assignment.parse_people(payload)


def test_more_than_eight_pool_headphones_rejected():
    state = engine.parse_state({
        "lines": [],
        "headphones": [{"id": f"H{i}", "must": [], "forbid": []}
                       for i in range(9)],
    })
    with pytest.raises(engine.ValidationError, match="8 副"):
        assignment.parse_assignment({"people": []}, state)


def test_person_must_attend_at_least_one_segment():
    with pytest.raises(engine.ValidationError, match="至少要勾选一段"):
        assignment.parse_people({"people": [{
            "id": "P1", "name": "甲", "segments": [],
            "requirements": {}}]})


def test_bad_segment_number_rejected():
    with pytest.raises(engine.ValidationError):
        assignment.parse_people({"people": [{
            "id": "P1", "name": "甲", "segments": [3]}]})


def test_must_forbid_overlap_rejected_for_segment():
    with pytest.raises(engine.ValidationError, match="冲突"):
        assignment.parse_people({"people": [{
            "id": "P1", "name": "甲", "segments": [1],
            "requirements": {"1": {"must": ["A"], "forbid": ["A"]}}}]})


def test_duplicate_person_id_rejected():
    with pytest.raises(engine.ValidationError, match="人员编号重复"):
        assignment.parse_people({"people": [
            {"id": "P1", "name": "甲", "segments": [1]},
            {"id": "P1", "name": "乙", "segments": [2]},
        ]})


def test_issued_unknown_person_or_headphone_rejected():
    state = sample_state()
    people = assignment.parse_people({"people": DEMO_PEOPLE})
    with pytest.raises(engine.ValidationError, match="未登记的人员"):
        assignment.parse_issued({"issued": {"NOPE": "Singer"}},
                                people, list(state.headphones))
    with pytest.raises(engine.ValidationError, match="不在当前接法"):
        assignment.parse_issued({"issued": {"P1": "GhostHP"}},
                                people, list(state.headphones))


# ---------------------------------------------------------------------------
# Randomised optimality cross-check against brute force
# ---------------------------------------------------------------------------

def test_random_instances_match_brute_force():
    rng = random.Random(20261202)
    mics = ["M0", "M1", "M2", "M3"]
    for trial in range(120):
        n_hp = rng.randint(1, 4)
        hp_ids = [f"H{i}" for i in range(n_hp)]
        n_lines = rng.randint(0, 8)
        lines = []
        for i in range(n_lines):
            targets = rng.sample(hp_ids, rng.randint(1, n_hp))
            lines.append({"id": f"L{i}", "source": rng.choice(mics),
                          "targets": targets})
        hps = [{"id": h, "must": [], "forbid": []} for h in hp_ids]
        state = engine.parse_state({"lines": lines, "headphones": hps})

        n_people = rng.randint(1, 5)
        roster = []
        for i in range(n_people):
            segs = [s for s in (1, 2) if rng.random() < 0.7]
            if not segs:
                segs = [rng.choice((1, 2))]
            reqs = {}
            for seg in segs:
                must, forbid = [], []
                for m in mics:
                    roll = rng.random()
                    if roll < 0.25:
                        must.append(m)
                    elif roll < 0.5:
                        forbid.append(m)
                reqs[str(seg)] = {"must": must, "forbid": forbid}
            roster.append({"id": f"P{i}", "name": f"人{i}",
                           "segments": segs, "requirements": reqs})
        people = assignment.parse_people({"people": roster})

        result = assignment.solve_assignment(state, people, {})
        brute = brute_optimum(state, people, {})
        if brute is None:
            assert not result.feasible, (trial, roster, result.reason)
        else:
            assert result.feasible, (trial, result.reason)
            assert result.swap_count == brute[0][0], (
                trial, result.swap_count, brute[0][0], roster)
