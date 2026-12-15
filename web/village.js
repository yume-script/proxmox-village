/* Proxmox Village - 마을 렌더러 (읽기 전용, 픽셀아트 룩)
 *
 * 주민 = (1) 앱 수집기가 찾은 "내 앱"(/api/apps, 로컬 /proc) + (2) top 프로세스(/api/top).
 * 상태(한가함/작업/매우 바쁨/쉬는 중/멈춤)에 따라 자세·색이 바뀐다.
 * 배경·캐릭터·소품 아트는 agent-village(MIT, 저작자 강C)의 기본 아트를 재사용한다.
 * 선택적으로 /roster.json 으로 top 프로세스 주민을 꾸밀 수 있다.
 */
"use strict";

const canvas = document.getElementById("village");
const ctx = canvas.getContext("2d");
const panel = document.getElementById("panel");
const panelBody = document.getElementById("panel-body");
const banner = document.getElementById("banner");

const CHARS = ["codex", "gemini"];
const POSES = ["idle", "work", "walkA", "walkB", "raise", "sleep", "portrait"];
const H_SPRITE = 128;
let BGW = 1672, BGH = 941;

const KIND_WORD = { ct: "컨테이너", vm: "가상머신", host: "호스트", etc: "기타" };
const TYPE_ICON = { docker: "🐳", app: "📦", bot: "🤖", cron: "⏰", rclone: "☁️",
                    media: "🎬", proxmox: "🖥️", db: "🗄️", web: "🌐", process: "⚙️" };
const GENERIC = new Set(["python", "python3", "node", "nodejs", "uvicorn", "gunicorn", "sh", "bash", "deno", "bun"]);

/* ---------- 이미지 ---------- */
const IMG = {};
let imgReady = false;
function loadImages(done) {
  const list = ["art/background.png", "art/props/sparkle.png"];
  for (const c of CHARS) for (const p of POSES) list.push(`art/${c}/${p}.png`);
  let left = list.length;
  for (const src of list) {
    const im = new Image();
    im.onload = im.onerror = () => {
      if (src.endsWith("background.png") && im.naturalWidth) { BGW = im.naturalWidth; BGH = im.naturalHeight; }
      if (--left === 0) { imgReady = true; done(); }
    };
    im.src = "/" + src;
    IMG[src] = im;
  }
}
const poseImg = (char, pose) => IMG[`art/${char}/${pose}.png`];

/* ---------- 유틸 ---------- */
function hashInt(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) & 0xffffffff; return h >>> 0; }
function hashHue(s) { return hashInt(s) % 360; }
function busyBucket(cpu) { return cpu >= 40 ? "hot" : cpu >= 5 ? "busy" : cpu < 0.5 ? "sleep" : "idle"; }
function bucketColor(b) {
  return b === "hot" ? "#e65a52" : b === "busy" ? "#e8b23a" : b === "down" ? "#9aa3af"
    : b === "sleep" ? "#6f86a8" : "#5ac77a";
}
function fmtPct(v) { return v == null ? "—" : (Math.round(v * 10) / 10) + "%"; }

function inferType(name) {
  const n = (name || "").toLowerCase();
  if (n.includes("rclone")) return "rclone";
  if (n.includes("cron")) return "cron";
  if (n.includes("docker") || n.includes("containerd")) return "docker";
  if (n.includes("ffmpeg") || n.includes("plex") || n.includes("transcode")) return "media";
  if (n.startsWith("pve") || n.includes("qemu") || n.includes("kvm") || n.includes("pmxcfs")) return "proxmox";
  if (n.includes("postgres") || n.includes("mysql") || n.includes("maria") || n.includes("redis")) return "db";
  if (n.includes("nginx") || n.includes("caddy") || n.includes("apache") || n.includes("httpd")) return "web";
  if (n.includes("python") || n.includes("node") || n.includes("bot") || n.includes("gunicorn") || n.includes("uvicorn")) return "app";
  return "process";
}
const typeIcon = (t) => TYPE_ICON[t] || "⚙️";

