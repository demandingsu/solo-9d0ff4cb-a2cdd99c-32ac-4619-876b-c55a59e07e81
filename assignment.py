"""Headphone allocation across the two back-to-back recording segments.

Scenario
--------
Two recording segments (首段 / 第二段) are close together in the same
studio.  The engineer has at most ``MAX_POOL_HEADPHONES`` physical headphone
pairs wired in the current send setup (the headphone ids registered in the
drill state — the targets of the open send lines).  At most
``MAX_PEOPLE`` performers enter the booth; each performer says in which
segment(s) they attend and, for every segment they attend, which mics they
must hear and which they must not hear.

A headphone *matches* a segment requirement when, against the **currently
open** send lines only:

* every required mic reaches that headphone through at least one open line;
* no forbidden mic reaches it through any open line.

For every segment each attending person gets one matching headphone and one
headphone is never assigned to two people in the same segment.  Performers
who attend both segments should keep the same pair whenever possible: the
primary objective is to minimise the number of dual-segment people who have
to switch headphones between segments.

The engineer may also register headphones already handed out for segment 1
(``issued``).  Those people keep exactly the registered pair in segment 1
during re-arrangement, and the registered pair must itself match the
segment-1 list; otherwise the arrangement is reported impossible and the
issuance records are left untouched by the caller.

The solver is an exact memoised DFS over people with bitmasks of the
headphones already used in each segment.  Bounds are tiny (6 people, 8
headphones, 2 segments) so the whole search is instantaneous and the
returned optimum is exact; among equally good optima the deterministic
lexicographically smallest assignment is returned.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import engine

MAX_PEOPLE = 6
MAX_POOL_HEADPHONES = 8
SEGMENTS = (1, 2)


@dataclass(frozen=True)
class SegmentReq:
    must: tuple[str, ...] = ()
    forbid: tuple[str, ...] = ()


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    segments: tuple[int, ...]
    req: dict[int, SegmentReq]


@dataclass
class AssignmentResult:
    feasible: bool
    swap_count: int = 0
    dual_count: int = 0
    reason: str = ""
    failures: list[str] = field(default_factory=list)
    people: list[dict] = field(default_factory=list)
    issued: dict[str, str] = field(default_factory=dict)
    pool: list[dict] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    segments: dict[str, list[dict]] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "feasible": self.feasible,
            "swap_count": self.swap_count,
            "dual_count": self.dual_count,
            "reason": self.reason,
            "failures": self.failures,
            "people": self.people,
            "issued": self.issued,
            "pool": self.pool,
            "rows": self.rows,
            "segments": self.segments,
            "max_people": MAX_PEOPLE,
            "max_headphones": MAX_POOL_HEADPHONES,
        }


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def _parse_segments(raw) -> tuple[int, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        raise engine.ValidationError("人员进棚段必须是数组（1、2）")
    out: list[int] = []
    for item in items:
        if isinstance(item, bool):
            raise engine.ValidationError("进棚段只能是 1 或 2")
        if isinstance(item, int):
            seg = item
        elif isinstance(item, str) and item.strip() in {"1", "2"}:
            seg = int(item.strip())
        else:
            raise engine.ValidationError(f"进棚段只能是 1 或 2，收到：{item!r}")
        if seg not in SEGMENTS:
            raise engine.ValidationError(f"只有两段录音（1、2），收到段号 {seg}")
        if seg not in out:
            out.append(seg)
    return tuple(sorted(out))


def _req_from(raw_person: dict, seg: int) -> SegmentReq:
    """Read per-segment lists from nested ``requirements`` or flat fields."""
    nested = raw_person.get("requirements")
    raw_req = None
    if isinstance(nested, dict):
        raw_req = nested.get(str(seg), nested.get(seg))
    if raw_req is None:
        must = raw_person.get(f"must{seg}", raw_person.get(f"must_seg{seg}", []))
        forbid = raw_person.get(
            f"forbid{seg}", raw_person.get(f"forbid_seg{seg}", []))
    elif isinstance(raw_req, dict):
        must = raw_req.get("must", [])
        forbid = raw_req.get("forbid", [])
    else:
        raise engine.ValidationError(
            f"第 {seg} 段的名单格式错误，应为 {{\"must\": [...], \"forbid\": [...]}}")
    label = f"人员「{raw_person.get('name', raw_person.get('id', '?'))}」第{seg}段"
    must_list = tuple(engine._clean_mic_list(must, f"{label}必听"))
    forbid_list = tuple(engine._clean_mic_list(forbid, f"{label}禁听"))
    overlap = [m for m in must_list if m in forbid_list]
    if overlap:
        raise engine.ValidationError(
            f"{label}的必听与禁听名单冲突：{'、'.join(overlap)}")
    return SegmentReq(must=must_list, forbid=forbid_list)


def parse_people(payload: dict) -> list[Person]:
    raw_people = payload.get("people")
    if raw_people is None:
        return []
    if not isinstance(raw_people, list):
        raise engine.ValidationError("people 必须是数组")
    if len(raw_people) > MAX_PEOPLE:
        raise engine.ValidationError(
            f"分配表最多登记 {MAX_PEOPLE} 人，当前 {len(raw_people)} 人")

    people: list[Person] = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_people):
        if not isinstance(raw, dict):
            raise engine.ValidationError(f"第 {i + 1} 位人员格式错误")
        pid = engine.clean_name(raw.get("id")) or f"P{i + 1}"
        if pid in seen:
            raise engine.ValidationError(f"人员编号重复：{pid}")
        seen.add(pid)
        name = engine.clean_name(raw.get("name")) or pid

        segments = _parse_segments(raw.get("segments"))
        if not segments:
            # Convenience: explicit seg1/seg2 booleans.
            seg_flags = []
            if bool(raw.get("seg1", raw.get("in_seg1", False))):
                seg_flags.append(1)
            if bool(raw.get("seg2", raw.get("in_seg2", False))):
                seg_flags.append(2)
            segments = tuple(seg_flags)
        if not segments:
            raise engine.ValidationError(
                f"人员「{name}」至少要勾选一段进棚（首段或第二段）")

        req = {seg: _req_from(raw, seg) for seg in segments}
        people.append(Person(id=pid, name=name, segments=segments, req=req))
    return people


def parse_issued(payload: dict, people: list[Person],
                 pool: list[str]) -> dict[str, str]:
    """Normalise the segment-1 issuance record.

    Accepts ``{"P1": "H1"}`` or a list of ``{"person": "P1",
    "headphone": "H1"}`` rows (also ``person_id``/``hp`` keys).
    """
    raw = payload.get("issued", {})
    if raw is None:
        return {}
    records: list[tuple[str, str]] = []
    if isinstance(raw, dict):
        for pid, hid in raw.items():
            records.append((str(pid), str(hid)))
    elif isinstance(raw, list):
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                raise engine.ValidationError(f"第 {i + 1} 条领用记录格式错误")
            pid = item.get("person", item.get("person_id", item.get("pid")))
            hid = item.get("headphone", item.get("headphone_id",
                                                  item.get("hp", item.get("hid"))))
            records.append((str(pid or ""), str(hid or "")))
    else:
        raise engine.ValidationError("issued 领用记录必须是对象或数组")

    person_ids = {p.id for p in people}
    pool_set = set(pool)
    issued: dict[str, str] = {}
    for pid_raw, hid_raw in records:
        pid = engine.clean_name(pid_raw)
        hid = engine.clean_name(hid_raw)
        if not pid or not hid:
            raise engine.ValidationError("领用记录必须同时包含人员与耳机编号")
        if pid not in person_ids:
            raise engine.ValidationError(
                f"领用记录指向未登记的人员「{pid}」，请先在人员表中填写")
        if hid not in pool_set:
            raise engine.ValidationError(
                f"领用记录中的耳机「{hid}」不在当前接法的耳机中，"
                "请核对接法或撤销这条领用记录")
        if pid in issued and issued[pid] != hid:
            raise engine.ValidationError(
                f"人员「{pid}」登记了两条不同的首段领用记录："
                f"{issued[pid]} 与 {hid}")
        issued[pid] = hid
    return issued


def parse_assignment(payload: dict, state: engine.State
                     ) -> tuple[list[Person], dict[str, str]]:
    """Validate the assignment-specific parts of a /api/assign payload."""
    pool = list(state.headphones.keys())
    if len(pool) > MAX_POOL_HEADPHONES:
        raise engine.ValidationError(
            f"当前接法登记了 {len(pool)} 副耳机，分配表最多从 "
            f"{MAX_POOL_HEADPHONES} 副里分配，请先精简接法中的耳机")
    people = parse_people(payload)
    issued = parse_issued(payload, people, pool)
    return people, issued


# ---------------------------------------------------------------------------
# Matching against the currently open lines
# ---------------------------------------------------------------------------

def heard_by_headphone(state: engine.State) -> dict[str, list[str]]:
    """Mic ids arriving at each registered headphone through open lines."""
    heard: dict[str, list[str]] = {hid: [] for hid in state.headphones}
    for ln in state.open_network().lines:
        for tgt in ln.targets:
            bucket = heard.get(tgt)
            if bucket is not None and ln.source not in bucket:
                bucket.append(ln.source)
    return heard


def matches(req: SegmentReq, heard: list[str]) -> bool:
    heard_set = set(heard)
    return (all(m in heard_set for m in req.must)
            and not any(m in heard_set for m in req.forbid))


def _audit_segment(person: Person, seg: int, hp_id: str,
                   heard: dict[str, list[str]]) -> dict:
    req = person.req[seg]
    h = heard.get(hp_id, [])
    heard_set = set(h)
    missing = [m for m in req.must if m not in heard_set]
    leaking = [m for m in req.forbid if m in heard_set]
    return {
        "headphone": hp_id,
        "must": list(req.must),
        "forbid": list(req.forbid),
        "heard": list(h),
        "missing": missing,
        "leaking": leaking,
        "ok": not missing and not leaking,
    }


def _reject_evidence(person: Person, seg: int,
                     pool: list[str], heard: dict[str, list[str]]) -> str:
    req = person.req[seg]
    parts: list[str] = []
    for hp_id in pool:
        audit = _audit_segment(person, seg, hp_id, heard)
        problems = []
        if audit["missing"]:
            problems.append("缺必听 " + "、".join(audit["missing"]))
        if audit["leaking"]:
            problems.append("串入禁听 " + "、".join(audit["leaking"]))
        if problems:
            parts.append(f"耳机「{hp_id}」" + "，".join(problems))
    if not parts:
        return "所有耳机都符合名单（不应出现此提示）"
    return "；".join(parts)


# ---------------------------------------------------------------------------
# Exact optimisation
# ---------------------------------------------------------------------------

def _solve_dp(people: list[Person], pool: list[str],
               candidates: dict[str, dict[int, list[str]]],
               issued: dict[str, str]):
    """Return ``(cost, choices)`` or ``None``.

    ``choices`` is a tuple aligned with ``people``; each entry is
    ``(h1_or_"", h2_or_"")``.  Minimises swap count, then the lexicographic
    tuple of headphone ids for a deterministic stable tie-break.
    """
    idx_of = {h: i for i, h in enumerate(pool)}
    memo: dict[tuple[int, int, int], tuple[int, tuple[tuple[str, str], ...]]] = {}

    def options_for(p: Person) -> list[tuple[str, str, int]]:
        c1 = candidates[p.id].get(1, [])
        c2 = candidates[p.id].get(2, [])
        if p.id in issued:
            # Issued pair is a hard seg-1 lock.  It is only a legal choice
            # when it itself matches the seg-1 list; otherwise this person
            # has no legal option and the caller reports the record.
            locked = issued[p.id]
            c1 = [locked] if locked in c1 else []
        opts: list[tuple[str, str, int]] = []
        in1 = 1 in p.segments
        in2 = 2 in p.segments
        if in1 and in2:
            for h1 in c1:
                for h2 in c2:
                    opts.append((h1, h2, 0 if h1 == h2 else 1))
        elif in1:
            for h1 in c1:
                opts.append((h1, "", 0))
        elif in2:
            for h2 in c2:
                opts.append(("", h2, 0))
        # Deterministic order: pool order, then id tie-break.
        opts.sort(key=lambda o: (idx_of.get(o[0], 99), idx_of.get(o[1], 99),
                                 o[0], o[1]))
        return opts

    def dfs(i: int, mask1: int, mask2: int):
        if i == len(people):
            return 0, ()
        key = (i, mask1, mask2)
        if key in memo:
            return memo[key]
        p = people[i]
        best = None
        for h1, h2, cost in options_for(p):
            b1 = idx_of[h1] if h1 else -1
            b2 = idx_of[h2] if h2 else -1
            if b1 >= 0 and (mask1 & (1 << b1)):
                continue
            if b2 >= 0 and (mask2 & (1 << b2)):
                continue
            sub_cost, sub_choices = dfs(
                i + 1,
                mask1 | (1 << b1 if b1 >= 0 else 0),
                mask2 | (1 << b2 if b2 >= 0 else 0),
            )
            if sub_cost is None:
                continue
            candidate = (cost + sub_cost, ((h1, h2),) + sub_choices)
            if best is None or candidate < best:
                best = candidate
        memo[key] = best if best is not None else (None, None)  # type: ignore[assignment]
        return memo[key]

    result = dfs(0, 0, 0)
    if result is None or result[0] is None:
        return None
    return result[0], result[1]


def solve_assignment(state: engine.State, people: list[Person],
                     issued: dict[str, str]) -> AssignmentResult:
    pool = list(state.headphones.keys())
    heard = heard_by_headphone(state)

    pool_view = [{"id": h, "heard": list(heard[h])} for h in pool]
    people_echo = [
        {
            "id": p.id,
            "name": p.name,
            "segments": list(p.segments),
            "requirements": {
                str(seg): {"must": list(p.req[seg].must),
                           "forbid": list(p.req[seg].forbid)}
                for seg in p.segments
            },
        }
        for p in people
    ]

    # Candidate edges against the live open network.
    candidates: dict[str, dict[int, list[str]]] = {p.id: {} for p in people}
    compatibility: dict[tuple[str, int, str], bool] = {}
    for p in people:
        for seg in p.segments:
            edges = [h for h in pool if matches(p.req[seg], heard[h])]
            candidates[p.id][seg] = edges
            for h in pool:
                compatibility[(p.id, seg, h)] = matches(p.req[seg], heard[h])

    failures: list[str] = []
    issued_blocked = False

    # --- Issuance-record sanity (these are facts the engineer registered).
    issued_by_hp: dict[str, list[str]] = {}
    for pid, hp in issued.items():
        issued_by_hp.setdefault(hp, []).append(pid)
    person_by_id = {p.id: p for p in people}

    for hp, pids in issued_by_hp.items():
        if len(pids) > 1:
            issued_blocked = True
            names = "、".join(person_by_id[pid].name for pid in pids
                              if pid in person_by_id)
            failures.append(
                f"首段耳机「{hp}」已登记发给 {names} 两人；"
                "同一段内一副耳机只能给一人，请撤销其中一条领用记录")

    for pid, hp in issued.items():
        p = person_by_id.get(pid)
        if p is None:
            continue  # parse layer rejects unknown ids
        if 1 not in p.segments:
            issued_blocked = True
            failures.append(
                f"领用记录里「{p.name}」已领首段耳机「{hp}」，"
                "但该人员没有勾选首段进棚")
        elif not compatibility.get((pid, 1, hp), False):
            issued_blocked = True
            evidence = _reject_evidence(p, 1, [hp], heard)
            failures.append(
                f"已发记录不符合首段名单：「{p.name}」首段已领「{hp}」，"
                f"按当前开着的送声线核对——{evidence}")

    # --- Empty candidate sets (zero matching headphones).
    for p in people:
        for seg in p.segments:
            if not candidates[p.id][seg]:
                req = p.req[seg]
                list_text = (
                    f"必听 {'、'.join(req.must) or '无'}；"
                    f"禁听 {'、'.join(req.forbid) or '无'}")
                failures.append(
                    f"「{p.name}」第{seg}段没有符合名单的耳机（{list_text}）。"
                    f"逐副核对：{_reject_evidence(p, seg, pool, heard)}")

    # --- Solve the exact optimum.
    dp_result = _solve_dp(people, pool, candidates, issued)

    if dp_result is None or issued_blocked:
        # Segment-level capacity / Hall witnesses (feasibility decomposes by
        # segment because headphones can be reused between the two segments).
        for seg in SEGMENTS:
            seg_people = [p for p in people if seg in p.segments]
            if not seg_people:
                continue
            forced = {p.id: issued[p.id] for p in seg_people
                      if seg == 1 and p.id in issued}
            forced_hps = set(forced.values())
            free_people = [p for p in seg_people if p.id not in forced]
            available_pool = [h for h in pool if h not in forced_hps]

            if len(seg_people) > len(pool):
                failures.append(
                    f"第{seg}段有 {len(seg_people)} 人进棚，当前接法只有 "
                    f"{len(pool)} 副耳机，一人一副，数量不够")
            elif len(free_people) > len(available_pool):
                failures.append(
                    f"第{seg}段扣除已发出的 {len(forced_hps)} 副后，"
                    f"还有 {len(free_people)} 人要分 {len(available_pool)} 副耳机，"
                    "数量不够")
            else:
                # Enumerate subsets to name a minimal Hall conflict.
                witness = None
                for mask in range(1, 1 << len(free_people)):
                    subset = [free_people[i] for i in range(len(free_people))
                              if mask & (1 << i)]
                    union: list[str] = []
                    for p in subset:
                        for h in candidates[p.id][seg]:
                            if h in available_pool and h not in union:
                                union.append(h)
                    if len(union) < len(subset):
                        if witness is None or len(subset) < len(witness[0]):
                            witness = (subset, union)
                if witness is not None:
                    subset, union = witness
                    names = "、".join(p.name for p in subset)
                    failures.append(
                        f"第{seg}段「{names}」的名单只符合耳机"
                        f" {'、'.join(f'「{h}」' for h in union) or '（无）'}"
                        f"（共 {len(union)} 副），同段一副只能给一人，"
                        f"{len(subset)} 人分不过来")

        # Deduplicate while preserving order.
        failures = list(dict.fromkeys(failures))
        reason = "排不出耳机分配表：" + "；".join(failures) + "。"
        return AssignmentResult(
            feasible=False, reason=reason, failures=failures,
            people=people_echo, issued=dict(issued), pool=pool_view,
            rows=[], segments={str(s): [] for s in SEGMENTS})

    swap_cost, choices = dp_result
    choice_map = {p.id: choices[i] for i, p in enumerate(people)}

    rows: list[dict] = []
    segments_out: dict[str, list[dict]] = {"1": [], "2": []}
    dual_count = sum(1 for p in people if set(p.segments) == {1, 2})
    swap_count = 0

    for p in people:
        h1, h2 = choice_map[p.id]
        row: dict = {
            "person_id": p.id,
            "name": p.name,
            "segments": list(p.segments),
            "seg1": None,
            "seg2": None,
            "swapped": False,
            "issued_seg1": p.id in issued,
        }
        if 1 in p.segments:
            audit = _audit_segment(p, 1, h1, heard)
            entry = {"segment": 1, "person_id": p.id, "name": p.name,
                     "issued": p.id in issued, **audit}
            row["seg1"] = entry
            segments_out["1"].append(entry)
        if 2 in p.segments:
            audit = _audit_segment(p, 2, h2, heard)
            entry = {"segment": 2, "person_id": p.id, "name": p.name,
                     "issued": False, **audit}
            row["seg2"] = entry
            segments_out["2"].append(entry)
        if 1 in p.segments and 2 in p.segments and h1 != h2:
            row["swapped"] = True
            swap_count += 1
        rows.append(row)

    # Sanity: the DP cost must equal the counted swaps.
    assert swap_count == swap_cost, (swap_count, swap_cost)

    reason = (
        f"分配成功：{len(people)} 人、两段共 "
        f"{sum(len(p.segments) for p in people)} 个进棚人次，"
        f"跨段换耳机 {swap_count} 人"
        + (f"（两段都进棚共 {dual_count} 人，已取最少换法）"
           if dual_count else "（没有两段都进棚的人）")
        + "。")
    return AssignmentResult(
        feasible=True, swap_count=swap_count, dual_count=dual_count,
        reason=reason, failures=[], people=people_echo,
        issued=dict(issued), pool=pool_view, rows=rows, segments=segments_out)
