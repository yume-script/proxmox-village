/* Proxmox Village - 마을 렌더러 (읽기 전용, 픽셀아트 룩)
 *
 * 프로세스 한 개 = 주민 한 명. 상태(바쁨/한가함)에 따라 자세와 분위기가 바뀐다.
 * 배경·캐릭터·소품 아트는 agent-village(MIT, 저작자 강C)의 기본 아트를 재사용한다.
 * 선택적으로 /roster.json 으로 주민 이름/종류/캐릭터를 덮어쓸 수 있다.
 */
"use strict";

const canvas = document.getElementById("village");
const ctx = canvas.getContext("2d");
const panel = document.getElementById("panel");
const panelBody = document.getElementById("panel-body");
const banner = document.getElementById("banner");

const CHARS = ["codex", "gemini"];
const POSES = ["idle", "work", "walkA", "walkB", "raise", "sleep", "portrait"];
const H_SPRITE = 128;            // 주민 키(월드 픽셀)
let BGW = 1672, BGH = 941;       // 배경 기본 크기(로드 후 갱신)

const KIND_WORD = { ct: "컨테이너", vm: "가상머신", host: "호스트", etc: "기타" };
const TYPE_ICON = { docker: "🐳", app: "📦", bot: "🤖", cron: "⏰", rclone: "☁️",
                    media: "🎬", proxmox: "🖥️", db: "🗄️", web: "🌐", process: "⚙️" };

/* ---------- 이미지 로딩 ---------- */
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
function bucketColor(b) { return b === "hot" ? "#e65a52" : b === "busy" ? "#e8b23a" : b === "sleep" ? "#6f86a8" : "#5ac77a"; }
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
function typeIcon(t) { return TYPE_ICON[t] || "⚙️"; }

/* ---------- 로스터(선택) ---------- */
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

/* ---------- 슬롯(배치 위치) ---------- */
let SLOTS = [];
function buildSlots() {
  // 분수(중앙)·연못(중앙 하단)을 피한 프랙셔널 좌표
  const rows = [
    { y: 0.17, xs: [0.07, 0.21, 0.35, 0.5, 0.65, 0.79, 0.93] },
    { y: 0.31, xs: [0.09, 0.24, 0.76, 0.91] },
    { y: 0.47, xs: [0.07, 0.19, 0.81, 0.93] },
    { y: 0.63, xs: [0.09, 0.23, 0.77, 0.91] },
    { y: 0.83, xs: [0.07, 0.21, 0.37, 0.63, 0.79, 0.93] },
  ];
  SLOTS = [];
  for (const r of rows) for (const x of r.xs) SLOTS.push({ x: x * BGW, y: r.y * BGH });
  // 주민 수가 적어도 맵 전체에 고르게 퍼지도록 결정론적으로 섞는다.
  SLOTS.sort((a, b) => (hashInt(`${Math.round(a.x)}:${Math.round(a.y)}`) - hashInt(`${Math.round(b.x)}:${Math.round(b.y)}`)));
}

/* ---------- 주민 상태 ---------- */
const residents = new Map();   // vk -> {proc, wx, wy, phase, appear}
let lastData = null;

function buildResidents(data) {
  const procs = [];
  const counts = {};
  for (const p of (data.processes || [])) {
    const ov = applyRoster(p);
    if (ov && ov.hide) continue;
    const idx = counts[p.name] = (counts[p.name] || 0) + 1;
    p._vk = `${p.guest}||${p.name}||${idx}`;
    p._name = (ov && ov.name) || p.name;
    p._type = (ov && ov.type) || inferType(p.name);
    p._desc = (ov && ov.desc) || "";
    p._char = (ov && ov.char && CHARS.includes(ov.char)) ? ov.char : CHARS[hashInt(p.guest + p.name) % CHARS.length];
    p._hue = (ov && ov.hue != null) ? ov.hue : (hashHue(p.guest) + (hashInt(p.name) % 40) - 20 + 360) % 360;
    procs.push(p);
  }
  procs.sort((a, b) => (a.guest < b.guest ? -1 : a.guest > b.guest ? 1 : b.cpu_percent - a.cpu_percent));
  const live = new Set();
  procs.forEach((p, i) => {
    live.add(p._vk);
    let v = residents.get(p._vk);
    if (!v) { v = { phase: Math.random() * Math.PI * 2, appear: performance.now() }; residents.set(p._vk, v); }
    v.proc = p;
    const slot = SLOTS.length ? SLOTS[i % SLOTS.length] : { x: BGW / 2, y: BGH / 2 };
    const ring = Math.floor(i / Math.max(1, SLOTS.length));
    v.wx = slot.x + (ring ? ring * 46 * ((i % 2) ? 1 : -1) : 0);
    v.wy = slot.y + (ring ? ring * 10 : 0);
  });
  for (const vk of Array.from(residents.keys())) if (!live.has(vk)) residents.delete(vk);
}