/* ---------- 로스터(선택, top 프로세스용) ---------- */
let ROSTER = [];
async function loadRoster() {
  try {
    const r = await fetch("/roster.json", { cache: "no-store" });
    if (!r.ok) return;
    const j = await r.json();
    ROSTER = Array.isArray(j) ? j : (j.residents || []);
  } catch (e) { ROSTER = []; }
}
function applyRoster(p) {
  for (const e of ROSTER) {
    const m = (e.match || "").toLowerCase();
    if (!m) continue;
    if ((p.name || "").toLowerCase().includes(m) || (p.guest || "").toLowerCase().includes(m)) return e;
  }
  return null;
}

/* ---------- 슬롯 ---------- */
let SLOTS = [];
function buildSlots() {
  const rows = [
    { y: 0.17, xs: [0.07, 0.21, 0.35, 0.5, 0.65, 0.79, 0.93] },
    { y: 0.31, xs: [0.09, 0.24, 0.76, 0.91] },
    { y: 0.47, xs: [0.07, 0.19, 0.81, 0.93] },
    { y: 0.63, xs: [0.09, 0.23, 0.77, 0.91] },
    { y: 0.83, xs: [0.07, 0.21, 0.37, 0.63, 0.79, 0.93] },
  ];
  SLOTS = [];
  for (const r of rows) for (const x of r.xs) SLOTS.push({ x: x * BGW, y: r.y * BGH });
  SLOTS.sort((a, b) => (hashInt(`${Math.round(a.x)}:${Math.round(a.y)}`) - hashInt(`${Math.round(b.x)}:${Math.round(b.y)}`)));
}

/* ---------- 주민(앱 + 프로세스 통합 유닛) ---------- */
const residents = new Map();   // vk -> {unit, wx, wy, phase, appear}

function mkChar(ov, key) {
  return (ov && CHARS.includes(ov)) ? ov : CHARS[hashInt(key) % CHARS.length];
}

function buildResidents(top, appsData) {
  const units = [];
  const appHosts = new Set();

  // 1) 앱 수집기 주민 (항상 이름 있음; 멈춘 앱도 표시)
  for (const a of ((appsData && appsData.apps) || [])) {
    if (a.host) appHosts.add(String(a.host).toLowerCase());
    units.push({
      _vk: `app||${a.host || ""}||${a.name}`,
      _name: a.name, _type: a.type || "app", _desc: a.desc || "",
      _char: mkChar(a.char, (a.host || "") + a.name),
      _hue: (a.hue != null) ? a.hue : hashHue(a.name),
      _app: true, running: !!a.running, instances: a.instances || 0, _host: a.host || "",
      cpu_percent: a.cpu_percent || 0,
      _state: a.running ? busyBucket(a.cpu_percent || 0) : "down",
      _prio: 0,
    });
  }

  // 2) top 프로세스 주민 (앱이 덮는 로컬 컨테이너의 generic 프로세스는 숨겨 중복 제거)
  const counts = {};
  for (const p of ((top && top.processes) || [])) {
    const ov = applyRoster(p);
    if (ov && ov.hide) continue;
    const gname = (p.guest_name || "").toLowerCase();
    if (GENERIC.has((p.name || "").toLowerCase()) && appHosts.has(gname)) continue;
    const idx = counts[p.name] = (counts[p.name] || 0) + 1;
    units.push({
      _vk: `${p.guest}||${p.name}||${idx}`,
      _name: (ov && ov.name) || p.name, _type: (ov && ov.type) || inferType(p.name),
      _desc: (ov && ov.desc) || "",
      _char: mkChar(ov && ov.char, p.guest + p.name),
      _hue: (ov && ov.hue != null) ? ov.hue : (hashHue(p.guest) + (hashInt(p.name) % 40) - 20 + 360) % 360,
      _app: false,
      cpu_percent: p.cpu_percent, machine_percent: p.machine_percent,
      guest: p.guest, guest_kind: p.guest_kind, guest_id: p.guest_id, guest_name: p.guest_name, name: p.name,
      _state: busyBucket(p.cpu_percent), _prio: 1,
    });
  }

  units.sort((a, b) => a._prio - b._prio || (b.cpu_percent || 0) - (a.cpu_percent || 0));
  const live = new Set();
  units.forEach((u, i) => {
    live.add(u._vk);
    let v = residents.get(u._vk);
    if (!v) { v = { phase: Math.random() * Math.PI * 2, appear: performance.now() }; residents.set(u._vk, v); }
    v.unit = u;
    const slot = SLOTS.length ? SLOTS[i % SLOTS.length] : { x: BGW / 2, y: BGH / 2 };
    const ring = Math.floor(i / Math.max(1, SLOTS.length));
    v.wx = slot.x + (ring ? ring * 46 * ((i % 2) ? 1 : -1) : 0);
    v.wy = slot.y + (ring ? ring * 10 : 0);
  });
  for (const vk of Array.from(residents.keys())) if (!live.has(vk)) residents.delete(vk);
}

