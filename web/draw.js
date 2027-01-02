// 비서 [그림] 탭
function wireDrawTab() {
  const pane = document.getElementById("pane-draw");
  const tab = document.getElementById("tab-draw");
  if (!pane || !tab) return;

  let turn = 0, timer = null, busy = false, shown = "", lost = false;
  let size = "square";
  try {
    const saved = localStorage.getItem("village-draw-size");
    if (["square", "wide", "tall"].includes(saved)) size = saved;
  } catch (e) {}

  pane.innerHTML = `<div class="pc-head">🎨 그림</div>`
    + `<p class="wk-dim">집 PC로 그려요. 꺼져 있으면 깨우느라 3분까지 걸려요.</p>`
    + `<p class="wk-err" role="alert" hidden></p>`
    + `<form class="wk-form"><textarea class="pc-input" maxlength="2000" aria-label="그림 설명"></textarea>`
    + `<select class="dr-size" aria-label="그림 크기"><option value="square">정사각형</option>`
    + `<option value="wide">가로</option><option value="tall">세로</option></select>`
    + `<button class="pc-send" type="submit">그리기</button></form>`
    + `<div class="dr-list" aria-live="polite"></div>`;

  const err = pane.querySelector(".wk-err");
  const form = pane.querySelector("form");
  const input = form.querySelector("textarea");
  const select = form.querySelector("select");
  const submit = form.querySelector("button");
  const list = pane.querySelector(".dr-list");
  select.value = size;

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
  const active = () => pane.isConnected && !pane.hidden;
  const imageUrl = (id) => "/api/draw/image?id=" + encodeURIComponent(id);

  const makeCard = (job) => {
    const card = el("article", "dr-card");
    card.dataset.id = job.id;
    const media = el("div", "dr-media");
    if (job.state === "done") {
      const link = document.createElement("a");
      link.href = imageUrl(job.id);
      link.target = "_blank";
      link.rel = "noopener";
      const img = document.createElement("img");
      img.src = link.href;
      img.loading = "lazy";
      img.alt = job.prompt || "그림";
      link.append(img);
      media.append(link);
    } else {
      const states = {
        queued: "차례를 기다려요",
        waking: "PC를 깨우는 중이에요",
        running: "그리는 중이에요"
      };
      media.append(el("p", "dr-state", job.state === "failed" ? (job.error || "그리지 못했어요") : (states[job.state] || "상태를 확인하고 있어요")));
    }
    card.append(media, el("p", "dr-prompt", job.prompt || ""));
    if (job.source === "discord") card.append(el("span", "dr-source", "디스코드"));
    else if (job.source === "terminal") card.append(el("span", "dr-source", "터미널"));

    const actions = el("div", "dr-actions");
    actions.append(button("다시 그리기", () => {
      input.value = job.prompt || "";
      select.value = ["square", "wide", "tall"].includes(job.size) ? job.size : size;
      input.focus();
    }));
    if (job.state === "done") {
      const save = el("a", "ps-refresh", "저장");
      save.href = imageUrl(job.id);
      save.download = `draw-${job.id}.png`;
      actions.append(save);
    }
    if (job.state !== "waking" && job.state !== "running") {
      actions.append(button("지우기", async () => {
        if (!confirm("이 그림을 지울까요?")) return;
        await send({ delete: true, id: job.id });
      }));
    }
    card.append(actions);
    return card;
  };

  const draw = (jobs) => {
    const key = JSON.stringify(jobs);
    if (key === shown) return;
    shown = key;
    const old = new Map([...list.children].map((card) => [card.dataset.id, card]));
    const frag = document.createDocumentFragment();
    for (const job of jobs) {
      const prior = old.get(String(job.id));
      const card = prior && prior.dataset.state === "done" && job.state === "done"
        ? prior : makeCard(job);
      card.dataset.state = job.state;
      frag.append(card);
    }
    list.replaceChildren(frag);
    repositionOpenPanel();
  };

  const call = async (payload) => {
    const my = ++turn;
    clearTimeout(timer);
    let d;
    try {
      const r = await fetch("/api/draw", payload
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }
        : { cache: "no-store" });
      d = await r.json();
    } catch (e) { d = { ok: false, error: "연결하지 못했어요" }; }
    if (!active() || my !== turn) return null;
    if (d.ok) {
      if (Array.isArray(d.jobs)) {
        draw(d.jobs);
        if (payload || lost) fail("");
        lost = false;
        const running = d.jobs.some((j) => ["queued", "waking", "running"].includes(j.state));
        timer = setTimeout(load, running ? 2000 : 15000);
      } else {
        if (payload) fail("");
        timer = setTimeout(load, 15000);
      }
    } else {
      lost = !payload;
      fail(d.error || "불러오지 못했어요");
      timer = setTimeout(load, 15000);
    }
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
    submit.disabled = false;
    if (d && d.ok && payload && !payload.delete) input.value = "";
    if (d && d.ok && payload) load();
    return !!(d && d.ok);
  };

  select.addEventListener("change", () => {
    size = select.value;
    try { localStorage.setItem("village-draw-size", size); } catch (e) {}
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const prompt = input.value.trim();
    if (!prompt || busy) return;
    send({ prompt, size: select.value });
  });
  tab.addEventListener("click", load);
}