/* ---------- 틴트 캐시 ---------- */
const tintCache = new Map();
function tinted(char, pose, hue) {
  const key = `${char}|${pose}|${Math.round(hue / 15) * 15}`;
  let c = tintCache.get(key);
  if (c) return c;
  const im = poseImg(char, pose);
  if (!im || !im.naturalWidth) return im;
  c = document.createElement("canvas");
  c.width = im.naturalWidth; c.height = im.naturalHeight;
  const g = c.getContext("2d");
  g.drawImage(im, 0, 0);
  g.globalCompositeOperation = "source-atop";
  g.fillStyle = `hsla(${hue},60%,50%,0.22)`;
  g.fillRect(0, 0, c.width, c.height);
  g.globalCompositeOperation = "source-over";
  tintCache.set(key, c);
  return c;
}

/* ---------- 뷰 변환 ---------- */
let DPR = 1, SCALE = 1, OFFX = 0, OFFY = 0, Wc = 0, Hc = 0;
function resize() {
  DPR = Math.min(window.devicePixelRatio || 1, 2);
  const stage = document.getElementById("stage");
  Wc = stage.clientWidth; Hc = stage.clientHeight;
  canvas.width = Math.round(Wc * DPR);
  canvas.height = Math.round(Hc * DPR);
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  SCALE = Math.max(Wc / BGW, Hc / BGH);   // cover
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

function poseFor(bucket, now, phase) {
  if (bucket === "sleep") return "sleep";
  if (bucket === "busy" || bucket === "hot") return "work";
  const t = Math.floor(now / 520 + phase * 3) % 6;
  return t === 2 ? "walkA" : t === 5 ? "walkB" : "idle";
}

function drawResident(v, now) {
  const p = v.proc;
  const bucket = busyBucket(p.cpu_percent);
  const pose = poseFor(bucket, now, v.phase);
  const img = tinted(p._char, pose, p._hue);
  const nat = poseImg(p._char, pose);
  if (!img || !img.width || !nat || !nat.naturalWidth) return;

  const h = H_SPRITE * SCALE;
  const w = h * (nat.naturalWidth / nat.naturalHeight);
  const bob = Math.sin(now * 0.004 + v.phase) * (bucket === "sleep" ? 0.5 : bucket === "idle" ? 2 : 3.5) * SCALE;
  const cx = sx(v.wx);
  const footY = sy(v.wy) + bob;
  const x = cx - w / 2, y = footY - h;
  const fade = Math.min(1, (now - v.appear) / 450);
  v._hit = { x: x - 6, y: y - 4, w: w + 12, h: h + 34 };

  ctx.globalAlpha = fade;
  ctx.fillStyle = "rgba(0,0,0,0.22)";
  ctx.beginPath();
  ctx.ellipse(cx, footY - 2, w * 0.33, h * 0.05, 0, 0, Math.PI * 2);
  ctx.fill();

  if (bucket === "hot") {
    const sp = IMG["art/props/sparkle.png"];
    if (sp && sp.naturalWidth) {
      const k = (now / 260) % 3, s = (18 + k * 4) * SCALE;
      ctx.globalAlpha = fade * (0.6 + 0.4 * Math.sin(now * 0.01 + v.phase));
      ctx.drawImage(sp, cx + w * 0.18, y - 6 * SCALE - k, s, s);
      ctx.globalAlpha = fade;
    }
  }

  ctx.drawImage(img, x, y, w, h);
  if (selectedVk === p._vk) { ctx.strokeStyle = "#ffd27a"; ctx.lineWidth = 2; ctx.strokeRect(x - 3, y - 3, w + 6, h + 6); }
  ctx.globalAlpha = 1;

  drawNameplate(cx, footY + 4, p, bucket);
}

function drawNameplate(cx, topY, p, bucket) {
  const label = `${typeIcon(p._type)} ${p._name}`;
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
  ctx.fillStyle = bucketColor(bucket);
  ctx.beginPath(); ctx.arc(x + padX + dotR, y + h / 2, dotR, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#f3e7d3"; ctx.textBaseline = "middle"; ctx.textAlign = "left";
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
  openResident(v.proc);
});
document.getElementById("panel-close").addEventListener("click", closePanel);
function closePanel() { panel.hidden = true; selectedVk = null; }

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function openResident(p) {
  selectedVk = p._vk;
  const bucket = busyBucket(p.cpu_percent);
  const word = KIND_WORD[p.guest_kind] || (p.guest_kind || "");
  const where = p.guest_kind === "host" ? "호스트 자체"
    : `${esc(p.guest_name || "?")} (${word} ${esc(p.guest_id || "?")})`;
  const mood = bucket === "hot" ? "🔥 매우 바쁨" : bucket === "busy" ? "⚡ 일하는 중"
    : bucket === "sleep" ? "😴 쉬는 중" : "🌿 한가함";
  panelBody.innerHTML = `
    <div class="pcard">
      <img class="portrait" src="/art/${p._char}/portrait.png" alt="">
      <div>
        <h2>${typeIcon(p._type)} ${esc(p._name)}</h2>
        <div class="sub">${esc(TYPE_ICON[p._type] ? p._type : "프로세스")} · ${mood}</div>
      </div>
    </div>
    ${p._desc ? `<p class="desc">${esc(p._desc)}</p>` : ""}
    <div class="kv"><span class="k">실제 프로세스</span><span class="v">${esc(p.name)}</span></div>
    <div class="kv"><span class="k">위치</span><span class="v">${where}</span></div>
    <div class="kv"><span class="k">CPU (코어 1개=100)</span><span class="v">${fmtPct(p.cpu_percent)}</span></div>
    <div class="kv"><span class="k">머신 전체 대비</span><span class="v">${fmtPct(p.machine_percent)}</span></div>
    <div class="meter"><span style="width:${Math.min(100, p.cpu_percent)}%;background:${bucketColor(bucket)}"></span></div>
    <p class="sub" style="margin-top:14px">프로세스 이름만 표시됩니다(명령줄 인자는 미수집·읽기 전용).</p>`;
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
  let data;
  try { data = await (await fetch("/api/top", { cache: "no-store" })).json(); }
  catch (e) { setPill("stat-conn", "서버 응답 없음", "pill-bad"); schedule(5000); return; }
  lastData = data;
  if (!SLOTS.length) buildSlots();
  buildResidents(data);

  const guestN = (data.guests || []).length;
  if (data.ok || data.stale) {
    setPill("stat-conn", data.stale ? "일시 지연" : "연결됨", data.stale ? "pill-stale" : "pill-ok");
    setPill("stat-cores", "코어 " + (data.cores ?? "—"));
    setPill("stat-guests", "구역 " + guestN);
    setPill("stat-procs", "주민 " + residents.size);
  } else {
    setPill("stat-conn", "연결 실패", "pill-bad");
    setPill("stat-procs", "주민 —");
  }
  setPill("stat-updated", "갱신 " + new Date((data.ts || Date.now() / 1000) * 1000).toLocaleTimeString("ko-KR"), "pill-dim");
  setPill("stat-host", data.host_percent == null ? "호스트 CPU —" : "호스트 CPU " + fmtPct(data.host_percent));

  if (!data.ok) {
    banner.hidden = false;
    banner.className = "banner" + (data.stale ? " warn" : "");
    banner.textContent = (data.stale ? "⚠ 최신 데이터를 못 받아 직전 상태를 보여 줍니다 — " : "⚠ ") + (data.reason || "알 수 없는 오류");
  } else banner.hidden = true;

  if (selectedVk && !panel.hidden) {
    const v = residents.get(selectedVk);
    if (v) openResident(v.proc); else closePanel();
  }
  schedule(Math.max(2000, (data.ttl || 3) * 1000));
}
function schedule(ms) { clearTimeout(refreshTimer); refreshTimer = setTimeout(refresh, ms); }

/* ---------- 시작 ---------- */
window.addEventListener("resize", resize);
resize();
loadImages(() => resize());
requestAnimationFrame(draw);
(async () => { await loadRoster(); resize(); refresh(); })();
