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

// 던전·판타지 여성 모험가 20종(오리지널 도트, scripts/gen_village_art.py 로 생성)
const CHARS = [
  "ad_sword", "ad_goddess", "ad_smith", "ad_mage", "ad_elf",
  "ad_support", "ad_warrior", "ad_rogue", "ad_paladin", "ad_bard",
  "ad_alche", "ad_beast", "ad_spear", "ad_darkmg", "ad_dancer",
  "ad_priest", "ad_berserk", "ad_spirit", "ad_captain", "ad_rookie",
  "ad_fox", "ad_hunter", "ad_maid", "ad_cook", "ad_clerk",
  "ad_noble", "ad_dragon", "ad_cat", "ad_ranger", "ad_amazon",
  "ad_cat_female", "ad_sword_female", "ad_animal_cat", "ad_animal_dog",
  // 2026-12-22 추가 28종
  "ad_sylvia", "ad_yurishia", "ad_aine", "ad_hayuru", "ad_reiri", "ad_rimuru",
  "ad_milim", "ad_shuna", "ad_shion", "ad_souei", "ad_rigurd", "ad_gabiru",
  "ad_souka", "ad_kurobe", "ad_treyni", "ad_hinata", "ad_ramiris", "ad_guy",
  "ad_luminous", "ad_leon", "ad_chloe", "ad_testarossa", "ad_carrera", "ad_ultima",
  "ad_gazel", "ad_kaijin", "ad_yuuki", "ad_slime",
];
// 고유 배정 순서: 이름 붙은 주민은 설정의 char 를 쓰되(겹치면 뒤의 것은 다시 배정),
// 비어 있거나 겹친 주민·자동(top 프로세스) 주민은 아래 순서로 '아직 아무도 안 쓰는' 캐릭터를
// 받는다. 여성 캐릭터 → 성별이 모호한 캐릭터 → 그 외 순. 마을 안에서 캐릭터는 절대 겹치지 않는다:
// 62종을 다 쓰면 남는 '자동(top 프로세스)' 주민은 캐릭터가 빌 때까지 숨긴다(바쁜 프로세스 우선).
const CHAR_PREF = [
  "ad_maid", "ad_mage", "ad_goddess", "ad_fox", "ad_amazon", "ad_dancer", "ad_priest", "ad_rookie",
  "ad_clerk", "ad_elf", "ad_alche", "ad_support", "ad_cook", "ad_smith", "ad_darkmg", "ad_paladin",
  "ad_noble", "ad_cat_female", "ad_sword_female",          // 여성 19
  "ad_hunter", "ad_spirit", "ad_dragon",                   // 모호
  "ad_bard", "ad_ranger", "ad_cat", "ad_spear", "ad_rogue", "ad_sword",
  "ad_captain", "ad_warrior", "ad_beast", "ad_berserk",
  "ad_sylvia", "ad_yurishia", "ad_aine", "ad_hayuru", "ad_reiri", "ad_rimuru",
  "ad_milim", "ad_shuna", "ad_shion", "ad_souei", "ad_rigurd", "ad_gabiru",
  "ad_souka", "ad_kurobe", "ad_treyni", "ad_hinata", "ad_ramiris", "ad_guy",
  "ad_luminous", "ad_leon", "ad_chloe", "ad_testarossa", "ad_carrera", "ad_ultima",
  "ad_gazel", "ad_kaijin", "ad_yuuki", "ad_slime",
  "ad_animal_cat", "ad_animal_dog",                        // 동물
];
const autoChar = new Map();         // vk -> 자동 배정된 캐릭터(주민이 있는 동안 유지)
function assignChars(units) {
  const used = new Set();
  // (1) 설정에 char 를 명시한 주민(앱 먼저, 설정 순서대로). 겹치면 먼저 나온 쪽이 가진다.
  for (const u of units) {
    const want = u._charReq;
    if (want && CHARS.includes(want) && !used.has(want)) { u._char = want; used.add(want); }
    else {
      if (want && used.has(want)) console.warn("[village] 캐릭터 중복:", u._name, want, "→ 다른 캐릭터로 바꿉니다");
      u._char = null;
    }
  }
  // (2) 이전에 받은 자동 캐릭터가 아직 비어 있으면 그대로 유지(갱신마다 얼굴이 바뀌지 않게).
  for (const u of units) {
    if (u._char) continue;
    const c = autoChar.get(u._vk);
    if (c && !used.has(c)) { u._char = c; used.add(c); }
  }
  // (3) 새로 받을 주민: 이름 붙은 주민(앱) 먼저, 자동 주민은 CPU 많이 쓰는 순으로 남은 캐릭터를 받는다.
  const pending = units.filter((u) => !u._char)
    .sort((a, b) => a._prio - b._prio || (b.cpu_percent || 0) - (a.cpu_percent || 0));
  const overflow = new Set();
  for (const u of pending) {
    const c = CHAR_PREF.find((k) => !used.has(k) && CHARS.includes(k));
    if (c) { u._char = c; used.add(c); autoChar.set(u._vk, c); }
    else overflow.add(u._vk);                                   // 남은 캐릭터 없음 → 숨김
  }
  for (const vk of Array.from(autoChar.keys())) {
    if (overflow.has(vk) || !units.some((u) => u._vk === vk)) autoChar.delete(vk);
  }
  if (overflow.size && overflow.size !== assignChars._lastOverflow) {
    console.info(`[village] 캐릭터 ${CHARS.length}종을 모두 써서 자동 주민 ${overflow.size}명을 숨겼습니다(중복 금지)`);
  }
  assignChars._lastOverflow = overflow.size;
  return overflow;
}
const POSES = ["idle", "work", "walkA", "walkA2", "walkB", "walkB2", "raise", "sleep", "portrait"];
const H_SPRITE = 128;
// 동물 캐릭터는 사람보다 작게 그린다(사람 키 대비 비율). 없는 캐릭터는 1.
const CHAR_SCALE = { ad_animal_cat: 0.42, ad_animal_dog: 0.5, ad_slime: 0.5, ad_ramiris: 0.75 };
function charScale(c) { return (CHAR_SCALE[c] || 1) * ((SCENE && SCENE.char) || 1); }   // 배경이 정한 주민 크기도 곱한다
let BGW = 3344, BGH = 1882;
// 배경 가운데의 '마을' 영역(화면을 꽉 채우는 부분) = 배경 가로·세로의 VILLAGE_FRAC 배.
// 배경을 갈아 끼워도(크기가 달라도) 항상 가운데 이 비율만큼을 확대해 보여 준다.
// 바깥 지역은 평소 화면 밖에 있다가 '일 없는 주민을 밖으로' 보낼 때 쓰인다.
let VILLAGE_FRAC = 0.5;             // 배경별 배치(SCENES)가 다른 값을 쓸 수 있다
let VILLAGE_W = 1672;               // 마을 영역의 논리 폭. 배경 전체의 논리 폭 = VILLAGE_W / VILLAGE_FRAC
let VX = 0, VY = 0;                 // 전체 배경 안에서 마을 영역의 좌상단(resize에서 계산)
// 편지 확인 위치(마을 좌표 기준) — 편지가 오면 여기에 이펙트를 그린다(배경의 우체통 그림은 2026-12-23에 지움).
const MAILBOX_R = { fx: 0.65, fy: 0.4835 };   // 마을 영역 가로·세로 비율
// 바깥 고리 + 안쪽 길 그래프, 갈림길마다 무작위로 방향을 고름
let PATROL_NODES = {
  // 바깥 고리
  tl:[0.135,0.22], t1:[0.2,0.17], t2:[0.37,0.166], t3:[0.5,0.165], t4:[0.63,0.166], t5:[0.8,0.17], tr:[0.865,0.22],
  r1:[0.87,0.5], br:[0.865,0.78], b5:[0.8,0.845], b4:[0.63,0.848], b3:[0.5,0.85], b2:[0.37,0.848], b1:[0.2,0.845], bl:[0.135,0.78], l1:[0.13,0.5],
  // 안쪽 길: 세로 두 줄(x 0.37, 0.63), 가로 한 줄(y 0.49), 가운데 광장은 남쪽으로 돌아감
  c1:[0.37,0.49], c2:[0.63,0.49], p1:[0.43,0.505], p2:[0.5,0.56], p3:[0.57,0.505],
};
let PATROL_EDGES = [
  ["tl","t1"],["t1","t2"],["t2","t3"],["t3","t4"],["t4","t5"],["t5","tr"],["tr","r1"],["r1","br"],["br","b5"],["b5","b4"],["b4","b3"],["b3","b2"],["b2","b1"],["b1","bl"],["bl","l1"],["l1","tl"],
  ["t2","c1"],["c1","b2"],["t4","c2"],["c2","b4"],["l1","c1"],["c1","p1"],["p1","p2"],["p2","p3"],["p3","c2"],["c2","r1"],
];
function patrolNode(k) { return { x: PATROL_NODES[k][0] * BGW, y: PATROL_NODES[k][1] * BGH }; }
let PATROL_ADJ = {};
function linkPatrol() {
  PATROL_ADJ = {};
  for (const k of Object.keys(PATROL_NODES)) PATROL_ADJ[k] = [];
  for (const [u, w] of PATROL_EDGES) { PATROL_ADJ[u].push(w); PATROL_ADJ[w].push(u); }
}
linkPatrol();

/* ---------- 배경별 배치 ----------
 * 구도가 다른 배경은 여기에 자리표를 둔다(없으면 위의 공통 배치). 좌표는 모두 마을 영역 가로·세로 %.
 *   key     끌어 둔 자리를 배경마다 따로 기억하는 이름
 *   width   마을 영역의 논리 폭, frac 배경에서 마을 영역이 차지하는 비율
 *   char    주민 크기(기본 1). 건물과 비율을 맞춘 배경에서 줄인다
 *   by      주민을 나누는 기준(기본 _place), villages 마을 단추로 확대할 영역(마을 영역 비율)
 *   places  일터 앞마당 자리. apps.json 의 by 값이 같은 주민이 차례로 선다
 *   free    일터가 없거나 앞마당이 찬 주민의 자리
 *   rest    외곽에서 쉬는 주민의 자리(순환로 바깥이라 0~100 을 벗어난다)
 *   patrol  순찰 길(점과 선), board 날씨판 발 위치, mail 편지 이펙트 위치
 */
// 다섯 마을(성 + 네 귀퉁이). 마을 하나가 1500×1000, 전체가 4650×2100 인 좌표로 적고 %로 바꾼다.
// 그림체만 다른 배경은 건물 자리가 같아 배치를 함께 쓰고(끌어 둔 자리도 공유), 다른 곳만 opt 로 준다.
//   roads 마을별 순환로 위치 [l, r, t, b, cx, cy], screen 극장 스크린 세 귀퉁이(극장 마을 안 좌표)
function fiveVillages(opt) {
  const W = 4650, H = 2100, pct = (x, y) => [x / W * 100, y / H * 100];
  const list = [   // 왼쪽 위 자리(x, y)와 그 안의 순환로 위치(l, r, t, b), 가운데 교차점(cx, cy)
    { key: "castle", name: "성", icon: "🏰", x: 1575, y: 550, l: 67, r: 1435, t: 52, b: 937, cx: 752, cy: 487 },
    { key: "office", name: "관청", icon: "🏛️", x: 0, y: 0, l: 63, r: 1440, t: 102, b: 937, cx: 749, cy: 505 },
    { key: "theater", name: "극장", icon: "🎬", x: 3150, y: 0, l: 52, r: 1440, t: 44, b: 928, cx: 748, cy: 471 },
    { key: "library", name: "책", icon: "📚", x: 0, y: 1100, l: 90, r: 1402, t: 44, b: 931, cx: 750, cy: 464 },
    { key: "works", name: "일터", icon: "📦", x: 3150, y: 1100, l: 48, r: 1452, t: 36, b: 955, cx: 750, cy: 492 },
  ];
  for (const v of list) if (opt.roads) [v.l, v.r, v.t, v.b, v.cx, v.cy] = opt.roads[v.key];
  // 건물에 가리지 않는 자리(마을 안 좌표)
  const spots = {
    castle: [[625, 700], [880, 700], [595, 235], [910, 235], [400, 445], [1090, 445], [655, 850], [850, 850], [265, 490], [1345, 535]],
    office: [[625, 700], [880, 700], [625, 235], [865, 235], [415, 490], [1060, 490], [625, 850], [880, 850], [205, 490], [1315, 505]],
    theater: [[625, 700], [835, 700], [610, 190], [910, 205], [460, 475], [1090, 460], [625, 850], [880, 850], [205, 475], [1345, 505]],
    library: [[625, 640], [835, 640], [625, 175], [910, 175], [400, 445], [1105, 475], [655, 865], [835, 865], [220, 475], [1285, 460]],
    works: [[625, 700], [865, 670], [550, 310], [850, 235], [400, 475], [1075, 460], [625, 850], [1000, 610], [220, 475], [1285, 490]],
  };
  const nodes = {}, loops = [], places = {};
  for (const v of list) {
    const k = v.key, at = (n, x, y) => { nodes[k + n] = pct(v.x + x, v.y + y); return k + n; };
    places[k] = spots[k].map(([x, y]) => pct(v.x + x, v.y + y));
    const c = 140, d = 42, { l, r, t, b, cx, cy } = v;
    const T = at("T", cx, t), B = at("B", cx, b), L = at("L", l, cy), E = at("R", r, cy);
    loops.push([T, at("a", r - c, t), at("b", r - d, t + d), at("c", r, t + c), E, at("d", r, b - c), at("e", r - d, b - d), at("f", r - c, b), B,
      at("g", l + c, b), at("h", l + d, b - d), at("i", l, b - c), L, at("j", l, t + c), at("k", l + d, t + d), at("m", l + c, t), T]);
    const ring = [0, 45, 90, 135, 180].map((g) => at("o" + g, cx + 225 * Math.cos(g * Math.PI / 180), cy + 127 * Math.sin(g * Math.PI / 180)));
    loops.push(ring, [E, ring[0]], [B, ring[2]], [L, ring[4]]);      // 광장은 건물 앞쪽 반만 돈다(뒤쪽은 지붕에 가린다)
  }
  const top = (x) => 250 + 48 * Math.sin((x - 1760) / 1130 * 4 * Math.PI), bottom = (x) => 1838 - 42 * Math.sin((x - 1760) / 1130 * 4 * Math.PI);
  const node = (n, x, y) => { nodes[n] = pct(x, y); return n; };
  const trail = (n, f, y0) => {     // 숲 앞 오솔길
    const ids = [node(n + "in", 1690, y0)];
    for (let x = 1760; x <= 2890; x += 113) ids.push(node(n + x, x, f(x)));
    return [...ids, node(n + "out", 2962, y0)];
  };
  const n1 = node("north", 2327, 488), s1 = node("south", 2327, 1580), w1 = node("west", 749, 1045), e1 = node("east", 3898, 1040);
  const nt = trail("nt", top, 494), st = trail("st", bottom, 1572);
  loops.push(["officeR", nt[0], n1, nt[nt.length - 1], "theaterL"], ["libraryR", st[0], s1, st[st.length - 1], "worksL"], nt, st,
    ["castleT", n1], ["castleB", s1], ["officeB", w1, "libraryT"], ["theaterB", e1, "worksT"], ["castleL", w1], ["castleR", e1]);
  return {
    test: opt.test, key: "villages", label: opt.label, width: 4200, frac: 0.88, side: 0.006, char: 0.75, by: "_village",
    villages: list.map((v) => ({ key: v.key, name: v.name, icon: v.icon, x: v.x / W, y: v.y / H, w: 1500 / W, h: 1000 / H })),
    places, free: [],
    screen: (opt.screen || [[216, 148], [432, 80], [217, 285]]).map(([x, y]) => pct(3150 + x, y)),
    rest: [[1800, 1], [1800, 0], [2850, 1], [2850, 0], [2325, 0], [2060, 0], [2590, 0], [2050, 1], [2600, 1]]
      .map(([x, up]) => pct(x, up ? top(x) + 110 : bottom(x) - 60)).concat([1925, 2725, 2170, 2480].map((x) => pct(x, top(x) - 10)), [1930, 2190, 2460, 2720].map((x) => pct(x, bottom(x) + 85))),
    board: { fx: 2325 / W, fy: 448 / H, k: 1.4 }, mail: { fx: 1250 / W, fy: 390 / H },
    patrol: { nodes, loops },
  };
}
const SCENES = [
  fiveVillages({ test: /background-villages\./, label: "다섯 마을" }),
  fiveVillages({
    test: /background-modern\./, label: "다섯 마을 (현대)",
    roads: {
      castle: [65, 1435, 54, 940, 750, 487], office: [65, 1435, 54, 940, 750, 487], theater: [65, 1435, 54, 940, 750, 487],
      library: [65, 1435, 54, 940, 750, 487], works: [45, 1455, 33, 956, 750, 492],
    },
    screen: [[208, 125], [454, 48], [208, 305]],
  }),
];
const PATROL_DEFAULT = { nodes: PATROL_NODES, edges: PATROL_EDGES };
let SCENE = null;
function applyScene(src) {
  const next = SCENES.find((s) => s.test.test(src)) || null;
  if (next === SCENE) return;
  SCENE = next;
  VILLAGE_W = (SCENE && SCENE.width) || 1672; VILLAGE_FRAC = (SCENE && SCENE.frac) || 0.5;
  PATROL_NODES = PATROL_DEFAULT.nodes; PATROL_EDGES = PATROL_DEFAULT.edges;
  if (SCENE) {
    const m = (1 - VILLAGE_FRAC) / 2;      // 마을 영역 % → 배경 전체 비율
    PATROL_NODES = {};
    for (const [k, [x, y]] of Object.entries(SCENE.patrol.nodes))
      PATROL_NODES[k] = [m + VILLAGE_FRAC * x / 100, m + VILLAGE_FRAC * y / 100];
    PATROL_EDGES = SCENE.patrol.loops.flatMap((l) => l.slice(1).map((k, i) => [l[i], k]));
  }
  linkPatrol();
  for (const v of residents.values()) { v.pe = null; v.at = null; v.moveAnim = null; v.life = null; }   // 순찰 주민은 새 길에서 다시 시작
}
// 끌어 둔 자리의 저장 이름 — 배경마다 구도가 달라 따로 기억한다.
const posKey = (vk) => (SCENE ? vk + "@@" + SCENE.key : vk);

function patrolNext(prev, cur) {
  const neighbors = PATROL_ADJ[cur] || [];
  const cand = neighbors.filter(n => n !== prev);
  if (!cand.length) return prev || neighbors[0];
  return cand[Math.floor(Math.random() * cand.length)];
}

function patrolAdvance(v, dist) {
  if (!v.pe) {
    const keys = Object.keys(PATROL_NODES);
    const h = hashInt(v.unit._vk);
    const from = keys[h % keys.length];
    const nbrs = PATROL_ADJ[from] || [];
    const to = nbrs.length ? nbrs[(h >>> 4) % nbrs.length] : from;
    v.pe = [from, to];
    v.pd = 0;
    v.patrolDir = 1;
  }
  v.pd = (v.pd || 0) + dist;
  let loops = 0;
  let fromPt = patrolNode(v.pe[0]), toPt = patrolNode(v.pe[1]);
  let segLen = Math.hypot(toPt.x - fromPt.x, toPt.y - fromPt.y);
  while (segLen > 0 && v.pd >= segLen && loops < 8) {
    v.pd -= segLen;
    const next = patrolNext(v.pe[0], v.pe[1]);
    v.pe = [v.pe[1], next];
    fromPt = toPt;
    toPt = patrolNode(v.pe[1]);
    segLen = Math.hypot(toPt.x - fromPt.x, toPt.y - fromPt.y);
    loops++;
  }
  const ratio = segLen > 0 ? Math.min(1, Math.max(0, v.pd / segLen)) : 0;
  const wx = fromPt.x + (toPt.x - fromPt.x) * ratio;
  const wy = fromPt.y + (toPt.y - fromPt.y) * ratio;
  const sgn = Math.sign(toPt.x - fromPt.x);
  if (sgn !== 0) v.patrolDir = sgn;
  else if (v.patrolDir == null) v.patrolDir = 1;
  return { wx, wy, dir: v.patrolDir };
}
/* ---------- 길로 걷기 ----------
 * 주민도 순찰 길(점과 선) 위로 다닌다: 가장 가까운 길로 나가 → 길을 따라 가장 짧게 → 목적지 앞에서 길을 벗어난다.
 * 바로 옆이라 길로 나가는 쪽이 더 멀면 곧장 걷는다. */
function nearestRoad(x, y) {
  let best = null;
  for (const [a, b] of PATROL_EDGES) {
    const p = patrolNode(a), q = patrolNode(b), dx = q.x - p.x, dy = q.y - p.y, len2 = dx * dx + dy * dy;
    const t = len2 ? Math.max(0, Math.min(1, ((x - p.x) * dx + (y - p.y) * dy) / len2)) : 0;
    const rx = p.x + dx * t, ry = p.y + dy * t, d = Math.hypot(x - rx, y - ry);
    if (!best || d < best.d) best = { d, x: rx, y: ry, a, b };
  }
  return best;
}
// 두 점 사이를 걸을 길 {pts: [[x, y]…], cum: [그 점까지의 거리…], len}
function roadPath(x0, y0, x1, y1) {
  let pts = [[x0, y0], [x1, y1]];
  const straight = Math.hypot(x1 - x0, y1 - y0);
  const s = straight > 1 ? nearestRoad(x0, y0) : null, e = s && nearestRoad(x1, y1);
  if (s && e && straight > (s.d + e.d) * 1.2) {
    const mid = (s.a === e.a && s.b === e.b) ? [] : roadNodes(s, e);
    if (mid) pts = [[x0, y0], [s.x, s.y], ...mid.map((k) => { const p = patrolNode(k); return [p.x, p.y]; }), [e.x, e.y], [x1, y1]];
  }
  const cum = [0];
  for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  return { pts, cum, len: cum[cum.length - 1] };
}
// 길 위의 두 자리 s·e 사이에 지나는 갈림길들(다익스트라). 길이 끊겨 있으면 null
function roadNodes(s, e) {
  const gap = (k, r) => { const p = patrolNode(k); return Math.hypot(p.x - r.x, p.y - r.y); };
  const dist = new Map([[s.a, gap(s.a, s)], [s.b, gap(s.b, s)]]), prev = new Map(), done = new Set();
  for (;;) {
    let cur = null;
    for (const [k, d] of dist) if (!done.has(k) && (cur == null || d < dist.get(cur))) cur = k;
    if (cur == null) break;
    done.add(cur);
    const p = patrolNode(cur);
    for (const n of PATROL_ADJ[cur] || []) {
      const d = dist.get(cur) + gap(n, p);
      if (d < (dist.has(n) ? dist.get(n) : Infinity)) { dist.set(n, d); prev.set(n, cur); }
    }
  }
  const at = (k) => (dist.has(k) ? dist.get(k) + gap(k, e) : Infinity);
  let k = at(e.a) <= at(e.b) ? e.a : e.b;
  if (at(k) === Infinity) return null;
  const out = [];
  for (; k != null; k = prev.get(k)) out.unshift(k);
  return out;
}
// 길의 p(0~1) 지점과 그때 보는 쪽
function pathAt(path, p) {
  const d = path.len * Math.max(0, Math.min(1, p));
  let i = 1;
  while (i < path.pts.length - 1 && path.cum[i] < d) i++;
  const [ax, ay] = path.pts[i - 1], [bx, by] = path.pts[i], seg = path.cum[i] - path.cum[i - 1];
  const t = seg > 0 ? (d - path.cum[i - 1]) / seg : 1;
  return { wx: ax + (bx - ax) * t, wy: ay + (by - ay) * t, dir: Math.sign(bx - ax) };
}
function walkMs(path, speed) { return Math.max(500, Math.min(WALK_MAX_MS, path.len / speed * 1000)); }
const WALK_MAX_MS = 45000;      // 먼 마을까지도 이 시간 안에 (그만큼 빨리 걷는다)
const ERRAND_SPEED = 200;       // 심부름은 종종걸음(발이 따라갈 수 있는 WALK_STRIDE × WALK_MAX_HZ 를 넘기지 않는다)
function patrolSpeed(cpu) { return cpu < 0.5 ? 0 : Math.min(120, 20 + cpu * 2); }

// 우체통의 월드(배경) 좌표.
function mailboxWorld() {
  const m = (SCENE && SCENE.mail) || MAILBOX_R;
  return { x: VX + BGW * VILLAGE_FRAC * m.fx, y: VY + BGH * VILLAGE_FRAC * m.fy };
}
// 날씨 현황판의 발 위치(마을 영역 비율) — 동상을 사이에 두고 우체통 반대편
const WEATHER_BOARD_R = { fx: 0.33, fy: 0.57 };
function weatherWorld() {
  const b = (SCENE && SCENE.board) || WEATHER_BOARD_R;
  return { x: VX + BGW * VILLAGE_FRAC * b.fx, y: VY + BGH * VILLAGE_FRAC * b.fy };
}
let WEATHER = null, weatherHit = null;   // /api/weather 응답, 판의 화면 영역(클릭용)
const SKY_KEY = "pv_sky_off";        // 밤·날씨 연출 끄기(이 브라우저에만)
let skyOff = false;
try { skyOff = localStorage.getItem(SKY_KEY) === "1"; } catch (e) {}
const CALM = matchMedia("(prefers-reduced-motion: reduce)");   // 움직임 줄이기를 켠 기기는 비·눈 입자 생략
let mailFxAt = 0;                   // 편지 도착 이펙트 시작 시각(performance.now), 0이면 없음
const MAILFX_MS = 4800;

const KIND_WORD = { ct: "컨테이너", vm: "가상머신", host: "호스트", etc: "기타" };
const TYPE_ICON = { docker: "🐳", app: "📦", bot: "🤖", cron: "⏰", rclone: "☁️",
                    media: "🎬", proxmox: "🖥️", db: "🗄️", web: "🌐", process: "⚙️" };
const GENERIC = new Set(["python", "python3", "node", "nodejs", "uvicorn", "gunicorn", "sh", "bash", "deno", "bun"]);

/* ---------- 이미지 ---------- */
const IMG = {};
let imgReady = false;
// 마을 배경: web/art/background*.{png,jpg,webp} 중 하나(선택은 브라우저에 저장). 기본은 다섯 마을.
const BG_KEY = "pv_bg_v1";
const BG_DEFAULT = "art/background-villages.webp";
let BG_SRC = (() => { try { return localStorage.getItem(BG_KEY) || BG_DEFAULT; } catch (e) { return BG_DEFAULT; } })();
// 배경은 해상도와 무관하게 논리 폭(VILLAGE_W / VILLAGE_FRAC)으로 늘려 쓴다(그리기는 BGW*SCALE로 늘림).
// → 어떤 크기의 배경으로 갈아도 가운데 VILLAGE_FRAC 영역이 화면을 채우고,
//   주민 좌표·캐릭터/이펙트 크기는 예전 그대로 유지된다.
function applyBgSize(im) {
  applyScene(BG_SRC);
  BGW = VILLAGE_W / VILLAGE_FRAC; BGH = Math.round(im.naturalHeight * BGW / im.naturalWidth);
}
// 배경을 바꾼다. 다 읽힌 뒤에 교체하므로 깜빡임이 없고, 못 읽으면 그대로 둔다.
function setBackground(src, persist) {
  const swap = (im) => {
    if (!im.naturalWidth) return false;
    BG_SRC = src; applyBgSize(im);
    if (persist) { try { localStorage.setItem(BG_KEY, src); } catch (e) {} }
    resize();      // 새 배경 크기로 다시 맞추고 주민 자리도 다시 잡는다(relayout)
    renderBgMenu();
    return true;
  };
  const cur = IMG[src];
  if (cur && cur.complete && swap(cur)) return;
  const im = new Image();
  im.onload = () => { IMG[src] = im; swap(im); };
  im.src = "/" + src;
}
function loadImages(done) {
  if (!/^art\/background[\w-]*\.(png|jpe?g|webp)$/i.test(BG_SRC)) BG_SRC = BG_DEFAULT;
  const list = [BG_SRC, "art/props/sparkle.png"];
  let left = list.length;
  for (const src of list) {
    const im = new Image();
    im.onload = im.onerror = () => {
      if (src === BG_SRC && im.naturalWidth) applyBgSize(im);
      if (--left === 0) {
        // 저장해 둔 배경이 사라졌으면(파일 삭제) 기본 배경으로 되돌린다.
        if (!(IMG[BG_SRC] && IMG[BG_SRC].naturalWidth) && BG_SRC !== BG_DEFAULT) {
          try { localStorage.removeItem(BG_KEY); } catch (e) {}
          BG_SRC = BG_DEFAULT;
          const im2 = new Image();
          im2.onload = im2.onerror = () => { if (im2.naturalWidth) applyBgSize(im2); imgReady = true; done(); };
          im2.src = "/" + BG_DEFAULT; IMG[BG_DEFAULT] = im2;
          return;
        }
        imgReady = true; done();
      }
    };
    im.src = "/" + src;
    IMG[src] = im;
  }
}
// 캐릭터 그림은 그 캐릭터가 화면에 나올 때 처음 읽는다(62종을 모두 미리 읽으면 첫 화면이 늦다).
// 한 자세를 찾으면 그 캐릭터의 나머지 자세도 함께 받아 두어 자세가 바뀔 때 깜빡이지 않게 한다.
function poseImg(char, pose) {
  const key = `art/${char}/${pose}.png`;
  if (!IMG[key] && CHARS.includes(char)) for (const p of POSES) {
    const k = `art/${char}/${p}.png`;
    if (!IMG[k]) { IMG[k] = new Image(); IMG[k].src = "/" + k; }
  }
  return IMG[key];
}

// 일하는 움직임: work.png → work2 → work3 → work4 를 돌려 가며 보여 준다(scripts/work_frames.py 로 만든 그림).
// 일하는 주민의 것만 읽고, 네 장이 다 오기 전이나 그림이 없는 캐릭터는 work.png 한 장으로 둔다.
const WORK_FRAMES = ["work", "work2", "work3", "work4"];
function workPose(char, now, phase, fast) {
  let ready = !!poseImg(char, "work");
  for (const p of WORK_FRAMES) {
    const k = `art/${char}/${p}.png`;
    if (!IMG[k]) { IMG[k] = new Image(); IMG[k].src = "/" + k; }
    if (!IMG[k].naturalWidth) ready = false;
  }
  if (!ready) return "work";
  const t = now / (fast ? 150 : 240) + phase * WORK_FRAMES.length;   // 주민마다 박자를 어긋나게
  return WORK_FRAMES[Math.floor(t) % WORK_FRAMES.length];
}

