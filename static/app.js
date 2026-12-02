"use strict";

let MAX_OPEN_LINES = 12;
let MAX_PEOPLE = 6;
let MAX_ASSIGN_HP = 8;

const $ = (sel) => document.querySelector(sel);
const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));

let state = null;   // {lines:[{id,source,targets,locked,closed}], headphones:[{id,must,forbid}]}
let busy = false;

/* ------------------------------------------------------------------ model */

function openLines() {
  return state.lines.filter((ln) => !ln.closed);
}

function nextId(prefix, used) {
  let n = 1;
  while (used.has(`${prefix}${n}`)) n += 1;
  return `${prefix}${n}`;
}

function bodyFor(extra) {
  return {
    lines: state.lines.map((ln) => ({
      id: ln.id,
      source: ln.source,
      targets: [...ln.targets],
      locked: !!ln.locked,
      closed: !!ln.closed,
    })),
    headphones: state.headphones.map((hp) => ({
      id: hp.id,
      must: [...hp.must],
      forbid: [...hp.forbid],
    })),
    ...extra,
  };
}

async function loadMeta() {
  try {
    const res = await fetch("/api/meta");
    const meta = await res.json();
    if (Number.isInteger(meta.max_lines) && meta.max_lines > 0) {
      MAX_OPEN_LINES = meta.max_lines;
      $("#meta").textContent = `最多 ${MAX_OPEN_LINES} 条送声线路`;
    }
    if (Number.isInteger(meta.max_people) && meta.max_people > 0) {
      MAX_PEOPLE = meta.max_people;
    }
    if (Number.isInteger(meta.max_assign_headphones) &&
        meta.max_assign_headphones > 0) {
      MAX_ASSIGN_HP = meta.max_assign_headphones;
    }
  } catch {
    /* keep the default caps */
  }
}

function parseNames(text) {
  return String(text ?? "").split(/[,，、]/).map((s) => s.trim()).filter(Boolean);
}

/* Replace the whole page state with the server's view and re-render.
   Any local draft is dropped: rejected edits are rolled back this way. */
function adopt(draft) {
  state = {
    lines: draft.lines.map((ln) => ({
      id: ln.id, source: ln.source, targets: [...ln.targets],
      locked: !!ln.locked, closed: !!ln.closed,
    })),
    headphones: draft.headphones.map((hp) => ({
      id: hp.id, must: [...hp.must], forbid: [...hp.forbid],
    })),
  };
  renderLines();
  renderHeadphones();
  // Wiring changes (including server-adopted trial closes) void any table.
  if (typeof syncAssignContext === "function") syncAssignContext();
}

/* ----------------------------------------------------------------- render */

function renderLines() {
  const list = $("#line-list");
  list.innerHTML = state.lines.map((ln, idx) => `
    <li class="line-row ${ln.locked ? "is-locked" : ""} ${ln.closed ? "is-closed" : ""}">
      <input type="text" class="line-id" value="${esc(ln.id)}"
             aria-label="线路编号" placeholder="编号">
      <input type="text" class="line-src" value="${esc(ln.source)}"
             aria-label="送声话筒" placeholder="话筒">
      <span class="arrow">→</span>
      <input type="text" class="line-tgt" value="${esc(ln.targets.join("、"))}"
             aria-label="接收耳机，多个用逗号分隔" placeholder="耳机（可多个）">
      <label class="toggle" title="勾选后这条线在方案中永远不会被切断">
        <input type="checkbox" class="line-locked" ${ln.locked ? "checked" : ""}
               ${ln.closed ? "disabled" : ""}> 不能关
      </label>
      <span class="row-actions">
        ${ln.closed
          ? `<button class="btn mini" type="button" data-act="reopen">恢复</button>`
          : `<button class="btn mini" type="button" data-act="trial">试关</button>`}
        <button class="icon-btn" type="button" data-act="remove"
                title="移除这条线路">✕</button>
      </span>
    </li>`).join("");

  list.querySelectorAll(".line-row").forEach((row, idx) => {
    const ln = state.lines[idx];
    row.querySelector(".line-id").addEventListener("input", (e) => {
      ln.id = e.target.value; onWiringDraftChange();
    });
    row.querySelector(".line-src").addEventListener("input", (e) => {
      ln.source = e.target.value; onWiringDraftChange();
    });
    row.querySelector(".line-tgt").addEventListener("input", (e) => {
      ln.targets = parseNames(e.target.value); onWiringDraftChange();
    });
    row.querySelector(".line-locked").addEventListener("change", (e) => { ln.locked = e.target.checked; renderLines(); });
    row.querySelectorAll("[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.act === "trial") trialClose(ln.id);
        if (btn.dataset.act === "reopen") reopenLine(ln.id);
        if (btn.dataset.act === "remove") removeLine(ln.id);
      });
    });
  });

  const open = openLines().length;
  $("#add-line").disabled = state.lines.length >= MAX_OPEN_LINES;
  $("#meta").textContent =
    `已开 ${open} / ${MAX_OPEN_LINES} 条 · 已录入 ${state.lines.length} 条`;
  if (typeof syncAssignContext === "function") syncAssignContext();
}