/* ---------- 틴트 ---------- */
const tintCache = new Map();
function tinted(char, pose, hue, gray) {
  const key = `${char}|${pose}|${Math.round(hue / 15) * 15}|${gray ? 1 : 0}`;
  let c = tintCache.get(key);
  if (c) return c;
  const im = poseImg(char, pose);
  if (!im || !im.naturalWidth) return im;
  c = document.createElement("canvas");
  c.width = im.naturalWidth; c.height = im.naturalHeight;
  const g = c.getContext("2d");
  g.drawImage(im, 0, 0);
  g.globalCompositeOperation = "source-atop";
  g.fillStyle = gray ? "rgba(120,130,145,0.55)" : `hsla(${hue},60%,50%,0.22)`;
  g.fillRect(0, 0, c.width, c.height);
  g.globalCompositeOperation = "source-over";
  tintCache.set(key, c);
  return c;
}

/* ---------- 뷰 ---------- */
let DPR = 1, SCALE = 1, OFFX = 0, OFFY = 0, Wc = 0, Hc = 0;
function resize() {
  DPR = Math.min(window.devicePixelRatio || 1, 2);
  const stage = document.getElementById("stage");
  Wc = stage.clientWidth; Hc = stage.clientHeight;
  canvas.width = Math.round(Wc * DPR);
  canvas.height = Math.round(Hc * DPR);
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  SCALE = Math.max(Wc / BGW, Hc / BGH);
  OFFX = (Wc - BGW * SCALE) / 2;
  OFFY = (Hc - BGH * SCALE) / 2;
}
const sx = (x) => OFFX + x * SCALE;
const sy = (y) => OFFY + y * SCALE;

/* ---------- 그리기 ---------- */
function draw(now) {
  ctx.clearRect(0, 0, Wc, Hc);
  if (!imgReady) { requestAnimationFrame(draw); return; }
  const bg = IMG["art/background.png"];
  if (bg && bg.naturalWidth) ctx.drawImage(bg, OFFX, OFFY, BGW * SCALE, BGH * SCALE);
  const list = Array.from(residents.values());
  list.sort((a, b) => a.wy - b.wy);
  for (const v of list) drawResident(v, now);
  requestAnimationFrame(draw);
}

function poseFor(state, now, phase) {
  if (state === "down" || state === "sleep") return "sleep";
  if (state === "busy" || state === "hot") return "work";
  const t = Math.floor(now / 520 + phase * 3) % 6;
  return t === 2 ? "walkA" : t === 5 ? "walkB" : "idle";
}

function drawResident(v, now) {
  const u = v.unit;
  const st = u._state;
  const pose = poseFor(st, now, v.phase);
  const img = tinted(u._char, pose, u._hue, st === "down");
  const nat = poseImg(u._char, pose);
  if (!img || !img.width || !nat || !nat.naturalWidth) return;

  const h = H_SPRITE * SCALE;
  const w = h * (nat.naturalWidth / nat.naturalHeight);
  const bob = Math.sin(now * 0.004 + v.phase) * (st === "sleep" || st === "down" ? 0.5 : st === "idle" ? 2 : 3.5) * SCALE;
  const cx = sx(v.wx), footY = sy(v.wy) + bob;
  const x = cx - w / 2, y = footY - h;
  const fade = Math.min(1, (now - v.appear) / 450);
  v._hit = { x: x - 6, y: y - 4, w: w + 12, h: h + 34 };

  ctx.globalAlpha = fade * (st === "down" ? 0.6 : 1);
  ctx.fillStyle = "rgba(0,0,0,0.22)";
  ctx.beginPath(); ctx.ellipse(cx, footY - 2, w * 0.33, h * 0.05, 0, 0, Math.PI * 2); ctx.fill();

  if (st === "hot") {
    const sp = IMG["art/props/sparkle.png"];
    if (sp && sp.naturalWidth) {
      const k = (now / 260) % 3, s = (18 + k * 4) * SCALE;
      ctx.globalAlpha = fade * (0.6 + 0.4 * Math.sin(now * 0.01 + v.phase));
      ctx.drawImage(sp, cx + w * 0.18, y - 6 * SCALE - k, s, s);
      ctx.globalAlpha = fade;
    }
  }

  ctx.drawImage(img, x, y, w, h);
  if (selectedVk === u._vk) { ctx.strokeStyle = "#ffd27a"; ctx.lineWidth = 2; ctx.strokeRect(x - 3, y - 3, w + 6, h + 6); }
  ctx.globalAlpha = 1;

  drawNameplate(cx, footY + 4, u);
}