// 걷기: 네 장(scripts/walk_frames.py 로 만든 그림)을 시간이 아니라 실제로 옮겨 간 거리만큼 넘긴다 — 발이 미끄러져 보이지 않게.
// 순서: 한 발 앞 → 다리 모음 → 다른 발 앞 → 다리 모음. 빨리 뛸 때도 다리가 떨리지 않게 1초에 WALK_MAX_HZ 바퀴까지만 돈다.
const WALK_FRAMES = ["walkA", "walkA2", "walkB", "walkB2"];
const WALK_STRIDE = 58;         // 두 걸음(한 바퀴)에 가는 거리(키 128 기준 월드 단위)
const WALK_MAX_HZ = 3.8;
function walkStep(v, ep, now) {
  const w = v._walk || (v._walk = { p: v.phase % 1, x: ep.wx, y: ep.wy, t: now });
  const dt = now - w.t, d = Math.hypot(ep.wx - w.x, ep.wy - w.y);
  if (ep.moving && dt > 0 && dt < 500) w.p = (w.p + Math.min(d / (WALK_STRIDE * charScale(v.unit._char)), WALK_MAX_HZ * dt / 1000)) % 1;
  w.x = ep.wx; w.y = ep.wy; w.t = now;
  return w.p;
}
function walkPose(char, p) {
  const f = WALK_FRAMES[Math.floor(p * 4) % 4], im = poseImg(char, f);
  return im && im.naturalWidth ? f : p < 0.5 ? "walkA" : "walkB";   // 사이 그림이 아직 안 왔으면 두 장으로
}

/* ---------- 유틸 ---------- */
function hashInt(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) & 0xffffffff; return h >>> 0; }
function hashHue(s) { return hashInt(s) % 360; }
function busyBucket(cpu) { return cpu >= 40 ? "hot" : cpu >= 5 ? "busy" : cpu < 0.5 ? "sleep" : "idle"; }
// status.live(재생·업로드 등)로 '지금 활성'인 앱은 CPU가 거의 0이어도 '쉬는 중/한가함'으로
// 보이면 안 된다(예: 0% CPU 로 업로드 중). 그럴 땐 최소 '일하는 중(busy)'으로 올려, 포즈·라벨이
// 머리 위 오버레이('올리는 중' 등)와 어긋나지 않게 한다.
function effState(running, cpu, live) {
  if (!running) return "down";
  const b = busyBucket(cpu || 0);
  return (live && (b === "sleep" || b === "idle")) ? "busy" : b;
}
function bucketColor(b) {
  return b === "hot" ? "#e65a52" : b === "busy" ? "#e8b23a" : b === "down" ? "#9aa3af"
    : b === "sleep" ? "#6f86a8" : "#5ac77a";
}
function fmtPct(v) { return v == null ? "—" : (Math.round(v * 10) / 10) + "%"; }

// 연출 설정 정규화: links=[{to,icon,kind}], overlay={icon,label}
function normLinks(v) {
  if (!v) return null;
  const arr = Array.isArray(v) ? v : [v];
  const out = [];
  for (const e of arr) {
    if (!e) continue;
    if (typeof e === "string") { out.push({ to: e, icon: "📦" }); continue; }
    if (e.to) out.push({ to: String(e.to), icon: e.icon || "📦", kind: e.kind || "", say: e.say || "", reply: e.reply || "" });
  }
  return out.length ? out : null;
}
function normOverlay(v) {
  if (!v) return null;
  if (typeof v === "string") return { icon: v, label: "" };
  if (v.icon) return { icon: String(v.icon), label: v.label || "" };
  return null;
}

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
let ROSTER_ONLY_NAMED = false;   // roster.json 의 only_named:true → 이름 붙인 주민·내 앱만 표시
let OPS_CONTROLS = [];           // roster.json 의 ops_controls → 운영 카드의 일꾼별 상태 표시(선택)
async function loadRoster() {
  try {
    const r = await fetch("/roster.json", { cache: "no-store" });
    if (!r.ok) return;
    const j = await r.json();
    ROSTER = Array.isArray(j) ? j : (j.residents || []);
    ROSTER_ONLY_NAMED = !Array.isArray(j) && !!j.only_named;
    OPS_CONTROLS = (!Array.isArray(j) && Array.isArray(j.ops_controls)) ? j.ops_controls : [];
  } catch (e) { ROSTER = []; ROSTER_ONLY_NAMED = false; OPS_CONTROLS = []; }
}
function applyRoster(p) {
  for (const e of ROSTER) {
    const m = (e.match || "").toLowerCase();
    if (!m) continue;
    if ((p.name || "").toLowerCase().includes(m) || (p.guest || "").toLowerCase().includes(m)) return e;
  }
  return null;
}

/* ---------- 슬롯 ----------
 * 주민은 "현재 화면에 실제로 보이는 영역" 안쪽에만 배치한다.
 * 배경을 꽉 채우며 크롭하기 때문에 배경 좌표의 가장자리는 화면 밖으로 잘릴 수 있다.
 * 그래서 슬롯을 뷰포트(보이는 월드 영역)에서 계산하고, 캐릭터 1개 높이만큼
 * 상단 여백을 두어 머리가 잘리지 않게 한다. 일지 패널이 열리면 그 폭만큼
 * 오른쪽을 비워 이름표가 가려지지 않게 한다. 캐릭터 크기는 바꾸지 않는다.
 */
let SLOTS = [];
function feedWidthPx() {
  // 일지·대화 창은 둘 다 오른쪽에 도킹하며 동시에 열리지 않는다(상호 배타).
  const el = feedOpen ? document.getElementById("feed")
           : (cfeedOpen ? document.getElementById("chatfeed") : null);
  if (!el) return 0;
  if (!el.hidden) { const w = el.getBoundingClientRect().width; if (w) return w; }
  return Math.min(340, Wc * 0.88);
}
function visibleWorldRect() {
  // 현재 화면에 보이는 월드(배경) 좌표 영역 — 배경 밖은 잘라낸다.
  // 주민은 '마을 영역'과 '화면에 보이는 영역'의 교집합 안에만 배치(외곽은 비워 둔다).
  const vw = BGW * VILLAGE_FRAC, vh = BGH * VILLAGE_FRAC;
  if (SCENE && SCENE.villages) return { left: VX, top: VY, right: VX + vw, bottom: VY + vh };   // 여러 마을: 안 보이는 마을의 주민도 제자리에
  return {
    // 확대/축소·이동과 무관하게 '기본 화면(ZOOM 1)' 기준 — 확대해도 주민 자리가 바뀌지 않는다.
    left: Math.max(VX, (-BASE_OFFX) / BASE_SCALE),
    top: Math.max(VY, (-BASE_OFFY) / BASE_SCALE),
    right: Math.min(VX + vw, (Wc - BASE_OFFX) / BASE_SCALE),
    bottom: Math.min(VY + vh, (Hc - BASE_OFFY) / BASE_SCALE),
  };
}
// 주민이 서는 자리(발 위치) 후보: 마을 영역 가로·세로 비율(%). 길과 탁 트인 잔디만 골랐다 -
// 가운데 동상·돌바닥 광장, 아래 연못, 우체통, 날씨 현황판, 네 모서리와 아래쪽의 울창한 나무 위는 뺐다.
// (SCENES 에 배치가 없는 배경을 넣었을 때만 쓰는 공통 배치)
const SLOT_SPOTS = [
  [25, 22], [25, 36], [25, 64], [25, 80], [75, 22], [75, 36], [75, 64], [75, 80],   // 세로 길
  [8, 50], [17, 50], [46, 69], [70, 50], [84, 50], [93, 50],                         // 가로 길(광장·우체통 빼고)
  [18, 22], [12, 36], [32, 24], [33, 38], [66, 24], [68, 38], [81, 36],               // 위쪽 잔디
  [10, 62], [18, 64], [38, 70], [32, 76], [68, 72], [69, 84], [82, 62],               // 아래쪽 잔디
];
// 배경의 자리표를 한 줄로 편 것과, 일터마다 몇 번째부터 몇 번째까지인지
function sceneSpots() {
  const spots = [], range = {};
  for (const [k, list] of Object.entries(SCENE.places)) { range[k] = [spots.length, spots.length + list.length]; spots.push(...list); }
  return { spots: spots.concat(SCENE.free), range, free: spots.length };
}
// 일터가 정해진 주민을 그 앞마당 자리로 보낸다. 나머지는 빈 자리 → 남는 앞마당 순서로 선다.
// 서버가 준 번호 순서로 나눠 주므로 어느 화면에서 열어도 같은 자리다.
// 외곽에서 쉬는 주민에게 한 자리씩: 예약 주민(일하러 와 있어도 번호를 지킨다) → 내보낸 순서 → 프로세스
function assignRest() {
  const sent = Array.from(outside.keys());
  const rank = (v) => (v.unit._app && v.unit._home === "outside" ? -1 : outside.has(v.unit._vk) ? sent.indexOf(v.unit._vk) : 1e6);
  Array.from(residents.values()).filter((v) => v.unit && !v.unit._patrol && (v.unit._home === "outside" || !v.unit._app || outside.has(v.unit._vk)))
    .sort((a, b) => rank(a) - rank(b) || (a.unit._vk < b.unit._vk ? -1 : 1))
    .forEach((v, n) => { v.restN = n; });
}
function assignPlaces() {
  const { spots, range, free } = sceneSpots(), used = new Set(), rest = [];
  const take = (v, i) => { v.slot = i; used.add(i); };
  const list = Array.from(residents.values()).filter((v) => v.unit && v.unit._app && !v.unit._patrol)
    .sort((a, b) => (a.unit._home === "outside") - (b.unit._home === "outside") || a.slot - b.slot);
  for (const v of list) {
    const g = Object.prototype.hasOwnProperty.call(range, v.unit[SCENE.by || "_place"]) ? range[v.unit[SCENE.by || "_place"]] : null;
    let i = g ? g[0] : 0;
    while (g && i < g[1] && used.has(i)) i++;
    if (g && i < g[1]) take(v, i); else rest.push(v);
  }
  const left = spots.map((_, i) => (i + free) % spots.length).filter((i) => !used.has(i));
  assignRest();
  rest.forEach((v, n) => { v.slot = n < left.length ? left[n] : spots.length + n - left.length; });
}
function buildSlots() {
  if (!SCALE) { SLOTS = []; return; }
  const vr = visibleWorldRect();
  const vw = BGW * VILLAGE_FRAC, vh = BGH * VILLAGE_FRAC;
  const left = vr.left + 72, right = vr.right - 72;          // 스프라이트 반폭 - 좌우가 안 잘리게
  const top = vr.top + H_SPRITE + 14, bottom = vr.bottom - 44; // 머리·이름표가 안 잘리게
  // SLOTS[i] 는 언제나 SLOT_SPOTS[i] 의 자리다(순서·개수 고정) — 창 크기가 달라도 같은 번호는 같은 자리.
  const spots = (SCENE ? sceneSpots().spots : SLOT_SPOTS).map(([fx, fy]) => ({ x: VX + vw * fx / 100, y: VY + vh * fy / 100 }));
  const done = spots.filter((p) => p.x >= left && p.x <= right && p.y >= top && p.y <= bottom);
  const seen = new Set(done);
  // 창이 좁아 안 보이는 자리만, 이 화면에서 가장 가까운 빈 곳으로 당겨 보여 준다.
  SLOTS = spots.map((p) => {
    if (seen.has(p)) return p;
    const c = clampVisible(p.x, p.y);
    let best = null, bd = Infinity;
    for (let y = top; y <= bottom; y += 45) for (let x = left; x <= right; x += 45) {
      const d = Math.hypot(x - c.wx, y - c.wy);
      if (d < bd && done.every((q) => Math.hypot(q.x - x, q.y - y) >= 90)) { bd = d; best = { x, y }; }
    }
    if (!best) best = { x: c.wx, y: c.wy };
    done.push(best);
    return best;
  });
}

/* ---------- 주민(앱 + 프로세스 통합 유닛) ---------- */
const residents = new Map();   // vk -> {unit, wx, wy, phase, appear, goneAt}
const LINGER_MS = 30000;       // top 프로세스 주민이 사라진 뒤 '멈춤'으로 머무는 시간(깜빡임 방지)
let LAST_TOP = null, LAST_APPS = null;

/* ---------- 주민 위치 공유(/api/layout) ----------
 * 자리 번호(slots)·끌어 둔 위치(pos)·외곽으로 내보낸 주민(outside)은 서버에 한 벌만 있고, 모든 화면이
 * 갱신 때마다 받아 쓴다. localStorage 는 서버 응답이 없을 때를 위한 사본이다. 집 밖 접속은 보기만 한다.
 */
let SHARED = null;             // 서버의 마지막 상태
let layoutEpoch = 0;           // 이 화면에서 위치를 바꿀 때마다 +1 (그 전에 보낸 조회 결과는 버린다)
let layoutBusy = 0;            // 저장 요청 진행 중
let layoutSeedTried = false;
function cleanPos(map) {
  const o = {}, c = (n) => Math.max(0, Math.min(20000, n));
  for (const [vk, p] of map) if (p && Number.isFinite(p.wx) && Number.isFinite(p.wy)) {
    o[vk] = { wx: c(p.wx), wy: c(p.wy) };
    if (p.out) o[vk].out = true;
  }
  return o;
}
function adoptLayout(j) {
  SHARED = j;
  if (!j.seeded) {             // 서버에 저장된 적 없음: 이 브라우저에 있던 위치를 한 번 올린다
    if (j.editable && !layoutSeedTried && (customPos.size || outside.size)) {
      layoutSeedTried = true;
      postLayout({ seed: true, pos: cleanPos(customPos), outside: cleanPos(outside) });
    }
    return;
  }
  customPos = new Map(Object.entries(j.pos || {}));
  outside = new Map(Object.entries(j.outside || {}));
  storeCustomPos(); storeOutside();
}
async function fetchLayout() {
  if (layoutBusy) return;
  const epoch = layoutEpoch;
  try {
    const r = await fetch("/api/layout", { cache: "no-store" });
    const j = r.ok ? await r.json() : null;
    if (j && j.ok && epoch === layoutEpoch && !layoutBusy && !drag) adoptLayout(j);
  } catch (e) {}
}
async function postLayout(body) {
  const epoch = layoutEpoch;
  let j = null;
  layoutBusy++;
  try {
    const r = await fetch("/api/layout", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.ok) j = await r.json();
  } catch (e) {}               // 실패하면 다음 fetchLayout 이 서버 상태로 되돌린다
  layoutBusy--;
  if (j && j.ok && epoch === layoutEpoch && !layoutBusy && !drag) adoptLayout(j);
}
// 이 화면에서 바뀐 것만 서버에 보낸다(없어진 것은 null).
function pushLayout() {
  layoutEpoch++;
  if (!SHARED || !SHARED.editable) return;
  const now = { pos: cleanPos(customPos), outside: cleanPos(outside) }, body = {};
  for (const k of ["pos", "outside"]) {
    const was = SHARED[k] || {}, d = {};
    for (const vk of new Set([...Object.keys(was), ...Object.keys(now[k])]))
      if (JSON.stringify(was[vk]) !== JSON.stringify(now[k][vk])) d[vk] = now[k][vk] || null;
    if (Object.keys(d).length) body[k] = d;
  }
  if (!body.pos && !body.outside) return;
  SHARED = Object.assign({}, SHARED, now);
  postLayout(body);
}
// 뷰포트·일지 상태가 바뀌면 슬롯을 다시 계산하고 주민을 그 자리에 다시 배치한다.
function relayout() { buildSlots(); if (LAST_TOP) buildResidents(LAST_TOP, LAST_APPS); positionOpsCard(); }
// 우측 상단 운영 상태 카드를 헤더 아래·오른쪽 도킹(일지·대화) 왼쪽에 붙인다.
function positionOpsCard() {
  const el = document.getElementById("ops-card");
  if (!el) return;
  const hb = document.getElementById("topbar");
  if (hb) el.style.top = (hb.getBoundingClientRect().bottom + 8) + "px";
  el.style.right = (feedWidthPx() + 12) + "px";
}

function mkChar(ov, key) {
  return (ov && CHARS.includes(ov)) ? ov : CHARS[hashInt(key) % CHARS.length];
}

// 누구를 보일지(서버 env PROXMOX_VILLAGE_SHOW_NO_CHAR / _SHOW_AUTO → /api/apps 의 display).
// 기본은 둘 다 숨김. /api/apps 가 잠깐 실패해도 직전 값을 유지해 주민이 깜빡이지 않게 한다.
let DISPLAY = { show_no_char: false, show_auto: false };
const hasChar = (c) => !!c && CHARS.includes(c);

