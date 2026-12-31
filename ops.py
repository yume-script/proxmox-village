"""마을 자율 운영자(ops) — 디스코드봇이 꺼져 있어도 마을 혼자 돌아간다.

흐름: 호스트 부하를 주기적으로 보고(이미 server.py 가 ssh 로 `top` 을 잼) → 부하가
오르면 마을 주민들이 litellm 으로 '부하 대책 회의'를 열어 결정하고, 그 대화를 마을
'대화 창'에 남긴다 → (제어가 켜져 있으면) 호스트 래퍼(village-ctl.sh)에 제어 verb 를
ssh 로 보내 실제로 늦추거나 되돌린다.

안전 원칙(공개 레포·읽기전용 모델을 지키기 위해 반드시):
- 기본은 '읽기 전용'. 실제 제어는 PROXMOX_VILLAGE_CONTROL=1 일 때만 동작한다.
- 재생·열람(시청/독서) 서비스는 어떤 경우에도 건드리지 않는다. 늦출 수 있는 대상은
  설정(PROXMOX_VILLAGE_OPS_TARGETS, gitignore 되는 env/파일)에 명시된 '짐꾼' 서비스뿐.
- 호스트 주소·SSH 대상·서비스 이름 같은 개인 설정은 코드가 아니라 env 에만 둔다.
  이 파일에는 일반적인 verb(ctl throttle/stop/...)만 있고 비밀값은 없다.

server.py 와 순환 import 를 피하려고, 필요한 기능(스냅샷 읽기, 이벤트 남기기, litellm
JSON 호출, ssh 실행)은 start() 로 주입받는다. 테스트는 그 자리에 가짜를 넣어 돌린다.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

import chain
import runbook

# ---- 설정(env) ------------------------------------------------------------
def _b(key: str, default: bool = False) -> bool:
    v = os.getenv(key, "").strip().lower()
    if not v:
        return default
    return v not in ("0", "false", "no", "off")


def _i(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, "").strip() or default)
    except ValueError:
        return default


def _f(key: str, default: float) -> float:
    try:
        return float(os.getenv(key, "").strip() or default)
    except ValueError:
        return default


ENABLED = _b("PROXMOX_VILLAGE_OPS", False)            # 운영자(감시+회의) 켜기
CONTROL = _b("PROXMOX_VILLAGE_CONTROL", False)        # 실제 제어(ssh verb) 켜기
INTERVAL = max(15, _i("PROXMOX_VILLAGE_OPS_INTERVAL", 60))   # 감시 주기(초)
HIGH = _f("PROXMOX_VILLAGE_OPS_HIGH", 85.0)           # 이 % 이상이면 회의를 연다
CLEAR = _f("PROXMOX_VILLAGE_OPS_CLEAR", 60.0)         # 이 % 아래로 내려오면 '평온'
GAP = max(60, _i("PROXMOX_VILLAGE_OPS_GAP", 600))     # 회의 최소 간격(초)
# 고부하인데 아직 늦추지 않은(제어 미작동) 상태면 GAP 전체를 기다리지 않고 이 간격으로
# 빨리 재소집한다(기본 120초). 일단 늦추기 시작하면 다시 GAP 간격으로 돌아가 과도한 회의를 막는다.
GAP_HIGH = max(30, _i("PROXMOX_VILLAGE_OPS_GAP_HIGH", 120))
CHAIR = os.getenv("PROXMOX_VILLAGE_OPS_CHAIR", "비서").strip() or "비서"
_PARTIES = [s.strip() for s in os.getenv("PROXMOX_VILLAGE_OPS_PARTIES", "").split(",") if s.strip()]

# 늦출 수 있는 '짐꾼' 대상: 추상 이름 -> {"svc","host"?,"ssh"?}. gitignore 되는 env 에만.
# 예: {"짐꾼":{"svc":"bookoasis_assistant.service"}, "업로드":{"svc":"upload"}}
try:
    TARGETS = json.loads(os.getenv("PROXMOX_VILLAGE_OPS_TARGETS", "") or "{}")
    if not isinstance(TARGETS, dict):
        TARGETS = {}
except ValueError:
    TARGETS = {}

ACTIONS = ("throttle", "unthrottle", "stop", "start", "watch")

# 동작 방식: "stage" = 호스트 래퍼의 기존 'stage N'(0~5) 하나로 조절(권장 — 튜닝된
# 로직 재사용, 래퍼 수정 불필요). "ctl" = 서비스별 'ctl <action> <svc>' (TARGETS 필요).
MODE = (os.getenv("PROXMOX_VILLAGE_OPS_MODE", "ctl").strip() or "ctl").lower()
STAGE_NAMES = {0: "평온", 1: "경계", 2: "양보", 3: "늦춤", 4: "새 작업 멈춤", 5: "메모리 비상"}
# 단계마다 호스트가 하는 일(village-ctl.sh stage) — 회의·알림 글에 쓴다.
STAGE_DOES = {
    0: "모두 원래대로",
    1: "바이러스 검사 25%로 제한, 배경 작업(tgup·BOA·FlaskFarm) CPU 양보",
    2: "검사 중단·업로드 2M, 배경 작업 CPU 양보",
    3: "배경 작업마다 CPU 1코어로 제한",
    4: "업로드 512k, 배경 작업 반 코어, tgup 새 올리기 멈춤",
    5: "폐지줍기 크롬 종료, tgup 멈춤",
}
# stage 모드에서 단계를 규칙(stages.py)으로 정한다(기본). 0 이면 예전처럼 LLM 회의가 단계를 고른다.
RULES = _b("PROXMOX_VILLAGE_OPS_RULES", True)
STAGE_VERB = os.getenv("PROXMOX_VILLAGE_OPS_STAGE_VERB", "stage").strip() or "stage"

# ---- 주입되는 외부 기능 ---------------------------------------------------
_deps = {"snapshot": None, "add_event": None, "llm_json": None,
         "ssh_run": None, "ssh_target": ""}

# ---- 상태 -----------------------------------------------------------------
_lock = threading.Lock()
_state = {
    "at": 0.0, "stage": "평온", "host_percent": None,
    "slow": False, "target": None, "action": "watch",
    "reason": "", "say": "", "by": CHAIR,
    "control": CONTROL, "enabled": ENABLED, "mode": MODE,
    "stage_to": None,            # 회의가 정한 경보 단계(stage 모드)
    "executed": None,            # {"ok","verb","detail"} 또는 None
}
_last_council = 0.0
_slow_active = False             # 지금 '늦춤' 지시가 살아 있는지
_last_stage = None               # 마지막으로 호스트에 보낸 단계(중복 전송 방지)


def current_directive() -> dict:
    """GET /api/directive 로 내려줄 현재 지시(연출·표시용). 비밀값 없음."""
    with _lock:
        return dict(_state)


def start(snapshot, add_event, llm_json, ssh_run, ssh_target) -> bool:
    """server.py 가 호출: 필요한 기능을 주입하고 감시 스레드를 띄운다.
    snapshot(): get_snapshot() 과 같음. add_event(d): 이벤트 남김.
    llm_json(system,user)->dict|None: litellm 에 물어 JSON 을 받아 옴.
    ssh_run(target,command)->(ok,out): ssh 한 줄 실행. ssh_target: 기본 ssh 대상."""
    _deps.update(snapshot=snapshot, add_event=add_event, llm_json=llm_json,
                 ssh_run=ssh_run, ssh_target=ssh_target)
    if not ENABLED:
        return False
    t = threading.Thread(target=_loop, name="village-ops", daemon=True)
    t.start()
    return True


def _loop() -> None:
    # 시작 직후 한 번은 기준만 잡고 조용히(배포 직후 튐 방지).
    time.sleep(min(INTERVAL, 20))
    _restore_stage()
    while True:
        try:
            tick_once()
        except Exception as e:  # noqa: BLE001  — 운영 루프는 절대 안 죽는다
            print(f"[ops] 루프 오류: {type(e).__name__}: {e}")
        try:
            _keepalive_stage()
        except Exception as e:  # noqa: BLE001
            print(f"[ops] 단계 유지 오류: {type(e).__name__}: {e}")
        time.sleep(INTERVAL)


# 호스트 게이트(village-gate.sh)는 단계 파일이 10분(600초) 넘게 안 바뀌면 '마을이 멈췄다'고 보고
# 그 단계를 버리고 PSI 로 직접 판단한다. 회의는 부하가 문턱을 넘을 때만 열리고 같은 단계는 다시
# 보내지 않으므로, 예전엔 정한 단계가 10분 뒤부터 무시됐다. 이 간격마다 지금 단계를 다시 보내
# 파일을 새로 고친다(village-ctl 의 stage 는 멱등 — 바뀐 것만 조절한다).
KEEPALIVE_SEC = max(60, _i("PROXMOX_VILLAGE_OPS_KEEPALIVE", 240))
_last_sent = 0.0


def _send_stage(st: int) -> tuple:
    ssh_run = _deps["ssh_run"]
    tgt = str(_deps["ssh_target"] or "").strip()
    if not ssh_run or not tgt:
        return (False, "ssh 대상이 설정되지 않음")
    return ssh_run(tgt, f"{STAGE_VERB} {int(st)}")


def _keepalive_stage() -> None:
    """stage 모드·제어 켜짐일 때, 마지막으로 정한 단계를 KEEPALIVE_SEC 마다 다시 보낸다."""
    global _last_sent
    if MODE != "stage" or not CONTROL or _last_stage is None:
        return
    if time.time() - _last_sent < KEEPALIVE_SEC:
        return
    ok, _out = _send_stage(_last_stage)
    if ok:
        _last_sent = time.time()


def _restore_stage() -> None:
    """마을을 다시 켜면 메모리의 '마지막 단계'가 비어, 호스트는 예전 단계(예: 4)에 머문 채
    해제 회의도 열리지 않았다. 호스트의 지금 단계를 읽어 와 이어 간다(status verb, 읽기만)."""
    global _last_stage, _slow_active, _last_sent
    if MODE != "stage" or not CONTROL:
        return
    ssh_run = _deps["ssh_run"]
    tgt = str(_deps["ssh_target"] or "").strip()
    if not ssh_run or not tgt:
        return
    try:
        ok, out = ssh_run(tgt, "status")
    except Exception:  # noqa: BLE001
        return
    m = re.search(r"stage\s+([0-5])\b", str(out or "")) if ok else None
    if not m:
        return
    st = int(m.group(1))
    _last_stage, _slow_active = st, st >= 2
    if RULES:
        _get_ladder().set_stage(st, time.time())
    with _lock:
        _state.update(stage_to=st, slow=st >= 2)
    ok2, _ = _send_stage(st)     # 파일도 바로 새로 고침
    if ok2:
        _last_sent = time.time()
    print(f"[ops] 호스트 단계 이어받음: {st}단계({STAGE_NAMES.get(st, '?')})", flush=True)


def tick_once(force: bool = False) -> dict | None:
    """한 번 감시한다. 부하가 높고(또는 막 내려왔고) 간격이 지났으면 회의를 연다.
    force=True 면 간격·문턱을 무시하고 바로 회의(수동 트리거/테스트용)."""
    global _last_council, _slow_active
    if MODE == "stage" and RULES:
        return _tick_rules(force)
    snap = (_deps["snapshot"] or (lambda: {}))()
    cpu = snap.get("host_percent")
    if cpu is None and not force:
        return None
    now = time.time()
    high = (cpu is not None and cpu >= HIGH)
    clear = (cpu is not None and cpu <= CLEAR)
    stage = "경보" if high else ("평온" if clear else "주의")
    with _lock:
        _state.update(stage=stage, host_percent=cpu, at=now,
                      control=CONTROL, enabled=ENABLED)
    # 고부하인데 아직 늦추는 중이 아니면(제어 미작동) GAP 전체를 기다리지 않고 빨리 재소집한다.
    under = high and not _slow_active
    high_gap = GAP_HIGH if under else GAP
    trigger = force or (high and (now - _last_council >= high_gap)) or \
        (_slow_active and clear and (now - _last_council >= GAP))
    if not trigger:
        return None
    _last_council = now
    res = _council(snap, cpu, high, clear)
    if not res:
        return None
    _emit(res)
    dec = res.get("decision") or {}
    if MODE == "stage":
        _slow_active = (dec.get("stage") or 0) >= 2
    elif dec.get("action") in ("throttle", "stop"):
        _slow_active = True
    elif dec.get("action") in ("unthrottle", "start"):
        _slow_active = False
    executed = _execute(dec)
    with _lock:
        _state.update(
            slow=bool(dec.get("slow")), target=dec.get("target"),
            action=(dec.get("action") or "watch"), stage_to=dec.get("stage"),
            reason=str(dec.get("reason") or "")[:300],
            say=str(dec.get("say") or "")[:300],
            by=str(res.get("chair") or CHAIR)[:40], executed=executed)
        return dict(_state)


_ladder = None


def _get_ladder():
    global _ladder
    if _ladder is None:
        import stages
        _ladder = stages.Ladder()
    return _ladder


def _probe() -> dict | None:
    """호스트 probe(읽기 전용)로 CPU·메모리·PSI 를 읽는다."""
    import stages
    ssh_run = _deps["ssh_run"]
    tgt = str(_deps["ssh_target"] or "").strip()
    if not ssh_run or not tgt:
        return None
    try:
        ok, out = ssh_run(tgt, "probe")
    except Exception:  # noqa: BLE001
        return None
    return stages.parse_probe(str(out or "")) if ok else None


STAGE_LOG_DAYS = 30
STAGE_LOG_COLS = ("cpu", "psi_cpu", "psi_io", "mem_avail_pct", "mem_full", "swap_used_mb", "playing", "psi_play")


def _stage_log(m: dict, r: dict, lad, now: float) -> None:
    """1분마다 한 줄씩 data/stage-log/날짜.csv 에 숫자만 남긴다 - 제한이 정말 필요했는지 나중에 따져 보려고."""
    try:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "stage-log")
        path = os.path.join(d, time.strftime("%Y-%m-%d", time.localtime(now)) + ".csv")
        new = not os.path.exists(path)
        if new:
            os.makedirs(d, exist_ok=True)
            for old in sorted(f for f in os.listdir(d) if f.endswith(".csv"))[:-(STAGE_LOG_DAYS - 1)]:
                os.remove(os.path.join(d, old))
        heat = lad.heat_pct(now, 3)
        row = [time.strftime("%H:%M:%S", time.localtime(now)), r["stage"], r["want"], int(lad.cool),
               "" if heat is None else round(heat, 1)] + ["" if m.get(k) is None else m[k] for k in STAGE_LOG_COLS]
        with open(path, "a", encoding="utf-8") as f:
            if new:
                f.write(",".join(("time", "stage", "want", "cool", "heat") + STAGE_LOG_COLS) + "\n")
            f.write(",".join(map(str, row)) + "\n")
    except OSError as e:
        print(f"[ops] 단계 기록 실패: {type(e).__name__}")


def _tick_rules(force: bool = False) -> dict | None:
    """규칙으로 단계를 정한다. 바뀌면 호스트에 보내고, 회의(LLM)는 그 결정을 설명만 한다."""
    global _slow_active, _last_council
    m = _probe()
    if not m:
        return None
    lad = _get_ladder()
    now = time.time()
    r = lad.update(m, now)
    st = r["stage"]
    _stage_log(m, r, lad, now)
    with _lock:
        _state.update(stage=("경보" if st >= 3 else ("주의" if st >= 1 else "평온")),
                      host_percent=m.get("cpu"), at=now, control=CONTROL, enabled=ENABLED,
                      metrics={k: m.get(k) for k in ("cpu", "mem_avail_pct", "swap_used_mb", "psi_cpu", "psi_io", "mem_full", "playing", "psi_play")},
                      cool=lad.cool)
    if not (r["changed"] or force):
        return None
    _slow_active = st >= 2
    _last_council = now
    dec = {"stage": st, "slow": st >= 2, "action": "throttle" if st >= 2 else "watch", "target": None,
           "reason": r["reason"]}
    executed = _execute_stage(dec)
    print(f"[ops] 단계 {r['prev']} → {st} ({STAGE_NAMES.get(st)}): {r['reason']} · {(executed or {}).get('detail', '')}"[:300], flush=True)
    if _deps["add_event"] and r["changed"] and (executed or {}).get("ok") and runbook.boss("zeeps"):      # 호스트가 재고, 비서가 정하고, 호스트가 따른다
        chain.up("zeeps", "서버 상태가 바뀌었어요. " + str(r["reason"]), "", _deps["add_event"], share=None, first=True)
        chain.order("zeeps", f"경보 {r['prev']}단계 → {st}단계({STAGE_NAMES.get(st)})로 맞춰 주세요.", _deps["add_event"])
    res = _explain(r) or {}
    say = str(res.get("say") or "").strip()
    if not say:
        arrow = "올렸어요" if st > r["prev"] else "내렸어요"
        say = (f"경보를 {r['prev']}단계에서 {st}단계({STAGE_NAMES.get(st)})로 {arrow}. "
               f"{r['reason']}. 지금 하는 일: {STAGE_DOES.get(st)}.")
    res["decision"] = dict(dec, say=say)
    _emit(res)
    with _lock:
        _state.update(slow=st >= 2, target=None, action=dec["action"], stage_to=st,
                      reason=str(r["reason"])[:300], say=say[:300], by=CHAIR, executed=executed)
        return dict(_state)


def _explain(r: dict) -> dict | None:
    """단계는 이미 정해졌다 - 주민 몇 명이 짧게 반응하고 사회자가 알리는 글만 LLM 에 맡긴다."""
    llm = _deps["llm_json"]
    if not llm:
        return None
    snap = (_deps["snapshot"] or (lambda: {}))() or {}
    parties = _parties(snap)
    st, prev = r["stage"], r["prev"]
    sys_prompt = ("너는 '집스거리' 서버 마을의 운영 회의를 정리하는 운영자다. 경보 단계는 규칙으로 이미 정해졌다. "
                  "주민들이 그 결정에 한두 문장씩 반응하고, 사회자가 결론을 알린다. 한국어, 캐릭터 말투. "
                  "단계 숫자와 하는 일을 바꾸거나 지어내지 않는다.")
    user_prompt = (f"[결정] {prev}단계 → {st}단계({STAGE_NAMES.get(st)})\n[이유] {r['reason']}\n"
                   f"[이 단계에서 하는 일] {STAGE_DOES.get(st)}\n"
                   f"[CPU 많이 쓰는 구역] " + (" · ".join(f"{g.get('name')} {g.get('machine_percent', '?')}%"
                                                  for g in (snap.get('guests') or [])[:4]) or "모름") + "\n"
                   f"[회의 참석 주민] {', '.join(parties)}\n[사회자] {CHAIR}\n\n"
                   "아래 JSON 으로만 답한다. lines 는 2~3줄.\n"
                   '{"lines":[{"speaker":"주민이름","line":"할 말"}],"say":"사회자가 결정을 알리는 1~2문장(단계 숫자 포함)",'
                   f'"chair":"{CHAIR}"}}')
    try:
        out = llm(sys_prompt, user_prompt)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(out, dict):
        return None
    say = str(out.get("say") or "")
    if str(st) not in say:          # 단계 숫자를 빼먹거나 바꾼 글은 버리고 규칙 글을 쓴다
        out["say"] = ""
    return out


def _parties(snap: dict) -> list[str]:
    if _PARTIES:
        return _PARTIES[:6]
    # 설정이 없으면 지금 CPU 를 많이 쓰는 게스트 이름으로 회의 참석자를 꾸린다.
    names = [str(g.get("name")) for g in (snap.get("guests") or []) if g.get("name")]
    return names[:4] or ["관리자"]


def _facts(snap: dict, cpu, high, clear) -> str:
    gl = " · ".join(
        f"{g.get('name')} {g.get('machine_percent', g.get('cpu_percent', '?'))}%"
        for g in (snap.get("guests") or [])[:6]) or "모름"
    pl = " · ".join(
        f"{p.get('name')} {p.get('cpu_percent', '?')}%"
        for p in (snap.get("processes") or [])[:5]) or "모름"
    situ = "경보(높음)" if high else ("평온(낮음)" if clear else "주의")
    return (f"호스트 CPU 지수 {cpu}% — 상황 {situ}.\n"
            f"CPU 많이 쓰는 구역: {gl}\n"
            f"눈에 띄는 프로세스: {pl}")


def _council(snap: dict, cpu, high, clear) -> dict | None:
    llm = _deps["llm_json"]
    if not llm:
        return None
    parties = _parties(snap)
    facts = _facts(snap, cpu, high, clear)
    if MODE == "stage":
        ladder = " · ".join(f"{k}={v}" for k, v in STAGE_NAMES.items())
        sys_prompt = (
            "너는 '집스거리' 서버 마을의 부하 대책 회의를 진행·정리하는 운영자다. 주민들이 "
            "짧게 의견을 나누고, 사회자가 '경보 단계'(0~5)를 정한다. 한국어, 캐릭터 말투. "
            "규칙은 절대 어기지 않는다: ①시청·독서(재생·열람)는 어떤 경우에도 늦추지 않는다 — "
            "단계는 짐꾼(업로드)과 방역(바이러스 검사)만 조절한다. ②부하가 낮거나 위험하지 않으면 "
            "0~1단계로 둔다. ③부하가 높고 원인이 짐꾼·방역이면 단계를 올려 그쪽만 늦춘다.")
        user_prompt = (
            f"[지금 상황]\n{facts}\n\n"
            f"[회의 참석 주민] {', '.join(parties)}\n[사회자] {CHAIR}\n"
            f"[경보 단계 뜻] {ladder}\n\n"
            "아래 JSON 으로만 답한다. lines 는 주민들이 한두 문장씩 나눈 대화, decision.stage 는 0~5 정수다.\n"
            '{"lines":[{"speaker":"주민이름","line":"할 말"}],'
            '"decision":{"stage":0,"reason":"한 문장 근거","say":"사회자가 결론을 알리는 1~2문장"},'
            f'"chair":"{CHAIR}"}}')
    else:
        targets = list(TARGETS.keys())
        sys_prompt = (
            "너는 '집스거리' 서버 마을의 부하 대책 회의를 진행·정리하는 운영자다. 주민들이 "
            "서버 상황을 보고 서로 짧게 의견을 나누고, 사회자가 결론을 낸다. 한국어, 캐릭터 말투로 "
            "자연스럽게. 다음 규칙은 절대 어기지 않는다: ①시청·독서(재생·열람)는 어떤 경우에도 "
            "늦추거나 멈추지 않는다. ②늦출 수 있는 대상은 아래 목록뿐이다. ③보는 사람이 없고 서버가 "
            "위험하지 않으면 괜히 건드리지 말고 '지켜봄'으로 둔다.")
        user_prompt = (
            f"[지금 상황]\n{facts}\n\n"
            f"[회의 참석 주민] {', '.join(parties)}\n"
            f"[사회자] {CHAIR}\n"
            f"[늦출 수 있는 대상(이 중에서만 고른다)] {', '.join(targets) if targets else '(설정된 대상 없음 — 지켜봄만 가능)'}\n\n"
            "아래 JSON 으로만 답한다. lines 는 참석 주민들이 한두 문장씩 나눈 대화, decision 은 사회자의 결론이다.\n"
            '{"lines":[{"speaker":"주민이름","line":"할 말"}],'
            '"decision":{"slow":true/false,'
            '"target":"위 목록 중 하나 또는 null",'
            '"action":"throttle|unthrottle|stop|start|watch",'
            '"reason":"한 문장 근거","say":"사회자가 결론을 알리는 1~2문장"},'
            f'"chair":"{CHAIR}"}}')
    out = llm(sys_prompt, user_prompt)
    if not isinstance(out, dict):
        return None
    dec = out.get("decision")
    if not isinstance(dec, dict):
        return None
    if MODE == "stage":
        # 안전 검증: 단계는 0~5 정수로만.
        try:
            st = int(dec.get("stage"))
        except (TypeError, ValueError):
            st = 0
        st = max(0, min(5, st))
        dec["stage"] = st
        dec["slow"] = st >= 2
        dec["action"] = "throttle" if st >= 2 else "watch"
        dec["target"] = None
    else:
        # 안전 검증: action/target 를 허용된 값으로만 통과시킨다.
        action = str(dec.get("action") or "watch").strip()
        if action not in ACTIONS:
            action = "watch"
        target = dec.get("target")
        if target is not None and str(target) not in TARGETS:
            target = None            # 목록에 없는 대상은 버린다(절대 임의 서비스 제어 금지)
        if action in ("throttle", "unthrottle", "stop", "start") and target is None:
            action = "watch"          # 대상이 없으면 실제 조치로 치지 않는다
        dec["action"] = action
        dec["target"] = (str(target) if target is not None else None)
    out["decision"] = dec
    return out


def _emit(res: dict) -> None:
    """회의 대화를 마을 '대화 창'(kind=ask)에 남긴다."""
    add_event = _deps["add_event"]
    if not add_event:
        return
    chair = str(res.get("chair") or CHAIR)[:40] or CHAIR
    for t in (res.get("lines") or []):
        if not isinstance(t, dict):
            continue
        name = str(t.get("speaker") or "").strip()
        line = str(t.get("line") or "").strip()
        if not name or not line:
            continue
        up = runbook.boss(name) if name != chair else ""                 # 앱은 서버 관리자에게, 관리자는 비서에게 말한다
        add_event({"from": name, "to": up or chair, "kind": "ask", "icon": "🗣️", "say": line[:300]})
    say = str((res.get("decision") or {}).get("say") or "").strip()
    if say:
        add_event({"from": chair, "to": "담당들", "kind": "ask", "icon": "🧑‍⚖️", "say": say[:300]})


def _execute(dec: dict) -> dict | None:
    """결정이 실제 조치고 제어가 켜져 있으면 호스트 래퍼에 verb 를 보낸다.
    읽기전용(CONTROL=False)이면 아무 것도 실행하지 않고 '표시'만 남긴다."""
    if MODE == "stage":
        return _execute_stage(dec)
    action = dec.get("action")
    target = dec.get("target")
    if action not in ("throttle", "unthrottle", "stop", "start") or not target:
        return None
    spec = TARGETS.get(target) or {}
    svc = str(spec.get("svc") or "").strip()
    if not svc:
        return {"ok": False, "verb": f"ctl {action} {target}", "detail": "대상 서비스(svc) 미설정"}
    verb = f"ctl {action} {svc}"
    if not CONTROL:
        return {"ok": None, "verb": verb, "detail": "읽기 전용 — 실행 안 함(PROXMOX_VILLAGE_CONTROL=1 로 켜기)"}
    ssh_run = _deps["ssh_run"]
    tgt = str(spec.get("ssh") or _deps["ssh_target"] or "").strip()
    if not ssh_run or not tgt:
        return {"ok": False, "verb": verb, "detail": "ssh 대상이 설정되지 않음"}
    try:
        ok, outp = ssh_run(tgt, verb)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "verb": verb, "detail": f"실행 실패: {type(e).__name__}"}
    return {"ok": bool(ok), "verb": verb, "detail": str(outp or "")[:200]}


def _execute_stage(dec: dict) -> dict | None:
    """stage 모드: 회의가 정한 단계를 호스트 래퍼의 기존 'stage N' 으로 보낸다.
    래퍼가 알아서 짐꾼·방역만 조절한다(재생·열람은 건드리지 않음). 같은 단계면 다시
    보내지 않는다(래퍼도 멱등이지만 ssh 를 아낀다)."""
    global _last_stage, _last_sent
    st = dec.get("stage")
    if st is None:
        return None
    st = int(st)
    verb = f"{STAGE_VERB} {st}"
    if not CONTROL:
        return {"ok": None, "verb": verb, "detail": "읽기 전용 — 실행 안 함(PROXMOX_VILLAGE_CONTROL=1 로 켜기)"}
    if st == _last_stage:
        return {"ok": True, "verb": verb, "detail": f"변동 없음(이미 {st}단계)"}
    ssh_run = _deps["ssh_run"]
    tgt = str(_deps["ssh_target"] or "").strip()
    if not ssh_run or not tgt:
        return {"ok": False, "verb": verb, "detail": "ssh 대상이 설정되지 않음"}
    try:
        ok, outp = ssh_run(tgt, verb)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "verb": verb, "detail": f"실행 실패: {type(e).__name__}"}
    if ok:
        _last_stage = st
        _last_sent = time.time()
    return {"ok": bool(ok), "verb": verb, "detail": str(outp or "")[:200]}
