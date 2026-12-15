/* Proxmox Village - 마을 렌더러 (읽기 전용)
 *
 * 프로세스 한 개 = 주민 한 명, 게스트(CT/VM/host) = 마을 구역(마당+집).
 * /api/top 을 주기적으로 받아 그린다. 아무 것도 실행하지 않는다.
 */
"use strict";

const canvas = document.getElementById("village");
const ctx = canvas.getContext("2d");
const panel = document.getElementById("panel");
const panelBody = document.getElementById("panel-body");
const banner = document.getElementById("banner");

const KIND_ICON = { ct: "📦", vm: "🖥️", host: "🏰" };
const KIND_WORD = { ct: "컨테이너", vm: "가상머신", host: "호스트" };

let DPR = Math.min(window.devicePixelRatio || 1, 2);
let W = 0, H = 0;           // CSS 픽셀 기준 크기
let plots = [];            // [{key, kind, id, name, label, hue, x,y,w,h, villagers:[]}]
const villagers = new Map(); // key -> 주민 상태 (프레임 간 유지)
let lastData = null;
let selected = null;       // {type:'proc'|'guest', key}
let refreshTimer = null;

/* ---------- 유틸 ---------- */
function hashHue(s) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) & 0xffffffff;
  return ((h % 360) + 360) % 360;
}
function busyBucket(cpuPercent) {
  if (cpuPercent >= 40) return "hot";
  if (cpuPercent >= 5) return "busy";
  return "idle";
}
function bucketColor(b) {
  return b === "hot" ? "#e65a52" : b === "busy" ? "#e8b23a" : "#5ac77a";
}
function fmtPct(v) { return (v == null ? "—" : (Math.round(v * 10) / 10) + "%"); }

/* ---------- 레이아웃 ---------- */
function resize() {
  DPR = Math.min(window.devicePixelRatio || 1, 2);
  const stage = document.getElementById("stage");
  W = stage.clientWidth;
  H = stage.clientHeight;
  canvas.width = Math.round(W * DPR);
  canvas.height = Math.round(H * DPR);
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  if (lastData) layout(lastData);
}

function layout(data) {
  const guests = (data.guests || []).slice();
  // host(호스트 자체)는 맨 뒤 큰 구역으로
  guests.sort((a, b) => (a.kind === "host") - (b.kind === "host"));

  // 게스트 키 -> 마당 매핑. 프로세스를 담는다.
  const byKey = new Map();
  function keyOf(kind, id, name) { return `${kind}:${id}:${name}`; }
  for (const g of guests) {
    byKey.set(keyOf(g.kind, g.id, g.name), {
      key: keyOf(g.kind, g.id, g.name), kind: g.kind, id: g.id, name: g.name,
      cpu_percent: g.cpu_percent, machine_percent: g.machine_percent,
      hue: hashHue(g.kind + g.id), villagers: [],
    });
  }
  // 게스트 목록에 없는 프로세스 소속은 "기타" 마당
  let other = null;
  for (const p of (data.processes || [])) {
    let plot = byKey.get(p.guest);
    if (!plot) {
      if (!other) {
        other = { key: "__other__", kind: "etc", id: "", name: "기타",
                  hue: 210, villagers: [] };
        byKey.set("__other__", other);
      }
      plot = other;
    }
    plot.villagers.push(p);
  }

  let arr = Array.from(byKey.values());
  // 빈 마당(주민 0)이 너무 많으면 뒤로, 주민 많은 마당을 앞/크게
  arr.sort((a, b) => b.villagers.length - a.villagers.length);

  // 반응형 그리드. 마당 크기는 주민 수에 따라 가중.
  const n = Math.max(1, arr.length);
  const cols = Math.max(1, Math.min(n, Math.round(Math.sqrt(n * (W / Math.max(H, 1)) * 1.1)) || 1));
  const rows = Math.ceil(n / cols);
  const pad = 14;
  const cellW = (W - pad) / cols;
  const cellH = (H - pad) / rows;

  arr.forEach((plot, i) => {
    const c = i % cols, r = Math.floor(i / cols);
    plot.x = pad + c * cellW;
    plot.y = pad + r * cellH;
    plot.w = cellW - pad;
    plot.h = cellH - pad;
    plot.label = plot.kind === "etc" ? "기타"
      : (plot.name || `${plot.kind}${plot.id}`) +
        (plot.kind === "host" ? "" : ` · ${KIND_WORD[plot.kind] || plot.kind} ${plot.id}`);
    // 주민 상태 생성/유지. 같은 이름 프로세스가 여럿일 수 있어 인덱스로 구분한다.
    const counts = {};
    plot.villagers.forEach((p) => {
      const idx = counts[p.name] = (counts[p.name] || 0) + 1;
      const vk = plot.key + "||" + p.name + "||" + idx;
      p._vk = vk;
      let v = villagers.get(vk);
      if (!v) {
        v = { vk, phase: Math.random() * Math.PI * 2, speed: 0.4 + Math.random() * 0.6,
              rx: Math.random(), ry: Math.random(), tx: Math.random(), ty: Math.random(),
              appear: performance.now() };
        villagers.set(vk, v);
      }
      v.proc = p;
      v.plotKey = plot.key;
    });
  });

  // 사라진 주민 제거
  const allLive = new Set();
  arr.forEach((pl) => pl.villagers.forEach((p) => allLive.add(p._vk)));
  for (const vk of Array.from(villagers.keys())) {
    if (!allLive.has(vk)) villagers.delete(vk);
  }

  plots = arr;
}