function buildResidents(top, appsData) {
  const units = [];
  const appHosts = new Set();
  if (appsData && appsData.display) DISPLAY = Object.assign({}, DISPLAY, appsData.display);
  const showNoChar = DISPLAY.show_no_char === true, showAuto = DISPLAY.show_auto === true;

  // 1) 앱 수집기 주민 (항상 이름 있음; 멈춘 앱도 표시)
  for (const a of ((appsData && appsData.apps) || [])) {
    if (a.host) appHosts.add(String(a.host).toLowerCase());
    if (!showNoChar && !hasChar(a.char)) continue;        // char 없는 앱 주민 숨김(기본)
    const u = {
      _vk: `app||${a.host || ""}||${a.name}`,
      _name: a.name, _base: a.name, _type: a.type || "app", _desc: a.desc || "",
      _charReq: a.char || "", _char: null,
      _home: a.home === "outside" ? "outside" : "",       // outside: 평소 외곽에서 지내는 주민(크론 등)
      _schedule: (typeof a.schedule === "string") ? a.schedule : "",
      _cron: (a.cron && typeof a.cron === "object") ? a.cron : null,   // 서버가 기억하는 지금 도는 개수·마지막 보고
      _guest: !!a.guest, _place: a.place || "", _village: a.village || "",
      _busyNote: (typeof a.busy_note === "string") ? a.busy_note : "",   // 지금 하는 일(예: 스캔 중 · 약 31%)
      _hasTrend: !!a.has_trend,                           // 창에 [추이] 탭 (기록관)
      _hasDraw: !!a.has_draw,                             // 비서 창에 [그림] 탭
      _hasWork: !!a.has_work,                             // 비서 창에 [업무] 탭
      _hasRouter: !!a.has_router,                         // 문지기 창에 [공유기] 탭
      _hasCooling: !!a.has_cooling,                       // 마을 의사 창에 [과열] 탭
      _hasLog: !!a.has_log,                               // 창에 [대응]·[일지] 탭
      _hasScan: !!a.has_scan,                             // 창에 [스캔] 탭 (Plex·샤이니)
      _canRun: !!a.can_run,                               // 크론 주민: 프로필에 [수동 실행] 버튼
      _hue: (a.hue != null) ? a.hue : hashHue(a.name),
      _app: true, running: !!a.running, instances: a.instances || 0, _host: a.host || "",
      cpu_percent: a.cpu_percent || 0,
      _links: normLinks(a.links), _overlay: normOverlay(a.overlay),
      _patrol: !!a.patrol, patrol: a.patrol,
      _cid: (a.cid != null) ? String(a.cid) : null,       // 통합 상태/대화 조회용 식별자
      _role: a.role ? String(a.role) : "",                 // 역할(secretary=비서/메신저)
      _hasStatus: !!a.has_status, _hasChat: !!a.has_chat, _chatPrivate: !!a.chat_private, _chatHint: a.chat_hint || "",
      _statusKind: a.status_kind || "",                   // "mcp"|"http"(상태 소스 종류)
      _statusLabel: a.status_label || "", _statusRefresh: a.status_refresh || 6,
      _live: !!a.live,                                    // status.live(재생중 등) → 머리 위 오버레이
      _hasLive: !!a.has_live,                             // status.live 추적이 켜진 앱인지(켜졌으면 오버레이는 live 기준만)
      _users: a.users > 0 ? Math.min(999, Math.floor(a.users)) : 0,   // 로그인해 접속 중인 사람 수(머리 위 숫자)
      _liveTitle: (typeof a.live_title === "string") ? a.live_title : "",  // 재생 중 제목(뱃지에 덧붙임)
      _showing: Array.isArray(a.showing) ? a.showing : [],
      _web: (typeof a.web === "string" && /^https?:\/\//.test(a.web)) ? a.web : "",
      _goto: (a.goto && a.goto.to)                        // status.goto → 소스에 따라 대상 주민에게 이동/방문
        ? { to: String(a.goto.to), mode: (a.goto.mode === "visit" ? "visit" : "beside") } : null,
      _state: effState(a.running, a.cpu_percent, a.live || !!a.busy_note),
      _prio: 0,
    };
    // guest: 서버 자체(컨테이너·호스트)를 나타내는 주민 — top 의 구역별 CPU(서버 전체 대비 %)로 상태를 정한다.
    if (a.guest) {
      const gn = String(a.guest).toLowerCase();
      const g = ((top && top.guests) || []).find((x) => String(x.name || "").toLowerCase() === gn);
      const c = !g ? 0 : (g.kind === "host" ? (top.host_percent || 0) : (g.machine_percent || 0));
      u.cpu_percent = c; u.running = true; u._state = effState(true, c, false);
    }
    // host_cpu: 호스트 전체 CPU 만큼 도는 순찰 주민(강아지)
    if (a.patrol && a.patrol.host_cpu) {
      const c = (top && top.host_percent) || 0;
      u.cpu_percent = c; u.running = true; u._state = effState(true, c, false); u._patrol = true;
    }
    if (a.patrol && Array.isArray(a.patrol.top_match)) {
      const pats = a.patrol.top_match.map(x => String(x).toLowerCase());
      let cpuP = 0, nP = 0;
      for (const p of ((top && top.processes) || [])) {
        const pn = (p.name || "").toLowerCase();
        if (pats.some(pat => pn.includes(pat))) {
          cpuP += p.cpu_percent || 0;
          nP += 1;
        }
      }
      u.cpu_percent = cpuP;
      u.running = true;
      u.instances = nP;
      u._state = effState(true, cpuP, false);
      u._patrol = true;
    }
    units.push(u);
  }

  // 2) top 프로세스 주민. 같은 표시 이름(= 로스터 이름 또는 프로세스 이름)끼리는
  //    한 명으로 묶어 ×N 으로 보여 준다(예: rclone 3개 → "백업요정 rclone ×3").
  const groups = new Map();   // key(표시이름) -> 집계
  for (const p of (showAuto && top && top.processes) || []) {   // 자동 주민 숨김(기본)
    const ov = applyRoster(p);
    if (ov && ov.hide) continue;
    if (ROSTER_ONLY_NAMED && !ov) continue;   // 화이트리스트: 이름 붙인 주민만(내 앱은 아래 별도)
    const gname = (p.guest_name || "").toLowerCase();
    if (GENERIC.has((p.name || "").toLowerCase()) && appHosts.has(gname)) continue;
    const dispName = (ov && ov.name) || p.name;
    let g = groups.get(dispName);
    if (!g) {
      g = {
        name: dispName, count: 0, cpu: 0, mach: 0, rep: p,
        type: (ov && ov.type) || inferType(p.name),
        desc: (ov && ov.desc) || "",
        char: (ov && ov.char) || "",
        hue: (ov && ov.hue != null) ? ov.hue : (hashHue(p.guest) + (hashInt(p.name) % 40) - 20 + 360) % 360,
        links: normLinks(ov && ov.links), overlay: normOverlay(ov && ov.overlay),
        cid: (ov && ov.cid != null) ? String(ov.cid) : null, // 통합 상태/대화 조회용 식별자
        role: (ov && ov.role) ? String(ov.role) : "",        // 역할(secretary=비서/메신저)
        hasStatus: !!(ov && ov.has_status), hasChat: !!(ov && ov.has_chat),
        statusKind: (ov && ov.status_kind) || "",
        statusLabel: (ov && ov.status_label) || "", statusRefresh: (ov && ov.status_refresh) || 6,
      };
      groups.set(dispName, g);
    }
    g.count += 1;
    g.cpu += p.cpu_percent || 0;
    g.mach += p.machine_percent || 0;
    if ((p.cpu_percent || 0) > (g.rep.cpu_percent || 0)) g.rep = p;   // 대표(가장 바쁜 것)
  }
  for (const g of groups.values()) {
    const p = g.rep;
    units.push({
      _vk: `proc||${g.name}`,                          // 표시 이름 기준 고정 키(자리 유지)
      _name: g.name + (g.count > 1 ? ` ×${g.count}` : ""), _base: g.name,
      _type: g.type, _desc: g.desc, _charReq: g.char, _char: null, _hue: g.hue,
      _app: false, instances: g.count,
      _links: g.links, _overlay: g.overlay,
      _cid: g.cid, _role: g.role, _hasStatus: g.hasStatus, _hasChat: g.hasChat,
      _statusKind: g.statusKind,
      _statusLabel: g.statusLabel, _statusRefresh: g.statusRefresh,
      cpu_percent: g.cpu, machine_percent: g.mach,
      guest: p.guest, guest_kind: p.guest_kind, guest_id: p.guest_id, guest_name: p.guest_name, name: p.name,
      _state: busyBucket(g.cpu), _prio: 1,
    });
  }

  // 배치 순서(새 주민에게 빈 슬롯을 줄 때만 쓰는 순서). CPU 로 정렬하면 매 갱신마다
  // 자리가 바뀌므로, CPU 가 아니라 안정적인 키(우선순위→vk)로만 정렬한다.
  units.sort((a, b) => a._prio - b._prio || (a._vk < b._vk ? -1 : a._vk > b._vk ? 1 : 0));
  const overflow = assignChars(units);
  if (overflow.size) for (let i = units.length - 1; i >= 0; i--) if (overflow.has(units[i]._vk)) units.splice(i, 1);

  const live = new Set();
  for (const u of units) {
    live.add(u._vk);
    let v = residents.get(u._vk);
    if (!v) { v = { phase: Math.random() * Math.PI * 2, appear: performance.now(), slot: null }; residents.set(u._vk, v); }
    v.unit = u;
    if (u._schedule) syncCron(v);
    v.goneAt = 0;   // 다시 보이면 '사라짐 대기' 해제
  }
  // 사라진 주민 정리. 앱 수집기 주민은 멈춰도 목록에 남으므로, 빠졌다면 바로 제거.
  // top 프로세스 주민(예: 백업요정 rclone)은 주기적으로 잠깐 실행됐다 끝나며 top 에서
  // 나타났다 사라지길 반복한다. 즉시 지우면 화면에서 깜빡이므로, 일정 시간(LINGER_MS)
  // 동안 '멈춤'으로 제자리에 머물다(흐릿하게) 그래도 안 돌아오면 그때 제거한다.
  const nowMs = performance.now();
  for (const vk of Array.from(residents.keys())) {
    if (live.has(vk)) continue;
    const v = residents.get(vk);
    if (!v.unit || v.unit._app || overflow.has(vk)) { residents.delete(vk); continue; }   // 앱·숨김 주민은 즉시 제거
    if (!v.goneAt) {
      v.goneAt = nowMs;
      v.courier = null;                                                // 멈추면 심부름도 중단
      v.unit = Object.assign({}, v.unit, { _state: "down", _links: null, _overlay: null,
                                           cpu_percent: 0, machine_percent: 0 });
    } else if (nowMs - v.goneAt > LINGER_MS) {
      residents.delete(vk);
    }
  }

  // 고정 슬롯 배정: 서버가 정해 둔 번호(모든 화면 공통)를 먼저 쓰고, 번호가 없는 주민만
  // 가진 자리를 지키거나 남은 슬롯을 순서대로 받는다. → 새로 열어도, 다른 컴퓨터에서도 같은 자리.
  const taken = new Set(), shared = (SHARED && SHARED.slots) || {};
  for (const [vk, v] of residents) if (Number.isInteger(shared[vk])) { v.slot = shared[vk]; taken.add(v.slot); }
  for (const [vk, v] of residents) if (!Number.isInteger(shared[vk]) && v.slot != null) {
    if (taken.has(v.slot)) v.slot = null;
    else taken.add(v.slot);
  }
  let probe = 0;
  for (const u of units) {
    const v = residents.get(u._vk);
    if (v.slot == null) { while (taken.has(probe)) probe++; v.slot = probe; taken.add(probe); }
  }
  if (SCENE) assignPlaces();
  // 슬롯 번호 → 좌표(슬롯 수를 넘으면 바깥 링으로 밀어 배치).
  // 사용자가 마우스로 옮긴 위치(customPos)가 있으면 그걸 우선한다.
  for (const [vk, v] of residents) {
    if (v.unit && v.unit._patrol) { const p = patrolAdvance(v, 0); v.wx = p.wx; v.wy = p.wy; continue; }
    const ex = outside.get(vk);
    if (ex) { const p = SCENE || (!ex.wx && !ex.wy) ? outsideTarget(v) : ex; v.wx = p.wx; v.wy = p.wy; continue; }   // 외곽에 나가 있으면 그 자리 유지
    // host top 프로세스로 자동 생성된 주민(=앱 아님)은 늘 마을 외곽 띠에만 머문다.
    if (!v.unit._app) { const to = outsideTarget(v); v.wx = to.wx; v.wy = to.wy; continue; }
    // 외곽이 집인 주민(크론 등): 일하는 중(cronActive)이 아니면 외곽에 머문다.
    if (v.unit._home === "outside" && !v.cronActive) { const to = outsideTarget(v); v.wx = to.wx; v.wy = to.wy; continue; }
    // 사용자가 끌어 둔 위치는 '보이는 영역' 안으로 가둔다(배경 확장 전 옛 좌표나
    // 초광각 화면에서 잘린 띠 밖으로 나가 안 보이는 데 생기지 않게).
    const cp = customPos.get(posKey(vk));
    if (cp && !cp.out) { const c = clampVisible(cp.wx, cp.wy); v.wx = c.wx; v.wy = c.wy; continue; }
    const i = v.slot || 0;
    const slot = SLOTS.length ? SLOTS[i % SLOTS.length] : { x: BGW / 2, y: BGH / 2 };
    const ring = Math.floor(i / Math.max(1, SLOTS.length));
    v.wx = slot.x + (ring ? ring * 46 * ((i % 2) ? 1 : -1) : 0);
    v.wy = slot.y + (ring ? ring * 10 : 0);
  }

  // 이름 → vk 색인(연출 대상 찾기용). 표시 기준 이름(_base)으로 매핑.
  nameIndex.clear();
  for (const v of residents.values()) {
    const b = (v.unit._base || v.unit._name || "").toLowerCase();
    if (b && !nameIndex.has(b)) nameIndex.set(b, v.unit._vk);
  }

  updateVillageNav();

  // status.goto(mode:"beside"): 소스에 따라 대상 주민 '옆'에 서도록 자리를 잡는다.
  // (대상 위치가 모두 정해진 뒤 + 이름 색인이 만들어진 뒤에 적용)
  applyGotoBeside();
}

/* ---------- 생활 연출(데이터 흐름) ----------
 * (A) CPU 기반 자동: 어떤 캐릭터가 '바빠지면' 설정된 대상(links)에게 아이콘을 보낸다.
 * (B) 이벤트 훅: /api/events 를 폴링해, 실제 사건(from→to)이 오면 전달을 연출한다.
 * 받는 쪽은 잠깐 반응(말풍선/알림 배지), 활동 중인 캐릭터는 머리 위 오버레이 표시.
 */
const nameIndex = new Map();        // lower(name) -> vk
const transfers = [];               // [{fromVk,toVk,icon,start,dur}]
const arrivals = new Map();         // vk -> {icon, until}  (받았어요 배지)
let seenEventIds = new Set();
let eventsPrimed = false;
const TRANSFER_MS = 1500, ARRIVE_MS = 2600;
// 심부름꾼 동작 구간(ms): 달려감 → 전달·대화 → 복귀 (천천히 걷는 느낌)
const COURIER_GO = 2200, COURIER_TALK = 1800, COURIER_BACK = 2200;
// 전달할 때 주고받는 기본 대사(링크/이벤트에 say·reply가 없을 때 사용)
const SAY_LINES = ["새 자료 왔어요!", "이거 받아 주세요!", "처리 좀 부탁해요~", "따끈한 거 왔어요!", "여기요, 방금 들어왔어요!"];
const REPLY_LINES = ["고마워요, 처리할게요!", "잘 받았어요 ✨", "바로 할게요!", "맡겨 주세요!", "오, 딱 기다렸어요!"];
const pick = (arr, seed) => arr[Math.abs(seed | 0) % arr.length];

function vkByName(name) {
  if (!name) return null;
  const k = String(name).toLowerCase();
  if (nameIndex.has(k)) return nameIndex.get(k);
  for (const [n, vk] of nameIndex) if (n.includes(k) || k.includes(n)) return vk;  // 느슨한 매칭
  return null;
}
// cid(통합 식별자)로 주민 vk 를 찾는다(대화창 애니메이션용).
function vkByCid(cid) {
  if (cid == null) return null;
  for (const [vk, v] of residents) if (v.unit && v.unit._cid === cid) return vk;
  return null;
}
// 비서(메신저) 주민의 vk. role=="secretary" 인 첫 주민. 없으면 null.
function secretaryVk() {
  for (const [vk, v] of residents) if (v.unit && v.unit._role === "secretary") return vk;
  return null;
}
// 전달: 보내는 캐릭터가 '직접' 대상에게 달려가 건네주고 돌아온다(심부름꾼).
// 보내는 쪽을 모르면(하늘에서 뚝) 아이콘만 날아가는 토큰으로 대체한다.
function fireTransfer(fromVk, toVk, icon, say, reply) {
  if (!toVk) return;
  const toV = residents.get(toVk);
  if (!toV || isOutside(toV)) return;                 // 외곽에 있는 주민에겐 심부름을 보내지 않음
  const fromV = (fromVk && fromVk !== toVk) ? residents.get(fromVk) : null;
  if (fromV && isOutside(fromV)) return;              // 외곽에 있는 주민은 심부름꾼이 되지 않음
  if (fromV) {
    if (fromV.courier) return;   // 이미 심부름 중이면 겹치지 않게
    fromV.courier = { toVk, icon: icon || "📦", say: say || "", reply: reply || "",
                      start: performance.now(), delivered: false, replied: false };
  } else {
    transfers.push({ fromVk: null, toVk, icon: icon || "📦", reply: reply || "",
                     start: performance.now(), dur: TRANSFER_MS });
    if (transfers.length > 60) transfers.splice(0, transfers.length - 60);
  }
}
// 걷는 진행률: 처음과 끝 EASE 만큼만 살짝 가감속하고 가운데는 고른 속도(정한 속도의 1.09배)로 간다.
const EASE = 0.08;
function smooth(p) {
  const v = 1 / (1 - EASE);
  return p < EASE ? v * p * p / (2 * EASE) : p > 1 - EASE ? 1 - v * (1 - p) * (1 - p) / (2 * EASE) : v * (p - EASE / 2);
}
// 심부름 중인 캐릭터의 '현재 위치'(월드 좌표)와 상태를 계산한다.
function courierPos(v, now) {
  const c = v.courier;
  if (!c) return { wx: v.wx, wy: v.wy, moving: false, talking: false, dir: 0 };
  const toV = residents.get(c.toVk);
  if (!toV) { v.courier = null; return { wx: v.wx, wy: v.wy, moving: false, talking: false, dir: 0 }; }
  // 집(원래 자리). 출발점을 고정해 둔 심부름(크론 보고)은 그 자리 기준.
  const hx = (c.hx != null) ? c.hx : v.wx, hy = (c.hy != null) ? c.hy : v.wy;
  const side = (toV.wx >= hx) ? -1 : 1;       // 대상 옆에 서는 쪽
  const tx = toV.wx + side * 64, ty = toV.wy; // 대상 바로 옆
  const e = now - c.start;
  if (e < 0) return { wx: hx, wy: hy, moving: false, talking: false, dir: 0 };   // 출발 대기(걸어오는 중 등)
  if (toV.life) goHome(toV);                  // 받을 주민이 산책 중이면 불러들인다
  if (!c.go) { c.go = roadPath(hx, hy, tx, ty); c.goMs = Math.max(COURIER_GO, walkMs(c.go, ERRAND_SPEED)); }
  if (e < c.goMs) return { ...pathAt(c.go, smooth(e / c.goMs)), moving: true, talking: false };
  const [ax, ay] = c.go.pts[c.go.pts.length - 1];      // 도착해 선 자리
  if (e < c.goMs + COURIER_TALK) {
    const seed = Math.floor(c.start);
    if (!c.delivered) {   // 도착 순간: 대상에게 '받았어요' 배지 + 내 머리 위 대사
      c.delivered = true;
      arrivals.set(c.toVk, { icon: c.icon, until: now + ARRIVE_MS });
      setBubble(v.unit._vk, { emoji: c.icon, text: c.say || pick(SAY_LINES, seed), dur: COURIER_TALK + 500 });
      toV.recv = now;
    }
    if (!c.replied && e > c.goMs + 520) {   // 받는 쪽이 살짝 뒤에 대답
      c.replied = true;
      setBubble(c.toVk, { emoji: "", text: c.reply || pick(REPLY_LINES, seed + 3), dur: COURIER_TALK - 200 });
    }
    return { wx: ax, wy: ay, moving: false, talking: true, dir: Math.sign(toV.wx - ax) };
  }
  if (!c.back) { c.back = roadPath(ax, ay, hx, hy); c.backMs = Math.max(COURIER_BACK, walkMs(c.back, ERRAND_SPEED)); }
  const b = e - c.goMs - COURIER_TALK;
  if (b < c.backMs) return { ...pathAt(c.back, smooth(b / c.backMs)), moving: true, talking: false };
  v.courier = null;
  cronLabel(v);
  if (c.then === "outside" && v.unit._cron && v.unit._cron.working > 0) return { wx: hx, wy: hy, moving: false, talking: false, dir: 0 };   // 겹쳐 도는 일이 남음
  if (c.then === "outside") {             // 보고를 마친 크론 주민: 외곽으로 걸어 나간다
    v.cronActive = false;
    cronLabel(v);
    v.wx = hx; v.wy = hy;                 // 실제로 서 있는 자리에서 출발
    startMove(v, outsideTarget(v), 210);
    return residentPos(v, now);
  }
  return { wx: hx, wy: hy, moving: false, talking: false, dir: 0 };
}

/* ---------- 크론 주민: 일하러 들어옴 → 비서에게 보고 → 외곽으로 ----------
 * 크론 래퍼(scripts/village-cron)가 /api/event 로 알린다:
 *   kind "cron_start" {from: 주민 이름, say}  → 외곽에서 마을(자기 자리)로 걸어 들어와 일한다.
 *   kind "cron_done"  {from, say, reply, icon} → 비서에게 걸어가 결과를 보고하고, 외곽으로 나간다.
 * 시작 알림을 못 받았어도(새로고침 등) 완료 알림만으로 외곽→비서→외곽 보고가 이뤄진다.
 */
// 서버가 아는 상태(지금 도는 개수·마지막 보고)에 맞춘다. 신호를 놓쳤거나 작업 중에 화면을 열어도 맞게 보인다.
function syncCron(v) {
  const u = v.unit, c = u._cron;
  if (c && c.last) v.cronLast = { at: c.last.ts * 1000, icon: c.last.icon || "✅", say: c.last.say || "" };
  if (c && !v.courier) {
    const was = !!v.cronActive;
    v.cronActive = c.working > 0;
    if (was !== v.cronActive && u._home === "outside" && v.wx != null) startMove(v, v.cronActive ? homePos(v) : outsideTarget(v), 210);
  }
  cronLabel(v);
}
// 창의 머리글·'지금'·머리 위 표시가 같은 값을 쓰게 한다(예약 작업은 CPU 로 판단하지 않는다).
function cronLabel(v) {
  const u = v.unit;
  if (!u || !u._schedule) return;
  u._cronWorking = !!v.cronActive && (!v.courier || !!(u._cron && u._cron.working > 0));
  u._cronReporting = !!v.courier && !u._cronWorking;
  if (u._state !== "down") u._state = u._cronWorking || u._cronReporting ? "busy" : "sleep";
  if (v.cronLast) u._lastRun = `${fmtWhen(v.cronLast.at)} ${v.cronLast.icon} ${v.cronLast.say}`;
}
function fmtWhen(ms) {   // 오늘이면 시각만, 아니면 날짜도
  const d = new Date(ms);
  return (d.toDateString() === new Date().toDateString() ? "" : `${d.getMonth() + 1}/${d.getDate()} `) + fmtClock(ms);
}
function cronStart(vk, e) {
  const v = residents.get(vk);
  if (!v || !v.unit) return;
  if (v.unit._cron) v.unit._cron.working = Math.max(1, v.unit._cron.working || 0);
  v.cronActive = true;
  v.cronSince = Date.now();
  if (v.unit._home === "outside" || outside.has(vk)) startMove(v, homePos(v), 230);
  cronLabel(v);
  setBubble(vk, { emoji: e.icon || "⏰", text: e.say || "일하러 왔어요!", dur: 3200 });
}
function cronDone(vk, e) {
  const v = residents.get(vk);
  if (!v || !v.unit) return;
  const now = performance.now();
  v.cronLast = { at: Date.now(), say: e.say || "", icon: e.icon || "✅" };
  if (v.unit._cron) v.unit._cron.working = Math.max(0, (v.unit._cron.working || 0) - 1);   // 다음 갱신 때 서버 값으로 다시 맞는다
  const secVk = secretaryVk();
  const sec = secVk && residents.get(secVk);
  if (!sec || secVk === vk || isOutside(sec)) {     // 비서가 없으면 말풍선만 남기고 나간다
    setBubble(vk, { emoji: e.icon || "✅", text: e.say || "끝났어요!", dur: 3200 });
    v.cronActive = false;
    cronLabel(v);
    if (v.unit._home === "outside") startMove(v, outsideTarget(v), 210);
    return;
  }
  v.cronActive = true;                              // 보고 끝날 때까지는 마을 주민 취급
  const startAt = (v.moveAnim) ? Math.max(now, v.moveAnim.start + v.moveAnim.dur) : now;
  v.courier = { toVk: secVk, hx: v.wx, hy: v.wy,   // 지금 자리(외곽 또는 일하던 자리)에서 출발
                icon: e.icon || "✅", say: e.say || "다 했어요!",
                reply: reportReply(e),
                start: startAt, delivered: false, replied: false,
                then: (v.unit._home === "outside") ? "outside" : "" };
  cronLabel(v);
}

// G.A.S통신(앱스 스크립트 입력 접수 주민): 비서에게 걸어가 보고하고 제자리로 돌아온다.
function gasReport(vk, e) {
  const v = residents.get(vk);
  if (!v || !v.unit) return;
  const now = performance.now();
  const secVk = secretaryVk();
  const sec = secVk && residents.get(secVk);
  if (!sec || secVk === vk || isOutside(sec) || v.courier) {
    setBubble(vk, { emoji: e.icon || "📡", text: e.say || "새 통신이 왔어요!", dur: 3200 });
    return;
  }
  const startAt = (v.moveAnim) ? Math.max(now, v.moveAnim.start + v.moveAnim.dur) : now;
  v.courier = { toVk: secVk, hx: v.wx, hy: v.wy, icon: e.icon || "📡", say: e.say || "새 통신이 왔어요!",
                reply: reportReply(e), start: startAt, delivered: false, replied: false, then: "" };
}

/* ---------- 외곽으로 내보내기 / 마을로 불러오기 ----------
 * 일 없는 주민을 마을 '바깥 외곽'으로 걸어 내보내고(움직임이 보임), 필요하면
 * 다시 마을로 불러들인다. 나가 있는 주민은 서버(/api/layout)에
 * 좌표로 저장돼 새로고침하거나 다른 컴퓨터에서 열어도 유지된다. 외곽 좌표는 배경 이미지 안이지만
 * 평소 화면(마을 영역) 밖이라, 내보내면 걸어서 화면 밖으로 사라진다.
 */
// 이름이 바뀐 주민: 이 브라우저에 저장된 자리(마을·외곽)를 새 이름으로 이어받는다. 자리를 읽기 전에 돈다.
const RENAMED = { "도서관": "3D 도서관", "플러그인 대장장이": "메타구조대원" };
for (const key of ["pv_pos_v1", "pv_outside_v1"]) {
  try {
    const o = JSON.parse(localStorage.getItem(key) || "{}");
    let hit = false;
    for (const k of Object.keys(o)) {
      const at = k.lastIndexOf("||") + 2, to = RENAMED[k.slice(at)];
      if (!k.startsWith("app||") || !to) continue;
      const n = k.slice(0, at) + to;
      if (!(n in o)) o[n] = o[k];
      delete o[k]; hit = true;
    }
    if (hit) localStorage.setItem(key, JSON.stringify(o));
  } catch (e) {}
}
const OUTSIDE_KEY = "pv_outside_v1";
let outside = loadOutside();     // vk -> {wx, wy} (외곽에 나가 있는 주민)
function loadOutside() {
  try { return new Map(Object.entries(JSON.parse(localStorage.getItem(OUTSIDE_KEY) || "{}"))); }
  catch (e) { return new Map(); }
}
function saveOutside() { storeOutside(); pushLayout(); }
function storeOutside() {
  try { localStorage.setItem(OUTSIDE_KEY, JSON.stringify(Object.fromEntries(outside))); } catch (e) {}
}
// 좌표를 '실제로 화면에 보이는 영역' 안으로 가둔다 — 옛 좌표나 드래그 위치가
// 화면 밖(특히 초광각·세로로 짧은 화면에서 잘려 나간 위/아래 띠)으로 나가지 않게.
// 마을 사각형이 아니라 '보이는 영역'을 기준으로 해야, 안 보이는 곳에 주민이 생기지 않는다.
function clampVisible(x, y) {
  const vr = visibleWorldRect();
  const mx = 70;                              // 좌우 여백(스프라이트 반폭)
  const mTop = H_SPRITE + 14, mBot = 44;      // 머리·이름표가 잘리지 않게
  const feedPad = 0;                          // 일지·대화 창을 열어도 자리 고정(창이 겹쳐 뜸)
  const left = vr.left + mx;
  const right = Math.max(left, vr.right - mx - feedPad);
  const top = vr.top + mTop;
  const bottom = Math.max(top, vr.bottom - mBot);
  return {
    wx: Math.max(left, Math.min(right, x)),
    wy: Math.max(top, Math.min(bottom, y)),
  };
}
// 외곽 네 귀퉁이 동상(배경 전체 가로·세로 %, 두 배경 공통). 외곽 목적지가 동상 몸(x±3.2, top~bottom)에
// 걸리면 동상을 가리므로, 발치 돌바닥에서 조금 떨어진 자리(spot)에 세운다.
const OUTER_STATUES = [
  { x: 13.6, top: 3, bottom: 32, spot: [18.7, 23.5] },    // 왼쪽 위(활)
  { x: 86.4, top: 3, bottom: 32, spot: [81.3, 23.5] },    // 오른쪽 위(도끼)
  { x: 13.6, top: 58, bottom: 93, spot: [18.9, 83.5] },   // 왼쪽 아래(도끼)
  { x: 86.3, top: 58, bottom: 93, spot: [80.9, 83.5] },   // 오른쪽 아래(지팡이)
];
// 주민별로 고르게 흩어진 외곽 목적지(마을 중심에서 방사형으로 바깥으로).
function outsideTarget(v) {
  // 외곽이 집인 주민을 사용자가 끌어다 놓은 자리(out)가 있으면 그곳
  const cp = SCENE || v.unit._home === "outside" ? customPos.get(posKey(v.unit._vk)) : null;
  if (cp && cp.out) return { wx: Math.max(40, Math.min(BGW - 40, cp.wx)), wy: Math.max(90, Math.min(BGH - 20, cp.wy)) };
  const vw = BGW * VILLAGE_FRAC, vh = BGH * VILLAGE_FRAC;
  const cx = VX + vw / 2, cy = VY + vh / 2;
  const ang = (hashInt(v.unit._vk) % 360) * Math.PI / 180;
  if (SCENE) {
    const [px, py] = SCENE.rest[(v.restN == null ? hashInt(v.unit._vk) : v.restN) % SCENE.rest.length];
    return { wx: VX + vw * px / 100, wy: VY + vh * py / 100 };
  }
  const R = Math.max(vw, vh) * 0.74;
  const tx = Math.max(90, Math.min(BGW - 90, cx + Math.cos(ang) * R));
  const ty = Math.max(90, Math.min(BGH - 90, cy + Math.sin(ang) * R));
  const px = tx * 100 / BGW, py = ty * 100 / BGH;
  const st = OUTER_STATUES.find((o) => Math.abs(px - o.x) <= 3.2 && py >= o.top && py <= o.bottom);
  if (st) return { wx: BGW * st.spot[0] / 100, wy: BGH * st.spot[1] / 100 };
  return { wx: tx, wy: ty };
}
/* ---------- 마을 생활(life): 산책·친구 방문·밤잠·잡담 ----------
 * 성격은 서버의 personas.json(/api/life). 산책과 인사는 브라우저가 알아서 하고(AI 호출 없음),
 * 두 주민의 잡담은 서버가 가끔 kind "life" 이벤트로 준다. 진짜 보고와 헷갈리지 않게 늘 💭 를 붙인다.
 * 일하는 중·심부름 중·외곽·순찰·누구 옆에 가 있는 주민은 건드리지 않는다. */
let LIFE = null, lifeNext = 0;
const LIFE_WALKERS = 3, LIFE_SPEED = 90, LIFE_LINE_MS = 3200, LIFE_KEEP = 60;
const lifeOf = (v) => (LIFE && LIFE.on && v && v.unit && LIFE.residents && LIFE.residents[v.unit._base]) || null;
async function pollLife() {
  if (document.hidden) return;
  try { const r = await fetch("/api/life", { cache: "no-store" }); if (r.ok) LIFE = await r.json(); } catch (e) { return; }
  addLifeTalks(LIFE.talks || []);          // 화면을 닫은 사이 나눈 대화도 대화 창에 채운다
  const b = document.getElementById("life-toggle");
  if (!b) return;
  b.hidden = !(LIFE && LIFE.enabled);
  b.textContent = LIFE && LIFE.on ? "💭 생활" : "💤 생활 꺼짐";
  const tales = ((LIFE && LIFE.stories) || []).map((x) => `\n이어지는 이야기: ${x.title}(${x.who.join(", ")}) ${x.step}/${x.total}`).join("");
  b.title = LIFE && LIFE.on ? `산책·잡담 켜짐 (오늘 잡담 ${LIFE.today}/${LIFE.daily}번) — 눌러서 끄기${tales}` : "눌러서 켜기";
}
async function toggleLife() {
  if (!LIFE) return;
  try {
    const r = await fetch("/api/life", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on: !LIFE.on }) });
    if (!r.ok) return;
    LIFE.on = !LIFE.on;
  } catch (e) { return; }
  if (!LIFE.on) for (const v of residents.values()) goHome(v);
  pollLife();
}
function lifeAsleep(v) {
  const p = lifeOf(v), s = p && p.sleep;
  if (!s || s[0] === s[1]) return false;
  const h = new Date().getHours();
  return s[0] < s[1] ? h >= s[0] && h < s[1] : h >= s[0] || h < s[1];
}
// 친밀도 탭: 하트 다섯 개와 사이, 마지막 기억 한 줄
function bondsHtml(list) {
  if (!Array.isArray(list) || !list.length) return "";
  return `<div class="bonds"><b>💞 친밀도</b>${list.map((b) => {
    const n = Math.max(0, Math.min(5, Math.round(b.score / 20)));
    return `<div class="bond" title="${b.score}점 · 대화 ${b.talks}번"><span class="hearts">${"♥".repeat(n)}<i>${"♥".repeat(5 - n)}</i></span> <span class="bn">${esc(b.name)}</span> <small>${esc(b.stage)}</small>${b.memo ? `<div class="memo">“${esc(b.memo)}”</div>` : ""}</div>`;
  }).join("")}</div>`;
}
// 집에서 쉬고 있어 불러내도 되는 주민인가
function lifeFree(v) {
  const u = v.unit, g = u && u._goto;
  return !!lifeOf(v) && !u._patrol && !v.life && !v.courier && !v.moveAnim && !v.mailrun && !v.cronActive && !isOutside(v)
    && u._state !== "down" && u._state !== "busy" && u._state !== "hot" && !u._live && !(g && g.to) && !(drag && drag.v === v);
}
function lifeTick() {
  const now = performance.now();
  if (document.hidden || !LIFE || !LIFE.on || now < lifeNext) return;
  lifeNext = now + 9000 + Math.random() * 14000;
  const all = Array.from(residents.values());
  if (all.filter((v) => v.life).length >= LIFE_WALKERS) return;
  const pool = all.filter((v) => lifeFree(v) && !lifeAsleep(v)).flatMap((v) => Array(Math.max(0, lifeOf(v).roam | 0)).fill(v));
  if (!pool.length) return;
  const v = pool[Math.floor(Math.random() * pool.length)], p = lifeOf(v);
  const near = (p.bonds || []).flatMap((b) => Array(1 + Math.floor(b.score / 20)).fill(b.name));    // 가까울수록 자주 찾아간다
  const pals = (near.length ? near : [...(p.friends || []), ...(p.rivals || [])]).map((n) => residents.get(vkByName(n)))
    .filter((t) => t && t !== v && !t.life && !t.courier && !t.moveAnim && !t.unit._patrol && !isOutside(t) && t.unit._state !== "down");
  if (pals.length && Math.random() < 0.45) return lifeVisit(v, pals[Math.floor(Math.random() * pals.length)], null);
  const keys = Object.keys(PATROL_NODES).map((k) => patrolNode(k)).filter((q) => {   // 너무 멀지 않은 길목까지
    const d = Math.hypot(q.x - v.wx, q.y - v.wy);
    return d > 90 && d < BGW * VILLAGE_FRAC * (SCENE && SCENE.villages ? 0.2 : 0.4);
  });
  if (!keys.length) return;
  const q = keys[Math.floor(Math.random() * keys.length)];
  v.life = { tx: q.x, ty: q.y, start: now, stay: 2500 + Math.random() * 5000, say: Math.random() < 0.5 ? pick(p.lines || [], Math.floor(now)) : "" };
}
// t 에게 걸어가 말을 나누고 돌아온다. lines 가 없으면 각자 준비된 인사 한마디씩. third 는 함께 이야기하는 세 번째 주민(있으면 반대쪽에 와서 선다).
function lifeVisit(v, t, lines, third) {
  const now = performance.now();
  const hi = (x) => pick((lifeOf(x) || {}).lines || [], Math.floor(now + Math.random() * 1000)) || "안녕하세요!";
  const talk = lines || [{ who: v.unit._base, say: hi(v) }, { who: t.unit._base, say: hi(t) }];
  if (t.life) goHome(t);
  const side = t.wx >= v.wx ? -1 : 1;
  v.life = { tx: t.wx + side * 64, ty: t.wy, toVk: t.unit._vk, start: now, stay: talk.length * LIFE_LINE_MS + 400, talk, said: 0 };
  if (third && third !== v && third !== t && lifeFree(third)) {
    const x = t.wx - side * 64, ms = (o, tx) => walkMs(roadPath(o.wx, o.wy, tx, t.wy), LIFE_SPEED);
    const wait = Math.max(0, ms(v, v.life.tx) - ms(third, x));       // 먼저 온 쪽은 상대가 올 때까지 서서 기다린다
    third.life = { tx: x, ty: t.wy, toVk: t.unit._vk, start: now, stay: v.life.stay + wait, say: "", join: true };
  }
}
function lifePos(v, now) {
  const c = v.life;
  if (!c.go) { c.go = roadPath(v.wx, v.wy, c.tx, c.ty); c.goMs = walkMs(c.go, LIFE_SPEED); }
  const e = now - c.start;
  if (e < c.goMs) return { ...pathAt(c.go, smooth(e / c.goMs)), moving: true, talking: false };
  const s = e - c.goMs;
  if (s < c.stay) {
    const t = c.toVk && residents.get(c.toVk);
    if (c.talk) {
      const i = Math.floor(s / LIFE_LINE_MS);
      if (i < c.talk.length && i >= c.said) {
        c.said = i + 1;
        const l = c.talk[i], vk = l.who === v.unit._base ? v.unit._vk : t && l.who === t.unit._base ? c.toVk : vkByName(l.who);
        if (vk && residents.has(vk)) setBubble(vk, { emoji: "💭", text: l.say, dur: LIFE_LINE_MS + 300 });
      }
    } else if (c.say) { setBubble(v.unit._vk, { emoji: "💭", text: c.say, dur: 3000 }); c.say = ""; }
    return { wx: c.tx, wy: c.ty, moving: false, talking: !!c.talk || !!c.join, dir: t ? Math.sign(t.wx - c.tx) : 0 };
  }
  if (!c.back) { c.back = roadPath(c.tx, c.ty, v.wx, v.wy); c.backMs = walkMs(c.back, LIFE_SPEED); }
  const b = s - c.stay;
  if (b < c.backMs) return { ...pathAt(c.back, smooth(b / c.backMs)), moving: true, talking: false };
  v.life = null;
  return { wx: v.wx, wy: v.wy, moving: false, talking: false, dir: 0 };
}
// 산책을 그만두고 제자리로(할 일이 생겼을 때). 돌아오는 데 걸리는 ms
function goHome(v, speed) {
  if (!v.life) return 0;
  v.life = null;
  startMove(v, { wx: v.wx, wy: v.wy }, speed || ERRAND_SPEED);
  return v.moveAnim.dur;
}
// 걸어서 이동하는 애니메이션 시작: 렌더는 moveAnim 으로 보간하고, 논리 위치는 즉시 목표로.
// 지금 화면에 서 있는 자리(v.at)에서 출발한다(자리 계산이 논리 위치를 먼저 바꿔 두어도 순간 이동하지 않게).
function startMove(v, to, speed) {
  v.life = null;
  const from = v.at || v, path = roadPath(from.wx, from.wy, to.wx, to.wy);
  v.moveAnim = { path, start: performance.now(), dur: walkMs(path, speed) };
  v.wx = to.wx; v.wy = to.wy;
}
// 주민이 평소 서 있을 '집' 좌표(사용자 지정 위치가 있으면 그것을 마을 안으로 가둔 값, 없으면 슬롯).
function homePos(v) {
  const cp = customPos.get(posKey(v.unit._vk));
  if (cp && !cp.out) return clampVisible(cp.wx, cp.wy);
  const i = v.slot || 0;
  const slot = SLOTS.length ? SLOTS[i % SLOTS.length] : { x: BGW / 2, y: BGH / 2 };
  const ring = Math.floor(i / Math.max(1, SLOTS.length));
  return { wx: slot.x + (ring ? ring * 46 * ((i % 2) ? 1 : -1) : 0),
           wy: slot.y + (ring ? ring * 10 : 0) };
}
// 현재 렌더 위치/상태: 이동 애니메이션 중이면 보간(걷는 모습), 아니면 심부름 위치.
function residentPos(v, now) {
  if (v.unit && v.unit._patrol && v.unit._state !== "down") {
    const last = v.patrolT || now; v.patrolT = now;
    const dt = Math.min(0.25, Math.max(0, (now - last) / 1000));
    const sp = patrolSpeed(v.unit.cpu_percent || 0);
    const p = patrolAdvance(v, sp * dt);
    v.wx = p.wx; v.wy = p.wy;
    return { wx: p.wx, wy: p.wy, moving: sp > 0, talking: false, dir: p.dir };
  }
  if (v.life && (v.courier || v.mailrun)) {      // 산책 중에 일이 생기면 제자리로 뛰어와서 시작한다
    const at = now + goHome(v);
    if (v.courier) v.courier.start = Math.max(v.courier.start, at);
    if (v.mailrun) v.mailrun.start = Math.max(v.mailrun.start, at);
  }
  const m = v.moveAnim;
  if (m) {
    const p = (now - m.start) / m.dur;
    if (p < 1) {
      return { ...pathAt(m.path, smooth(p)), moving: true, talking: false };
    }
    v.moveAnim = null;
  }
  if (v.life) return lifePos(v, now);
  if (v.mailrun) { const mp = courierToMailbox(v, now); if (mp) return mp; }
  return courierPos(v, now);
}
// 비서가 우체통까지 걸어가 편지를 확인하고(→ 대화창에 올림) 돌아오는 심부름.
const MAILRUN = { go: 950, check: 1200, back: 950 };
function courierToMailbox(v, now) {
  const c = v.mailrun;
  if (!c) return null;
  const hx = v.wx, hy = v.wy;
  const MAILBOX = mailboxWorld(), u = BGW * VILLAGE_FRAC / 1672;   // u: 예전 1672폭 기준 픽셀 단위
  const side = (MAILBOX.x >= hx) ? -1 : 1;
  const tx = MAILBOX.x + side * 58 * u, ty = MAILBOX.y + 22 * u;   // 우체통 바로 옆
  const e = now - c.start;
  if (!c.go) { c.go = roadPath(hx, hy, tx, ty); c.goMs = Math.max(MAILRUN.go, walkMs(c.go, ERRAND_SPEED)); }
  if (e < c.goMs) return { ...pathAt(c.go, smooth(e / c.goMs)), moving: true, talking: false };
  if (e < c.goMs + MAILRUN.check) {
    if (!c.checked) {                 // 도착: 편지 확인 → 대화창에 올린다
      c.checked = true;
      setBubble(v.unit._vk, { emoji: "📬", text: "편지 왔네, 확인할게요", dur: MAILRUN.check });
      flushMailPending();
    }
    return { wx: tx, wy: ty, moving: false, talking: true, dir: Math.sign(MAILBOX.x - tx) };
  }
  if (!c.back) { c.back = roadPath(tx, ty, hx, hy); c.backMs = Math.max(MAILRUN.back, walkMs(c.back, ERRAND_SPEED)); }
  const b = e - c.goMs - MAILRUN.check;
  if (b < c.backMs) return { ...pathAt(c.back, smooth(b / c.backMs)), moving: true, talking: false };
  v.mailrun = null;
  return { wx: hx, wy: hy, moving: false, talking: false, dir: 0 };
}
function sendOutside(v) {
  if (!v || !v.unit) return;
  v.courier = null;                       // 심부름 중이면 취소하고 밖으로
  outside.set(v.unit._vk, { wx: 0, wy: 0 });
  if (SCENE) assignRest();
  const to = outsideTarget(v);
  // 자리표가 있는 배경의 좌표는 다른 배경에 맞지 않으므로 0,0(자리는 배경이 정함)으로 남긴다
  if (!SCENE) outside.set(v.unit._vk, { wx: to.wx, wy: to.wy });
  saveOutside();
  startMove(v, to, ERRAND_SPEED);                  // 천천히 걸어 나감
  updateOutsidePill();
}
function callBack(v) {
  if (!v || !v.unit) return;
  outside.delete(v.unit._vk); saveOutside();
  startMove(v, homePos(v), ERRAND_SPEED);          // 걸어서 마을로 복귀
  updateOutsidePill();
}
function callBackAll() {
  for (const v of residents.values()) if (v.unit && outside.has(v.unit._vk)) callBack(v);
}
// 외곽에 있는가? apps.json 주민이 아니면(=host top 프로세스로 자동 생성된 주민) 항상 외곽에서만
// 지낸다. apps.json 주민은 사용자가 수동으로 내보냈을 때(outside 에 등록)만 외곽으로 친다.
function isOutside(v) {
  if (v && v.unit && v.unit._patrol) return true;
  if (v && v.unit && v.unit._home === "outside" && !v.cronActive) return true;
  return !!(v && v.unit && (!v.unit._app || outside.has(v.unit._vk)));
}