function renderHeadphones() {
  const list = $("#hp-list");
  list.innerHTML = state.headphones.map((hp, idx) => `
    <li class="hp-row">
      <div class="hp-head">
        <input type="text" class="hp-id" value="${esc(hp.id)}"
               aria-label="耳机名称" placeholder="耳机名称">
        <span style="flex:1"></span>
        <button class="btn mini" type="button" data-act="save">保存名单</button>
        <button class="icon-btn" type="button" data-act="remove-hp"
                title="移除这副耳机">✕</button>
      </div>
      <div class="hp-fields">
        <label>必听
          <input type="text" class="hp-must" value="${esc(hp.must.join("、"))}"
                 placeholder="Vocal、Kick">
        </label>
        <label>禁听
          <input type="text" class="hp-forbid" value="${esc(hp.forbid.join("、"))}"
                 placeholder="Click、GTR">
        </label>
      </div>
    </li>`).join("");

  list.querySelectorAll(".hp-row").forEach((row, idx) => {
    const hp = state.headphones[idx];
    row.querySelector(".hp-id").addEventListener("input", (e) => {
      hp.id = e.target.value; onWiringDraftChange();
    });
    // must/forbid are drafts until “保存名单” is pressed, so a rejected edit
    // can be rolled back by re-rendering the server's unchanged state.
    row.querySelector('[data-act="save"]').addEventListener("click", () => {
      saveRules(hp.id, parseNames(row.querySelector(".hp-must").value),
                parseNames(row.querySelector(".hp-forbid").value));
    });
    row.querySelector('[data-act="remove-hp"]').addEventListener("click", () => {
      state.headphones = state.headphones.filter((h) => h !== hp);
      renderHeadphones();
      refresh();
    });
  });
  if (typeof syncAssignContext === "function") syncAssignContext();
}

function fillTrialSelect() {
  const select = $("#trial-line");
  if (!select) return;
  const usable = openLines().filter((ln) => !ln.locked);
  select.innerHTML = usable.length
    ? usable.map((ln) => `<option value="${esc(ln.id)}">${esc(ln.id)} · ${esc(ln.source)} → ${esc(ln.targets.join("、"))}</option>`).join("")
    : `<option value="">没有可试关的线路</option>`;
  $("#trial-run").disabled = !usable.length;
}

function renderResult(data) {
  const box = $("#result");
  if (!data) { box.innerHTML = ""; return; }
  if (!data.solution) {
    box.innerHTML = `<div class="summary bad"><h3>没有排到方案</h3>
      <p>请先修正录入内容再计算。</p></div>`;
    return;
  }
  const sol = data.solution;
  if (!sol.feasible) {
    box.innerHTML = `
      <div class="summary bad">
        <h3>排不出隔离方案</h3>
        <p>${esc(sol.reason || "无法完成隔离。")}</p>
        <p class="hint">可试关线路或改必听/禁听名单；只受理改后仍能完成隔离的改动。</p>
      </div>`;
    return;
  }
  const cut = data.plan || [];
  const cutIds = new Set(sol.cut);
  const rows = (data.verification || []).map((row) => `
    <tr>
      <td><strong>${esc(row.id)}</strong></td>
      <td class="mono">${esc(row.must.join("、")) || "—"}</td>
      <td class="mono">${esc(row.heard.join("、")) || "—"}</td>
      <td class="mono">${esc(row.forbid.join("、")) || "—"}</td>
      <td class="${row.ok ? "ok" : "bad"}">${row.ok ? "✔ 无串音" : "✘ 未隔离"}</td>
    </tr>`).join("");

  box.innerHTML = `
    <div class="summary">
      <h3>隔离成功 · 关 ${cut.length} 条线，保住全部必听话筒</h3>
      <p>${cut.length
        ? "关：" + cut.map((c) => `<span class="mono">${esc(c.text)}</span>`).join("；")
        : "无需关线，当前接法已经隔离。"}</p>
      <div class="chips">
        ${state.lines.map((ln) => cutIds.has(ln.id)
          ? `<span class="chip cut">关 ${esc(ln.id)}</span>`
          : `<span class="chip keep">留 ${esc(ln.id)}${ln.closed ? "（原本已关）" : ""}</span>`).join("")}
      </div>
    </div>
    <table>
      <thead><tr><th>耳机</th><th>必听</th><th>实际收到</th><th>禁听</th><th>结论</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <div class="trial">
      <select id="trial-line" aria-label="选择要试关的线路"></select>
      <button class="btn" type="button" id="trial-run">试关这条线</button>
      <span class="hint">关后仍能完成隔离才受理；否则保留原接法与名单。</span>
    </div>`;
  fillTrialSelect();
  $("#trial-run").addEventListener("click", () => {
    const lineId = $("#trial-line").value;
    if (lineId) trialClose(lineId);
  });
}

