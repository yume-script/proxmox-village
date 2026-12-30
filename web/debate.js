// 비서 [토론] 탭
function wireDebateTab() {
  const pane = document.getElementById("pane-debate");
  const tab = document.getElementById("tab-debate");
  if (!pane || !tab) return;

  let open = null, shown = "", turn = 0, busy = false, timer = null, lost = false, follow = false;
  let opts = { ai: [true, true, true], deep: false };
  try {
    const saved = JSON.parse(localStorage.getItem("village-debate") || "null");
    if (saved && Array.isArray(saved.ai) && saved.ai.length === 3) {
      opts = { ai: saved.ai.map(Boolean), deep: !!saved.deep };
    }
  } catch (e) {}

  pane.innerHTML = `<div class="pc-head pc-head-row"><span></span><span class="wk-acts"></span></div>`
    + `<div class="wk-body" aria-live="polite"></div><p class="wk-err" role="alert" hidden></p>`
    + `<div class="db-options"><label><input type="checkbox" data-ai="codex"> 코덱스</label>`
    + `<label><input type="checkbox" data-ai="gemini"> 제미나이</label>`
    + `<label><input type="checkbox" data-ai="claude"> 클로드 종합</label>`
    + `<select aria-label="토론 깊이"><option value="0">토론 (반박 1번)</option>`
    + `<option value="1">심층 (반박 2번까지)</option></select></div>`
    + `<p class="wk-dim db-warning">@코덱스처럼 부르면 그 AI만 답해요. 질문은 외부 AI로 보내지니 회사 업무나 개인정보는 적지 마세요.</p>`
    + `<form class="wk-form"><textarea class="pc-input" rows="3" maxlength="6000" aria-label="토론 질문"></textarea>`
    + `<button class="pc-send" type="submit">물어보기</button></form>`;

  const head = pane.querySelector(".pc-head span");
  const acts = pane.querySelector(".wk-acts");
  const body = pane.querySelector(".wk-body");
  const err = pane.querySelector(".wk-err");
  const form = pane.querySelector("form");
  const input = form.querySelector("textarea");
  const submit = form.querySelector("button");
  const select = pane.querySelector("select");
  const checks = [...pane.querySelectorAll("[data-ai]")];
  checks.forEach((x, i) => { x.checked = opts.ai[i]; });
  select.value = opts.deep ? "1" : "0";

  const el = (tag, cls, text) => {
    const x = document.createElement(tag);
    if (cls) x.className = cls;
    if (text != null) x.textContent = text;
    return x;
  };
  const button = (text, fn) => {
    const b = el("button", "ps-refresh", text);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  };
  const fail = (text) => {
    err.hidden = !text;
    err.textContent = text ? "⚠ " + text : "";
  };
  const saveOpts = () => {
    opts = { ai: checks.map((x) => x.checked), deep: select.value === "1" };
    try { localStorage.setItem("village-debate", JSON.stringify(opts)); } catch (e) {}
  };
  checks.forEach((x) => x.addEventListener("change", saveOpts));
  select.addEventListener("change", saveOpts);

  const drawList = (debates) => {
    head.textContent = "⚖️ AI 토론";
    acts.textContent = "";
    input.placeholder = "물어볼 것을 입력하세요";
    if (!debates.length) {
      body.append(el("p", "pc-hint", "물어볼 것을 적어 주세요. 코덱스와 제미나이가 따로 답하고 서로 반박한 뒤, 클로드가 결론을 정리해요."));
    }
    for (const d of debates) {
      const b = el("button", "wk-job");
      b.type = "button";
      b.append(el("span", "wk-title", `${d.id}. ${d.title}`),
        el("span", "wk-state", `${({ queued: "⏳ 차례 기다림", running: "💬 토론 중", done: "✅ 끝남", failed: "⚠️ 못 끝냄", stopped: "⏹ 멈춤" })[d.state] || d.state}${d.step ? " · " + d.step : ""}`));
      b.addEventListener("click", () => { open = d.id; shown = ""; load(); });
      body.append(b);
    }
  };
  const drawDebate = (d) => {
    const going = d.state === "queued" || d.state === "running";
    head.textContent = `⚖️ 토론 ${d.id}번`;
    acts.textContent = "";
    acts.append(button("목록", () => { open = null; shown = ""; load(); }));
    acts.append(going
      ? button("멈추기", () => { if (confirm("이 토론을 멈출까요?")) send({ id: d.id, stop: true }); })
      : button("지우기", () => { if (confirm("이 토론을 목록에서 지울까요?")) send({ id: d.id, delete: true }); }));
    input.placeholder = "덧붙이거나 이어서 물어볼 내용";

    const log = el("div", "pc-log");
    for (const m of d.messages || []) {
      if (m.role === "note") {
        log.append(el("div", "pc-hint", m.content));
        continue;
      }
      if (m.role === "user") {
        log.append(el("div", "pc-msg me", m.content));
        continue;
      }
      const name = { codex: "코덱스", gemini: "제미나이", claude: "클로드" }[m.role] || m.role;
      const msg = el("div", `pc-msg bot db-${m.role}`);
      msg.append(el("small", "db-name", name + (m.kind ? ` · ${m.kind}` : "")), el("span", "", m.content));
      log.append(msg);
    }
    if (going) log.append(el("div", "pc-msg bot pc-step", (d.step || "차례를 기다리는 중") + "…"));
    body.append(log);
    if (d.state === "done" && Number(d.tokens) > 0) {
      body.append(el("p", "wk-dim", `무료 모델이 쓴 토큰 ${d.tokens}`));
    }
    input.disabled = going;
    submit.disabled = going;
  };

  const draw = (d) => {
    const key = JSON.stringify(d);
    if (key === shown) return;
    const oldLog = body.querySelector(".pc-log");
    const stick = follow || !oldLog || oldLog.scrollHeight - oldLog.scrollTop - oldLog.clientHeight < 32;
    const at = oldLog ? oldLog.scrollTop : 0;
    shown = key;
    body.textContent = "";
    if (d.debate) drawDebate(d.debate);
    else {
      input.disabled = false;
      submit.disabled = false;
      drawList(d.debates || []);
    }
    const log = body.querySelector(".pc-log");
    follow = false;
    if (log && stick) {                      // 끝났으면 마지막 답(결론)의 첫 줄부터 보이게 한다
      const last = log.lastElementChild;
      log.scrollTop = last ? log.scrollTop + last.getBoundingClientRect().top - log.getBoundingClientRect().top - 8 : 0;
    } else if (log) log.scrollTop = at;      // 위로 올려 읽는 중이면 그 자리를 지킨다
    repositionOpenPanel();
  };

  const active = () => pane.isConnected && !pane.hidden;
  const call = async (payload) => {
    const my = ++turn;
    clearTimeout(timer);
    let d;
    try {
      const url = "/api/debate" + (!payload && open != null ? "?id=" + encodeURIComponent(open) : "");
      const r = await fetch(url, payload
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }
        : { cache: "no-store" });
      d = await r.json();
    } catch (e) { d = { ok: false, error: "연결 실패" }; }
    if (!active() || my !== turn) return null;
    if (d.ok) {
      if (d.debate) open = d.debate.id;
      else if (payload && payload.delete) open = null;
      if (payload) follow = true;            // 방금 물어본 글이 보이게
      draw(d);
      if (payload || lost) fail("");
      lost = false;
    } else {
      lost = !payload;                       // 다시 읽기가 실패한 것이면 이어졌을 때 지운다
      fail(d.error || "불러오지 못했어요");
    }
    const going = d.debate && /^(queued|running)$/.test(d.debate.state);
    timer = setTimeout(load, going ? 2500 : 8000);
    return d;
  };
  const load = () => {
    if (!active() || busy) return;
    call();
  };
  const send = async (payload) => {
    if (busy) return false;
    busy = true;
    submit.disabled = true;
    const d = await call(payload);
    busy = false;
    if (!input.disabled) submit.disabled = false;
    return !!(d && d.ok);
  };

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || input.disabled) return;
    const payload = { text, ai: checks.filter((x) => x.checked).map((x) => x.dataset.ai), deep: select.value === "1" };
    if (open != null) payload.id = open;
    if (await send(payload)) input.value = "";
  });
  tab.addEventListener("click", load);
}