/* ---------- status.goto: 소스에 따라 다른 주민에게 이동/방문 ----------
 * 서버가 앱의 현재 상태에서 뽑아 준 goto={to:대상이름, mode} 에 따라:
 *   beside — 대상 주민 옆으로 걸어가 그 자리에 선다(재생 소스가 PLEX면 PLEX 옆 등).
 *   visit  — 대상 주민에게 걸어가 잠깐 대화하고 돌아온다(심부름 연출 재사용, 반복).
 * 대상은 '주민 이름'으로만 지정되고(민감 정보 아님), 소스 값 자체는 받지 않는다.
 */
// 대상 주민 옆에 설 좌표(여럿이 겹치지 않게 vk 로 좌/우·상하 살짝 분산).
function besidePos(tv, v) {
  const h = hashInt(v.unit._vk);
  const dx = ((h % 2) ? 1 : -1) * 74;
  const dy = (((h >> 2) % 3) - 1) * 14;
  return clampVisible(tv.wx + dx, tv.wy + dy);
}
// goto 대상 주민의 vk(이름→vk). 자기 자신이거나 못 찾으면 null.
function gotoTargetVk(v) {
  const g = v.unit && v.unit._app && v.unit._goto;
  if (!g || !g.to) return null;
  const tvk = vkByName(g.to);
  return (tvk && tvk !== v.unit._vk) ? tvk : null;
}
// beside 모드 주민을 대상 옆으로 배치(대상이 바뀌면 걸어서 이동), 대상이 없어지면 집으로 복귀.
function applyGotoBeside() {
  for (const v of residents.values()) {
    const g = v.unit && v.unit._app && v.unit._goto;
    if (g && g.mode === "beside") {
      const tvk = gotoTargetVk(v);
      const tv = tvk && residents.get(tvk);
      if (tv && !isOutside(tv)) {
        const to = besidePos(tv, v);
        const key = tvk + "|" + Math.round(to.wx) + "|" + Math.round(to.wy);
        if (v._besideKey !== key) { v._besideKey = key; startMove(v, to, 220); }
        else { v.wx = to.wx; v.wy = to.wy; }
        continue;
      }
    }
    if (v._besideKey) { v._besideKey = null; startMove(v, homePos(v), ERRAND_SPEED); }  // 대상 사라짐 → 귀가
  }
}
// visit 모드 주민을 대상에게 보내 잠깐 대화시키고 돌려보낸다(심부름 연출 재사용, 쉬면 또 간다).
function applyGotoVisit() {
  const now = performance.now();
  for (const v of residents.values()) {
    const g = v.unit && v.unit._app && v.unit._goto;
    if (!g || g.mode !== "visit") continue;
    if (v.courier) continue;                              // 이미 방문(심부름) 중
    if (v._visitCool && now < v._visitCool) continue;     // 직후 재발사 방지
    const tvk = gotoTargetVk(v);
    const tv = tvk && residents.get(tvk);
    if (!tv || isOutside(tv)) continue;
    fireTransfer(v.unit._vk, tvk, "💬", "", "");
    v._visitCool = now + 1500;
  }
}

function headPoint(v) {
  // 캐릭터 머리 위 지점(화면 좌표). 심부름 중이면 현재 위치 기준.
  const ep = v._ep || { wx: v.wx, wy: v.wy };
  return { x: sx(ep.wx), y: sy(ep.wy) - H_SPRITE * SCALE * charScale(v.unit && v.unit._char) * 0.92 };
}

/* 새 화면이 배포되면 스스로 새로고침한다. 주민 창을 열어 두었거나 글을 쓰거나 주민을 옮기는 중이면 끝날 때까지 기다리고,
 * 보던 자리(확대·위치)는 새로고침 뒤에 되살린다. 대화 창·일지와 그 열림 상태는 이미 브라우저에 저장돼 있다. */
const VIEW_KEY = "pv_reload_view_v1";
let webVersion = "", webTouched = 0;
["pointerdown", "wheel", "keydown", "touchmove"].forEach((n) => window.addEventListener(n, () => { webTouched = Date.now(); }, { passive: true }));
function checkWebVersion(ver) {
  if (!ver) return;
  if (!webVersion) { webVersion = ver; return; }
  if (ver === webVersion || !panel.hidden || drag || Date.now() - webTouched < 10000) return;
  const el = document.activeElement;
  if (el && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && el.value) return;
  try { sessionStorage.setItem(VIEW_KEY, JSON.stringify([ZOOM, CAMX, CAMY])); } catch (e) {}
  location.reload();
}
function restoreView() {
  try {
    const s = JSON.parse(sessionStorage.getItem(VIEW_KEY) || "null");
    sessionStorage.removeItem(VIEW_KEY);
    if (Array.isArray(s) && s[0] > 0) { [ZOOM, CAMX, CAMY] = s; applyView(); }
  } catch (e) {}
}
async function pollEvents() {
  let j = null;
  try { j = await (await fetch("/api/events", { cache: "no-store" })).json(); } catch (e) { return; }
  checkWebVersion(j && j.web);
  const evs = (j && j.events) || [];
  if (!eventsPrimed) { for (const e of evs) seenEventIds.add(e.id); eventsPrimed = true; return; }
  for (const e of evs) {
    if (!e.id || seenEventIds.has(e.id)) continue;
    seenEventIds.add(e.id);
    const fromVk = vkByName(e.from), toVk = vkByName(e.to);
    const icon = e.icon || "📨";
    if (e.kind === "cron_start" || e.kind === "cron_done" || e.kind === "gas_report") {
      if (fromVk) (e.kind === "cron_start" ? cronStart : (e.kind === "gas_report" ? gasReport : cronDone))(fromVk, e);
      else if (e.kind === "gas_report" && secretaryVk()) {   // G.A.S통신 주민이 없으면 비서가 직접 알린다
        setBubble(secretaryVk(), { emoji: "📡", text: e.say || "새 통신이 왔어요!", dur: 3200 });
      }
      if (e.kind === "cron_done" || e.kind === "gas_report") {
        if (!reportSeen.has(e.id)) {             // 지난 보고 채우기가 먼저 올렸으면 건너뜀
          markReportSeen(e.id);
          pushChat(e.from, e.to || secretaryName(), reportText(e), reportReply(e));      // 지휘 체계가 있으면 to 는 상관(서버 관리자)
        }
        pushEvent(fromVk, icon, e.from || "", e.kind === "gas_report" ? "gas" : "cron", esc(e.say || (e.kind === "gas_report" ? "통신 접수" : "작업 완료")));
      }
      continue;
    }
    // 비서 자신의 운영 알림(secretary.py: 응답 없음·복구·원고 대기열·하루 요약): 비서 머리 위 말풍선 + 대화 창.
    if (e.kind === "ops_note") {
      const sv = secretaryVk();
      if (sv) setBubble(sv, { emoji: icon, text: (e.say || "").split("\n")[0].slice(0, 60), dur: 4200 });
      if (!reportSeen.has(e.id)) { markReportSeen(e.id); pushChat(secretaryName(), "", reportText(e), ""); }
      pushEvent(sv, icon, secretaryName(), "ops", esc((e.say || "").split("\n")[0]));
      continue;
    }
    // 주민끼리의 잡담: 걸어가서 주고받고, 대화 창에는 💭 를 붙여 조용히(배지 없이) 남긴다.
    if (e.kind === "life") {
      const a = fromVk && residents.get(fromVk), t = toVk && residents.get(toVk), lines = Array.isArray(e.lines) ? e.lines : [];
      const c = e.third && residents.get(vkByName(e.third));
      if (!LIFE || !LIFE.on || !lines.length) continue;
      if (a && t && lifeFree(a) && !isOutside(t) && !t.unit._patrol) lifeVisit(a, t, lines, c);
      else if (a && t && lifeFree(t) && !isOutside(a) && !a.unit._patrol) lifeVisit(t, a, lines, c);
      else lines.forEach((l, i) => setTimeout(() => {      // 순찰·일하는 중이면 걸어가지 않고 제자리에서 주고받는다
        const vk = vkByName(l.who); if (vk && residents.has(vk) && LIFE && LIFE.on) setBubble(vk, { emoji: "💭", text: l.say, dur: LIFE_LINE_MS + 300 });
      }, i * LIFE_LINE_MS));
      addLifeTalks([{ ts: Date.now() / 1000, a: e.from, b: e.to, c: e.third, lines, news: e.news, source: e.source, link: e.link, bond: e.bond, story: e.story }]);
      continue;
    }
    // 편지(mail)는 비서가 우체통까지 '걸어가' 확인하는 연출을 쓰므로, 날아가는 토큰은 생략한다.
    if (toVk && e.kind !== "mail") fireTransfer(fromVk, toVk, icon, e.say || "", e.reply || "");
    // 캐릭터 대화(비서 중계 등)는 '마을 일지'가 아니라 전용 '대화 창'에만 쌓는다.
    // 말풍선(fireTransfer)으로 잠깐 떠올랐다 사라져도, 대화 창에 기록이 남는다.
    if (e.kind === "ask") {
      pushChat(e.from, e.to, e.say || "", e.reply || "");
      continue;
    }
    // 주민이 방금 한 일을 스스로 말함(상태 변화 감지): 머리 위 말풍선 + 대화 창에 기록.
    if (e.kind === "narrate") {
      if (fromVk) setBubble(fromVk, { emoji: icon, text: e.say || "", dur: COURIER_TALK + 1200 });
      pushChat(e.from, "", e.say || "", "", true);
      continue;
    }
    // 지휘 체계로 전하는 말(chain.py): 위 fireTransfer 로 주고받는 모습만 보이고 마을 일지에 한 줄. 대화 창에는 처음 보고와 비서의 알림만 남긴다.
    if (e.kind === "relay") {
      pushEvent(toVk || fromVk, icon, `${e.from} → ${e.to}`, "", esc((e.say || "").split("\n")[0]));
      continue;
    }
    // 외부에서 온 편지: 우체통에 이펙트 → 비서가 걸어가 확인 → 대화 창에 올린다.
    if (e.kind === "mail") {
      mailboxPing(e);                                              // 우체통 이펙트 + 토스트
      _mailPending.push({ from: e.from, to: e.to, q: e.say || "", a: e.reply || "" });
      dispatchSecretaryToMailbox();                               // 비서를 우체통으로 보냄(없으면 바로 올림)
      continue;
    }
    const nm = e.to || e.from || "";
    const msg = e.from && e.to ? `${esc(e.from)} → ${esc(e.to)} ${esc(e.kind || "")}`.trim()
                               : `${esc(e.kind || "데이터")}`;
    if (nm) pushEvent(toVk || fromVk, icon, nm, "", msg);
  }
  if (seenEventIds.size > 800) seenEventIds = new Set(evs.map((x) => x.id));
}

/* ---------- 크론 보고를 대화 창에 남기기 ----------
 * 이벤트는 서버에 2분만 머물러, 화면을 안 보고 있을 때 들어온 보고는 사라졌다.
 * 서버가 보고(cron_done)를 따로 7일 보관하므로(/api/reports), 처음 열 때와 주기적으로
 * 받아서 아직 못 본 것을 대화 창에 시간순으로 채워 넣는다(본 것은 id 로 기억).
 */
const REPORT_SEEN_KEY = "pv_report_seen_v1";
// 비서의 대답: 실패(⚠️)면 확인이 필요하다고, 성공이면 수고 인사.
function reportReply(e) {
  if (e.reply) return e.reply;
  if (e.kind === "ops_note") return "";
  if (e.kind === "gas_report") return "접수했어요, 확인해 둘게요!";
  return (e.icon === "⚠️") ? "앗, 실패했군요. 확인이 필요하다고 적어 둘게요!" : "수고했어요, 기록해 둘게요!";
}
let reportSeen = new Set(JSON.parse(localStorage.getItem(REPORT_SEEN_KEY) || "[]"));
function markReportSeen(id) {
  if (!id || reportSeen.has(id)) return;
  reportSeen.add(id);
  const arr = Array.from(reportSeen).slice(-600);
  reportSeen = new Set(arr);
  try { localStorage.setItem(REPORT_SEEN_KEY, JSON.stringify(arr)); } catch (e) {}
}
function secretaryName() {
  const sv = secretaryVk();
  return (sv && residents.get(sv)) ? residents.get(sv).unit._base : "비서";
}
// "무슨 일을 하는 주민인지" + 결과(래퍼가 보낸 문장: 호스트·성공/실패·걸린 시간·마지막 출력).
function reportText(e) {
  if (e.kind === "ops_note") return e.say || "";
  if (e.kind === "gas_report") return (e.icon ? e.icon + " " : "") + (e.source ? `[${e.source}] ` : "") + (e.say || "") + (e.link ? "\n" + e.link : "");
  if (e.reply) return (e.icon ? e.icon + " " : "") + e.say;     // 직접 쓴 보고(VILLAGE_SAY): 설명을 덧붙이지 않는다
  const vk = vkByName(e.from);
  const desc = (vk && residents.get(vk) && residents.get(vk).unit._desc) || "";
  return (e.icon ? e.icon + " " : "") + (desc ? `[${desc}] ` : "") + (e.say || "작업 끝났어요");
}
// 주민끼리의 잡담을 대화 창에 💭 로 조용히(배지 없이) 남긴다. 이미 있는 것은 건너뛴다.
function addLifeTalks(talks) {
  let n = 0;
  for (const k of talks) {
    const lines = Array.isArray(k.lines) ? k.lines : []; if (!lines.length) continue;
    const id = `life:${k.a}:${lines[0].say}`;
    if (reportSeen.has(id)) continue;
    markReportSeen(id);
    const q = (k.story ? k.story + "\n" : "") + lines.map((l) => `💭 ${l.who}: ${l.say}`).join("\n");
    if (cfeed.some((c) => (c.q || "").startsWith(q))) continue;
    cfeed.push({ t: Math.round(k.ts * 1000), from: k.a, to: k.c ? `${k.b} · ${k.c}` : k.b, a: "", life: true,
                 q: q + (k.news ? `\n📰 ${k.news}${k.source ? ` (${k.source})` : ""}${k.link ? "\n" + k.link : ""}` : "") + (k.bond ? `\n💞 ${k.bond}` : "") });
    n++;
  }
  if (!n) return;
  cfeed.sort((a, b) => a.t - b.t);
  const old = cfeed.filter((c) => c.life).slice(0, -LIFE_KEEP);      // 잡담이 진짜 보고를 밀어내지 않게
  if (old.length) cfeed = cfeed.filter((c) => !old.includes(c));
  if (cfeed.length > CFEED_MAX) cfeed = cfeed.slice(-CFEED_MAX);
  saveCFeed(); renderCFeedAll(); updateCFCount();
}
async function pollReports() {
  let j = null;
  try { j = await (await fetch("/api/reports", { cache: "no-store" })).json(); } catch (e) { return; }
  const list = ((j && j.reports) || []).filter((r) => r.id && !reportSeen.has(r.id))
    .sort((a, b) => a.ts - b.ts).slice(-60);
  if (!list.length) return;
  for (const r of list) {
    markReportSeen(r.id);
    cfeed.push({ t: Math.round(r.ts * 1000), from: (r.from || "").trim(), to: r.kind === "ops_note" ? "" : secretaryName(),
                 q: reportText(r), a: reportReply(r) });
  }
  cfeed.sort((a, b) => a.t - b.t);
  if (cfeed.length > CFEED_MAX) cfeed = cfeed.slice(-CFEED_MAX);
  saveCFeed();
  renderCFeedAll();
  updateCFCount();
  if (!cfeedOpen) { cfeedUnread += list.length; updateCFBadge(); }   // 지난 보고는 배지로만 알림
}

/* ---------- 마을 일지(활동 피드) + 말풍선 ---------- */
const FEED_KEY = "pv_feed_v1", FEED_OPEN_KEY = "pv_feed_open", FEED_MAX = 200, BUBBLE_MS = 3400;
let feed = loadFeed();          // 오래된→최신 순
let prevAct = new Map();        // vk -> {cls, ...}
let primed = false;
const bubbles = new Map();      // vk -> {emoji, text, born, dur}  (performance.now 기준)
function setBubble(vk, opt) {
  if (!vk) return;
  bubbles.set(vk, { emoji: opt.emoji || "", text: opt.text || "",
                    born: performance.now(), dur: opt.dur || BUBBLE_MS });
}
let feedUnread = 0, feedOpen = false;

const feedEl = () => document.getElementById("feed");
const feedListEl = () => document.getElementById("feed-list");
const feedEmptyEl = () => document.getElementById("feed-empty");

/* ---------- 대화 창(주민 간 대화 전용, 일지와 분리) ---------- */
const CFEED_KEY = "pv_chat_v1", CFEED_OPEN_KEY = "pv_chat_open", CFEED_MAX = 200;
let cfeed = loadCFeed();        // 오래된→최신 순  [{t, from, to, q, a}]
let cfeedUnread = 0, cfeedOpen = false;
const cfeedListEl = () => document.getElementById("chatfeed-list");
const cfeedEmptyEl = () => document.getElementById("chatfeed-empty");
function loadCFeed() {
  try { const a = JSON.parse(localStorage.getItem(CFEED_KEY) || "[]"); return Array.isArray(a) ? a.slice(-CFEED_MAX) : []; }
  catch (e) { return []; }
}
function saveCFeed() { try { localStorage.setItem(CFEED_KEY, JSON.stringify(cfeed.slice(-CFEED_MAX))); } catch (e) {} }
function cfRowHtml(ev) {
  const head = `<div class="ce-head">`
    + `<span class="ce-from">${esc(ev.from || "주민")}</span>`
    + (ev.to ? `<span class="ce-arrow">→</span><span class="ce-to">${esc(ev.to)}</span>` : "")
    + `<span class="ce-time">${fmtWhen(ev.t)}</span></div>`;
  const q = ev.q ? `<div class="ce-q">${linkify(ev.q)}</div>` : "";
  const a = ev.a ? `<div class="ce-a">${linkify(ev.a)}</div>` : "";
  return head + q + a;
}
function appendCFRow(ev, live) {
  const list = cfeedListEl(); if (!list) return;
  const em = cfeedEmptyEl(); if (em) em.hidden = true;
  const near = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
  const el = document.createElement("div"); el.className = "ce"; el.innerHTML = cfRowHtml(ev);
  list.appendChild(el);
  while (list.children.length > CFEED_MAX) list.removeChild(list.firstChild);
  if (live && (near || cfeedOpen)) list.scrollTop = list.scrollHeight;
}
function renderCFeedAll() {
  const list = cfeedListEl(); if (!list) return;
  list.innerHTML = "";
  for (const ev of cfeed) { const el = document.createElement("div"); el.className = "ce"; el.innerHTML = cfRowHtml(ev); list.appendChild(el); }
  const em = cfeedEmptyEl(); if (em) em.hidden = cfeed.length > 0;
  list.scrollTop = list.scrollHeight;
  updateCFCount();
}
function updateCFCount() { const c = document.getElementById("chatfeed-count"); if (c) c.textContent = cfeed.length; }
function updateCFBadge() {
  const b = document.getElementById("chat-badge"); if (!b) return;
  if (cfeedOpen || cfeedUnread <= 0) { b.hidden = true; }
  else { b.hidden = false; b.textContent = cfeedUnread > 99 ? "99+" : String(cfeedUnread); }
}
// 주민 간 대화(ask) 한 건을 대화 창에 쌓는다. 새 대화가 오면 창을 자동으로 띄운다.
// quiet=true 면(내가 주민 창에서 직접 말을 거는 경우 등) 창을 자동으로 띄우지 않고 배지만 올린다.
function pushChat(from, to, q, a, quiet) {
  const ev = { t: Date.now(), from: (from || "").trim(), to: (to || "").trim(), q: (q || "").trim(), a: (a || "").trim() };
  if (!ev.q && !ev.a) return;
  cfeed.push(ev); if (cfeed.length > CFEED_MAX) cfeed = cfeed.slice(-CFEED_MAX);
  saveCFeed();
  appendCFRow(ev, true);
  updateCFCount();
  if (cfeedOpen) return;                              // 이미 대화 창을 보는 중(실시간으로 추가됨)
  if (quiet || feedOpen) { cfeedUnread++; updateCFBadge(); }  // 조용히/일지 보는 중엔 배지만
  else openChatFeed();                               // 아무 창도 없으면 대화 창을 자동으로 띄운다
}
// cid 로 주민 표시 이름을 찾는다(없으면 '주민').
function residentName(cid) {
  try { const v = residents.get(vkByCid(cid)); if (v && v.unit && v.unit._name) return v.unit._name; } catch (e) {}
  return "주민";
}
function openChatFeed() {
  if (feedOpen) closeFeed();   // 일지와 상호 배타(둘 다 오른쪽 도킹)
  cfeedOpen = true;
  const el = document.getElementById("chatfeed"); if (el) el.hidden = false;
  const tog = document.getElementById("chat-toggle"); if (tog) tog.setAttribute("aria-pressed", "true");
  cfeedUnread = 0; updateCFBadge();
  const l = cfeedListEl(); if (l) l.scrollTop = l.scrollHeight;
  try { localStorage.setItem(CFEED_OPEN_KEY, "1"); } catch (e) {}
  relayout();
  repositionOpenPanel();
}
function closeChatFeed() {
  cfeedOpen = false;
  const el = document.getElementById("chatfeed"); if (el) el.hidden = true;
  const tog = document.getElementById("chat-toggle"); if (tog) tog.setAttribute("aria-pressed", "false");
  try { localStorage.setItem(CFEED_OPEN_KEY, "0"); } catch (e) {}
  relayout();
  repositionOpenPanel();
}
function wireChatFeed() {
  document.getElementById("chat-toggle").addEventListener("click", () => cfeedOpen ? closeChatFeed() : openChatFeed());
  document.getElementById("chatfeed-close").addEventListener("click", closeChatFeed);
  document.getElementById("chatfeed-clear").addEventListener("click", () => { cfeed = []; saveCFeed(); renderCFeedAll(); });
  renderCFeedAll();
  if (localStorage.getItem(CFEED_OPEN_KEY) === "1") openChatFeed();
}

/* ---------- 마을 자율 운영자 상태(한눈 배지) ---------- */
// 단계 창을 [X] 로 닫았는지(이 기기에만 기억). 닫혀 있으면 위쪽 단계 배지를 눌러 다시 연다.
const OPS_CLOSED_KEY = "pv-ops-card-closed";
let opsCardClosed = false, lastOps = null;
try { opsCardClosed = localStorage.getItem(OPS_CLOSED_KEY) === "1"; } catch (e) {}
function setOpsCardClosed(v) {
  opsCardClosed = v;
  try { localStorage.setItem(OPS_CLOSED_KEY, v ? "1" : "0"); } catch (e) {}
  renderOps(lastOps);
}
const OPS_ICON = { throttle: "🐢", unthrottle: "✅", stop: "⛔", start: "▶️", watch: "👀" };
const OPS_STAGE_NAMES = { 0: "평시", 1: "경계", 2: "방역 정지", 3: "방어", 4: "짐꾼 늦춤", 5: "짐꾼 최소" };
function renderOps(d) {
  lastOps = d;
  const pill = document.getElementById("ops-pill");
  const ro = document.getElementById("ro-badge");
  if (!pill) return;
  if (!d || !d.enabled) { pill.hidden = true; }
  else {
    pill.hidden = false;
    const stage = d.stage || "평온";
    const icon = OPS_ICON[d.action] || "⚙️";
    const stageIcon = stage === "경보" ? "🔴" : stage === "주의" ? "🟡" : "🟢";
    const hasStage = d.stage_to != null;
    pill.textContent = `${stageIcon} ${stage}`
      + (hasStage ? ` · ${icon}${d.stage_to}단계` : (d.say ? ` · ${icon}` : ""));
    const lines = [];
    if (d.host_percent != null) lines.push(`호스트 CPU ${d.host_percent}%`);
    if (hasStage) lines.push(`결정 단계: ${d.stage_to} (${OPS_STAGE_NAMES[d.stage_to] || "?"})`);
    lines.push(d.say ? `${d.by || "운영"}: ${d.say}` : "아직 결정된 지시가 없어요");
    if (d.reason) lines.push(`근거: ${d.reason}`);
    if (d.executed && d.executed.verb) {
      const ex = d.executed.ok === true ? "실행함" : d.executed.ok === null ? "읽기전용(표시만)" : "실행실패";
      lines.push(`조치: ${d.executed.verb} — ${ex}`);
    }
    pill.title = lines.join("\n");
    pill.className = "pill ops-pill" + (stage === "경보" ? " ops-hot" : stage === "주의" ? " ops-warn" : "");
  }
  // 우측 상단 상시 카드 — "지금 어떻게 낮추는 중인지"를 항상 보여 준다(운영 켜졌을 때).
  const card = document.getElementById("ops-card");
  if (card) {
    if (!d || !d.enabled || opsCardClosed) { card.hidden = true; }
    else {
      card.hidden = false;
      const stage = d.stage || "평온";
      const icon = OPS_ICON[d.action] || "⚙️";
      const stageIcon = stage === "경보" ? "🔴" : stage === "주의" ? "🟡" : "🟢";
      // 헤더와 같은 실시간 호스트 CPU 를 쓴다(directive 의 host_percent 는 마지막 점검
      // 시점 값이라 헤더와 어긋나 보일 수 있으므로, 최신 top 스냅샷을 우선).
      const liveCpu = (LAST_TOP && LAST_TOP.host_percent != null) ? LAST_TOP.host_percent : d.host_percent;
      const sEl = document.getElementById("oc-stage");
      if (sEl) sEl.textContent = `${stageIcon} ${stage}` + (liveCpu != null ? ` · CPU ${liveCpu}%` : "");
      const bEl = document.getElementById("oc-badge");
      if (bEl) {
        if (d.stage_to != null) { bEl.hidden = false; bEl.textContent = `${icon} ${d.stage_to}단계 · ${OPS_STAGE_NAMES[d.stage_to] || "?"}`; }
        else { bEl.hidden = true; }
      }
      const sayEl = document.getElementById("oc-say");
      if (sayEl) sayEl.textContent = d.say ? `${d.by || "운영"}: ${d.say}` : "지켜보는 중";
      renderOpsControls(d);
      const actEl = document.getElementById("oc-act");
      if (actEl) {
        if (d.executed && d.executed.verb) {
          const ex = d.executed.ok === true ? "실행함" : d.executed.ok === null ? "표시만(읽기 전용)" : "실행 실패";
          actEl.hidden = false; actEl.textContent = `조치: ${d.executed.verb} — ${ex}`;
        } else { actEl.hidden = true; }
      }
      card.className = "ops-card" + (stage === "경보" ? " ops-hot" : stage === "주의" ? " ops-warn" : "");
    }
    positionOpsCard();
  }
  // 제어가 켜져 있으면 '읽기 전용' 배지를 '자율 운영'으로 정직하게 바꾼다.
  if (ro) {
    if (d && d.control) {
      ro.textContent = "자율 운영";
      ro.title = "부하가 높을 때 마을이 짐꾼 작업만 늦출 수 있어요 (재생·열람은 건드리지 않음)";
      ro.classList.add("ro-live");
    } else {
      ro.textContent = "읽기 전용";
      ro.title = "상태를 바꾸는 명령은 없습니다";
      ro.classList.remove("ro-live");
    }
  }
}
// 현재 단계에서 해당 일꾼의 상태값(기본값이면 null). stages 의 키 중 stage 이하에서 가장 큰 것.
function controlNow(c, stage) {
  const st = c.stages || {};
  let best = null, bestK = -1;
  for (const k of Object.keys(st)) {
    const kn = parseInt(k, 10);
    if (!isNaN(kn) && kn <= stage && kn > bestK) { bestK = kn; best = st[k]; }
  }
  return best;
}
// 운영 카드의 '일꾼별 상태' 줄. roster.json 의 ops_controls 가 있으면 그걸로(기본값 → 현재),
// 없으면 호스트가 보고한 executed.detail 줄을 그대로 파싱해 보여 준다(폴백).
function renderOpsControls(d) {
  const box = document.getElementById("oc-controls");
  if (!box) return;
  const rows = [];
  const stage = (d.stage_to != null) ? d.stage_to : 0;
  if (OPS_CONTROLS.length) {
    for (const c of OPS_CONTROLS) {
      const now = controlNow(c, stage);
      const on = now != null;
      const nm = (c.icon ? c.icon + " " : "") + (c.name || "대상");
      const val = on ? `${c.base ? c.base + " → " : ""}${now}` : `기본값${c.base ? " (" + c.base + ")" : ""}`;
      rows.push(`<div class="ocr${on ? " on" : ""}"><span class="ocr-ic">${on ? "🐢" : "✅"}</span>`
        + `<span class="ocr-nm">${esc(nm)}</span><span class="ocr-v">${esc(val)}</span></div>`);
    }
  } else if (d.executed && d.executed.detail) {
    for (const line of String(d.executed.detail).split("\n")) {
      const t = line.trim().split(/\s+/);
      if (t.length < 2) continue;
      const val = t[t.length - 1];
      const svc = t[t.length - 2].replace(/\.service$/, "");
      rows.push(`<div class="ocr on"><span class="ocr-ic">⚙️</span>`
        + `<span class="ocr-nm">${esc(svc)}</span><span class="ocr-v">${esc(val)}</span></div>`);
    }
  }
  if (rows.length) { box.hidden = false; box.innerHTML = rows.join(""); }
  else { box.hidden = true; box.innerHTML = ""; }
}
let lastDirective = null;
async function pollDirective() {
  try { lastDirective = await (await fetch("/api/directive", { cache: "no-store" })).json(); renderOps(lastDirective); }
  catch (e) {}
}
async function pollWeather() {
  try {
    const r = await fetch("/api/weather", { cache: "no-store" });
    if (!r.ok) return;
    WEATHER = await r.json();
    if (weatherPanelOpen()) openWeather();
  } catch (e) {}
}
function wireOps() {
  const pill = document.getElementById("ops-pill");
  if (pill) pill.addEventListener("click", () => {
    if (opsCardClosed) setOpsCardClosed(false);
    else if (cfeedOpen) closeChatFeed();
    else openChatFeed();
  });
  document.getElementById("oc-close").addEventListener("click", () => setOpsCardClosed(true));
  pollDirective();
  setInterval(pollDirective, 15000);
  pollWeather();
  setInterval(pollWeather, 300000);
}