function setStatus(text, kind) {
  const el = $("#status");
  el.textContent = text || "";
  el.className = `status ${kind || ""}`;
}

/* ------------------------------------------------------------------- api */

async function postJSON(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  let data;
  try {
    data = await res.json();
  } catch {
    data = { ok: false, error: `服务器返回异常（HTTP ${res.status}）` };
  }
  return { status: res.status, data };
}

function adoptServerState(data) {
  if (!data || !data.state) return;
  adopt(data.state);
}

function showError(data) {
  const msg = data && data.error ? data.error : "请求失败";
  setStatus(msg, "bad");
  if (data && data.state) adoptServerState(data);
}

/* --------------------------------------------------------------- actions */

async function refresh() {
  if (busy || !state) return;
  busy = true;
  setStatus("正在计算最少关线方案…", "work");
  try {
    const { status, data } = await postJSON("/api/solve", bodyFor());
    if (status !== 200) { showError(data); return; }
    adoptServerState(data);
    renderResult(data);
    setStatus(data.solution.feasible
      ? "已排出最少关线方案。"
      : "排不出方案，请调整接法或名单。",
      data.solution.feasible ? "ok" : "bad");
  } catch {
    setStatus("网络错误，无法计算。", "bad");
  } finally {
    busy = false;
  }
}

async function trialClose(lineId) {
  if (busy || !state) return;
  busy = true;
  setStatus(`正在试关 ${lineId}…`, "work");
  try {
    const { status, data } = await postJSON("/api/trial-close",
      bodyFor({ line_id: lineId }));
    if (status === 200) {
      adoptServerState(data);
      renderResult(data);
      setStatus(data.reason || "试关已受理。", "ok");
    } else if (status === 409 && data && data.state) {
      // Rejected: server returned the untorched wiring and its plan.
      adoptServerState(data);
      renderResult(data);
      setStatus(data.reason || "试关未受理，已保留原接法。", "bad");
    } else {
      showError(data);
    }
  } catch {
    setStatus("网络错误，试关未生效。", "bad");
  } finally {
    busy = false;
  }
}

async function saveRules(hpId, must, forbid) {
  if (busy || !state) return;
  busy = true;
  setStatus(`正在核对「${hpId}」的名单…`, "work");
  try {
    const { status, data } = await postJSON("/api/update-rules",
      bodyFor({ headphone_id: hpId, must, forbid }));
    if (status === 200) {
      adoptServerState(data);
      renderResult(data);
      setStatus(data.reason || "名单已更新。", "ok");
    } else if (status === 409 && data && data.state) {
      adoptServerState(data);
      renderResult(data);
      setStatus(data.reason || "名单改动未受理，已退回原名单。", "bad");
    } else {
      showError(data);
    }
  } catch {
    setStatus("网络错误，名单未改动。", "bad");
  } finally {
    busy = false;
  }
}

async function reopenLine(lineId) {
  if (busy || !state) return;
  const line = state.lines.find((ln) => ln.id === lineId);
  if (!line) return;
  line.closed = false;
  renderLines();
  busy = true;
  setStatus(`正在恢复 ${lineId}…`, "work");
  try {
    const { status, data } = await postJSON("/api/solve", bodyFor());
    if (status !== 200) { showError(data); return; }
    adoptServerState(data);
    renderResult(data);
    setStatus(data.solution.feasible
      ? `线路 ${lineId} 已恢复，方案已重算。`
      : `线路 ${lineId} 已恢复，但当前无法隔离。`,
      data.solution.feasible ? "ok" : "bad");
  } catch {
    setStatus("网络错误，恢复未生效。", "bad");
  } finally {
    busy = false;
  }
}