/* ---------- 그리기 ---------- */
function yardRect(plot) {
  // 라벨 공간 빼고 마당 안쪽 영역
  return { x: plot.x + 8, y: plot.y + 30, w: plot.w - 16, h: plot.h - 40 };
}

function draw(now) {
  ctx.clearRect(0, 0, W, H);
  // 배경 잔디 그라데이션
  const g = ctx.createLinearGradient(0, 0, 0, H);
  g.addColorStop(0, "#132033");
  g.addColorStop(1, "#0d1626");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, W, H);

  for (const plot of plots) drawPlot(plot, now);
  for (const plot of plots) {
    const yr = yardRect(plot);
    for (const p of plot.villagers) {
      const v = villagers.get(p._vk);
      if (v) drawVillager(v, yr, now);
    }
  }
  requestAnimationFrame(draw);
}

function drawPlot(plot, now) {
  const { x, y, w, h } = plot;
  if (w <= 0 || h <= 0) return;
  const hue = plot.hue;
  // 마당
  ctx.fillStyle = `hsla(${hue},40%,24%,0.55)`;
  ctx.strokeStyle = `hsla(${hue},45%,55%,0.5)`;
  ctx.lineWidth = 1.5;
  roundRect(x, y, w, h, 12);
  ctx.fill();
  ctx.stroke();

  // 집 아이콘 + 라벨 (좌상단 간판)
  const icon = KIND_ICON[plot.kind] || "🏠";
  ctx.font = "16px sans-serif";
  ctx.textBaseline = "middle";
  ctx.fillText(icon, x + 12, y + 16);
  ctx.font = "600 13px sans-serif";
  ctx.fillStyle = "#e8eef7";
  const label = fitText(plot.label, w - 90);
  ctx.fillText(label, x + 34, y + 16);
  // 주민 수 배지
  const cnt = plot.villagers.length;
  const badge = `${cnt}명`;
  ctx.font = "11px sans-serif";
  ctx.fillStyle = `hsla(${hue},45%,70%,0.9)`;
  const bw = ctx.measureText(badge).width;
  ctx.textAlign = "right";
  ctx.fillText(badge, x + w - 10, y + 16);
  ctx.textAlign = "left";
}