function loadFeed() {
  try { const a = JSON.parse(localStorage.getItem(FEED_KEY) || "[]"); return Array.isArray(a) ? a.slice(-FEED_MAX) : []; }
  catch (e) { return []; }
}
function saveFeed() { try { localStorage.setItem(FEED_KEY, JSON.stringify(feed.slice(-FEED_MAX))); } catch (e) {} }

function activityClass(u) {
  if (u._app && !u.running) return "down";
  if (u._state === "down") return "down";   // 사라져 '멈춤'으로 머무는 프로세스 주민
  return (u._state === "hot" || u._state === "busy") ? "busy" : "calm";
}
function activityPct(u) { return (u.running === false) ? "멈춤" : fmtPct(u.cpu_percent); }

function fmtWhen(t) {
  const d = new Date(t), n = new Date();
  if (d.toDateString() === n.toDateString()) return fmtClock(t);
  return `${d.getMonth() + 1}/${d.getDate()} ${fmtClock(t)}`;
}
function fmtClock(t) { return new Date(t).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" }); }
function rowHtml(ev) {
  return `<span class="fi">${ev.icon || "•"}</span>`
    + `<span class="fn">${esc(ev.name)}</span>`
    + `<span class="fm">${ev.msg}</span>`
    + `<span class="ft">${fmtClock(ev.t)}</span>`;
}
function appendRow(ev, live) {
  const list = feedListEl(); if (!list) return;
  const em = feedEmptyEl(); if (em) em.hidden = true;
  const near = list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  const el = document.createElement("div"); el.className = "fe"; el.innerHTML = rowHtml(ev);
  list.appendChild(el);
  while (list.children.length > FEED_MAX) list.removeChild(list.firstChild);
  if (live && (near || feedOpen)) list.scrollTop = list.scrollHeight;
}
function renderFeedAll() {
  const list = feedListEl(); if (!list) return;
  list.innerHTML = "";
  for (const ev of feed) { const el = document.createElement("div"); el.className = "fe"; el.innerHTML = rowHtml(ev); list.appendChild(el); }
  const em = feedEmptyEl(); if (em) em.hidden = feed.length > 0;
  list.scrollTop = list.scrollHeight;
  updateCount();
}
function updateCount() { const c = document.getElementById("feed-count"); if (c) c.textContent = feed.length; }
function updateBadge() {
  const b = document.getElementById("feed-badge"); if (!b) return;
  if (feedOpen || feedUnread <= 0) { b.hidden = true; }
  else { b.hidden = false; b.textContent = feedUnread > 99 ? "99+" : String(feedUnread); }
}

function pushEvent(vk, icon, name, type, msg, emoji) {
  const ev = { t: Date.now(), icon, name, type, msg };
  feed.push(ev); if (feed.length > FEED_MAX) feed = feed.slice(-FEED_MAX);
  saveFeed();
  if (vk && emoji) setBubble(vk, { emoji });
  appendRow(ev, true);
  updateCount();
  if (!feedOpen) { feedUnread++; updateBadge(); }
}

// buildResidents 직후 호출: 직전 상태와 비교해 "생활 이벤트"를 만든다.
function detectEvents() {
  const units = [];
  for (const v of residents.values()) if (v.unit) units.push(v.unit);
  const cur = new Map();
  for (const u of units) cur.set(u._vk, { cls: activityClass(u), name: u._name, type: u._type, app: !!u._app });
  if (!primed) { prevAct = cur; primed = true; return; }  // 첫 로드는 기준만 잡고 조용히
  for (const u of units) {
    const vk = u._vk, cls = activityClass(u), prev = prevAct.get(vk);
    const nm = u._name, ty = u._type, ic = typeIcon(ty);
    if (!prev) {
      if (u._app) pushEvent(vk, ic, nm, ty, "마을에 왔어요", "🎒");
      else if (cls === "busy") pushEvent(vk, ic, nm, ty, `일하러 나타났어요 · <b>${esc(activityPct(u))}</b>`, "💪");
      continue;
    }
    if (prev.cls === cls) continue;
    if (cls === "down") pushEvent(vk, ic, nm, ty, "멈췄어요", "💤");
    else if (prev.cls === "down") pushEvent(vk, ic, nm, ty, "다시 깨어났어요", "👋");
    else if (cls === "busy") {
      pushEvent(vk, ic, nm, ty, `바빠지기 시작했어요 · <b>${esc(activityPct(u))}</b>`, "💪");
      // CPU 기반 자동 전달: 바빠진 캐릭터가 설정된 대상에게 데이터를 넘긴다.
      if (u._links) for (const ln of u._links) fireTransfer(vk, vkByName(ln.to), ln.icon, ln.say, ln.reply);
    }
    else pushEvent(vk, ic, nm, ty, "한숨 돌리는 중", "😌");
  }
  prevAct = cur;  // 사라진 프로세스(top 변동)는 조용히 — 소음 방지
}

function drawBubble(cx, baseY, bub, now) {
  const born = bub.born, dur = bub.dur || BUBBLE_MS;
  const elapsed = now - born, life = born + dur - now;
  let a = 1;
  if (elapsed < 180) a = elapsed / 180; else if (life < 400) a = Math.max(0, life / 400);
  const em = bub.emoji || "";
  let text = bub.text || "";
  if (text.length > 42) text = text.slice(0, 42) + "…";   // 말풍선은 한 줄이라 길면 줄임(전문은 일지·대화창에)
  const label = (em && text) ? `${em} ${text}` : (text || em);
  const fs = Math.round((text ? 15 : 19) * Math.min(SCALE, 1.5));
  ctx.save();
  ctx.font = `${fs}px -apple-system, "Apple Color Emoji", "Apple SD Gothic Neo", "Malgun Gothic", sans-serif`;
  const tw = ctx.measureText(label).width;
  const padX = text ? 11 : 8, padY = text ? 6 : Math.round(fs * 0.25);
  const bw = tw + padX * 2, bh = fs + padY * 2;
  const rise = (1 - Math.min(1, elapsed / 220)) * 7;
  // 화면 위/옆으로 잘리지 않게 말풍선을 보이는 영역 안으로 민다(위 주민은 특히 상단에서 잘림).
  const by = Math.max(4 * SCALE, baseY - bh - 4 + rise);
  const bx = Math.max(6, Math.min(cx - bw / 2, ((feedOpen || cfeedOpen) ? Wc - feedWidthPx() : Wc) - bw - 6));
  const tailX = Math.max(bx + 8, Math.min(cx, bx + bw - 8));   // 꼬리는 캐릭터 쪽을 가리키되 풍선 안에서
  ctx.globalAlpha = a;
  ctx.fillStyle = "rgba(255,255,255,0.97)";
  roundRect(bx, by, bw, bh, 9); ctx.fill();
  ctx.strokeStyle = "rgba(0,0,0,0.16)"; ctx.lineWidth = 1.5; ctx.stroke();
  ctx.beginPath(); ctx.moveTo(tailX - 5, by + bh - 1); ctx.lineTo(tailX + 5, by + bh - 1); ctx.lineTo(tailX, by + bh + 7); ctx.closePath();
  ctx.fillStyle = "rgba(255,255,255,0.97)"; ctx.fill();
  ctx.fillStyle = "#1a2436"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText(label, bx + bw / 2, by + bh / 2 + 1);
  ctx.restore();
}

function openFeed() {
  if (cfeedOpen) closeChatFeed();   // 대화 창과 상호 배타(둘 다 오른쪽 도킹)
  feedOpen = true; feedEl().hidden = false;
  document.getElementById("feed-toggle").setAttribute("aria-pressed", "true");
  feedUnread = 0; updateBadge();
  const l = feedListEl(); if (l) l.scrollTop = l.scrollHeight;
  try { localStorage.setItem(FEED_OPEN_KEY, "1"); } catch (e) {}
  relayout();   // 패널이 덮는 오른쪽을 비워 주민·이름표가 안 가리게 재배치
  repositionOpenPanel();
}
function closeFeed() {
  feedOpen = false; feedEl().hidden = true;
  document.getElementById("feed-toggle").setAttribute("aria-pressed", "false");
  try { localStorage.setItem(FEED_OPEN_KEY, "0"); } catch (e) {}
  relayout();   // 패널이 닫히면 오른쪽까지 다시 사용
  repositionOpenPanel();
}
// 상태창이 열려 있으면 선택된 캐릭터 옆으로 다시 보정(일지 토글·리사이즈 대응)
function repositionOpenPanel() {
  if (panel.hidden) return;
  if (weatherPanelOpen()) { positionPanel({ _hit: weatherHit }); return; }
  if (aiPanelOpen()) { positionPanel(null); return; }
  if (!selectedVk) return;
  const v = residents.get(selectedVk);
  if (v) positionPanel(v);
}
function wireFeed() {
  document.getElementById("feed-toggle").addEventListener("click", () => feedOpen ? closeFeed() : openFeed());
  document.getElementById("feed-close").addEventListener("click", closeFeed);
  document.getElementById("feed-clear").addEventListener("click", () => { feed = []; saveFeed(); renderFeedAll(); });
  renderFeedAll();
  if (localStorage.getItem(FEED_OPEN_KEY) === "1") openFeed();
}

/* ---------- 틴트 ---------- */
const tintCache = new Map();
function tinted(char, pose, hue, gray) {
  const im = poseImg(char, pose);
  // 캐릭터마다 고유 팔레트를 쓰므로 평상시엔 색조 오버레이를 입히지 않는다.
  // '멈춤(down)' 상태만 회색으로 흐리게 처리한다.
  if (!gray) return im;
  const key = `${char}|${pose}|gray`;
  let c = tintCache.get(key);
  if (c) return c;
  if (!im || !im.naturalWidth) return im;
  c = document.createElement("canvas");
  c.width = im.naturalWidth; c.height = im.naturalHeight;
  const g = c.getContext("2d");
  g.drawImage(im, 0, 0);
  g.globalCompositeOperation = "source-atop";
  g.fillStyle = "rgba(120,130,145,0.55)";
  g.fillRect(0, 0, c.width, c.height);
  g.globalCompositeOperation = "source-over";
  tintCache.set(key, c);
  return c;
}

/* ---------- 뷰 ---------- */
let DPR = 1, SCALE = 1, OFFX = 0, OFFY = 0, Wc = 0, Hc = 0;
// 기본 화면(ZOOM 1): 마을 영역이 화면에 맞게 보이는 배율·위치. 주민 배치는 항상 이 기준.
let BASE_SCALE = 1, BASE_OFFX = 0, BASE_OFFY = 0;
// 지도처럼 단계별 확대/축소. CAMX/CAMY = 화면 가운데에 오는 월드 좌표(null이면 마을 중심).
const ZOOM_STEPS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 2.5, 3, 4];
let ZOOM = 1, CAMX = null, CAMY = null;
// 배경이 화면을 다 덮는 최소 배율(그보다 작아지면 배경 밖 빈 곳이 보인다).
function minZoom() { return Math.max(Wc / BGW, Hc / BGH) / BASE_SCALE; }
// 배율·카메라를 적용(배경 밖이 보이지 않게 카메라를 가둔다).
function applyView() {
  ZOOM = Math.max(Math.min(ZOOM, ZOOM_STEPS[ZOOM_STEPS.length - 1]), Math.min(1, minZoom()));
  SCALE = BASE_SCALE * ZOOM;
  const vw = BGW * VILLAGE_FRAC, vh = BGH * VILLAGE_FRAC;
  let cx = CAMX == null ? VX + vw / 2 : CAMX, cy = CAMY == null ? VY + vh / 2 : CAMY;
  const hw = Wc / 2 / SCALE, hh = Hc / 2 / SCALE;
  cx = (BGW <= 2 * hw) ? BGW / 2 : Math.max(hw, Math.min(BGW - hw, cx));
  cy = (BGH <= 2 * hh) ? BGH / 2 : Math.max(hh, Math.min(BGH - hh, cy));
  if (CAMX != null) { CAMX = cx; CAMY = cy; }
  OFFX = Wc / 2 - cx * SCALE;
  OFFY = Hc / 2 - cy * SCALE;
  updateZoomUi();
  if (typeof repositionOpenPanel === "function" && typeof panel !== "undefined" && !panel.hidden) repositionOpenPanel();
}
// 화면 좌표 (ax, ay) 지점을 고정한 채로 배율을 바꾼다(없으면 화면 가운데).
function zoomTo(z, ax, ay) {
  if (ax == null) { ax = Wc / 2; ay = Hc / 2; }
  const wx = (ax - OFFX) / SCALE, wy = (ay - OFFY) / SCALE;
  ZOOM = z;
  const s = BASE_SCALE * Math.max(Math.min(z, ZOOM_STEPS[ZOOM_STEPS.length - 1]), Math.min(1, minZoom()));
  CAMX = wx - (ax - Wc / 2) / s;
  CAMY = wy - (ay - Hc / 2) / s;
  applyView();
}
function zoomStep(dir, ax, ay) {
  const lo = Math.min(1, minZoom());
  const steps = ZOOM_STEPS.filter((z) => z >= lo - 1e-6);
  if (!steps.length || steps[0] > lo + 1e-6) steps.unshift(lo);
  let z;
  if (dir > 0) z = steps.find((s) => s > ZOOM + 1e-3);
  else z = [...steps].reverse().find((s) => s < ZOOM - 1e-3);
  if (z == null) return;
  zoomTo(z, ax, ay);
}
function zoomReset() { ZOOM = 1; CAMX = CAMY = null; applyView(); }
/* ---------- 여러 마을: 단추로 오가기 ---------- */
function villageRect(a) {
  const vw = BGW * VILLAGE_FRAC, vh = BGH * VILLAGE_FRAC;
  return { x: VX + a.x * vw, y: VY + a.y * vh, w: a.w * vw, h: a.h * vh };
}
function villageAt(wx, wy) {
  return ((SCENE && SCENE.villages) || []).find((a) => { const r = villageRect(a); return wx >= r.x && wx <= r.x + r.w && wy >= r.y && wy <= r.y + r.h; }) || null;
}
let viewTween = 0;
function focusVillage(key) {
  const a = ((SCENE && SCENE.villages) || []).find((x) => x.key === key);
  const vw = BGW * VILLAGE_FRAC, vh = BGH * VILLAGE_FRAC, run = ++viewTween;
  const r = a ? villageRect(a) : { x: VX, y: VY, w: vw, h: vh };
  const to = { x: r.x + r.w / 2, y: r.y + r.h / 2, z: a ? Math.min(Wc / r.w, Hc / r.h) / BASE_SCALE : 1 };
  const from = { x: (Wc / 2 - OFFX) / SCALE, y: (Hc / 2 - OFFY) / SCALE, z: ZOOM }, t0 = performance.now(), ms = CALM.matches ? 1 : 420;
  const step = (now) => {
    if (run !== viewTween || pan || pinch) return;      // 도중에 사람이 움직이면 멈춘다
    const p = Math.min(1, Math.max(0, (now - t0) / ms)), e = p * p * (3 - 2 * p);
    if (p >= 1 && !a) { zoomReset(); return; }
    ZOOM = from.z * Math.pow(to.z / from.z, e);
    CAMX = from.x + (to.x - from.x) * e; CAMY = from.y + (to.y - from.y) * e;
    applyView();
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
// 단추의 숫자 = 소속이 아니라 지금 그 마을 안에 서 있는 주민 수. 일하는 주민이 있으면 주황, 멈춘 주민이 있으면 빨강.
let villageNavHtml = "";
function updateVillageNav() {
  const nav = document.getElementById("village-nav");
  if (!nav) return;
  const list = (SCENE && SCENE.villages) || [];
  nav.hidden = !list.length;
  if (!list.length) return;
  if (nav.matches(":active")) return;      // 누르는 중에 단추를 갈아 끼우면 클릭이 사라진다
  const n = {}, count = () => ({ all: 0, busy: 0, down: 0 }), away = count();
  for (const v of residents.values()) {
    const u = v.unit, at = v._ep || v;
    if (!u || !Number.isFinite(at.wx)) continue;
    const a = villageAt(at.wx, at.wy), c = a ? (n[a.key] = n[a.key] || count()) : away;
    c.all++;
    if (u._state === "down") c.down++;
    else if (u._state === "busy" || u._state === "hot" || u._busyNote) c.busy++;
  }
  const here = ZOOM > 1.3 || Wc < Hc ? villageAt((Wc / 2 - OFFX) / SCALE, (Hc / 2 - OFFY) / SCALE) : null;
  const html = [{ key: "", name: "전체", icon: "🗺️" }, ...list].map((a) => {
    const c = n[a.key] || count(), on = (here ? here.key : "") === a.key;
    const say = a.key ? `${a.name}, 지금 있는 주민 ${c.all}명${c.busy ? `, 일하는 주민 ${c.busy}명` : ""}${c.down ? `, 멈춘 주민 ${c.down}명` : ""}`
      : `전체 보기, 마을 밖 길에 있는 주민 ${away.all}명`;
    return `<button data-key="${a.key}" class="${on ? "on" : ""}" aria-pressed="${on}" aria-label="${say}" title="${say}">${a.icon} ${a.name}`
      + (a.key ? `<b class="${c.down ? "down" : c.busy ? "busy" : ""}">${c.all}</b>` : "") + "</button>";
  }).join("");
  if (html !== villageNavHtml) { villageNavHtml = html; nav.innerHTML = html; }
}
document.getElementById("village-nav").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) { closePanel(); focusVillage(b.dataset.key); }
});
function updateZoomUi() {
  updateVillageNav();
  const lab = document.getElementById("zoom-level");
  if (!lab) return;
  lab.textContent = Math.round(ZOOM * 100) + "%";
  const lo = Math.min(1, minZoom());
  document.getElementById("zoom-in").disabled = ZOOM >= ZOOM_STEPS[ZOOM_STEPS.length - 1] - 1e-3;
  document.getElementById("zoom-out").disabled = ZOOM <= lo + 1e-3;
  document.getElementById("zoom-reset").disabled = ZOOM === 1 && CAMX == null;
}
function resize() {
  DPR = Math.min(window.devicePixelRatio || 1, 2);
  const stage = document.getElementById("stage");
  Wc = stage.clientWidth; Hc = stage.clientHeight;
  canvas.width = Math.round(Wc * DPR);
  canvas.height = Math.round(Hc * DPR);
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  // 가운데 '마을' 영역이 화면을 꽉 채우도록 스케일(외곽은 화면 밖으로 넘어간다).
  const vw = BGW * VILLAGE_FRAC, vh = BGH * VILLAGE_FRAC;
  VX = (BGW - vw) / 2; VY = (BGH - vh) / 2;
  // 가로로 넓은 화면에서도 위아래가 잘리지 않게: 세로는 마을 영역 전체(+여백 4%)가 항상 보이도록 상한을 둔다.
  // (그만큼 양옆은 외곽 풀밭이 보인다. 세로로 긴 화면은 예전처럼 좌우를 잘라 채운다.)
  BASE_SCALE = Math.min(Math.max(Wc / vw, Hc / vh), Hc / (vh * 1.08));
  // 자리표가 있는 배경은 가로 화면에서 마을 전체가 꼭 맞게 보인다(배경 밖 빈 곳은 생기지 않게).
  if (SCENE && Wc > Hc) BASE_SCALE = Math.max(Math.min(Wc / (vw * (1 + 2 * SCENE.side)), Hc / vh), Wc / BGW, Hc / BGH);
  BASE_OFFX = Wc / 2 - (VX + vw / 2) * BASE_SCALE;   // 마을 중심을 화면 중심에
  BASE_OFFY = Hc / 2 - (VY + vh / 2) * BASE_SCALE;
  applyView();  // 현재 확대 단계·이동 위치를 새 화면 크기에 맞춰 다시 적용
  relayout();   // 화면 크기가 바뀌면 보이는 영역 기준으로 슬롯을 다시 잡는다.
  if (typeof repositionOpenPanel === "function") repositionOpenPanel();
}
const sx = (x) => OFFX + x * SCALE;
const sy = (y) => OFFY + y * SCALE;

// 글자 배율. 여러 마을을 한눈에 볼 때는 주민이 작아져도 글자는 읽을 만한 크기를 지킨다.
function textScale() { return Math.max(SCENE && SCENE.villages ? 0.66 : 0, Math.min(SCALE, 1.6)); }

/* ---------- 그리기 ---------- */
function draw(now) {
  ctx.clearRect(0, 0, Wc, Hc);
  if (!imgReady) { requestAnimationFrame(draw); return; }
  const bg = IMG[BG_SRC];
  if (bg && bg.naturalWidth) ctx.drawImage(bg, OFFX, OFFY, BGW * SCALE, BGH * SCALE);
  // 밤·비·눈은 배경에만 입힌다 — 주민·이름표·현황판은 그 위에 원래 밝기로 그려 밤에도 잘 보인다.
  const dark = skyOff ? 0 : Sky.darkness(Date.now(), WEATHER && WEATHER.sunrise, WEATHER && WEATHER.sunset);
  if (!skyOff) Sky.draw(ctx, Wc, Hc, now, dark, Sky.kind(WEATHER), CALM.matches);
  drawTheater(now);
  const list = Array.from(residents.values());
  for (const v of list) { v._ep = residentPos(v, now); v.at = { wx: v._ep.wx, wy: v._ep.wy }; }  // 외곽 이동·복귀·심부름 중이면 이동한 위치
  list.sort((a, b) => a._ep.wy - b._ep.wy);
  const boardY = weatherWorld().y;
  let i = 0;
  while (i < list.length && list[i]._ep.wy <= boardY) drawResident(list[i++], now);
  drawWeatherBoard(dark);     // 판보다 앞(아래쪽)에 선 주민은 판 위에 그린다
  while (i < list.length) drawResident(list[i++], now);
  drawTransfers(now);     // (보낸 이가 없는) 하늘 전달 토큰은 맨 위에
  drawMailFx(now);        // 우체통 편지 도착 이펙트(맨 위)
  requestAnimationFrame(draw);
}