function removeLine(lineId) {
  state.lines = state.lines.filter((ln) => ln.id !== lineId);
  renderLines();
  refresh();
}

function addLine() {
  if (state.lines.length >= MAX_OPEN_LINES) return;
  const used = new Set(state.lines.map((ln) => ln.id));
  state.lines.push({
    id: nextId("L", used), source: "", targets: [], locked: false, closed: false,
  });
  renderLines();
}

function addHeadphone() {
  const used = new Set(state.headphones.map((hp) => hp.id));
  state.headphones.push({ id: nextId("HP", used), must: [], forbid: [] });
  renderHeadphones();
}

/* ============================================================ assignment
   Headphone allocation across the two back-to-back segments.
   The server is the exact optimizer; this module owns the editable
   people/issuance drafts, live compatibility hints and stale-table
   invalidation. ---------------------------------------------------------- */

const ASSIGN_DEMO_PEOPLE = [
  { id: "P1", name: "林岚", seg1: true, seg2: true,
    m1: "Vocal", f1: "Kick", m2: "Vocal", f2: "Bass" },
  { id: "P2", name: "阿鼓", seg1: true, seg2: true,
    m1: "Click", f1: "Bass", m2: "Bass", f2: "" },
  { id: "P3", name: "小弦", seg1: true, seg2: true,
    m1: "Vocal", f1: "", m2: "Vocal", f2: "" },
  { id: "P4", name: "阿键", seg1: false, seg2: true,
    m1: "", f1: "", m2: "Kick", f2: "" },
  { id: "P5", name: "阿和", seg1: true, seg2: false,
    m1: "Click", f1: "", m2: "", f2: "" },
];

let people = ASSIGN_DEMO_PEOPLE.map((p) => ({ ...p }));
let issued = {};            // personId -> headphoneId already handed out seg1
let assignData = null;      // last server `assignment` object
let lastAssignSig = null;   // signature of the inputs behind assignData
let assignBusy = false;
let assignQueued = false;
let assignSeq = 0;

function normNames(text) {
  return [...new Set(parseNames(text))];
}