function drawVillager(v, yr, now) {
  const p = v.proc;
  const bucket = busyBucket(p.cpu_percent);
  const col = bucketColor(bucket);
  // 목표점으로 천천히 이동 (한가할수록 느리게 배회)
  const wanderSpeed = bucket === "hot" ? 0.012 : bucket === "busy" ? 0.007 : 0.0035;
  v.rx += (v.tx - v.rx) * wanderSpeed;
  v.ry += (v.ty - v.ry) * wanderSpeed;
  if (Math.abs(v.tx - v.rx) < 0.02 && Math.abs(v.ty - v.ry) < 0.02) {
    v.tx = 0.08 + Math.random() * 0.84;
    v.ty = 0.12 + Math.random() * 0.8;
  }
  const px = yr.x + v.rx * yr.w;
  const py = yr.y + v.ry * yr.h;
  const bob = Math.sin(now * 0.004 * v.speed + v.phase) * (bucket === "idle" ? 1.2 : 3);
  const size = 7 + Math.min(6, p.cpu_percent / 14);
  const fade = Math.min(1, (now - v.appear) / 500);

  v._hit = { x: px, y: py - size, r: size + 9 };

  ctx.globalAlpha = fade;
  // 그림자
  ctx.fillStyle = "rgba(0,0,0,0.3)";
  ctx.beginPath();
  ctx.ellipse(px, py + size * 0.5, size * 0.9, size * 0.35, 0, 0, Math.PI * 2);
  ctx.fill();

  // hot 오라 (맥동)
  if (bucket === "hot") {
    const pulse = 0.5 + 0.5 * Math.sin(now * 0.008 + v.phase);
    ctx.fillStyle = `rgba(230,90,82,${0.12 + pulse * 0.16})`;
    ctx.beginPath();
    ctx.arc(px, py - size + bob, size + 7 + pulse * 3, 0, Math.PI * 2);
    ctx.fill();
  }

  // 몸 (로브)
  ctx.fillStyle = col;
  ctx.beginPath();
  ctx.moveTo(px, py - size * 1.4 + bob);
  ctx.lineTo(px - size * 0.8, py + size * 0.3 + bob);
  ctx.lineTo(px + size * 0.8, py + size * 0.3 + bob);
  ctx.closePath();
  ctx.fill();
  // 머리
  ctx.fillStyle = "#f2d6b3";
  ctx.beginPath();
  ctx.arc(px, py - size * 1.6 + bob, size * 0.55, 0, Math.PI * 2);
  ctx.fill();
  // 선택 표시
  if (selected && selected.type === "proc" && selected.key === p._vk) {
    ctx.strokeStyle = "#6aa0ff";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(px, py - size * 0.6 + bob, size + 7, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;

  // 이름(바쁜 주민 위주로, 작게)
  if (bucket !== "idle" || v._hover) {
    ctx.font = "10px sans-serif";
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(232,238,247,0.85)";
    ctx.fillText(fitText(p.name, 90), px, py + size * 1.6 + bob);
    ctx.textAlign = "left";
  }
}

function roundRect(x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}
function fitText(s, maxw) {
  s = s || "";
  if (ctx.measureText(s).width <= maxw) return s;
  while (s.length > 1 && ctx.measureText(s + "…").width > maxw) s = s.slice(0, -1);
  return s + "…";
}

/* ---------- 상호작용 ---------- */
function hitTest(mx, my) {
  // 주민 먼저
  for (const [vk, v] of villagers) {
    const h = v._hit;
    if (h && (mx - h.x) ** 2 + (my - h.y) ** 2 <= h.r * h.r) return { type: "proc", v };
  }
  // 마당
  for (const plot of plots) {
    if (mx >= plot.x && mx <= plot.x + plot.w && my >= plot.y && my <= plot.y + plot.h)
      return { type: "guest", plot };
  }
  return null;
}

canvas.addEventListener("mousemove", (e) => {
  const r = canvas.getBoundingClientRect();
  const hit = hitTest(e.clientX - r.left, e.clientY - r.top);
  for (const [, v] of villagers) v._hover = false;
  if (hit && hit.type === "proc") hit.v._hover = true;
  canvas.style.cursor = hit ? "pointer" : "default";
});
canvas.addEventListener("click", (e) => {
  const r = canvas.getBoundingClientRect();
  const hit = hitTest(e.clientX - r.left, e.clientY - r.top);
  if (!hit) { closePanel(); return; }
  if (hit.type === "proc") openProc(hit.v.proc);
  else openGuest(hit.plot);
});
document.getElementById("panel-close").addEventListener("click", closePanel);

function closePanel() { panel.hidden = true; selected = null; }

function openProc(p) {
  selected = { type: "proc", key: p._vk };
  const bucket = busyBucket(p.cpu_percent);
  const word = KIND_WORD[p.guest_kind] || (p.guest_kind || "");
  const where = p.guest_kind === "host" ? "호스트 자체"
    : `${p.guest_name || "?"} (${word} ${p.guest_id || "?"})`;
  panelBody.innerHTML = `
    <h2>${esc(p.name)}</h2>
    <div class="sub">${bucket === "hot" ? "🔥 매우 바쁨" : bucket === "busy" ? "⚡ 바쁨" : "🌿 한가함"}</div>
    <div class="kv"><span class="k">위치</span><span class="v">${esc(where)}</span></div>
    <div class="kv"><span class="k">CPU (코어 1개=100)</span><span class="v">${fmtPct(p.cpu_percent)}</span></div>
    <div class="kv"><span class="k">머신 전체 대비</span><span class="v">${fmtPct(p.machine_percent)}</span></div>
    <div class="meter"><span style="width:${Math.min(100, p.cpu_percent)}%;background:${bucketColor(bucket)}"></span></div>
    <p class="sub" style="margin-top:16px">프로세스 이름만 표시됩니다. 명령줄 인자는 보안상 가져오지 않습니다(읽기 전용).</p>`;
  panel.hidden = false;
}

function openGuest(plot) {
  selected = { type: "guest", key: plot.key };
  const procs = plot.villagers.slice().sort((a, b) => b.cpu_percent - a.cpu_percent);
  const rows = procs.map((p) =>
    `<li><span class="pn">${esc(p.name)}</span><span class="pc">${fmtPct(p.cpu_percent)}</span></li>`).join("");
  const sub = plot.kind === "etc" ? "게스트 목록 밖 프로세스"
    : `${KIND_WORD[plot.kind] || plot.kind} ${plot.id}`;
  panelBody.innerHTML = `
    <h2>${esc(plot.name || plot.label)}</h2>
    <div class="sub">${esc(sub)} · 주민 ${procs.length}명</div>
    ${plot.machine_percent != null ? `<div class="kv"><span class="k">구역 CPU (머신 대비)</span><span class="v">${fmtPct(plot.machine_percent)}</span></div>` : ""}
    <ul class="plist">${rows || '<li class="sub">표시할 프로세스 없음</li>'}</ul>`;
  panel.hidden = false;
}

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ---------- 데이터 ---------- */
function setPill(id, text, cls) {
  const el = document.getElementById(id);
  el.textContent = text;
  el.className = "pill" + (cls ? " " + cls : "");
}

async function refresh() {
  let data;
  try {
    const res = await fetch("/api/top", { cache: "no-store" });
    data = await res.json();
  } catch (e) {
    setPill("stat-conn", "서버 응답 없음", "pill-bad");
    return;
  }
  lastData = data;
  layout(data);

  if (data.ok || data.stale) {
    const procN = (data.processes || []).length;
    const guestN = (data.guests || []).length;
    setPill("stat-conn", data.stale ? "일시 지연" : "연결됨", data.stale ? "pill-stale" : "pill-ok");
    setPill("stat-cores", "코어 " + (data.cores ?? "—"));
    setPill("stat-guests", "구역 " + guestN);
    setPill("stat-procs", "주민 " + procN);
  } else {
    setPill("stat-conn", "연결 실패", "pill-bad");
    setPill("stat-cores", "코어 —");
    setPill("stat-guests", "구역 —");
    setPill("stat-procs", "주민 —");
  }
  setPill("stat-updated", "갱신 " + new Date((data.ts || Date.now() / 1000) * 1000).toLocaleTimeString("ko-KR"), "pill-dim");

  // host_percent 가 top 안에는 없으므로 숨김 처리(있으면 표시)
  const hp = data.host_percent;
  setPill("stat-host", hp == null ? "호스트 CPU —" : "호스트 CPU " + fmtPct(hp));

  if (!data.ok) {
    banner.hidden = false;
    banner.className = "banner" + (data.stale ? " warn" : "");
    banner.textContent = (data.stale ? "⚠ 최신 데이터를 못 받아 직전 상태를 보여 줍니다 — " : "⚠ ") + (data.reason || "알 수 없는 오류");
  } else {
    banner.hidden = true;
  }

  // 선택 패널 갱신(상세가 열려 있으면 최신 수치로)
  if (selected && !panel.hidden) {
    if (selected.type === "proc") {
      const v = villagers.get(selected.key);
      if (v) openProc(v.proc); else closePanel();
    } else {
      const plot = plots.find((p) => p.key === selected.key);
      if (plot) openGuest(plot); else closePanel();
    }
  }

  // 다음 갱신 주기 (서버 TTL 존중)
  const ms = Math.max(2000, (data.ttl || 3) * 1000);
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, ms);
}

window.addEventListener("resize", resize);
resize();
requestAnimationFrame(draw);
refresh();