// 날씨 현황판 — 나무 기둥 위의 칠판. 치수는 모두 월드 단위라 확대하면 함께 커진다.
const deg = (v) => (v == null ? "—" : (Math.round(v) || 0) + "°");   // || 0: -0 방지
function drawWeatherBoard(dark) {
  const W = 200, H = 84, LEG = 24, at = weatherWorld(), w = WEATHER;
  // 좁은 화면(휴대폰)에서 왼쪽이 잘리면, 오른쪽 끝은 그대로 두고 보이는 폭에 맞춰 줄인다.
  const right = at.x + W / 2;
  let k = Math.max(0.6, Math.min(1, (right - visibleWorldRect().left - 8) / W));
  at.x = right - W * k / 2;
  if (SCENE && SCENE.board.k) { k = SCENE.board.k; at.x = weatherWorld().x; }
  const font = (px, bold) => `${bold ? "bold " : ""}${px}px -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", "Apple Color Emoji", sans-serif`;
  ctx.save();
  ctx.translate(sx(at.x), sy(at.y));
  ctx.scale(SCALE * k, SCALE * k);         // 원점 = 두 기둥 사이 땅
  if (dark > 0) {                          // 밤에는 판 둘레에 은은한 등불빛
    const lamp = ctx.createRadialGradient(0, -LEG - H / 2, 30, 0, -LEG - H / 2, W * 0.85);
    lamp.addColorStop(0, `rgba(255,214,130,${0.45 * dark})`); lamp.addColorStop(1, "rgba(255,214,130,0)");
    ctx.fillStyle = lamp; ctx.fillRect(-W, -LEG - H / 2 - W, W * 2, W * 2);
  }
  ctx.fillStyle = "rgba(0,0,0,0.22)";
  ctx.beginPath(); ctx.ellipse(0, 0, W * 0.46, 7, 0, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#4a3220";
  for (const x of [-W * 0.36, W * 0.36]) { roundRect(x - 5, -LEG - 8, 10, LEG + 10, 3); ctx.fill(); }
  const top = -LEG - H;
  const g = ctx.createLinearGradient(0, top, 0, top + H);
  g.addColorStop(0, "#8a6138"); g.addColorStop(1, "#5a3d25");
  ctx.fillStyle = g; roundRect(-W / 2, top, W, H, 8); ctx.fill();
  ctx.strokeStyle = "rgba(0,0,0,0.45)"; ctx.lineWidth = 1.5; ctx.stroke();
  ctx.fillStyle = "#22362f"; roundRect(-W / 2 + 6, top + 6, W - 12, H - 12, 4); ctx.fill();
  ctx.textBaseline = "middle"; ctx.textAlign = "center";
  if (!w || !w.ok) {
    ctx.fillStyle = "#f3e7d3"; ctx.font = font(14);
    ctx.fillText(w ? "날씨를 받지 못했어요" : "날씨를 불러오는 중", 0, top + H / 2, W - 24);
  } else {
    ctx.fillStyle = w.stale ? "#ffcf7a" : "#c9d8cf"; ctx.font = font(12);
    ctx.fillText(`${w.name} 날씨 · ${w.time}${w.stale ? " (지난 값)" : ""}`, 0, top + 18, W - 24);
    ctx.fillStyle = "#fff"; ctx.font = font(30);
    ctx.fillText(w.icon, -68, top + 51, 42);
    ctx.font = font(30, true);
    ctx.fillText(deg(w.temp), -14, top + 51, 58);
    ctx.fillStyle = "#f3e7d3"; ctx.font = font(14, true);
    ctx.fillText(w.text, 54, top + 41, 72);
    ctx.font = font(12);
    ctx.fillText(`↑${deg(w.max)} ↓${deg(w.min)}`, 54, top + 60, 72);
  }
  ctx.restore();
  weatherHit = { x: sx(at.x - W * k / 2), y: sy(at.y - (LEG + H) * k), w: W * k * SCALE, h: (H + LEG) * k * SCALE };
}
function onWeatherBoard(mx, my) {
  const h = weatherHit;
  return !!h && mx >= h.x && mx <= h.x + h.w && my >= h.y && my <= h.y + h.h;
}

// 극장 스크린 — 재생 중인 영상이 있으면 배경의 빈 스크린(SCENE.screen: 왼위·오른위·왼아래)에 포스터를 띄운다.
const posterCache = new Map();
const titleLinesCache = new Map();

// 받은 그림. 아직이면 null (실패하면 60초 뒤 다시)
function posterImage(src, now) {
  if (!src) return null;
  let it = posterCache.get(src);
  if (it && it.retryAt && now >= it.retryAt) { posterCache.delete(src); it = null; }
  if (!it) {
    it = { im: new Image(), retryAt: 0 };
    it.im.onerror = () => { it.retryAt = performance.now() + 60000; };
    it.im.src = src;
    posterCache.set(src, it);
    if (posterCache.size > 12) posterCache.delete(posterCache.keys().next().value);
  }
  return it.im.complete && it.im.naturalWidth ? it.im : null;
}

function titleLines(title, maxWidth, font) {
  const key = maxWidth + "|" + title;
  if (titleLinesCache.has(key)) return titleLinesCache.get(key);
  ctx.save();
  ctx.font = font;
  const lines = [];
  let line = "";
  for (const ch of title) {
    if (line && ctx.measureText(line + ch).width > maxWidth) {
      const cut = ch === " " ? -1 : line.lastIndexOf(" ");      // 띄어쓰기가 있으면 거기서, 너무 앞이면 글자에서 끊는다
      const at = cut > line.length * 0.3 ? cut + 1 : line.length;
      lines.push(line.slice(0, at).trim());
      line = (line.slice(at) + ch).trimStart();
    } else line += ch;
  }
  if (line) lines.push(line);
  if (lines.length > 4) {
    lines.length = 4;
    let last = lines[3];
    while (last && ctx.measureText(last + "…").width > maxWidth) last = last.slice(0, -1);
    lines[3] = last + "…";
  }
  ctx.restore();
  titleLinesCache.set(key, lines);
  if (titleLinesCache.size > 200) titleLinesCache.delete(titleLinesCache.keys().next().value);
  return lines;
}

function drawTheater(now) {
  if (!SCENE || !SCENE.screen) return;
  const showing = [];
  for (const v of residents.values()) {
    const u = v.unit;
    if (!u || !Array.isArray(u._showing)) continue;
    for (const p of u._showing) {
      if (!p || !p.title) continue;
      const poster = p.poster == null ? "" : String(p.poster);
      showing.push({
        title: String(p.title),
        by: u._name || "",
        src: poster && u._cid != null
          ? `/api/poster?id=${encodeURIComponent(u._cid)}&k=${encodeURIComponent(poster)}` : "",
      });
    }
  }
  if (!showing.length) return;
  const index = Math.floor(now / 8000) % showing.length;
  const item = showing[index];
  const [tl, tr, bl] = SCENE.screen.map(([x, y]) => ({
    x: sx(VX + BGW * VILLAGE_FRAC * x / 100),
    y: sy(VY + BGH * VILLAGE_FRAC * y / 100),
  }));
  const ax = (tr.x - tl.x) / 320, ay = (tr.y - tl.y) / 320;
  const cx = (bl.x - tl.x) / 200, cy = (bl.y - tl.y) / 200;
  const im = posterImage(item.src, now);
  ctx.save();
  ctx.transform(ax, ay, cx, cy, tl.x, tl.y);
  ctx.beginPath();
  ctx.rect(0, 0, 320, 200);
  ctx.clip();
  ctx.fillStyle = "#10131f";
  ctx.fillRect(0, 0, 320, 200);
  const face = '"Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", "Apple Color Emoji", sans-serif';
  ctx.textBaseline = "alphabetic";
  if (im) {
    const put = (k, x, alpha) => {
      const w = im.naturalWidth * k, h = im.naturalHeight * k;
      ctx.globalAlpha = alpha;
      ctx.drawImage(im, x == null ? (320 - w) / 2 : x, (200 - h) / 2, w, h);
      ctx.globalAlpha = 1;
      return w;
    };
    put(Math.max(320 / im.naturalWidth, 200 / im.naturalHeight), null, 0.3);
    const left = 10 + put(Math.min(184 / im.naturalHeight, 170 / im.naturalWidth), 10, 1) + 14, room = 310 - left;
    ctx.textAlign = "left";
    ctx.fillStyle = "#ffd27a"; ctx.font = `bold 14px ${face}`;
    ctx.fillText("▶ 상영 중", left, 30, room);
    ctx.fillStyle = "#fff"; ctx.font = `bold 22px ${face}`;
    titleLines(item.title, room, ctx.font).forEach((t, i) => ctx.fillText(t, left, 62 + i * 27));
    ctx.fillStyle = "rgba(255,255,255,0.7)"; ctx.font = `14px ${face}`;
    ctx.fillText(item.by, left, 176, room);
  } else {
    ctx.textAlign = "center";
    ctx.fillStyle = "#fff"; ctx.font = `34px ${face}`;
    ctx.fillText("🎬", 160, 56);
    ctx.font = `bold 22px ${face}`;
    titleLines(item.title, 290, ctx.font).slice(0, 3).forEach((t, i) => ctx.fillText(t, 160, 90 + i * 27));
    ctx.fillStyle = "rgba(255,255,255,0.7)"; ctx.font = `14px ${face}`;
    ctx.fillText(item.by, 160, 176, 290);
  }
  for (let i = 0; showing.length > 1 && i < showing.length; i++) {
    ctx.beginPath();
    ctx.arc(160 + (i - (showing.length - 1) / 2) * 12, 190, 2.5, 0, Math.PI * 2);
    ctx.fillStyle = i === index ? "#fff" : "rgba(255,255,255,0.4)";
    ctx.fill();
  }
  ctx.restore();
}

// 우편물 도착 이펙트 — 우체통 위로 편지가 떠오르고 글로우·반짝임이 잠깐 돈다.
function drawMailFx(now) {
  if (!mailFxAt) return;
  const t = now - mailFxAt;
  if (t > MAILFX_MS || t < 0) { mailFxAt = 0; return; }
  const p = t / MAILFX_MS;
  const alpha = p < 0.1 ? p / 0.1 : (p > 0.78 ? (1 - p) / 0.22 : 1);
  const MB = mailboxWorld(), bx = sx(MB.x), by = sy(MB.y);
  ctx.save();
  ctx.textAlign = "center"; ctx.textBaseline = "middle";
  // 1) 은은한 노란 글로우(맥동)
  const glowR = (24 + 7 * Math.sin(now / 180)) * SCALE;
  const g = ctx.createRadialGradient(bx, by, 0, bx, by, glowR * 2.2);
  g.addColorStop(0, `rgba(255,224,130,${0.34 * alpha})`);
  g.addColorStop(1, "rgba(255,224,130,0)");
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(bx, by, glowR * 2.2, 0, Math.PI * 2); ctx.fill();
  // 2) 떠오르는 편지(처음에 통통 튀며 커짐)
  const rise = Math.min(1, p / 0.42);
  const bob = Math.sin(now / 210) * 3 * SCALE;
  const ey = by - 20 * SCALE - 34 * SCALE * rise + bob;
  const pop = 0.7 + 0.3 * Math.min(1, p / 0.16);
  const fs = Math.round(22 * textScale() * pop);
  ctx.globalAlpha = alpha;
  ctx.font = `${fs}px -apple-system, "Apple Color Emoji", "Segoe UI Emoji", sans-serif`;
  ctx.fillText("✉️", bx, ey);
  // 3) 반짝임 3개가 편지 주위를 돈다
  const spark = IMG["art/props/sparkle.png"];
  for (let i = 0; i < 3; i++) {
    const ang = now / 420 + i * (Math.PI * 2 / 3);
    const rr = (16 + 4 * Math.sin(now / 160 + i)) * SCALE;
    const px2 = bx + Math.cos(ang) * rr, py2 = ey + Math.sin(ang) * rr * 0.8;
    const tw = 0.45 + 0.55 * Math.abs(Math.sin(now / 130 + i * 2));
    ctx.globalAlpha = alpha * tw;
    if (spark && spark.naturalWidth) {
      const s = 13 * SCALE * (0.6 + 0.4 * tw);
      ctx.drawImage(spark, px2 - s / 2, py2 - s / 2, s, s);
    } else {
      ctx.font = `${Math.round(12 * textScale())}px sans-serif`;
      ctx.fillText("✨", px2, py2);
    }
  }
  ctx.restore();
}

// 전달 애니메이션: from 머리 위 → to 머리 위로 아이콘이 포물선으로 날아간다.
function drawTransfers(now) {
  for (let k = transfers.length - 1; k >= 0; k--) {
    const t = transfers[k];
    const toV = residents.get(t.toVk);
    if (!toV) { transfers.splice(k, 1); continue; }
    const p = (now - t.start) / t.dur;
    if (p >= 1) {
      arrivals.set(t.toVk, { icon: t.icon, until: now + ARRIVE_MS });   // 받았어요!
      setBubble(t.toVk, { emoji: "", text: t.reply || pick(REPLY_LINES, Math.floor(t.start)), dur: 2000 });
      if (toV) toV.recv = now;
      transfers.splice(k, 1);
      continue;
    }
    const to = headPoint(toV);
    const fromV = t.fromVk && residents.get(t.fromVk);
    const from = fromV ? headPoint(fromV) : { x: to.x, y: to.y - 90 * SCALE };  // 하늘에서 떨어짐
    const ease = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
    const x = from.x + (to.x - from.x) * ease;
    const lift = Math.sin(Math.PI * p) * 46 * SCALE;                      // 포물선
    const y = from.y + (to.y - from.y) * ease - lift;
    const fs = Math.round(21 * textScale());
    ctx.save();
    ctx.globalAlpha = p < 0.12 ? p / 0.12 : (p > 0.88 ? (1 - p) / 0.12 : 1);
    ctx.font = `${fs}px -apple-system, "Apple Color Emoji", sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    // 살짝 반짝이는 흔적
    ctx.globalAlpha *= 0.5; ctx.fillText(t.icon, x - (to.x - from.x) * 0.02, y + 3 * SCALE);
    ctx.globalAlpha /= 0.5; ctx.fillText(t.icon, x, y);
    ctx.restore();
  }
}

function poseFor(state, now, phase) {
  if (state === "down" || state === "sleep") return "sleep";
  if (state === "busy" || state === "hot") return "work";
  const t = Math.floor(now / 520 + phase * 3) % 6;
  return t === 2 ? "walkA2" : t === 5 ? "walkB2" : "idle";   // 제자리에서 발만 살짝 뗀다
}

function drawResident(v, now) {
  const u = v.unit;
  const st = (v.cronActive && !v.courier && u._state !== "down") ? "busy" : u._state;
  const ep = v._ep || { wx: v.wx, wy: v.wy, moving: false, talking: false, dir: 0 };
  // 심부름 중: 이동 중이면 걷기, 전달 중이면 손 드는 포즈
  const step = walkStep(v, ep, now);
  let pose = ep.moving ? walkPose(u._char, step)
             : ep.talking ? "raise"
             : poseFor(lifeAsleep(v) && lifeFree(v) ? "sleep" : st, now, v.phase);   // 밤에는 집에서 잔다
  if (pose === "work") pose = workPose(u._char, now, v.phase, st === "hot");   // 아주 바쁘면 더 빠르게
  const img = tinted(u._char, pose, u._hue, st === "down");
  const nat = poseImg(u._char, pose);
  if (!img || !img.width || !nat || !nat.naturalWidth) return;

  // 포즈마다 원본 이미지 높이가 다르다(선 자세 ~480, 웅크린 sleep ~297).
  // 이미지 높이를 고정하면 짧은(앉은/웅크린) 포즈가 과장되게 커진다.
  // 그래서 각 캐릭터의 idle(선 자세) 높이를 기준으로 "동일 픽셀 스케일"로 그려
  // 포즈 간 실제 비율(앉으면 조금 낮게, 자면 더 낮게)이 그대로 유지되게 한다.
  const refNat = poseImg(u._char, "idle");
  if (refNat && !refNat.complete) return;      // 기준(idle)이 아직 안 왔으면 잠깐 기다린다(크기가 튀지 않게)
  const refH = (refNat && refNat.naturalHeight) ? refNat.naturalHeight : nat.naturalHeight;
  const h = H_SPRITE * SCALE * charScale(u._char) * (nat.naturalHeight / refH);
  const w = h * (nat.naturalWidth / nat.naturalHeight);
  // 걸을 때만 몸이 오르내린다: 발을 벌리면 낮고 다리를 모으면 높다(그림과 같은 박자). 가만히 서 있을 땐 흔들지 않는다.
  const bob = ep.moving ? -1.5 * (1 - Math.cos(Math.PI * (4 * step - 0.5))) * SCALE * charScale(u._char) : 0;
  const cx = sx(ep.wx), footY = sy(ep.wy) + bob;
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

  const flip = ep.dir < 0;   // 왼쪽으로 이동 중이면 좌우 반전해 가는 방향을 본다
  if (flip) { ctx.save(); ctx.translate(cx, 0); ctx.scale(-1, 1); ctx.translate(-cx, 0); }
  ctx.drawImage(img, x, y, w, h);
  if (flip) ctx.restore();
  if (selectedVk === u._vk) { ctx.strokeStyle = "#ffd27a"; ctx.lineWidth = 2; ctx.strokeRect(x - 3, y - 3, w + 6, h + 6); }
  ctx.globalAlpha = 1;

  // 심부름 중 '자료를 들고 가는' 아이콘: 진행 방향 손 높이에서 살짝 흔들린다.
  if (v.courier && ep.moving) {
    const fs = Math.round(17 * textScale());
    const carry = Math.sin(now * 0.02 + v.phase) * 2 * SCALE;
    ctx.save();
    ctx.globalAlpha = fade;
    ctx.font = `${fs}px -apple-system, "Apple Color Emoji", sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(v.courier.icon, cx + (ep.dir < 0 ? -w * 0.36 : w * 0.36), y + h * 0.52 + carry);
    ctx.restore();
    ctx.globalAlpha = 1;
  }

  // 머리 위 오버레이: status.live 추적이 켜진 앱(_hasLive)은 '실제 재생/활성'(_live)일 때만
  // 띄운다 — CPU 가 바빠도(인덱싱·웹서버 등) 재생이 아니면 안 뜸. live 추적이 없는 앱은
  // 예전처럼 활동(바쁨) 중일 때 담당 화면/아이콘을 띄운다(예: 📺, ☁️).
  const lift = u._users && st !== "down" ? drawUsers(cx, y, u._users) : 0;   // 접속자 수는 머리 바로 위, 나머지는 그 위로
  let topY = y - 2 * SCALE - lift;
  const working = st === "busy" || st === "hot";
  if (u._overlay && (u._hasLive ? u._live : working)) {
    // 실제 재생 중이고 제목이 있으면 '재생중 · <제목>'으로 보여 준다(길면 줄임).
    let ov = u._overlay.label ? u._overlay : { icon: u._overlay.icon, label: "일하는 중" };
    if (u._live && u._liveTitle) {
      const t = u._liveTitle.length > 30 ? u._liveTitle.slice(0, 29) + "…" : u._liveTitle;
      ov = { icon: u._overlay.icon, label: (u._overlay.label ? u._overlay.label + " · " : "") + t };
    }
    drawOverlay(cx, y - lift, ov, now, v.phase);
    topY = y - 30 * SCALE - lift;
  } else if ((working || u._busyNote) && !v.courier && st !== "down") {   // 정해 둔 문구가 없어도 일하는 중이면 무엇을 하는지 알린다
    drawOverlay(cx, y - lift, busyBadge(v, st), now, v.phase);
    topY = y - 30 * SCALE - lift;
  }

  // 받았어요! 배지: 전달이 도착한 직후 잠깐 아이콘이 통통 뜬다.
  const arr = arrivals.get(u._vk);
  if (arr) {
    if (now >= arr.until) arrivals.delete(u._vk);
    else drawArrival(cx, topY, arr, now);
  }

  const bub = bubbles.get(u._vk);
  if (bub) {
    if (now >= bub.born + (bub.dur || BUBBLE_MS)) bubbles.delete(u._vk);
    else drawBubble(cx, topY, bub, now);
  }

  drawNameplate(cx, footY + 4, u);
}

function busyBadge(v, st) {
  const u = v.unit;
  if (u._busyNote) return { icon: "🔎", label: u._busyNote };                 // 서버가 아는 일(스캔 등)
  if (u._schedule || v.cronActive) return { icon: "⏰", label: "일하는 중" };
  if (u._patrol) return { icon: "👣", label: "순찰 중" };
  if (u._guest) return { icon: "💻", label: "CPU " + Math.round(u.cpu_percent) + "%" };
  return st === "hot" ? { icon: "🔥", label: "매우 바쁨" } : { icon: "⚙️", label: "일하는 중" };
}

// 머리 위 작은 화면/아이콘(오버레이)
function drawOverlay(cx, spriteTopY, ov, now, phase) {
  const fs = Math.round(17 * textScale());
  const padX = 7, padY = 4;
  ctx.save();
  ctx.font = `${fs}px -apple-system, "Apple Color Emoji", "Apple SD Gothic Neo", sans-serif`;
  const label = ov.label ? ` ${ov.label}` : "";
  const text = ov.icon + label;
  const tw = ctx.measureText(text).width;
  const bw = tw + padX * 2, bh = fs + padY * 2;
  const bob = Math.sin(now * 0.005 + phase) * 1.5 * SCALE;
  const bx = cx - bw / 2, by = spriteTopY - bh - 6 * SCALE + bob;
  ctx.fillStyle = "rgba(20,28,44,0.92)";
  roundRect(bx, by, bw, bh, 7); ctx.fill();
  ctx.strokeStyle = "rgba(120,180,255,0.5)"; ctx.lineWidth = 1.5; ctx.stroke();
  ctx.fillStyle = "#eaf2ff"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText(text, cx, by + bh / 2 + 0.5);
  ctx.restore();
}

// 접속 중인 로그인 사용자 수. 차지한 높이를 돌려준다
function drawUsers(cx, spriteTopY, n) {
  const fs = Math.max(11, Math.round(14 * textScale())), text = `👤 ${n}`;
  ctx.save();
  ctx.font = `700 ${fs}px -apple-system, "Apple Color Emoji", "Apple SD Gothic Neo", sans-serif`;
  const w = ctx.measureText(text).width + 12, h = fs + 6, by = spriteTopY - h - 2 * SCALE;
  ctx.fillStyle = "rgba(30,110,70,0.94)";
  roundRect(cx - w / 2, by, w, h, h / 2); ctx.fill();
  ctx.strokeStyle = "rgba(190,255,215,0.6)"; ctx.lineWidth = 1.2; ctx.stroke();
  ctx.fillStyle = "#fff"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText(text, cx, by + h / 2 + 0.5);
  ctx.restore();
  return h + 4 * SCALE;
}

// 받았어요! 배지(도착 직후)
function drawArrival(cx, baseY, arr, now) {
  const life = arr.until - now, elapsed = ARRIVE_MS - life;
  const pop = elapsed < 260 ? 0.6 + 0.4 * (elapsed / 260) : 1;
  const a = life < 500 ? Math.max(0, life / 500) : 1;
  const fs = Math.round(20 * textScale() * pop);
  const rise = Math.min(1, elapsed / 300) * 6 * SCALE;
  ctx.save();
  ctx.globalAlpha = a;
  ctx.font = `${fs}px -apple-system, "Apple Color Emoji", sans-serif`;
  ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText(arr.icon + "❗", cx, baseY - 10 * SCALE - rise);
  ctx.restore();
}

function drawNameplate(cx, topY, u) {
  const far = !!(SCENE && SCENE.villages) && SCALE < 0.6;      // 멀리서 볼 때는 이름만 작게
  const label = far ? u._name : `${typeIcon(u._type)} ${u._name}`;
  ctx.font = `${Math.max(11, Math.round(13 * textScale()))}px -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif`;
  const padX = far ? 5 : 9, dotR = far ? 3 : 4, gap = far ? 4 : 7;
  const tw = ctx.measureText(label).width;
  const w = padX * 2 + dotR * 2 + gap + tw, h = far ? 17 : 22;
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

/* ---------- 끌어서 위치 옮기기(저장됨) ---------- */
const CUSTOM_KEY = "pv_pos_v1";
let customPos = loadCustomPos();     // vk -> {wx, wy}
let drag = null;                     // {v, dx, dy, moved}
let pan = null;                      // 빈 곳 드래그로 화면 이동 중 {x, y, cx, cy, moved}
let justDragged = false;            // 드래그 직후 click 억제
function loadCustomPos() {
  try { return new Map(Object.entries(JSON.parse(localStorage.getItem(CUSTOM_KEY) || "{}"))); }
  catch (e) { return new Map(); }
}
function saveCustomPos() { storeCustomPos(); pushLayout(); }
function storeCustomPos() {
  try { localStorage.setItem(CUSTOM_KEY, JSON.stringify(Object.fromEntries(customPos))); } catch (e) {}
}
const toWorldX = (mx) => (mx - OFFX) / SCALE;
const toWorldY = (my) => (my - OFFY) / SCALE;

// 마우스·터치·펜을 모두 받는 Pointer Events 를 쓴다(아이패드 사파리는 끌기 중 mouse 이벤트를 안 보낸다).
// 캔버스에 touch-action:none 이 있어야 브라우저가 스크롤로 가로채지 않는다(style.css).
const pointers = new Map();          // pointerId -> {x, y} (캔버스 좌표)
let pinch = null;                    // 두 손가락 확대/축소 {d, z, cx, cy}
const canvasXY = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
function startPinch() {
  const [a, b] = Array.from(pointers.values());
  pinch = { d: Math.max(10, Math.hypot(a.x - b.x, a.y - b.y)), z: ZOOM };
}
// 끌어다 놓은 자리를 기억한다. 외곽에 있는 주민은 외곽 자리로(그래야 다음 갱신 때 제자리로 돌아가지 않는다).
function rememberPos(v) {
  const vk = v.unit._vk, at = { wx: v.wx, wy: v.wy };
  if (outside.has(vk)) { if (!SCENE) { outside.set(vk, at); return; } at.out = true; }
  if (v.unit._home === "outside" && !v.cronActive) at.out = true;
  customPos.set(posKey(vk), at);
}
function endDrag() {
  if (drag && drag.moved) { saveCustomPos(); saveOutside(); justDragged = true; }   // 옮긴 경우만 저장
  if (pan && pan.moved) justDragged = true;
  drag = pan = null;
  canvas.style.cursor = "default";
}
canvas.addEventListener("pointerdown", (e) => {
  if (e.pointerType === "mouse" && e.button !== 0) return;
  const p = canvasXY(e);
  if (!pointers.size) justDragged = false;        // 터치는 끌기 뒤 click 이 안 올 수 있어, 새로 누를 때 푼다
  pointers.set(e.pointerId, p);
  try { canvas.setPointerCapture(e.pointerId); } catch (err) {}
  if (pointers.size === 2) { endDrag(); justDragged = true; startPinch(); return; }
  if (pointers.size > 2) return;
  const v = hitTest(p.x, p.y);
  const slop = e.pointerType === "mouse" ? 4 : 10;   // 손가락은 살짝 떨려도 '누르기'로 본다
  // 빈 곳을 끌면 지도처럼 화면을 옮긴다. 캐릭터는 잡은 지점이 튀지 않게 발 위치와의 차이를 기억한다.
  if (!v) pan = { x: p.x, y: p.y, cx: (Wc / 2 - OFFX) / SCALE, cy: (Hc / 2 - OFFY) / SCALE, slop, moved: false };
  else if (!v.unit._patrol) drag = { v, x: p.x, y: p.y, dx: sx(v.wx) - p.x, dy: sy(v.wy) - p.y, slop, moved: false };
});
canvas.addEventListener("pointermove", (e) => {
  const p = canvasXY(e);
  if (pointers.has(e.pointerId)) pointers.set(e.pointerId, p);
  if (pinch && pointers.size >= 2) {
    const [a, b] = Array.from(pointers.values());
    zoomTo(pinch.z * Math.hypot(a.x - b.x, a.y - b.y) / pinch.d, (a.x + b.x) / 2, (a.y + b.y) / 2);
    return;
  }
  const g = drag || pan;
  if (!g) {
    if (e.pointerType === "mouse") canvas.style.cursor = hitTest(p.x, p.y) ? "grab" : onWeatherBoard(p.x, p.y) ? "pointer" : "default";
    return;
  }
  if (!g.moved && Math.hypot(p.x - g.x, p.y - g.y) <= g.slop) return;
  g.moved = true;
  canvas.style.cursor = "grabbing";
  if (pan) {
    CAMX = pan.cx - (p.x - pan.x) / SCALE; CAMY = pan.cy - (p.y - pan.y) / SCALE;
    applyView();
    return;
  }
  const v = drag.v;
  v.courier = null; v.moveAnim = null; v.life = null;            // 옮기는 중엔 심부름·걷기 취소
  v.wx = toWorldX(p.x + drag.dx);
  v.wy = toWorldY(p.y + drag.dy);
  rememberPos(v);
});
function pointerEnd(e) {
  if (!pointers.delete(e.pointerId)) return;
  if (pinch) { if (!pointers.size) pinch = null; return; }   // 손가락을 모두 뗄 때까지 끌기로 이어지지 않게
  endDrag();
}
canvas.addEventListener("pointerup", pointerEnd);
canvas.addEventListener("pointercancel", pointerEnd);
canvas.addEventListener("click", (e) => {
  if (justDragged) { justDragged = false; return; }   // 방금 드래그였으면 패널 안 엶
  const r = canvas.getBoundingClientRect();
  const mx = e.clientX - r.left, my = e.clientY - r.top;
  const v = hitTest(mx, my);
  if (!v) {
    if (onWeatherBoard(mx, my)) { openWeather(); return; }
    const at = panel.hidden && ZOOM < 1.3 ? villageAt(toWorldX(mx), toWorldY(my)) : null;
    closePanel();
    if (at) focusVillage(at.key);          // 전체 보기에서 마을을 누르면 그 마을로
    return;
  }
  openResident(v);
});
// 더블클릭: 그 캐릭터를 자동 배치로 되돌린다(저장된 위치 삭제).
canvas.addEventListener("dblclick", (e) => {
  const r = canvas.getBoundingClientRect();
  const v = hitTest(e.clientX - r.left, e.clientY - r.top);
  if (!v) return;
  if (customPos.delete(posKey(v.unit._vk))) { saveCustomPos(); if (LAST_TOP) buildResidents(LAST_TOP, LAST_APPS); }
});
// 마우스 휠: 커서 위치를 중심으로 한 단계씩 확대/축소(연속 휠은 잠깐 간격을 둔다).
let _wheelAt = 0;
canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const now = Date.now();
  if (now - _wheelAt < 120 || Math.abs(e.deltaY) < 1) return;
  _wheelAt = now;
  const r = canvas.getBoundingClientRect();
  zoomStep(e.deltaY < 0 ? 1 : -1, e.clientX - r.left, e.clientY - r.top);
}, { passive: false });
document.getElementById("zoom-in").addEventListener("click", () => zoomStep(1));
document.getElementById("zoom-out").addEventListener("click", () => zoomStep(-1));
document.getElementById("zoom-reset").addEventListener("click", zoomReset);
// 키보드: + / - 단계 확대·축소, 0 원래 크기(입력창에 쓰는 중이면 무시).
window.addEventListener("keydown", (e) => {
  const t = e.target;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
  if (e.key === "+" || e.key === "=") { zoomStep(1); e.preventDefault(); }
  else if (e.key === "-" || e.key === "_") { zoomStep(-1); e.preventDefault(); }
  else if (e.key === "0") { zoomReset(); e.preventDefault(); }
});