function stableJSON(value) {
  if (Array.isArray(value)) return `[${value.map(stableJSON).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value).sort()
      .map((k) => `${JSON.stringify(k)}:${stableJSON(value[k])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/* Signature of every input the allocation depends on: the live wiring
   (line ids/sources/targets/open-state) and the registered headphone pool
   ids, plus the people/segment lists and issuance records.  The section-2
   isolation must/forbid lists do not feed this solver (it audits the open
   lines directly), so they are intentionally excluded. */
function assignSnapshot() {
  return {
    wiring: state ? state.lines.map((ln) => [
      ln.id, ln.source, [...ln.targets], !!ln.locked, !!ln.closed,
    ]) : [],
    pool: state ? state.headphones.map((hp) => hp.id) : [],
    people: people.map((p) => [
      p.id, p.name.trim(), !!p.seg1, !!p.seg2,
      normNames(p.m1), normNames(p.f1), normNames(p.m2), normNames(p.f2),
    ]),
    issued: Object.entries(issued).sort(),
  };
}

function assignSig() {
  return stableJSON(assignSnapshot());
}

function setAssignStatus(text, kind) {
  const el = $("#assign-status");
  if (!el) return;
  el.textContent = text || "";
  el.className = `status ${kind || ""}`;
}

/* Client-side view of what each wired headphone currently receives through
   the OPEN lines — the same check the server performs. */
function clientHeard() {
  const heard = {};
  if (!state) return heard;
  state.headphones.forEach((hp) => { heard[hp.id] = []; });
  openLines().forEach((ln) => ln.targets.forEach((tgt) => {
    if (heard[tgt] && !heard[tgt].includes(ln.source)) heard[tgt].push(ln.source);
  }));
  return heard;
}

function personSegReq(p, seg) {
  return seg === 1
    ? { must: normNames(p.m1), forbid: normNames(p.f1) }
    : { must: normNames(p.m2), forbid: normNames(p.f2) };
}

function reqMatches(must, forbid, heardList) {
  const heardSet = new Set(heardList || []);
  return must.every((m) => heardSet.has(m))
    && !forbid.some((m) => heardSet.has(m));
}

function compatibleHps(p, seg) {
  if (!state) return [];
  const heard = clientHeard();
  const req = personSegReq(p, seg);
  return state.headphones
    .map((hp) => hp.id)
    .filter((hid) => reqMatches(req.must, req.forbid, heard[hid] || []));
}

function onWiringDraftChange() {
  syncAssignContext();
}

/* Refresh every assignment-adjacent view after a wiring/state change. */
function syncAssignContext() {
  renderAssignPool();
  syncIssueForm();
  updateCompatHints();
  refreshStaleBar();
}

function renderAssignPool() {
  const box = $("#assign-pool");
  if (!box || !state) return;
  const heard = clientHeard();
  box.innerHTML = state.headphones.length
    ? state.headphones.map((hp) => `
        <span class="pool-chip" title="按当前开着的送声线，这副耳机实际收到的话筒">
          <strong class="mono">${esc(hp.id)}</strong>
          <span class="pool-heard">${esc((heard[hp.id] || []).join("、") || "（无送声）")}</span>
        </span>`).join("")
    : `<span class="hint">当前接法还没有登记耳机（线路目标），请先在第 2 节添加。</span>`;
}

function renderPeopleEditor() {
  const list = $("#people-list");
  if (!list) return;
  list.innerHTML = people.map((p) => `
    <li class="person-row" data-pid="${esc(p.id)}">
      <div class="person-head">
        <input type="text" class="p-name" value="${esc(p.name)}"
               aria-label="人员姓名" placeholder="姓名">
        <label class="toggle"><input type="checkbox" class="p-seg1" ${p.seg1 ? "checked" : ""}> 首段进棚</label>
        <label class="toggle"><input type="checkbox" class="p-seg2" ${p.seg2 ? "checked" : ""}> 第二段进棚</label>
        <span class="person-id mono">${esc(p.id)}</span>
        <button class="icon-btn" type="button" data-act="remove-person" title="移除该人员">✕</button>
      </div>
      <div class="person-segs">
        <fieldset class="seg-fields ${p.seg1 ? "" : "off"}" data-seg="1">
          <legend>首段 · 要听 / 不能听</legend>
          <label>必听话筒
            <input type="text" class="p-must1" value="${esc(p.m1)}" placeholder="Vocal、Kick">
          </label>
          <label>禁听话筒
            <input type="text" class="p-forbid1" value="${esc(p.f1)}" placeholder="GTR、Click">
          </label>
          <span class="compat-hint" data-compat="1"></span>
        </fieldset>
        <fieldset class="seg-fields ${p.seg2 ? "" : "off"}" data-seg="2">
          <legend>第二段 · 要听 / 不能听</legend>
          <label>必听话筒
            <input type="text" class="p-must2" value="${esc(p.m2)}" placeholder="Vocal">
          </label>
          <label>禁听话筒
            <input type="text" class="p-forbid2" value="${esc(p.f2)}" placeholder="Bass">
          </label>
          <span class="compat-hint" data-compat="2"></span>
        </fieldset>
      </div>
    </li>`).join("");

  list.querySelectorAll(".person-row").forEach((row) => {
    const p = people.find((x) => x.id === row.dataset.pid);
    if (!p) return;
    row.querySelector(".p-name").addEventListener("input", (e) => {
      p.name = e.target.value; onPeopleDraftChange();
    });
    row.querySelector(".p-seg1").addEventListener("change", (e) => {
      p.seg1 = e.target.checked;
      row.querySelector('.seg-fields[data-seg="1"]').classList.toggle("off", !p.seg1);
      syncIssueForm(); onPeopleDraftChange();
    });
    row.querySelector(".p-seg2").addEventListener("change", (e) => {
      p.seg2 = e.target.checked;
      row.querySelector('.seg-fields[data-seg="2"]').classList.toggle("off", !p.seg2);
      onPeopleDraftChange();
    });
    const fieldClass = { m1: ".p-must1", f1: ".p-forbid1", m2: ".p-must2", f2: ".p-forbid2" };
    Object.entries(fieldClass).forEach(([key, cls]) => {
      row.querySelector(cls).addEventListener("input", (e) => {
        p[key] = e.target.value; onPeopleDraftChange();
      });
    });
    row.querySelector('[data-act="remove-person"]').addEventListener("click", () => {
      removePerson(p.id);
    });
  });

  $("#add-person").disabled = people.length >= MAX_PEOPLE;
  updateCompatHints();
}

function onPeopleDraftChange() {
  updateCompatHints();
  refreshStaleBar();
}

function updateCompatHints() {
  document.querySelectorAll("#people-list .person-row").forEach((row) => {
    const p = people.find((x) => x.id === row.dataset.pid);
    if (!p) return;
    [1, 2].forEach((seg) => {
      const hint = row.querySelector(`.compat-hint[data-compat="${seg}"]`);
      if (!hint) return;
      const attending = seg === 1 ? p.seg1 : p.seg2;
      if (!attending) {
        hint.textContent = "未勾选该段";
        hint.className = "compat-hint muted";
        return;
      }
      const edges = compatibleHps(p, seg);
      if (edges.length) {
        hint.textContent = `当前开线符合：${edges.join("、")}`;
        hint.className = "compat-hint ok";
      } else {
        hint.textContent = "当前开线没有符合的耳机，计算时会给出原因";
        hint.className = "compat-hint bad";
      }
    });
  });
}

function syncIssueForm() {
  const psel = $("#issue-person");
  const hsel = $("#issue-hp");
  const addBtn = $("#issue-add");
  if (!psel || !hsel || !state) return;
  const seg1People = people.filter((p) => p.seg1);
  const prevP = psel.value;
  psel.innerHTML = seg1People.length
    ? seg1People.map((p) =>
      `<option value="${esc(p.id)}">${esc(p.name)}（${esc(p.id)}）</option>`).join("")
    : `<option value="">（没有首段进棚人员）</option>`;
  if ([...psel.options].some((o) => o.value === prevP)) psel.value = prevP;

  const prevH = hsel.value;
  hsel.innerHTML = state.headphones.length
    ? state.headphones.map((hp) => `<option value="${esc(hp.id)}">${esc(hp.id)}</option>`).join("")
    : `<option value="">（当前接法无耳机）</option>`;
  if ([...hsel.options].some((o) => o.value === prevH)) hsel.value = prevH;
  if (addBtn) addBtn.disabled = !seg1People.length || !state.headphones.length;
}

function renderIssued() {
  const box = $("#issued-list");
  if (!box) return;
  const entries = Object.entries(issued);
  box.innerHTML = entries.length
    ? entries.map(([pid, hp]) => {
      const p = people.find((x) => x.id === pid);
      return `<span class="issued-chip">
        <span>${esc(p ? p.name : pid)} → <strong class="mono">${esc(hp)}</strong>
          <em class="issued-tag">首段已发</em></span>
        <button class="icon-btn" type="button" data-issue-remove="${esc(pid)}"
                title="撤销这条领用记录">✕</button>
      </span>`;
    }).join("")
    : `<span class="hint">尚未登记首段已发耳机；算出表后可在首段行点“登记此副”。</span>`;
  box.querySelectorAll("[data-issue-remove]").forEach((btn) => {
    btn.addEventListener("click", () => removeIssued(btn.dataset.issueRemove));
  });
}

function refreshStaleBar() {
  const bar = $("#assign-stale");
  const box = $("#assign-result");
  const stale = !!assignData && lastAssignSig !== assignSig();
  if (bar) bar.hidden = !stale;
  if (box) box.classList.toggle("is-stale", stale);
}

function assignBody() {
  return {
    ...bodyFor(),
    people: people.map((p) => ({
      id: p.id,
      name: p.name,
      segments: [p.seg1 ? 1 : null, p.seg2 ? 2 : null].filter(Boolean),
      requirements: {
        "1": { must: normNames(p.m1), forbid: normNames(p.f1) },
        "2": { must: normNames(p.m2), forbid: normNames(p.f2) },
      },
    })),
    issued: { ...issued },
  };
}

function auditCell(entry) {
  return `
    <div class="hp-pick">
      <strong class="mono">${esc(entry.headphone)}</strong>
      <span class="${entry.ok ? "ok" : "bad"}">${entry.ok ? "✔ 符合名单" : "✘ 不符合"}</span>
      ${entry.issued ? `<span class="badge-issued">已登记发出</span>` : ""}
    </div>
    <div class="audit-line">实际收到：<span class="mono">${esc(entry.heard.join("、") || "—")}</span></div>
    <div class="audit-line">必听 ${esc(entry.must.join("、") || "—")} ｜ 禁听 ${esc(entry.forbid.join("、") || "—")}</div>`;
}

function renderAssignResult(a) {
  const box = $("#assign-result");
  if (!box) return;
  if (!a) { box.innerHTML = ""; return; }

  if (!a.feasible) {
    box.innerHTML = `
      <div class="summary bad">
        <h3>排不出耳机分配表</h3>
        <p>${esc(a.reason || "无法按当前接法与名单完成分配。")}</p>
        ${(a.failures || []).length
          ? `<ul class="fail-list">${a.failures.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>`
          : ""}
        <p class="hint">已保留上方全部领用记录；调整接法、人员名单或领用记录后重新计算即可。</p>
      </div>`;
    return;
  }

  const rows = a.rows.map((r) => {
    const cell1 = r.seg1 ? auditCell(r.seg1)
      : `<span class="hint">未进首段</span>`;
    const cell2 = r.seg2 ? auditCell(r.seg2)
      : `<span class="hint">未进第二段</span>`;
    let swapCell;
    if (r.seg1 && r.seg2) {
      swapCell = r.swapped
        ? `<span class="swap-yes">换耳机</span>`
        : `<span class="swap-no">同一副</span>`;
    } else {
      swapCell = `<span class="hint">只进一段</span>`;
    }
    const action = r.seg1
      ? (r.issued_seg1
          ? `<button class="btn mini" type="button" data-row-issue-remove="${esc(r.person_id)}">撤销登记</button>`
          : `<button class="btn mini" type="button" data-row-issue="${esc(r.person_id)}"
               data-hp="${esc(r.seg1.headphone)}">登记此副</button>`)
      : `<span class="hint">—</span>`;
    return `<tr>
      <td><strong>${esc(r.name)}</strong><br><span class="person-id mono">${esc(r.person_id)}</span></td>
      <td class="mono">${r.segments.map((s) => (s === 1 ? "首段" : "二段")).join("、")}</td>
      <td>${cell1}</td>
      <td>${cell2}</td>
      <td>${swapCell}</td>
      <td>${action}</td>
    </tr>`;
  }).join("");

  const boards = [1, 2].map((seg) => {
    const entries = a.segments[String(seg)] || [];
    return `<div class="board">
      <h4>第${seg === 1 ? "首" : "第二"}段 · ${entries.length} 人次</h4>
      <ul class="board-list">
        ${entries.map((e) => `<li>
          <span class="mono board-hp">${esc(e.headphone)}</span>
          <span class="board-arrow">→</span>
          <strong>${esc(e.name)}</strong>
          ${e.issued ? `<span class="badge-issued">已发</span>` : ""}
          <span class="${e.ok ? "ok" : "bad"}">${e.ok ? "✔" : "✘"}</span>
        </li>`).join("")}
      </ul>
    </div>`;
  }).join("");

  box.innerHTML = `
    <div class="summary">
      <h3>分配成功 · 两段都进棚的人中换耳机 ${a.swap_count} 人（已取最少）</h3>
      <p>${esc(a.reason)}</p>
      <div class="assign-boards">${boards}</div>
    </div>
    <table class="assign-table">
      <thead><tr>
        <th>人员</th><th>进棚段</th><th>首段分配（按当前开线核对）</th>
        <th>第二段分配（按当前开线核对）</th><th>跨段</th><th>领用登记</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <p class="hint">分配只依据当前仍开着的送声线；在第 1/3 节关线或改名单后，请重新计算本表。</p>`;

  box.querySelectorAll("[data-row-issue]").forEach((btn) => {
    btn.addEventListener("click", () => registerIssued(btn.dataset.rowIssue, btn.dataset.hp));
  });
  box.querySelectorAll("[data-row-issue-remove]").forEach((btn) => {
    btn.addEventListener("click", () => removeIssued(btn.dataset.rowIssueRemove));
  });
}

async function runAssign() {
  if (!state) return;
  if (assignBusy) { assignQueued = true; return; }
  assignBusy = true;
  assignSeq += 1;
  const seq = assignSeq;
  const runBtn = $("#assign-run");
  if (runBtn) runBtn.disabled = true;
  setAssignStatus("正在按当前开着的送声线核对名单并求最少换法…", "work");
  try {
    const { status, data } = await postJSON("/api/assign", assignBody());
    if (status !== 200) {
      setAssignStatus((data && data.error) ? data.error : "分配计算失败。", "bad");
      return;
    }
    // Adopt the server-validated wiring; this refreshes the pool/stale view.
    adoptServerState(data);
    if (seq !== assignSeq) return;
    assignData = data.assignment;
    lastAssignSig = assignSig();
    renderAssignResult(data.assignment);
    renderIssued();
    refreshStaleBar();
    setAssignStatus(
      data.assignment.feasible
        ? data.assignment.reason
        : "排不出分配表，原因见下方；已保留领用记录。",
      data.assignment.feasible ? "ok" : "bad");
  } catch {
    setAssignStatus("网络错误，分配表未计算。", "bad");
  } finally {
    assignBusy = false;
    if (runBtn) runBtn.disabled = false;
    if (assignQueued) {
      assignQueued = false;
      runAssign();
    }
  }
}

function registerIssued(pid, hp) {
  const p = people.find((x) => x.id === pid);
  if (!p || !p.seg1) {
    setAssignStatus("该人员没有勾选首段进棚，不能登记首段领用。", "bad");
    return;
  }
  if (!state.headphones.some((h) => h.id === hp)) {
    setAssignStatus(`耳机「${hp}」不在当前接法中。`, "bad");
    return;
  }
  issued[pid] = hp;
  renderIssued();
  syncIssueForm();
  runAssign();
}

function removeIssued(pid) {
  if (!(pid in issued)) return;
  delete issued[pid];
  renderIssued();
  syncIssueForm();
  runAssign();
}

function addPerson() {
  if (people.length >= MAX_PEOPLE) return;
  const used = new Set(people.map((p) => p.id));
  let n = 1;
  while (used.has(`P${n}`)) n += 1;
  people.push({
    id: `P${n}`, name: `新人${n}`, seg1: true, seg2: true,
    m1: "", f1: "", m2: "", f2: "",
  });
  renderPeopleEditor();
  refreshStaleBar();
}

function removePerson(pid) {
  people = people.filter((p) => p.id !== pid);
  delete issued[pid];
  renderPeopleEditor();
  renderIssued();
  syncIssueForm();
  refreshStaleBar();
}

function fillAssignDemo() {
  people = ASSIGN_DEMO_PEOPLE.map((p) => ({ ...p }));
  issued = {};
  renderPeopleEditor();
  renderIssued();
  syncIssueForm();
  refreshStaleBar();
  setAssignStatus("已填入分配示例：5 人、两段、当前示例接法 4 副耳机。", "");
}

function initAssignmentPanel() {
  renderPeopleEditor();
  renderAssignPool();
  renderIssued();
  syncIssueForm();
  $("#assign-run").addEventListener("click", runAssign);
  $("#add-person").addEventListener("click", addPerson);
  $("#assign-demo").addEventListener("click", () => {
    fillAssignDemo();
    runAssign();
  });
  $("#issue-add").addEventListener("click", () => {
    const pid = $("#issue-person").value;
    const hp = $("#issue-hp").value;
    if (!pid || !hp) {
      setAssignStatus("请先选择登记领用的人员和耳机。", "bad");
      return;
    }
    registerIssued(pid, hp);
  });
}

/* --------------------------------------------------------------- startup */

async function loadSample() {
  busy = true;
  setStatus("正在载入示例接法…", "work");
  try {
    const res = await fetch("/api/sample");
    const data = await res.json();
    adoptServerState(data);
  } catch {
    setStatus("示例接法载入失败。", "bad");
  } finally {
    busy = false;
  }
  await refresh();
}

function clearAll() {
  state = {
    lines: [{ id: "L1", source: "", targets: [], locked: false, closed: false }],
    headphones: [{ id: "HP1", must: [], forbid: [] }],
  };
  renderLines();
  renderHeadphones();
  setStatus("已清空，请录入线路和名单。", "");
  $("#result").innerHTML = "";
}

document.addEventListener("DOMContentLoaded", async () => {
  await loadMeta();
  document.querySelector(".panel:nth-child(2) .panel-head")
    .insertAdjacentHTML("beforeend",
      `<button class="btn ghost" type="button" id="add-hp">+ 添加耳机</button>`);
  $("#add-line").addEventListener("click", addLine);
  $("#add-hp").addEventListener("click", addHeadphone);
  $("#run").addEventListener("click", refresh);

  const toolbar = document.querySelector(".toolbar");
  const demo = document.createElement("button");
  demo.className = "btn ghost";
  demo.type = "button";
  demo.textContent = "示例接法";
  demo.addEventListener("click", loadSample);
  const clear = document.createElement("button");
  clear.className = "btn ghost";
  clear.type = "button";
  clear.textContent = "清空";
  clear.addEventListener("click", clearAll);
  toolbar.append(demo, clear);

  initAssignmentPanel();

  // Load the built-in wiring sample, then immediately produce the demo
  // allocation table so the new panel is visible on first paint.
  loadSample().then(() => runAssign()).catch(() => {});
});