function drawNameplate(cx, topY, u) {
  const label = `${typeIcon(u._type)} ${u._name}`;
  ctx.font = `${Math.max(11, Math.round(13 * Math.min(SCALE, 1.6)))}px -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif`;
  const padX = 9, dotR = 4, gap = 7;
  const tw = ctx.measureText(label).width;
  const w = padX * 2 + dotR * 2 + gap + tw, h = 22;
  const x = cx - w / 2, y = topY;
  const g = ctx.createLinearGradient(0, y, 0, y + h);
  g.addColorStop(0, "#6b4a2b"); g.addColorStop(1, "#4a3220");
  ctx.fillStyle = g; roundRect(x, y, w, h, 7); ctx.fill();
  ctx.strokeStyle = "rgba(0,0,0,0.45)"; ctx.lineWidth = 1.5; ctx.stroke();
  ctx.strokeStyle = "rgba(255,220,170,0.18)"; ctx.lineWidth = 1;
  roundRect(x + 1.5, y + 1.5, w - 3, h - 3, 6); ctx.stroke();
  ctx.fillStyle = bucketColor(u._state);
  ctx.beginPath(); ctx.arc(x + padX + dotR, y + h / 2, dotR, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = u._state === "down" ? "#c6ccd6" : "#f3e7d3";
  ctx.textBaseline = "middle"; ctx.textAlign = "left";
  ctx.fillText(label, x + padX + dotR * 2 + gap, y + h / 2 + 0.5);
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

/* ---------- 상호작용 ---------- */
let selectedVk = null;
function hitTest(mx, my) {
  const list = Array.from(residents.values()).sort((a, b) => b.wy - a.wy);
  for (const v of list) {
    const h = v._hit;
    if (h && mx >= h.x && mx <= h.x + h.w && my >= h.y && my <= h.y + h.h) return v;
  }
  return null;
}
canvas.addEventListener("mousemove", (e) => {
  const r = canvas.getBoundingClientRect();
  canvas.style.cursor = hitTest(e.clientX - r.left, e.clientY - r.top) ? "pointer" : "default";
});
canvas.addEventListener("click", (e) => {
  const r = canvas.getBoundingClientRect();
  const v = hitTest(e.clientX - r.left, e.clientY - r.top);
  if (!v) { closePanel(); return; }
  openResident(v.unit);
});
document.getElementById("panel-close").addEventListener("click", closePanel);
function closePanel() { panel.hidden = true; selectedVk = null; }

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function moodText(st) {
  return st === "hot" ? "🔥 매우 바쁨" : st === "busy" ? "⚡ 일하는 중"
    : st === "down" ? "⛔ 멈춤(실행 안 됨)" : st === "sleep" ? "😴 쉬는 중" : "🌿 한가함";
}

function openResident(u) {
  selectedVk = u._vk;
  const st = u._state;
  const typeLabel = TYPE_ICON[u._type] ? u._type : (u._app ? "앱" : "프로세스");
  let rows;
  if (u._app) {
    rows = `
      <div class="kv"><span class="k">위치(컨테이너)</span><span class="v">${esc(u._host || "로컬")}</span></div>
      <div class="kv"><span class="k">상태</span><span class="v">${u.running ? "실행 중" : "멈춤"}${u.running ? ` · ${u.instances}개 프로세스` : ""}</span></div>
      <div class="kv"><span class="k">CPU (코어 1개=100)</span><span class="v">${u.running ? fmtPct(u.cpu_percent) : "—"}</span></div>
      <div class="meter"><span style="width:${u.running ? Math.min(100, u.cpu_percent) : 0}%;background:${bucketColor(st)}"></span></div>
      <p class="sub" style="margin-top:14px">앱 수집기(로컬 /proc)로 식별된 주민입니다. 명령줄 인자는 내보내지 않습니다(읽기 전용).</p>`;
  } else {
    const word = KIND_WORD[u.guest_kind] || (u.guest_kind || "");
    const where = u.guest_kind === "host" ? "호스트 자체" : `${esc(u.guest_name || "?")} (${word} ${esc(u.guest_id || "?")})`;
    rows = `
      <div class="kv"><span class="k">실제 프로세스</span><span class="v">${esc(u.name)}</span></div>
      <div class="kv"><span class="k">위치</span><span class="v">${where}</span></div>
      <div class="kv"><span class="k">CPU (코어 1개=100)</span><span class="v">${fmtPct(u.cpu_percent)}</span></div>
      <div class="kv"><span class="k">머신 전체 대비</span><span class="v">${fmtPct(u.machine_percent)}</span></div>
      <div class="meter"><span style="width:${Math.min(100, u.cpu_percent)}%;background:${bucketColor(st)}"></span></div>
      <p class="sub" style="margin-top:14px">프로세스 이름만 표시됩니다(명령줄 인자는 미수집·읽기 전용).</p>`;
  }
  panelBody.innerHTML = `
    <div class="pcard">
      <img class="portrait" src="/art/${u._char}/portrait.png" alt="">
      <div>
        <h2>${typeIcon(u._type)} ${esc(u._name)}</h2>
        <div class="sub">${esc(typeLabel)} · ${moodText(st)}</div>
      </div>
    </div>
    ${u._desc ? `<p class="desc">${esc(u._desc)}</p>` : ""}
    ${rows}`;
  panel.hidden = false;
}

/* ---------- 상태바/데이터 ---------- */
function setPill(id, text, cls) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = text;
  el.className = "pill" + (cls ? " " + cls : "");
}

let refreshTimer = null;
async function refresh() {
  let top = null, apps = null;
  const [tR, aR] = await Promise.allSettled([
    fetch("/api/top", { cache: "no-store" }).then(r => r.json()),
    fetch("/api/apps", { cache: "no-store" }).then(r => r.json()),
  ]);
  if (tR.status === "fulfilled") top = tR.value;
  if (aR.status === "fulfilled") apps = aR.value;

  if (!top) { setPill("stat-conn", "서버 응답 없음", "pill-bad"); schedule(5000); return; }
  if (!SLOTS.length) buildSlots();
  buildResidents(top, apps);

  const appN = (apps && apps.apps) ? apps.apps.length : 0;
  if (top.ok || top.stale) {
    setPill("stat-conn", top.stale ? "일시 지연" : "연결됨", top.stale ? "pill-stale" : "pill-ok");
    setPill("stat-cores", "코어 " + (top.cores ?? "—"));
    setPill("stat-guests", appN ? ("앱 " + appN) : ("구역 " + ((top.guests || []).length)));
    setPill("stat-procs", "주민 " + residents.size);
  } else {
    setPill("stat-conn", "연결 실패", "pill-bad");
    setPill("stat-procs", "주민 " + residents.size);
  }
  setPill("stat-updated", "갱신 " + new Date((top.ts || Date.now() / 1000) * 1000).toLocaleTimeString("ko-KR"), "pill-dim");
  setPill("stat-host", top.host_percent == null ? "호스트 CPU —" : "호스트 CPU " + fmtPct(top.host_percent));

  if (!top.ok) {
    banner.hidden = false;
    banner.className = "banner" + (top.stale ? " warn" : "");
    banner.textContent = (top.stale ? "⚠ 최신 데이터를 못 받아 직전 상태를 보여 줍니다 — " : "⚠ ") + (top.reason || "알 수 없는 오류");
  } else banner.hidden = true;

  if (selectedVk && !panel.hidden) {
    const v = residents.get(selectedVk);
    if (v) openResident(v.unit); else closePanel();
  }
  schedule(Math.max(2000, (top.ttl || 3) * 1000));
}
function schedule(ms) { clearTimeout(refreshTimer); refreshTimer = setTimeout(refresh, ms); }

/* ---------- 시작 ---------- */
window.addEventListener("resize", resize);
resize();
loadImages(() => resize());
requestAnimationFrame(draw);
(async () => { await loadRoster(); resize(); refresh(); })();