/* ---------- 배경 고르기 ---------- */
let BG_LIST = [];
function bgLabel(src) {
  const s = SCENES.find((x) => x.test.test(src));
  if (s) return s.label;
  const n = src.replace(/^art\//, "").replace(/\.[a-z]+$/i, "");
  return n.replace(/^background[-_]?/, "배경 ");
}
function renderBgMenu() {
  const btn = document.getElementById("bg-toggle"), menu = document.getElementById("bg-menu");
  if (!btn || !menu) return;
  btn.hidden = BG_LIST.length < 2;              // 고를 게 하나뿐이면 숨김
  menu.innerHTML = BG_LIST.map((src) =>
    `<button class="bg-opt${src === BG_SRC ? " on" : ""}" data-src="${esc(src)}">`
    + `<img src="/${esc(src)}" alt="" loading="lazy"><span>${esc(bgLabel(src))}</span></button>`).join("");
}
function loadBgList() {
  fetch("/api/backgrounds").then((r) => r.json()).then((j) => {
    BG_LIST = Array.isArray(j && j.backgrounds) ? j.backgrounds : [];
    renderBgMenu();
  }).catch(() => {});
}
document.getElementById("bg-toggle").addEventListener("click", (e) => {
  e.stopPropagation();
  const menu = document.getElementById("bg-menu");
  if (menu.hidden) loadBgList();                // 새로 넣은 배경도 바로 보이게 열 때마다 다시 읽음
  const r = e.currentTarget.getBoundingClientRect();
  menu.style.top = Math.round(r.bottom + 6) + "px";
  menu.hidden = !menu.hidden;
});
document.getElementById("bg-menu").addEventListener("click", (e) => {
  const b = e.target.closest(".bg-opt");
  if (!b) return;
  setBackground(b.dataset.src, true);
  document.getElementById("bg-menu").hidden = true;
});
document.addEventListener("click", (e) => {
  const menu = document.getElementById("bg-menu");
  if (!menu.hidden && !e.target.closest("#bg-menu")) menu.hidden = true;
});
loadBgList();

document.getElementById("panel-close").addEventListener("click", closePanel);
function closePanel() { stopStatusPoll(); panel.hidden = true; selectedVk = null; }

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
// 텍스트를 이스케이프하되 http(s) URL 은 클릭 가능한 링크로 바꾼다(편지 링크용).
function linkify(s) {
  const parts = String(s == null ? "" : s).split(/(https?:\/\/[^\s]+)/g);
  return parts.map((p, i) => {
    if (i % 2 === 1) { const u = esc(p); return `<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`; }
    return esc(p);
  }).join("");
}
// 도착했지만 아직 비서가 대화창에 올리지 않은 편지들(비서가 우체통에서 확인할 때 한꺼번에 올림).
let _mailPending = [];
// 대기 중인 편지를 대화창에 올린다(비서가 띄워 줌). 비서가 없거나 바쁘면 바로 호출된다.
function flushMailPending() {
  if (!_mailPending.length) return;
  const items = _mailPending; _mailPending = [];
  for (const it of items) pushChat(it.from, it.to, it.q, it.a, true);
  if (!cfeedOpen && !feedOpen) openChatFeed();   // 비서가 대화창을 띄워 준다
}
// 비서를 우체통으로 보낸다. 비서가 없거나 이미 다른 일(심부름/외출/이동) 중이면 바로 올린다.
function dispatchSecretaryToMailbox() {
  const vk = secretaryVk();
  if (!vk) { flushMailPending(); return; }
  const v = residents.get(vk);
  if (!v || isOutside(v) || v.courier || v.moveAnim) { flushMailPending(); return; }
  if (v.mailrun) return;                          // 이미 가는 중 — 도착할 때 함께 확인
  v.mailrun = { start: (typeof performance !== "undefined" ? performance.now() : Date.now()), checked: false };
}
// 편지 도착 알림 — 우체통 토스트를 잠깐 띄운다(누르면 대화 기록 창을 연다).
let _mailToastTimer = null;
function mailboxPing(e) {
  mailFxAt = (typeof performance !== "undefined" ? performance.now() : Date.now());  // 우체통 캔버스 이펙트 시작
  let t = document.getElementById("mail-toast");
  if (!t) {
    t = document.createElement("div");
    t.id = "mail-toast"; t.className = "mail-toast";
    t.title = "눌러서 대화 기록 열기";
    t.addEventListener("click", () => { if (!cfeedOpen) openChatFeed(); t.classList.remove("show"); });
    document.body.appendChild(t);
  }
  const title = (e && e.say) ? e.say : "새 편지가 도착했어요";
  t.innerHTML = `<span class="mt-ic">📬</span><span class="mt-tx">${esc(title)}</span>`;
  t.classList.add("show");
  if (_mailToastTimer) clearTimeout(_mailToastTimer);
  _mailToastTimer = setTimeout(() => { t.classList.remove("show"); }, 5000);
}

function moodText(st) {
  return st === "hot" ? "🔥 매우 바쁨" : st === "busy" ? "⚡ 일하는 중"
    : st === "down" ? "⛔ 멈춤(실행 안 됨)" : st === "sleep" ? "😴 쉬는 중" : "🌿 한가함";
}

// 패널을 클릭한 캐릭터 바로 옆에 띄운다(일지·화면 밖을 피해 위치 보정).
function positionPanel(v) {
  const hit = v && v._hit;
  const vis = panel.style.visibility;
  panel.style.visibility = "hidden"; panel.hidden = false;   // 크기 측정용
  // 창 높이는 마을 화면(stage) 안으로 제한한다 — 넘치는 내용은 창 안에서 스크롤.
  panel.style.maxHeight = Math.max(160, Hc - 16) + "px";
  const cw = panel.offsetWidth, ch = panel.offsetHeight, pad = 8;
  const rightLimit = Wc - feedWidthPx() - pad;   // 일지 패널 영역은 피한다
  let left, top;
  if (hit) {
    left = hit.x + hit.w + 10;                    // 기본: 캐릭터 오른쪽
    if (left + cw > rightLimit) left = hit.x - cw - 10;   // 안 들어가면 왼쪽
    top = hit.y - 4;
  } else { left = rightLimit - cw; top = pad; }
  left = Math.max(pad, Math.min(left, rightLimit - cw));
  top = Math.max(pad, Math.min(top, Hc - ch - pad));
  panel.style.left = left + "px"; panel.style.top = top + "px"; panel.style.right = "auto";
  panel.style.visibility = vis || "";
}

// 긴 답변·상태 갱신으로 창 크기가 바뀌면 화면 안으로 다시 맞춘다. 아래쪽 캐릭터의 창이
// 화면 밖으로 늘어나 페이지가 밀려 올라가던 문제 방지(필요한 만큼만 위로 옮김).
if (typeof ResizeObserver === "function") {
  let _panelRO = 0;
  new ResizeObserver(() => {
    if (panel.hidden || _panelRO) return;
    _panelRO = requestAnimationFrame(() => { _panelRO = 0; repositionOpenPanel(); });
  }).observe(panel);
}

// 창 맨 위에 늘 보이는 얼굴·이름·상태
function panelHeadHtml(u) {
  const typeLabel = TYPE_ICON[u._type] ? u._type : (u._app ? "앱" : "프로세스");
  let web = "";
  if (u._web) {
    let local = false;
    try {
      const host = new URL(u._web).hostname.toLowerCase();
      local = host === "localhost" || /^10\./.test(host) || /^192\.168\./.test(host)
        || /^127\./.test(host) || /^172\.(1[6-9]|2\d|3[01])\./.test(host);
    } catch (e) {}
    const label = local ? "🌐 웹 열기 (집 안에서만)" : "🌐 웹 열기";
    web = `<a class="web-btn" href="${esc(u._web)}" target="_blank" rel="noopener noreferrer" title="${esc(u._web)}">${label}</a>`;
  }
  return `<img class="portrait" src="/art/${u._char}/portrait.png" alt="">
      <div>
        <h2>${typeIcon(u._type)} ${esc(u._name)}</h2>
        <div class="sub">${esc(typeLabel)} · ${moodText(u._state)}</div>
        ${web}
      </div>`;
}

function panelInfoHtml(u) {
  const st = u._state;
  let rows;
  if (u._app && u._schedule) {
    rows = `
      <div class="kv"><span class="k">일정</span><span class="v">${esc(u._schedule)}</span></div>
      <div class="kv"><span class="k">지금</span><span class="v">${u._cronWorking ? "⏰ 일하는 중" : u._cronReporting ? "📨 비서에게 보고하는 중" : "🏕 외곽에서 쉬는 중"}</span></div>
      <div class="kv"><span class="k">최근 보고</span><span class="v">${esc(u._lastRun || "아직 없음(최근 7일)")}</span></div>
      <p class="sub" style="margin-top:14px">예약 작업 주민입니다. 작업이 시작되면 마을에 들어와 일하고, 끝나면 비서에게 결과를 보고한 뒤 외곽으로 돌아갑니다.</p>`;
  } else if (u._app) {
    rows = `
      <div class="kv"><span class="k">위치(컨테이너)</span><span class="v">${esc(u._host || "로컬")}</span></div>
      <div class="kv"><span class="k">상태</span><span class="v">${u.running ? "실행 중" : "멈춤"}${u.running ? ` · ${u.instances}개 프로세스` : ""}</span></div>
      <div class="kv"><span class="k">CPU (코어 1개=100)</span><span class="v">${u.running ? fmtPct(u.cpu_percent) : "—"}</span></div>
      <div class="meter"><span style="width:${u.running ? Math.min(100, u.cpu_percent) : 0}%;background:${bucketColor(st)}"></span></div>`;
  } else {
    const word = KIND_WORD[u.guest_kind] || (u.guest_kind || "");
    const where = u.guest_kind === "host" ? "호스트 자체" : `${esc(u.guest_name || "?")} (${word} ${esc(u.guest_id || "?")})`;
    rows = `
      <div class="kv"><span class="k">실제 프로세스</span><span class="v">${esc(u.name)}${(u.instances > 1) ? ` · ${u.instances}개` : ""}</span></div>
      <div class="kv"><span class="k">위치</span><span class="v">${where}</span></div>
      <div class="kv"><span class="k">CPU (코어 1개=100)</span><span class="v">${fmtPct(u.cpu_percent)}${(u.instances > 1) ? " · 합계" : ""}</span></div>
      <div class="kv"><span class="k">머신 전체 대비</span><span class="v">${fmtPct(u.machine_percent)}</span></div>
      <div class="meter"><span style="width:${Math.min(100, u.cpu_percent)}%;background:${bucketColor(st)}"></span></div>
      <p class="sub" style="margin-top:14px">프로세스 이름만 표시됩니다(명령줄 인자는 미수집·읽기 전용).</p>`;
  }
  return `
    ${u._desc ? `<p class="desc">${esc(u._desc)}</p>` : ""}
    ${LIFE && LIFE.residents && LIFE.residents[u._base] ? `<p class="desc">💭 ${esc(LIFE.residents[u._base].persona)}</p>` : ""}
    ${rows}`;
}

// 클릭으로 열기. 위는 얼굴·이름(#phead), 그 아래 왼쪽은 주민이 가진 것만 담은 세로 탭 막대, 오른쪽은 내용.
//  - 프로필 탭: 정보(#pinfo) + 내보내기/불러오기
//  - MCP 탭: 실시간 상태(MCP). HTTP 로 조회하는 주민은 '상태' 탭으로 표시
//  - 대화 탭: litellm 대화창
//  - 친밀도 탭: 사이가 있는 주민 모두
// 정보 영역만 #pinfo 로 감싸, 데이터 갱신(refresh) 때 그 부분과 #phead 만 다시 그리고
// 상태창·대화 내역은 유지한다(입력 중이던 글이 날아가지 않게).
function openResident(v) {
  const u = v.unit;
  stopStatusPoll();
  selectedVk = u._vk;
  panel.classList.add("tabbed");
  const life = LIFE && LIFE.residents && LIFE.residents[u._base];
  const hasBonds = !!(life && Array.isArray(life.bonds) && life.bonds.length);
  const hasChat = u._hasChat && u._cid != null;
  const hasStatus = u._hasStatus && u._cid != null;
  const hasScan = u._hasScan && u._cid != null;
  const hasTrend = u._hasTrend && u._cid != null;
  const hasLog = !!u._hasLog, hasWork = !!u._hasWork, hasDraw = !!u._hasDraw, hasRouter = !!u._hasRouter, hasCooling = !!u._hasCooling;
  const tab = (pane, icon, name) => `<button class="ptab ptab-${pane}${pane === "profile" ? " active" : ""}" type="button" role="tab" id="tab-${pane}" aria-controls="pane-${pane}" data-pane="${pane}" aria-selected="${pane === "profile"}"><span class="pt-ic" aria-hidden="true">${icon}</span><span>${name}</span></button>`;
  panelBody.innerHTML =
    `<div class="pcard" id="phead">${panelHeadHtml(u)}</div>
     <div class="ptabs" role="tablist" aria-label="주민 정보">
       ${tab("profile", "👤", "프로필")}
       ${hasWork ? tab("work", "📋", "업무") + tab("debate", "⚖️", "토론") : ""}
       ${hasDraw ? tab("draw", "🎨", "그림") : ""}
       ${hasStatus ? (u._statusKind === "mcp" ? tab("status", "🔌", "MCP") : tab("status", "📡", "상태")) : ""}
       ${hasScan ? tab("scan", "🔎", "스캔") : ""}
       ${hasTrend ? tab("trend", "📈", "추이") : ""}
       ${hasRouter ? tab("router", "📶", "공유기") : ""}
       ${hasCooling ? tab("cooling", "🌡️", "과열") : ""}
       ${hasLog ? tab("log", "📓", "일지") + tab("guide", "🧰", "대응") : ""}
       ${hasChat ? tab("chat", "💬", "대화") : ""}
       ${hasBonds ? tab("bonds", "💗", "친밀도") : ""}
     </div>
     <div class="pmain"><div class="ppane" id="pane-profile" role="tabpanel" aria-labelledby="tab-profile"><div id="pinfo">${panelInfoHtml(u)}</div></div>
       ${hasStatus ? `<div class="ppane" id="pane-status" role="tabpanel" aria-labelledby="tab-status" hidden></div>` : ""}
       ${hasScan ? `<div class="ppane" id="pane-scan" role="tabpanel" aria-labelledby="tab-scan" hidden></div>` : ""}
       ${hasTrend ? `<div class="ppane" id="pane-trend" role="tabpanel" aria-labelledby="tab-trend" hidden></div>` : ""}
       ${hasRouter ? `<div class="ppane" id="pane-router" role="tabpanel" aria-labelledby="tab-router" hidden></div>` : ""}
       ${hasCooling ? `<div class="ppane" id="pane-cooling" role="tabpanel" aria-labelledby="tab-cooling" hidden></div>` : ""}
       ${hasLog ? `<div class="ppane" id="pane-log" role="tabpanel" aria-labelledby="tab-log" hidden></div><div class="ppane" id="pane-guide" role="tabpanel" aria-labelledby="tab-guide" hidden></div>` : ""}
       ${hasWork ? `<div class="ppane" id="pane-work" role="tabpanel" aria-labelledby="tab-work" hidden></div><div class="ppane" id="pane-debate" role="tabpanel" aria-labelledby="tab-debate" hidden></div>` : ""}
       ${hasDraw ? `<div class="ppane" id="pane-draw" role="tabpanel" aria-labelledby="tab-draw" hidden></div>` : ""}
       ${hasChat ? `<div class="ppane" id="pane-chat" role="tabpanel" aria-labelledby="tab-chat" hidden></div>` : ""}
       ${hasBonds ? `<div class="ppane" id="pane-bonds" role="tabpanel" aria-labelledby="tab-bonds" hidden>${bondsHtml(life.bonds)}</div>` : ""}</div>`;
  appendResidentActions(v, document.getElementById("pane-profile"));
  if (hasStatus) appendResidentStatus(v, document.getElementById("pane-status"));
  if (hasScan) appendResidentScan(v, document.getElementById("pane-scan"));
  if (hasTrend) appendResidentTrend(v, document.getElementById("pane-trend"));
  if (hasChat) appendResidentChat(v, document.getElementById("pane-chat"));
  wirePanelTabs();
  if (hasLog) wireLogTabs(u);
  if (hasWork) { wireWorkTab(); wireDebateTab(); }
  if (hasDraw) wireDrawTab();
  if (hasRouter) wireRouterTab();
  if (hasCooling) wireCoolingTab();
  panel.hidden = false;
  positionPanel(v);
}

// 대응 문서(마크다운)를 제목·목록·코드만 살려 보여 준다. 글자는 모두 esc 를 거친다.
function guideHtml(md) {
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  let code = null;
  const out = [];
  for (const line of String(md).split("\n")) {
    if (line.startsWith("```")) {
      if (code) { out.push(`<pre>${esc(code.join("\n"))}</pre>`); code = null; } else code = [];
    } else if (code) code.push(line);
    else if (/^#{1,3} /.test(line)) out.push(`<h3>${inline(line.replace(/^#+ /, ""))}</h3>`);
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (code) out.push(`<pre>${esc(code.join("\n"))}</pre>`);
  return out.join("");
}

// [일지]: 그 주민이 한 일(날마다 한 파일), [대응]: 문제가 생겼을 때 할 일. 탭을 누를 때마다 새로 받는다.
function wireLogTabs(u) {
  const get = async (path) => (await fetch(path + encodeURIComponent(u._base), { cache: "no-store" })).json();
  const pane = document.getElementById("pane-log"), guide = document.getElementById("pane-guide");
  const loadLog = async (day) => {
    let j;
    try { j = await get(`/api/daylog?day=${day || ""}&name=`); } catch (e) { j = { error: "연결 실패" }; }
    if (!pane.isConnected) return;
    if (!j.ok) { pane.innerHTML = `<p class="log-msg">⚠ ${esc(j.error || "로그인이 필요합니다")}</p>`; return; }
    if (!j.days.length) { pane.innerHTML = `<p class="log-msg">아직 남긴 기록이 없어요.</p>`; return; }
    const hm = (ts) => new Date(ts * 1000).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
    pane.innerHTML = `<select class="log-day" aria-label="날짜">${j.days.map((d) => `<option${d === j.day ? " selected" : ""}>${esc(d)}</option>`).join("")}</select>`
      + j.open.map((o) => `<p class="log-open">⏳ 아직 하는 중: ${esc(hm(o.since))}부터 · ${esc(o.text)}</p>`).join("")
      + `<ul class="log-list">${j.lines.slice().reverse().map((l) => `<li><time>${esc(l.t.slice(0, 5))}</time> <b>${esc(l.kind)}</b> ${esc(l.text)}</li>`).join("")}</ul>`;
    pane.querySelector(".log-day").addEventListener("change", (e) => loadLog(e.target.value));
    repositionOpenPanel();
  };
  const loadGuide = async () => {
    let j;
    try { j = await get("/api/runbook?name="); } catch (e) { j = { error: "연결 실패" }; }
    if (!guide.isConnected) return;
    guide.innerHTML = j.ok ? (j.text ? `<div class="guide">${guideHtml(j.text)}</div>` : `<p class="log-msg">대응 문서가 아직 없어요.</p>`)
      : `<p class="log-msg">⚠ ${esc(j.error || "로그인이 필요합니다")}</p>`;
    repositionOpenPanel();
  };
  document.getElementById("tab-log").addEventListener("click", () => loadLog());
  document.getElementById("tab-guide").addEventListener("click", loadGuide);
}

// 문지기 [공유기] 탭: 공유기 원격 관리 포트를 보고, 승인번호를 넣어 켜고 끈다. 탭을 누를 때 새로 읽는다.
function wireRouterTab() {
  const pane = document.getElementById("pane-router");
  let busy = false;
  const draw = (d, err) => {
    const known = d && d.ok;
    pane.innerHTML = `<div class="pc-head pc-head-row"><span>📶 공유기 원격 관리</span><button class="ps-refresh" type="button">새로고침</button></div>`
      + (known ? `<p class="rt-state ${d.on ? "on" : ""}">${d.on ? "🔓 켜짐" : "🔒 꺼짐"} · ${d.https ? `HTTPS ${esc(d.https_port)}` : `포트 ${esc(d.port)}`}</p>
        <p class="wk-dim">${d.on ? "집 밖 누구나 공유기 로그인 화면을 열 수 있어요. 다 쓰면 꺼 주세요." : "집 밖에서는 공유기 관리 화면을 열 수 없어요."}</p>
        <form class="wk-pin"><input class="pc-input" type="password" inputmode="numeric" autocomplete="off" placeholder="승인번호" aria-label="승인번호"><button class="pc-send" type="submit">${d.on ? "끄기" : "켜기"}</button></form>` : "")
      + `<p class="wk-err" role="alert"${err ? "" : " hidden"}>⚠ ${esc(err || "")}</p>`;
    pane.querySelector(".ps-refresh").addEventListener("click", load);
    const form = pane.querySelector("form");
    if (form) form.addEventListener("submit", (e) => {
      e.preventDefault();
      const pin = form.querySelector("input").value;
      if (!pin || busy) return;
      if (!d.on && !confirm("공유기 관리 화면을 인터넷에 열까요? 암호화되지 않은 접속이라 꼭 필요할 때만 켜세요.")) return;
      call({ on: !d.on, pin }, d);
    });
    repositionOpenPanel();
  };
  const call = async (payload, before) => {
    if (busy) return;
    busy = true;
    for (const x of pane.querySelectorAll("button, input")) x.disabled = true;
    if (payload) pane.querySelector(".pc-send").textContent = "바꾸는 중…";
    else pane.innerHTML = `<p class="log-msg">공유기에 물어보는 중…</p>`;
    let d;
    try {
      const r = await fetch("/api/router", payload
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : { cache: "no-store" });
      d = await r.json();
    } catch (e) { d = { ok: false, error: "연결 실패" }; }
    busy = false;
    if (!pane.isConnected) return;
    if (d.ok) draw(d); else draw(before, d.error || "불러오지 못했어요");
  };
  const load = () => call();
  document.getElementById("tab-router").addEventListener("click", load);
}

// 마을 의사 [과열] 탭: CPU 가 계속 뜨거우면 덜 쓰는 앱부터 멈추는 옵션. 실제 일은 호스트가 1분마다 한다.
function wireCoolingTab() {
  const pane = document.getElementById("pane-cooling");
  let busy = false;
  const clock = (s) => new Date(s * 1000).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
  const draw = (d, err) => {
    const known = d && d.ok, held = known ? d.apps.filter((a) => a.held) : [];
    pane.innerHTML = `<div class="pc-head pc-head-row"><span>🌡️ 과열 대응</span><button class="ps-refresh" type="button">새로고침</button></div>`
      + (known ? `<label class="cl-main"><input type="checkbox" data-set="on"${d.on ? " checked" : ""}><span>뜨거우면 덜 쓰는 앱부터 멈추기</span></label>
        <p class="wk-dim">${d.fresh ? `지금 CPU ${esc(d.temp)}°C · ` : ""}5분 평균이 기준을 넘으면 하나씩 멈추고, 기준보다 15도 낮게 식으면 다시 켜요. 바꾼 것은 1분 안에 적용돼요.</p>
        <label class="cl-limit">기준 온도 <select data-set="limit">${d.limits.map((x) => `<option value="${x}"${x === d.limit ? " selected" : ""}>${x}°C</option>`).join("")}</select></label>
        ${d.snooze * 1000 > Date.now() ? `<p class="wk-dim">⏸ ${clock(d.snooze)} 까지는 새로 멈추지 않아요.</p>` : ""}
        <p class="cl-title">멈춰도 되는 앱 <span class="wk-dim">덜 쓰는 순서</span></p>
        <ul class="cl-list">${d.apps.map((a) => `<li><label><input type="checkbox" data-app="${esc(a.key)}"${d.allow[a.key] ? " checked" : ""}><span><b>${esc(a.name)}</b>${a.held ? ` <em>${clock(a.held)} 부터 멈춤</em>` : ""}
          <small>최근 7일 ${a.hours == null ? "기록 없음" : `${esc(a.hours)}시간 씀`}${d.fresh && a.cpu != null ? ` · CPU ${esc(a.cpu)}%` : ""}</small>
          ${d.on && d.fresh && d.allow[a.key] && a.why ? `<small>${esc(a.why)}</small>` : ""}${a.note ? `<small>${esc(a.note)}</small>` : ""}</span></label></li>`).join("")}</ul>
        ${held.length ? `<button class="pc-send cl-resume" type="button">지금 모두 다시 켜기 (1시간 동안 멈추지 않음)</button>` : ""}
        ${d.log.length ? `<p class="cl-title">최근 기록</p><ul class="cl-log">${d.log.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}` : "")
      + `<p class="wk-err" role="alert"${err ? "" : " hidden"}>⚠ ${esc(err || "")}</p>`;
    pane.querySelector(".ps-refresh").addEventListener("click", load);
    for (const x of pane.querySelectorAll("[data-set], [data-app]")) x.addEventListener("change", () =>
      call(x.dataset.app ? { allow: { [x.dataset.app]: x.checked } } : x.dataset.set === "on" ? { on: x.checked } : { limit: Number(x.value) }, d));
    const again = pane.querySelector(".cl-resume");
    if (again) again.addEventListener("click", () => call({ resume: true }, d));
    repositionOpenPanel();
  };
  const call = async (payload, before) => {
    if (busy) return;
    busy = true;
    for (const x of pane.querySelectorAll("button, input, select")) x.disabled = true;
    if (!payload) pane.innerHTML = `<p class="log-msg">불러오는 중…</p>`;
    let d;
    try {
      const r = await fetch("/api/cooling", payload
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : { cache: "no-store" });
      d = await r.json();
    } catch (e) { d = { ok: false, error: "연결 실패" }; }
    busy = false;
    if (!pane.isConnected) return;
    if (d.ok) draw(d); else draw(before, d.error || "불러오지 못했어요");
  };
  const load = () => call();
  document.getElementById("tab-cooling").addEventListener("click", load);
}

// 비서 [업무] 탭: 일을 시키면 클로드가 나눠 맡기고 검토해 돌려준다. 운영을 바꾸는 일은 여기서 승인번호를 넣어야 실행된다.
const WORK_STATE = { queued: "⏳ 차례 기다림", running: "🔨 하는 중", waiting: "🙋 승인 필요", done: "✅ 끝남", failed: "⚠️ 못 끝냄", stopped: "⏹ 멈춤" };
const WORK_ASK = { rejected: "거절함", running: "실행 중…", done: "✅ 실행함", error: "⚠️ 실행 실패" };
let workTimer = null;
function wireWorkTab() {
  const pane = document.getElementById("pane-work");
  let open = null, shown = "", turn = 0, busy = false;
  const el = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text != null) x.textContent = text; return x; };
  const button = (cls, text, fn) => { const b = el("button", cls, text); b.type = "button"; b.addEventListener("click", fn); return b; };
  pane.innerHTML = `<div class="pc-head pc-head-row"><span></span><span class="wk-acts"></span></div><div class="wk-body" aria-live="polite"></div><p class="wk-err" role="alert" hidden></p>`
    + `<form class="wk-form"><textarea class="pc-input" rows="3" maxlength="6000" aria-label="시킬 일"></textarea><button class="pc-send" type="submit">맡기기</button></form>`;
  const head = pane.querySelector(".pc-head span"), acts = pane.querySelector(".wk-acts"), body = pane.querySelector(".wk-body");
  const err = pane.querySelector(".wk-err"), form = pane.querySelector("form"), input = form.querySelector("textarea");
  const fail = (t) => { err.hidden = !t; err.textContent = t ? "⚠ " + t : ""; };
  const go = (id) => { open = id; shown = ""; input.value = ""; fail(""); body.textContent = "불러오는 중…"; load(); };

  const drawList = (jobs) => {
    head.textContent = "📋 비서에게 업무 지시"; acts.textContent = "";
    input.placeholder = "예: 어제 백업이 잘 됐는지 확인하고 문제가 있으면 고쳐 줘";
    if (!jobs.length) body.append(el("p", "pc-hint", "시킬 일을 적어 주세요. 클로드가 코덱스, 제미나이와 나눠 하고 검토한 결과를 알려 드려요."));
    for (const j of jobs) {
      const b = button("wk-job", null, () => go(j.id));
      b.append(el("span", "wk-title", `${j.id}. ${j.title}`), el("span", "wk-state", (WORK_STATE[j.state] || j.state) + (j.state === "running" && j.step ? ` · ${j.step}` : "")));
      body.append(b);
    }
  };
  const drawAsk = (p) => {
    const box = el("div", "wk-ask" + (p.state === "pending" ? " on" : ""));
    box.append(el("b", "", (p.state === "pending" ? "🙋 승인 요청: " : "승인 요청: ") + p.title), el("p", "", p.reason), el("pre", "", p.show));
    if (p.url) { const a = el("a", "", "PR 내용 보기"); a.href = p.url; a.target = "_blank"; a.rel = "noopener"; box.append(a); }
    if (p.undo) box.append(el("p", "wk-dim", "되돌리기: " + p.undo));
    if (p.state !== "pending") {
      box.append(el("p", "wk-dim", WORK_ASK[p.state] || p.state));
      if (p.result) { const d = el("details"); d.append(el("summary", "", "실행 결과"), el("pre", "", p.result)); box.append(d); }
      return box;
    }
    const f = el("form", "wk-pin"), pin = el("input", "pc-input"), ok = el("button", "pc-send", "승인하고 실행");
    pin.type = "password"; pin.inputMode = "numeric"; pin.autocomplete = "off"; pin.placeholder = "승인번호"; pin.setAttribute("aria-label", "승인번호"); pin.dataset.ask = p.id;
    f.append(pin, ok, button("wk-no", "거절", () => send({ id: open, reject: p.id })));
    f.addEventListener("submit", (e) => { e.preventDefault(); if (pin.value) send({ id: open, approve: p.id, pin: pin.value }); });
    box.append(f);
    return box;
  };
  const drawJob = (j) => {
    head.textContent = `${j.id}번 · ${WORK_STATE[j.state] || j.state}`; acts.textContent = "";
    const going = j.state === "queued" || j.state === "running";
    acts.append(button("ps-refresh", "목록", () => go(null)), going ? button("ps-refresh", "멈추기", () => confirm("이 업무를 멈출까요?") && send({ id: j.id, stop: true }))
      : button("ps-refresh", "지우기", () => confirm("이 업무를 목록에서 지울까요?") && send({ id: j.id, delete: true })));
    input.placeholder = "덧붙이거나 이어서 시킬 말";
    const log = el("div", "pc-log");
    for (const m of j.messages) log.append(el("div", m.role === "note" ? "pc-hint" : "pc-msg " + (m.role === "user" ? "me" : "bot"), m.content));
    if (going) log.append(el("div", "pc-msg bot pc-step", (j.step || "차례를 기다리는 중") + "…"));
    body.append(log);
    for (const p of j.prs) { const a = el("a", "wk-pr", `🔗 ${p.project} PR #${p.number}`); a.href = p.url; a.target = "_blank"; a.rel = "noopener"; body.append(a); }
    const crew = Object.entries(j.crew).map(([k, n]) => `${k} ${n}번`).join(", ");
    if (crew) body.append(el("p", "wk-dim", "나눠 맡긴 일: " + crew));
    for (const p of j.proposals) body.append(drawAsk(p));
    log.scrollTop = log.scrollHeight;
  };
  const draw = (d) => {
    const key = JSON.stringify(d);
    if (key === shown) return;
    shown = key;
    const pin = body.querySelector("[data-ask]:focus"), kept = [...body.querySelectorAll("[data-ask]")].map((x) => [x.dataset.ask, x.value]);
    const at = pin && pin.dataset.ask;
    body.textContent = "";
    d.job ? drawJob(d.job) : drawList(d.jobs || []);
    for (const [id, v] of kept) { const x = body.querySelector(`[data-ask="${id}"]`); if (x) { x.value = v; if (id === at) x.focus(); } }
    repositionOpenPanel();
  };
  const call = async (payload) => {
    const my = ++turn;
    clearTimeout(workTimer);
    let d;
    try {
      const r = await fetch("/api/work" + (payload || !open ? "" : "?id=" + open), payload
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : { cache: "no-store" });
      d = await r.json();
    } catch (e) { d = { ok: false, error: "연결 실패" }; }
    if (!pane.isConnected || my !== turn) return null;
    if (d.ok) { open = d.job ? d.job.id : null; draw(d); if (payload) fail(""); }
    else { if (body.textContent === "불러오는 중…") body.textContent = ""; fail(d.error || "불러오지 못했어요"); }
    if (!pane.hidden) workTimer = setTimeout(load, d.job && /queued|running/.test(d.job.state) ? 2500 : 8000);
    return d;
  };
  const load = () => { if (!pane.hidden && !busy) call(); };
  const send = async (payload) => {
    if (busy) return false;
    busy = true;
    for (const b of pane.querySelectorAll("button")) b.disabled = true;
    const d = await call(payload);
    busy = false;
    for (const b of pane.querySelectorAll("button")) b.disabled = false;
    if (payload.pin) for (const x of body.querySelectorAll("[data-ask]")) x.value = "";
    return !!(d && d.ok);
  };
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (text && await send(open ? { id: open, text } : { text })) input.value = "";
  });
  document.getElementById("tab-work").addEventListener("click", load);
}

// 외부(디스코드 등)에서 온 캐릭터 대화(ask)가 도착하면 그 주민의 대화창을 띄우고,
// 주고받은 내용을 대화 로그에 남긴다. 이미 그 주민 창이 열려 있으면 로그만 갱신.
function showAskConversation(v, question, answer) {
  const u = v && v.unit;
  if (!u || !u._hasChat || u._cid == null) return;
  const cid = u._cid;
  const hist = chatHist.get(cid) || [];
  if (question) hist.push({ role: "user", content: String(question) });
  if (answer) hist.push({ role: "assistant", content: String(answer) });
  chatHist.set(cid, hist);
  if (selectedVk !== u._vk || panel.hidden) openResident(v);   // 대화창 띄우기
  const tab = panelBody.querySelector('.ptab[data-pane="chat"]');
  if (tab) tab.click();                                        // 대화 탭 활성화
  renderChatLog(cid);
}

// 프로필/MCP(상태)/대화 탭 전환 배선.
function wirePanelTabs() {
  const tabs = Array.from(panelBody.querySelectorAll(".ptab"));
  for (const t of tabs) t.addEventListener("click", () => {
    const pane = t.getAttribute("data-pane");
    for (const x of tabs) {
      x.classList.toggle("active", x === t);
      x.setAttribute("aria-selected", x === t ? "true" : "false");
    }
    for (const name of ["profile", "status", "scan", "trend", "router", "cooling", "log", "guide", "work", "debate", "draw", "chat", "bonds"]) {
      const el = document.getElementById("pane-" + name);
      if (el) el.hidden = pane !== name;
    }
    if (pane === "chat") {
      const log = document.getElementById("pc-log"); if (log) log.scrollTop = log.scrollHeight;
      const inp = document.getElementById("pc-input"); if (inp) inp.focus();
    }
    repositionOpenPanel();   // 탭에 따라 높이가 바뀌므로 화면 안으로 다시 보정
  });
}

// 캐릭터 상태창 하단에 명령 버튼을 붙인다. 외곽에 나가 있으면 '불러오기', 아니면 '내보내기'.
function appendResidentActions(v, container) {
  if (!v.unit._app) return;   // 자동 생성 주민은 늘 외곽에서만 지냄 — 내보내기/불러오기 없음
  const vk = v.unit._vk, out = outside.has(vk);
  const box = document.createElement("div");
  box.className = "pactions";
  const btn = document.createElement("button");
  btn.className = "act-btn" + (out ? " act-call" : "");
  btn.textContent = out ? "🏠 마을로 불러오기" : "🚶 외곽으로 내보내기";
  btn.title = out ? "이 주민을 마을로 다시 걸어오게 합니다" : "일 없는 주민을 마을 밖 외곽으로 걸어 내보냅니다";
  btn.addEventListener("click", () => {
    const vv = residents.get(vk);
    if (vv) { out ? callBack(vv) : sendOutside(vv); }
    closePanel();   // 걸어가는 모습이 보이도록 창을 닫는다
  });
  box.appendChild(btn);
  if (v.unit._canRun && !(SHARED && !SHARED.editable)) appendRunButton(v.unit, box);   // 집 밖 접속에는 안 보임
  (container || panelBody).appendChild(box);
}
// 크론 주민: 예약 시각을 기다리지 않고 지금 한 번 실행. 시작·완료는 주민이 평소처럼 비서에게 보고한다.
function appendRunButton(u, box) {
  const btn = document.createElement("button"), msg = document.createElement("div");
  btn.className = "act-btn act-run"; btn.type = "button"; btn.textContent = "▶ 수동 실행";
  btn.title = "예약된 작업을 지금 한 번 실행합니다";
  msg.className = "act-msg"; msg.setAttribute("role", "status");
  btn.addEventListener("click", async () => {
    if (!confirm(`'${u._base}' 작업을 지금 실행할까요?`)) return;
    btn.disabled = true; msg.textContent = "실행하는 중…";
    let j = null;
    try {
      const r = await fetch("/api/cron/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: u._cid }) });
      j = await r.json();
    } catch (e) {}
    const rs = (j && j.results) || [], ok = rs.filter((x) => x.ok).map((x) => x.host);
    const lines = rs.filter((x) => !x.ok).map((x) => `⚠️ ${x.host}: ${x.error}`);
    if (ok.length) lines.unshift(`✅ ${ok.join(", ")}에서 시작했어요. 끝나면 비서에게 보고합니다.`);
    msg.textContent = lines.join("\n") || "⚠️ " + ((j && j.error) || "서버에 연결하지 못했어요");
    btn.disabled = false;
    repositionOpenPanel();
  });
  box.append(btn, msg);
}

/* ---------- 캐릭터 상태(MCP/HTTP) + 대화(litellm) ----------
 * 로스터에 status/chat 가 설정된 주민만 세부창에 '상태'·'대화' 영역을 보여 준다.
 * 엔드포인트·키는 서버가 들고 있고, 프런트는 cid(id) 로만 /api/status·/api/chat 를 부른다.
 */
let statusTimer = null;
const chatHist = new Map();          // cid -> [{role,content}]  (세션 동안 대화 내역 유지)

function stopStatusPoll() { if (statusTimer) { clearInterval(statusTimer); statusTimer = null; } }

// MCP/HTTP 실시간 상태 섹션. 열려 있는 동안 status_refresh 주기로 /api/status 를 폴링.
function appendResidentStatus(v, container) {
  const u = v.unit;
  if (!u._hasStatus || u._cid == null) return;
  const box = document.createElement("div");
  box.className = "pstatus";
  // MCP 로 연결된 주민은 즉시 다시 조회하는 'MCP 갱신' 버튼을 단다(HTTP 상태는 버튼 없이 자동 폴링).
  const refreshBtn = (u._statusKind === "mcp")
    ? `<button class="ps-refresh" id="ps-refresh" type="button" title="MCP 다시 조회">↻ MCP 갱신</button>`
    : "";
  box.innerHTML = `<div class="ps-head"><span class="ps-label">${esc(u._statusLabel || "현재 상태")}</span>`
    + refreshBtn
    + `<span class="ps-dot" id="ps-dot"></span></div>`
    + `<pre class="ps-body" id="ps-body">불러오는 중…</pre>`;
  (container || panelBody).appendChild(box);
  const cid = u._cid;
  const load = async () => {
    const dot = document.getElementById("ps-dot"), body = document.getElementById("ps-body");
    if (!body) return;   // 패널이 바뀌었으면 중단
    try {
      const j = await (await fetch("/api/status?id=" + encodeURIComponent(cid), { cache: "no-store" })).json();
      if (!document.getElementById("ps-body")) return;
      if (j.ok && j.stale) {   // 조회가 늦어/실패해 직전 성공 값을 보여 주는 중
        body.textContent = `⏳ 응답이 늦어 ${j.stale}초 전 값을 보여 줍니다\n\n` + (j.text || "(내용 없음)");
        if (dot) dot.className = "ps-dot warn";
      } else if (j.ok) { body.textContent = j.text || "(내용 없음)"; if (dot) dot.className = "ps-dot ok"; }
      else { body.textContent = "⚠ " + (j.error || "상태를 가져오지 못했습니다"); if (dot) dot.className = "ps-dot bad"; }
    } catch (e) {
      if (document.getElementById("ps-body")) { body.textContent = "⚠ 연결 실패"; if (dot) dot.className = "ps-dot bad"; }
    }
  };
  const rb = document.getElementById("ps-refresh");
  if (rb) rb.addEventListener("click", () => {
    rb.disabled = true; rb.classList.add("spin");
    const dot = document.getElementById("ps-dot"); if (dot) dot.className = "ps-dot";
    load().finally(() => { rb.disabled = false; rb.classList.remove("spin"); });
  });
  load();
  stopStatusPoll();
  statusTimer = setInterval(load, Math.max(2, u._statusRefresh || 6) * 1000);
}

// 스캔 현황 탭(Plex·샤이니). 탭이 보이는 동안만 10초마다 다시 묻고, 창이 바뀌면 저절로 멈춘다.
function appendResidentScan(v, pane) {
  const cid = v.unit._cid;
  pane.innerHTML = `<div class="scan-body" role="status">불러오는 중…</div>`;
  const body = pane.firstChild;
  let busy = false;
  const draw = (b) => {
    const state = ["run", "warn"].includes(b.state) ? b.state : "idle";
    const pct = b.progress == null ? null : Math.max(0, Math.min(100, Number(b.progress) || 0));
    return `<section class="scan-block"><div class="scan-head"><span class="scan-dot ${state}"></span>${esc(b.title)}</div>`
      + (pct == null ? "" : `<div class="meter"><span style="width:${pct}%"></span></div>`)
      + (b.rows || []).map((r) => `<div class="kv"><span class="k">${esc(r[0])}</span><span class="v">${esc(r[1])}</span></div>`).join("")
      + `</section>`;
  };
  const load = async () => {
    if (busy) return;
    busy = true;
    try {
      const j = await (await fetch("/api/scan?id=" + encodeURIComponent(cid), { cache: "no-store" })).json();
      if (j.ok) body.innerHTML = (j.blocks || []).map(draw).join("");
      else body.textContent = "⚠ " + (j.error || "스캔 현황을 가져오지 못했습니다");
    } catch (e) { body.textContent = "⚠ 연결 실패"; }
    busy = false;
  };
  load();
  const timer = setInterval(() => {
    if (!pane.isConnected || panel.hidden) { clearInterval(timer); return; }
    if (!pane.hidden) load();
  }, 10000);
}

// 추이 탭(기록관). 줄 = [유닉스초, CPU 온도, 열 제한 %, CPU %, 메모리 %, 경보 단계], 10분 간격, 값은 null 일 수 있다.
const TREND_ROWS = [["CPU 온도", "°C", 40, 100], ["열로 느려진 시간", "%", 0, 100], ["CPU 사용", "%", 0, 100],
  ["메모리 사용", "%", 0, 100], ["경보 단계", "단계", 0, 5]];
const TREND_GAP = 1500;      // 이보다 벌어지면(초) 기록이 끊긴 것 — 선을 잇지 않는다
function appendResidentTrend(v, pane) {
  const cid = v.unit._cid;
  let days = 1, rows = [], from = 0, to = 1, busy = false;
  pane.innerHTML = `<div class="trend-ctl" role="group" aria-label="기간">`
    + [[1, "24시간"], [7, "7일"], [14, "14일"]].map(([d, t]) => `<button type="button" data-d="${d}" aria-pressed="${d === 1}">${t}</button>`).join("")
    + `</div><div class="trend-msg" role="status">불러오는 중…</div><div class="trend-plots" hidden>`
    + TREND_ROWS.map(([name, unit, lo, hi]) => `<div class="trend-row"><div class="trend-head"><span>${name}</span><span class="trend-val"></span></div>`
      + `<div class="trend-plot"><svg viewBox="0 0 300 54" preserveAspectRatio="none" role="img" aria-label="${name} 추이"><path class="trend-line"/></svg>`
      + `<i class="trend-x" hidden></i><span class="trend-hi">${hi}</span><span class="trend-lo">${lo}</span></div></div>`).join("")
    + `<div class="trend-foot"><span></span><span></span><span></span></div></div>`;
  const msg = pane.querySelector(".trend-msg"), plots = pane.querySelector(".trend-plots");
  const vals = [...pane.querySelectorAll(".trend-val")], lines = [...pane.querySelectorAll(".trend-line")];
  const marks = [...pane.querySelectorAll(".trend-x")], foot = [...pane.querySelectorAll(".trend-foot span")];
  const two = (n) => String(n).padStart(2, "0");
  const when = (t) => { const d = new Date(t * 1000); return `${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`; };
  const withUnit = (n, unit) => unit === "단계" ? `${n}단계` : `${n}${unit}`;
  const summary = () => {
    TREND_ROWS.forEach(([, unit], i) => {
      const a = rows.map((r) => r[i + 1]).filter((n) => n != null);
      vals[i].textContent = a.length ? `지금 ${withUnit(a[a.length - 1], unit)} · `
        + (unit === "단계" ? "" : `평균 ${Math.round(a.reduce((x, y) => x + y, 0) / a.length)} · `) + `최고 ${Math.max(...a)}` : "아직 기록 없음";
    });
    marks.forEach((m) => { m.hidden = true; });
    foot[1].textContent = "";
  };
  const draw = (all) => {
    to = Date.now() / 1000; from = to - days * 86400;
    rows = all.filter((r) => Array.isArray(r) && r[0] >= from && r[0] <= to);
    TREND_ROWS.forEach(([, unit, lo, hi], i) => {
      let d = "", prev = null;
      for (const r of rows) {
        const n = r[i + 1];
        if (n == null) { prev = null; continue; }
        const x = ((r[0] - from) / (to - from) * 300).toFixed(2);
        const y = (52 - (Math.max(lo, Math.min(hi, n)) - lo) / (hi - lo) * 50).toFixed(1);
        if (prev == null || r[0] - prev > TREND_GAP) d += `M${x} ${y}h0.01`;     // 혼자 있는 점도 보이게
        else d += unit === "단계" ? `H${x}V${y}` : `L${x} ${y}`;
        prev = r[0];
      }
      lines[i].setAttribute("d", d);
    });
    foot[0].textContent = when(from); foot[2].textContent = "지금";
    summary();
  };
  let all = [];
  const load = async () => {
    if (busy) return;
    busy = true;
    try {
      const j = await (await fetch("/api/trend?id=" + encodeURIComponent(cid), { cache: "no-store" })).json();
      if (j.ok && Array.isArray(j.rows)) {
        const first = plots.hidden;
        all = j.rows; msg.textContent = ""; plots.hidden = false;
        if (first || !marks.some((m) => !m.hidden)) draw(all);     // 짚어 보는 중에는 다시 그리지 않는다
        if (first) repositionOpenPanel();
      } else msg.textContent = "⚠ " + (j.error || "기록을 가져오지 못했습니다");
    } catch (e) { msg.textContent = "⚠ 연결 실패"; }
    busy = false;
  };
  pane.querySelectorAll(".trend-ctl button").forEach((b) => b.addEventListener("click", () => {
    days = Number(b.dataset.d);
    pane.querySelectorAll(".trend-ctl button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    draw(all);
  }));
  const point = (e) => {
    if (!rows.length) return;
    const box = marks[0].parentNode.getBoundingClientRect();
    const t = from + (e.clientX - box.left) / box.width * (to - from);
    const r = rows.reduce((a, b) => Math.abs(b[0] - t) < Math.abs(a[0] - t) ? b : a);
    marks.forEach((m) => { m.hidden = false; m.style.left = (r[0] - from) / (to - from) * 100 + "%"; });
    TREND_ROWS.forEach(([, unit], i) => { vals[i].textContent = r[i + 1] == null ? "기록 없음" : withUnit(r[i + 1], unit); });
    foot[1].textContent = when(r[0]);
  };
  plots.addEventListener("pointermove", point);
  plots.addEventListener("pointerdown", point);
  plots.addEventListener("pointerleave", summary);
  plots.addEventListener("pointercancel", summary);
  load();
  const timer = setInterval(() => {
    if (!pane.isConnected || panel.hidden) { clearInterval(timer); return; }
    if (!pane.hidden) load();
  }, 60000);
}

// litellm 대화창. chat 설정이 있는 주민만. 대화 내역은 cid 별로 세션 동안 유지.
function appendResidentChat(v, container) {
  const u = v.unit;
  if (!u._hasChat || u._cid == null) return;
  if (u._chatPrivate) { appendPrivateChat(v, container); return; }
  const cid = u._cid;
  if (!chatHist.has(cid)) chatHist.set(cid, []);
  const box = document.createElement("div");
  box.className = "pchat";
  box.innerHTML = `<div class="pc-head">💬 ${esc(u._name)}에게 말 걸기</div>`
    + `<div class="pc-log" id="pc-log"></div>`
    + `<form class="pc-form" id="pc-form" autocomplete="off">`
    + `<input class="pc-input" id="pc-input" type="text" placeholder="메시지를 입력…" maxlength="2000">`
    + `<button class="pc-send" id="pc-send" type="submit">보내기</button></form>`;
  (container || panelBody).appendChild(box);
  renderChatLog(cid);
  const form = document.getElementById("pc-form");
  form.addEventListener("submit", (e) => { e.preventDefault(); sendChat(cid); });
}

/* 로그인한 사람하고만 이야기하는 주민(클로드). 답이 몇 분 걸릴 수 있어 질문을 접수해 두고 진행 상황을 받아 본다.
 * 대화는 서버 쪽에 남아 있어 창을 닫거나 다른 기기에서 열어도 이어진다. */
let privateTimer = null;
function appendPrivateChat(v, container) {
  const cid = v.unit._cid;
  clearTimeout(privateTimer);
  const box = document.createElement("div");
  box.className = "pchat";
  box.innerHTML = `<div class="pc-head pc-head-row"><span>💬 ${esc(v.unit._name)}에게 말 걸기</span>`
    + `<button class="ps-refresh" type="button">새 대화</button></div>`
    + `<div class="pc-log" role="log" aria-live="polite"></div>`
    + `<form class="pc-form" autocomplete="off">`
    + `<input class="pc-input" id="pc-input" type="text" aria-label="메시지" placeholder="메시지를 입력…" maxlength="4000">`
    + `<button class="pc-send" type="submit">보내기</button></form>`;
  (container || panelBody).appendChild(box);
  const log = box.querySelector(".pc-log"), form = box.querySelector("form"), input = box.querySelector("input");
  const send = box.querySelector(".pc-send"), fresh = box.querySelector(".ps-refresh");
  let shown = "", posting = false, turn = 0;
  const add = (cls, text) => {
    const row = document.createElement("div");
    row.className = cls; row.textContent = text; log.appendChild(row);
  };
  const draw = (s, error) => {
    const key = JSON.stringify([s.history, s.busy, s.step, error]);
    if (key === shown) return;
    shown = key;
    log.textContent = "";
    if (!s.history.length && !error) add("pc-hint", v.unit._chatHint || "서버 상태, 로그, 코드를 물어보세요. 살펴보기만 하고 바꾸지는 않습니다.");
    for (const m of s.history) add("pc-msg " + (m.role === "user" ? "me" : "bot"), m.content);
    if (s.busy) add("pc-msg bot pc-step", (s.step || "생각하는 중") + "…");
    if (error) add("pc-hint", "⚠ " + error);
    send.disabled = !!s.busy;
    log.scrollTop = log.scrollHeight;
  };
  let last = { history: [], busy: false };
  // 창이 닫히거나 다른 주민으로 바뀌면 멈춘다
  const call = async (body) => {
    clearTimeout(privateTimer);
    const my = ++turn;
    let j;
    try {
      const r = await fetch("/api/chat/private" + (body ? "" : "?id=" + encodeURIComponent(cid)), body
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: cid, ...body }) }
        : { cache: "no-store" });
      j = await r.json();
    } catch (e) { j = { ok: false, error: "연결 실패" }; }
    if (!box.isConnected || my !== turn) return false;
    if (j.ok) last = j;
    draw(last, j.ok ? "" : (j.error || "대화를 불러오지 못했어요"));
    if (last.busy) privateTimer = setTimeout(call, 2000);
    return !!j.ok;
  };
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || posting || last.busy) return;
    posting = send.disabled = true;
    if (await call({ text })) input.value = "";   // 접수되지 않았으면 쓴 글을 남겨 둔다
    posting = false; send.disabled = !!last.busy;
    if (box.isConnected) input.focus();
  });
  fresh.addEventListener("click", () => {
    if (last.history.length && confirm("지금까지의 대화를 지우고 새로 시작할까요?")) call({ reset: true });
  });
  call();
}

function renderChatLog(cid) {
  const log = document.getElementById("pc-log");
  if (!log) return;
  const hist = chatHist.get(cid) || [];
  log.innerHTML = "";
  if (!hist.length) {
    const hint = document.createElement("div");
    hint.className = "pc-hint"; hint.textContent = "무엇이든 물어보세요. 이 주민이 답합니다.";
    log.appendChild(hint);
  }
  for (const m of hist) {
    const row = document.createElement("div");
    row.className = "pc-msg " + (m.role === "user" ? "me" : "bot");
    row.textContent = m.content;
    log.appendChild(row);
  }
  log.scrollTop = log.scrollHeight;
}

async function sendChat(cid) {
  const input = document.getElementById("pc-input"), send = document.getElementById("pc-send");
  if (!input) return;
  const text = input.value.trim();
  if (!text) return;
  const hist = chatHist.get(cid) || [];
  hist.push({ role: "user", content: text });
  chatHist.set(cid, hist);
  input.value = "";
  input.disabled = true; if (send) send.disabled = true;
  renderChatLog(cid);
  // 비서(메신저) 주민이 있으면, 대상 주민에게 달려가 '질문'을 전하는 모습을 보여 준다.
  // (답은 아래 /api/chat 로 받아 대화창에 뜬다. 연출은 거드는 역할.)
  let askCourier = null;
  try {
    const secVk = secretaryVk(), tVk = vkByCid(cid);
    if (secVk && tVk && secVk !== tVk) {
      fireTransfer(secVk, tVk, "❓", text.slice(0, 56), "");
      const sv = residents.get(secVk);
      if (sv && sv.courier && sv.courier.toVk === tVk) askCourier = sv.courier;
    }
  } catch (e) { /* 연출 실패는 대화에 영향 없음 */ }
  // '입력 중…' 표시
  const log = document.getElementById("pc-log");
  let typing = null;
  if (log) { typing = document.createElement("div"); typing.className = "pc-msg bot typing"; typing.textContent = "…"; log.appendChild(typing); log.scrollTop = log.scrollHeight; }
  let replyText = "";
  try {
    const j = await (await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: cid, messages: hist.slice(-16) }),
    })).json();
    // 비서가 아직 '대답' 말풍선을 안 띄웠으면, 받은 실제 답(요약)을 그 말풍선에 싣는다.
    if (askCourier && !askCourier.replied && j.ok && j.reply) askCourier.reply = String(j.reply).slice(0, 56);
    replyText = j.ok ? (j.reply || "(빈 응답)") : ("⚠ " + (j.error || "답하지 못했어요"));
  } catch (e) {
    replyText = "⚠ 연결 실패";
  }
  hist.push({ role: "assistant", content: replyText });
  chatHist.set(cid, hist);
  // 내가 건 말과 주민의 답을 공용 '대화 기록' 창에도 남긴다(주민 창을 보는 중이라 조용히 배지만).
  try { pushChat("나", residentName(cid), text, replyText, true); } catch (e) {}
  // 현재도 같은 주민 창이 열려 있을 때만 다시 그린다
  if (document.getElementById("pc-log")) {
    renderChatLog(cid);
    const inp = document.getElementById("pc-input"), snd = document.getElementById("pc-send");
    if (inp) { inp.disabled = false; inp.focus(); } if (snd) snd.disabled = false;
  }
}

// 날씨 현황판 클릭 → 자세한 날씨
function weatherPanelOpen() { return !panel.hidden && !!document.getElementById("weather-info"); }
function openWeather() {
  stopStatusPoll();
  selectedVk = null;
  panel.classList.remove("tabbed");
  const w = WEATHER || {};
  const val = (v, unit) => (v == null ? "—" : esc(v) + unit);
  const rows = !w.ok ? [] : [
    ["날씨", esc(w.text)], ["기온", val(w.temp, "°C")], ["체감", val(w.feels, "°C")],
    ["습도", val(w.humidity, "%")], ["바람", val(w.wind, " m/s")], ["1시간 강수량", val(w.rain, " mm")],
    ["오늘 최고 / 최저", `${val(w.max, "°")} / ${val(w.min, "°")}`], ["오늘 강수확률", val(w.pop, "%")],
    ["해돋이 / 해넘이", `${esc(w.sunrise || "—")} / ${esc(w.sunset || "—")}`],
    ["기준 시각", esc(w.time) + (w.stale ? " (지난 값)" : "")],
  ];
  panelBody.innerHTML = `<div id="weather-info"><h2>${esc(w.icon || "🌡️")} ${esc(w.name || "")} 날씨</h2>`
    + (rows.length ? rows.map(([k, v]) => `<div class="kv"><span class="k">${k}</span><span class="v">${v}</span></div>`).join("")
                   : `<p class="desc">아직 날씨를 받지 못했어요. 잠시 뒤 다시 확인합니다.</p>`)
    + `<div class="sub" style="margin:10px 0 0">자료: 네이버 날씨${w.area ? " · " + esc(w.area) + " 기준" : ""}</div>`
    + `<div class="pactions"><button class="act-btn" id="sky-toggle" type="button">${skyOff ? "🌙 밤·날씨 연출 켜기" : "☀️ 밤·날씨 연출 끄기"}</button></div></div>`;
  document.getElementById("sky-toggle").addEventListener("click", () => {
    skyOff = !skyOff;
    try { localStorage.setItem(SKY_KEY, skyOff ? "1" : "0"); } catch (e) {}
    openWeather();
  });
  panel.hidden = false;
  positionPanel({ _hit: weatherHit });
}

/* ---------- AI 사용량(클로드·코덱스·제미나이): 상단 [API 잔량] 버튼을 누르면 남은 양 창 ---------- */
let AI_USAGE = null;
const aiBtn = document.getElementById("ai-usage");
const aiPanelOpen = () => !panel.hidden && !!document.getElementById("ai-info");
const aiLeft = (x) => (x.error || x.left == null ? null : x.left);
const aiColor = (left) => (left <= 10 ? "var(--hot)" : left <= 30 ? "var(--busy)" : "var(--idle)");
// 지금부터 얼마나: 앞날이면 '3시간 뒤', 지난 일이면 '5분 전'
function aiWhen(ts) {
  const s = ts - Date.now() / 1000, m = Math.round(Math.abs(s) / 60);
  const t = m < 1 ? "방금" : m < 60 ? `${m}분` : m < 2880 ? `${Math.floor(m / 60)}시간${m < 600 && m % 60 ? ` ${m % 60}분` : ""}` : `${Math.round(m / 1440)}일`;
  return m < 1 ? t : t + (s > 0 ? " 뒤" : " 전");
}
async function loadAiUsage() {
  try {
    const j = await (await fetch("/api/ai-usage", { cache: "no-store" })).json();
    AI_USAGE = j.ok && Array.isArray(j.items) ? j : null;
  } catch (e) { return; }                       // 잠깐 끊긴 것이면 보던 값을 그대로 둔다
  if (!aiBtn) return;
  aiBtn.hidden = !AI_USAGE;
  if (!AI_USAGE) return;
  const lefts = AI_USAGE.items.map(aiLeft), low = Math.min(...lefts.filter((x) => x != null), 100);
  const old = Date.now() / 1000 - AI_USAGE.ts > 2400;      // 10분마다 오는데 40분 넘게 안 왔다
  aiBtn.textContent = "🔋 API 잔량" + (old ? " ⏳" : "");
  aiBtn.className = "pill btn" + (low <= 10 ? " pill-bad" : low <= 30 ? " pill-stale" : "");
  if (aiPanelOpen()) openAiUsage();
}
function openAiUsage() {
  if (!AI_USAGE) return;
  stopStatusPoll();
  selectedVk = null;
  panel.classList.remove("tabbed");
  const row = (k, v) => `<div class="kv"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`;
  const block = (x) => {
    const left = aiLeft(x);
    return `<section class="ai-block"><h3>${esc(x.name)}<small>${esc(x.sub || "")}</small>${left == null ? "" : `<b style="color:${aiColor(left)}">${left}% 남음</b>`}</h3>`
      + (x.error ? `<p class="ai-note">⚠ ${esc(x.error)}</p>` : "")
      + (x.bars || []).map((b) => {
        const used = Math.max(0, Math.min(100, Number(b.used) || 0));
        return `<div class="ai-bar"><span>${esc(b.label)}</span><span>${esc(b.text ? b.text : `${Math.round(used)}% 씀`)}${b.reset ? ` · ${esc(aiWhen(b.reset))} 초기화` : ""}</span></div>`
          + `<div class="meter"><span style="width:${used}%;background:${aiColor(100 - used)}"></span></div>`;
      }).join("")
      + (x.rows || []).map((r) => row(r[0], r[1])).join("")
      + `<p class="ai-note">${esc([x.note, x.at ? `${aiWhen(x.at)} 기준` : ""].filter(Boolean).join(" · "))}</p></section>`;
  };
  panelBody.innerHTML = `<div id="ai-info"><h2>🔋 AI 사용량</h2>${AI_USAGE.items.map(block).join("")}</div>`;
  panel.hidden = false;
  positionPanel(null);
}
if (aiBtn) aiBtn.addEventListener("click", () => (aiPanelOpen() ? closePanel() : openAiUsage()));
loadAiUsage();
setInterval(loadAiUsage, 60000);

// 상단 '🏕 외곽 N' 배지 클릭 → 외곽에 나간 주민 목록(개별/전체 불러오기).
function openOutsideList() {
  stopStatusPoll();
  selectedVk = null;
  panel.classList.remove("tabbed");
  const outs = [];
  for (const v of residents.values()) if (v.unit && outside.has(v.unit._vk)) outs.push(v);
  let html = `<div class="pcard"><div><h2>🏕 외곽에 나간 주민</h2>`
    + `<div class="sub">${outs.length}명 · 눌러서 마을로 불러옵니다</div></div></div>`;
  if (!outs.length) {
    html += `<p class="desc">외곽에 나간 주민이 없습니다. 주민을 클릭하면 '외곽으로 내보내기'로 마을 밖에 내보낼 수 있어요.</p>`;
    panelBody.innerHTML = html;
  } else {
    html += `<div class="pactions"><button class="act-btn act-call" id="out-all">🏠 전체 불러오기</button></div><div class="outlist">`;
    for (const v of outs) {
      const u = v.unit;
      html += `<div class="outrow" data-vk="${esc(u._vk)}">`
        + `<img src="/art/${u._char}/portrait.png" alt="">`
        + `<span>${typeIcon(u._type)} ${esc(u._name)}</span><em>불러오기</em></div>`;
    }
    html += `</div>`;
    panelBody.innerHTML = html;
    const all = document.getElementById("out-all");
    if (all) all.addEventListener("click", () => { callBackAll(); openOutsideList(); });
    for (const row of panelBody.querySelectorAll(".outrow")) {
      row.addEventListener("click", () => {
        const vv = residents.get(row.getAttribute("data-vk"));
        if (vv) callBack(vv);
        openOutsideList();   // 목록 즉시 갱신
      });
    }
  }
  panel.hidden = false;
  positionPanel(null);   // 특정 캐릭터 없음 → 우측 상단
}

// 외곽에 나가 있는 주민 수를 상단 배지에 반영(0이면 숨김).
function updateOutsidePill() {
  let n = 0;
  for (const v of residents.values()) if (v.unit && outside.has(v.unit._vk)) n++;
  const el = document.getElementById("stat-outside");
  if (!el) return;
  el.textContent = "🏕 외곽 " + n;
  el.hidden = n === 0;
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
    fetch("/api/top", { cache: "no-store" }).then(r => {
      if (r.status === 401) { location.replace("/login.html"); throw new Error("login"); }   // 로그인이 풀림
      return r.json();
    }),
    fetch("/api/apps", { cache: "no-store" }).then(r => r.json()),
    fetchLayout(),               // 자리를 정하기 전에 서버의 공용 위치를 받는다
  ]);
  if (tR.status === "fulfilled") top = tR.value;
  if (aR.status === "fulfilled") apps = aR.value;

  if (!top) { setPill("stat-conn", "서버 응답 없음", "pill-bad"); schedule(5000); return; }
  LAST_TOP = top; LAST_APPS = apps;
  if (lastDirective) renderOps(lastDirective);   // 카드의 실시간 CPU 를 헤더와 같이 갱신
  if (!SLOTS.length) buildSlots();
  buildResidents(top, apps);
  detectEvents();
  applyGotoVisit();     // status.goto(visit): 소스에 따라 대상 주민에게 가서 대화
  updateOutsidePill();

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
    const info = document.getElementById("pinfo");
    // 정보(#pinfo)와 친밀도만 갱신하고 상태창·대화창 DOM 은 그대로 둔다.
    if (v && info) {
      info.innerHTML = panelInfoHtml(v.unit);
      const head = document.getElementById("phead"), html = panelHeadHtml(v.unit);
      if (head && head.dataset.html !== html) { head.innerHTML = html; head.dataset.html = html; }
      const pane = document.getElementById("pane-bonds");
      const life = LIFE && LIFE.residents && LIFE.residents[v.unit._base];
      if (pane && life) pane.innerHTML = bondsHtml(life.bonds);
    } else if (!v) closePanel();
  }
  schedule(Math.max(2000, (top.ttl || 3) * 1000));
}
function schedule(ms) { clearTimeout(refreshTimer); refreshTimer = setTimeout(refresh, ms); }

/* ---------- 로그아웃(로그인을 켠 마을만) ---------- */
fetch("/api/auth/state", { cache: "no-store" }).then((r) => r.json()).then((s) => {
  const btn = document.getElementById("logout-btn");
  if (!btn || !s.login || !s.user) return;
  btn.title = `${s.user} 로그아웃`;
  btn.hidden = false;
  btn.addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); } catch (e) {}
    location.replace("/login.html");
  });
}).catch(() => {});

/* ---------- 시작 ---------- */
window.addEventListener("resize", resize);
const outsideBtn = document.getElementById("stat-outside");
if (outsideBtn) outsideBtn.addEventListener("click", openOutsideList);
resize();
loadImages(() => { resize(); restoreView(); });
requestAnimationFrame(draw);
wireFeed();
wireChatFeed();
wireOps();
(async () => { await loadRoster(); resize(); refresh(); })();
// 실제 이벤트 훅 폴링(읽기 전용). 첫 호출은 기준만 잡고 이후 새 이벤트만 연출.
pollEvents();
setInterval(pollEvents, 3000);
pollLife();
setInterval(pollLife, 45000);
setInterval(lifeTick, 1000);
document.getElementById("life-toggle").addEventListener("click", toggleLife);
setInterval(() => { if (!document.hidden) updateVillageNav(); }, 1000);      // 걸어서 오가는 주민도 바로 센다
// 지난 보고 채우기: 주민 목록이 뜬 뒤(설명 붙이기 위해) 곧바로 한 번, 이후 30초마다.
(function reportLoop() {
  if (residents.size) { pollReports(); setTimeout(reportLoop, 30000); }
  else setTimeout(reportLoop, 1000);
})();
