"""
빌리지 비서 (Secretary) - 서버 응답 확인, 원고 입고 대기열 감시, 하루 운영 요약을 통합 수행하는 백그라운드 모듈.

역할:
  1. 서비스 응답 확인 (Uptime): 지정된 웹/API 엔드포인트에 주기적으로 HTTP 요청을 보내고 다운/지연 시 알림 및 자동 복구.
  2. 원고 입고 대기열 감시 (GDW): bookoasis_assistant MCP의 gdw_status를 확인하여 워커 중단이나 대기열 적체 시 알림.
  3. 하루 운영 요약 (Ops Digest): 매일 정해진 시각에 서비스·웹툰·텔레그램·원고 입고 상태를 한 번에 정리하여 보고.

환경 변수:
  PROXMOX_VILLAGE_SECRETARY              비서 기능 활성화 여부 ("1"이면 켬, 기본 "0")
  PROXMOX_VILLAGE_SECRETARY_NAME         비서 이름 (기본 "비서")
  PROXMOX_VILLAGE_DISCORD_WEBHOOK        알림을 전송할 디스코드 웹훅 URL (비어 있으면 디스코드 전송 안 함)
  PROXMOX_VILLAGE_SECRETARY_STATE        상태 저장 JSON 경로 (기본: secretary.py 옆 secretary.json)

  PROXMOX_VILLAGE_UPTIME                 확인 대상 목록 ("이름|주소|설명;이름|주소|설명")
  PROXMOX_VILLAGE_UPTIME_RESTART         서비스별 자동 복구 명령 ("이름=명령;이름=명령")
  PROXMOX_VILLAGE_UPTIME_RESTART_SSH     다시 시작 명령을 실행할 원격 ssh 대상 (비어 있으면 로컬 sh -c)
  PROXMOX_VILLAGE_UPTIME_AUTORESTART     자동 복구 기능 사용 여부 (기본 "1")
  PROXMOX_VILLAGE_UPTIME_TIMEOUT         응답 대기 제한 시간 초 (기본 8)
  PROXMOX_VILLAGE_UPTIME_FAIL_N          연속 실패 알림 기준 횟수 (기본 3)
  PROXMOX_VILLAGE_UPTIME_SLOW_SEC        느린 응답 기준 초 (기본 5.0)
  PROXMOX_VILLAGE_UPTIME_RESTART_N       자동 복구 시도 기준 연속 실패 횟수 (최소 2, 기본 3)
  PROXMOX_VILLAGE_UPTIME_RESTART_GAP_MIN 재시작 시도 최소 간격 분 (기본 15)
  PROXMOX_VILLAGE_UPTIME_RESTART_DAILY_MAX 하루 최대 재시작 횟수 (기본 3)

  PROXMOX_VILLAGE_BOA_URL                bookoasis_assistant MCP 주소 (예: http://192.168.0.31:5931)
  PROXMOX_VILLAGE_BOA_TOKEN              bookoasis_assistant MCP 인증 Bearer 토큰
  PROXMOX_VILLAGE_TGUP_URL               tgup MCP 주소 (비어 있으면 BOA 주소 사용)
  PROXMOX_VILLAGE_TGUP_TOKEN             tgup MCP 토큰 (비어 있으면 BOA 토큰 사용)

  PROXMOX_VILLAGE_GDW_CHECK_MIN          원고 입고 대기열 확인 주기 분 (기본 5)
  PROXMOX_VILLAGE_GDW_WARN               대기열 1단계 경고 건수 (기본 30)
  PROXMOX_VILLAGE_GDW_HIGH               대기열 2단계 위험 건수 (기본 150)
  PROXMOX_VILLAGE_GDW_FAIL               실패 누적 경고 기준 건수 (기본 10)

  PROXMOX_VILLAGE_DIGEST                 하루 운영 요약 활성화 여부 (기본 "1")
  PROXMOX_VILLAGE_DIGEST_HOUR            운영 요약 발송 시각 (0~23, 기본 9)
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from functools import partial

import chain
import runbook

print = partial(print, flush=True)   # systemd 로그에 바로 남도록 (stdout 버퍼링 방지)  # noqa: A001


def _i(key: str, default: int) -> int:
    val = os.getenv(key, "")
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def _f(key: str, default: float) -> float:
    val = os.getenv(key, "")
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


ENABLED = os.getenv("PROXMOX_VILLAGE_SECRETARY", "0").strip().lower() in ("1", "true", "yes")
NAME = os.getenv("PROXMOX_VILLAGE_SECRETARY_NAME", "비서").strip() or "비서"
DISCORD_WEBHOOK = os.getenv("PROXMOX_VILLAGE_DISCORD_WEBHOOK", "").strip()

DEFAULT_STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "secretary.json")
STATE_PATH = os.getenv("PROXMOX_VILLAGE_SECRETARY_STATE", "").strip() or DEFAULT_STATE_PATH

# Uptime 설정
UPTIME_RAW = os.getenv("PROXMOX_VILLAGE_UPTIME", "").strip()
UPTIME_AUTORESTART = os.getenv("PROXMOX_VILLAGE_UPTIME_AUTORESTART", "1").strip().lower() not in ("0", "false", "no", "")
UPTIME_TIMEOUT = _f("PROXMOX_VILLAGE_UPTIME_TIMEOUT", 8.0)
UPTIME_FAIL_N = max(1, _i("PROXMOX_VILLAGE_UPTIME_FAIL_N", 3))
UPTIME_SLOW_SEC = _f("PROXMOX_VILLAGE_UPTIME_SLOW_SEC", 5.0)
UPTIME_SLOW_N = 5
UPTIME_REPEAT_MIN = 180
UPTIME_RESTART_N = max(2, _i("PROXMOX_VILLAGE_UPTIME_RESTART_N", 3))
UPTIME_RESTART_GAP_MIN = max(1, _i("PROXMOX_VILLAGE_UPTIME_RESTART_GAP_MIN", 15))
UPTIME_RESTART_DAILY_MAX = max(1, _i("PROXMOX_VILLAGE_UPTIME_RESTART_DAILY_MAX", 3))
UPTIME_RESTART_SSH = os.getenv("PROXMOX_VILLAGE_UPTIME_RESTART_SSH", "").strip()
UPTIME_RESTART_RAW = os.getenv("PROXMOX_VILLAGE_UPTIME_RESTART", "").strip()

# BOA / TGUP MCP 설정
BOA_URL = os.getenv("PROXMOX_VILLAGE_BOA_URL", "").strip().rstrip("/")
BOA_TOKEN = os.getenv("PROXMOX_VILLAGE_BOA_TOKEN", "").strip()
TGUP_URL = os.getenv("PROXMOX_VILLAGE_TGUP_URL", "").strip().rstrip("/")
TGUP_TOKEN = os.getenv("PROXMOX_VILLAGE_TGUP_TOKEN", "").strip()

# GDW 설정
GDW_CHECK_MIN = max(1, _i("PROXMOX_VILLAGE_GDW_CHECK_MIN", 5))
GDW_WARN = max(1, _i("PROXMOX_VILLAGE_GDW_WARN", 30))
GDW_HIGH = max(GDW_WARN, _i("PROXMOX_VILLAGE_GDW_HIGH", 150))
GDW_FAIL = max(1, _i("PROXMOX_VILLAGE_GDW_FAIL", 10))
GDW_LEVELS = [(1, GDW_WARN, 60), (2, GDW_HIGH, 180)]

# Ops Digest 설정
DIGEST_ENABLED = os.getenv("PROXMOX_VILLAGE_DIGEST", "1").strip().lower() not in ("0", "false", "no", "")
DIGEST_HOUR = max(0, min(23, _i("PROXMOX_VILLAGE_DIGEST_HOUR", 9)))

_SAFE_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:[0-9]+)?(/[A-Za-z0-9._~/\-]*)?$")
# 알림 글 맨 앞의 이모지(⛔ ✅ 🔧 🛰️ 등: 글자·숫자·괄호가 아닌 것)를 마을 아이콘으로 쓴다
_RE_EMOJI = re.compile(r"^([^\w\s\[\(]{1,4})\s")

_state_lock = threading.Lock()
_gdw_cache = {"at": 0.0, "data": None}


# ----------------------------------------------------------------------
# 상태 영속화 (Single JSON file with atomic write)
# ----------------------------------------------------------------------
def load_state() -> dict:
    with _state_lock:
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}


def save_state(data: dict) -> None:
    with _state_lock:
        os.makedirs(os.path.dirname(os.path.abspath(STATE_PATH)), exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_PATH)


def _update_section(key: str, section_data: dict) -> None:
    st = load_state()
    st[key] = section_data
    save_state(st)


# ----------------------------------------------------------------------
# 1. 서비스 응답 확인 (Uptime)
# ----------------------------------------------------------------------
class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirectHandler)


def targets() -> list[dict]:
    """확인 대상 목록 파싱: [{'name': ..., 'url': ..., 'what': ...}]"""
    out = []
    if not UPTIME_RAW:
        return out
    for part in UPTIME_RAW.split(";"):
        part = part.strip()
        if not part:
            continue
        tokens = [t.strip() for t in part.split("|")]
        if len(tokens) >= 2:
            name, url = tokens[0], tokens[1]
            what = tokens[2] if len(tokens) >= 3 else name
            if name and _SAFE_URL.match(url):
                out.append({"name": name, "url": url, "what": what})
    return out


def restart_cmds() -> dict:
    """서비스 이름 -> 재시작 명령 딕셔너리"""
    out = {}
    if not UPTIME_RESTART_RAW:
        return out
    for part in UPTIME_RESTART_RAW.split(";"):
        name, eq, cmd = part.partition("=")
        if eq and name.strip() and cmd.strip():
            out[name.strip()] = cmd.strip()
    return out


def run_restart(cmd: str) -> tuple[bool, str]:
    """다시 시작 명령 실행 (ssh 설정 시 ssh 경유, 없으면 로컬 sh -c) -> (성공, 오류내용)"""
    args = (
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", UPTIME_RESTART_SSH, cmd]
        if UPTIME_RESTART_SSH
        else ["sh", "-c", cmd]
    )
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=120)
        return p.returncode == 0, (p.stderr or p.stdout or "").strip()[-160:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, repr(e)[:160]


def probe(url: str, get=None) -> tuple[bool, float, str]:
    """
    URL 호출 상태 점검 -> (응답여부, 소요시간초, 오류메시지)
    리다이렉트(3xx)나 인증요구(401/403 등 4xx)도 서버 프로세스가 살아있는 응답으로 간주.
    5xx, 연결 실패, 타임아웃만 실패로 처리.
    """
    t0 = time.monotonic()
    if get is not None:
        try:
            code = get(url)
            took = time.monotonic() - t0
            if code >= 500:
                return False, took, f"HTTP {code}"
            return True, took, ""
        except Exception as e:
            return False, time.monotonic() - t0, str(e)[:120]

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "village-secretary"},
        method="GET",
    )
    try:
        with _opener.open(req, timeout=UPTIME_TIMEOUT) as resp:
            code = resp.getcode()
    except urllib.error.HTTPError as e:
        code = e.code
    except urllib.error.URLError as e:
        took = time.monotonic() - t0
        reason = getattr(e, "reason", e)
        if isinstance(reason, socket.timeout) or "timed out" in str(reason).lower():
            return False, took, f"{UPTIME_TIMEOUT:g}초 안에 응답 없음"
        return False, took, "연결 안 됨 (꺼졌거나 포트가 닫힘)"
    except (socket.timeout, TimeoutError):
        took = time.monotonic() - t0
        return False, took, f"{UPTIME_TIMEOUT:g}초 안에 응답 없음"
    except Exception as e:
        took = time.monotonic() - t0
        return False, took, str(e)[:120]

    took = time.monotonic() - t0
    if code >= 500:
        return False, took, f"HTTP {code}"
    return True, took, ""


def _minutes(since: str, now: datetime) -> int:
    try:
        return max(1, round((now - datetime.fromisoformat(since)).total_seconds() / 60))
    except (ValueError, TypeError):
        return 0


def _auto_restart(t: dict, s: dict, now: datetime, restarter) -> str:
    """응답 없는 서비스 자동 복구 판단 및 실행"""
    cmd = restart_cmds().get(t["name"])
    if not UPTIME_AUTORESTART or not cmd or s.get("fails", 0) < UPTIME_RESTART_N:
        return ""
    stamp, today = now.isoformat(timespec="seconds"), now.strftime("%Y-%m-%d")
    if s.get("restart_day") != today:
        s.update(restart_day=today, restarts=0, restart_capped="")
    last = s.get("restart_at")
    if last:
        try:
            if (now - datetime.fromisoformat(last)).total_seconds() < UPTIME_RESTART_GAP_MIN * 60:
                return ""
        except ValueError:
            pass

    if s["restarts"] >= UPTIME_RESTART_DAILY_MAX:
        if s.get("restart_capped"):
            return ""
        s["restart_capped"] = stamp
        return (
            f"🧯 **{t['name']}** 자동 복구 한도 - 오늘 {UPTIME_RESTART_DAILY_MAX}번 다시 시작해도 응답이 없어요. "
            f"관리자 확인이 필요합니다 (`{cmd}`, 로그를 봐 주세요)."
        )

    ok, err = restarter(cmd)
    s["restart_at"] = stamp
    s["restarts"] = s.get("restarts", 0) + 1
    print(f"[비서/응답확인] {t['name']} 자동 재시작 ({'성공' if ok else '실패'}): {cmd} {err}")
    if ok:
        return f"🔧 **{t['name']}** 응답이 없어 다시 시작했어요 (오늘 {s['restarts']}번째, `{cmd}`) - 다시 응답하면 알릴게요."
    return f"⚠️ **{t['name']}** 다시 시작하지 못했어요 (`{cmd}`): {err or '오류'}"


def uptime_step(
    now: datetime | None = None,
    prober=None,
    tlist: list[dict] | None = None,
    restarter=None,
) -> list[str]:
    """[매분 실행] 모든 서비스를 확인하고 상태를 갱신하며 이벤트 알림 문구를 반환"""
    now = now or datetime.now()
    targets_list = targets() if tlist is None else tlist
    active_targets = [t for t in targets_list if t.get("url")]
    if not active_targets:
        return []

    probe_fn = prober or probe
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(active_targets)) as ex:
        results = dict(zip([t["name"] for t in active_targets], ex.map(lambda t: probe_fn(t["url"]), active_targets)))

    st = load_state()
    uptime_state = st.setdefault("uptime", {})
    svc = uptime_state.setdefault("svc", {})
    stamp = now.isoformat(timespec="seconds")
    msgs = []

    for t in active_targets:
        ok, took, err = results[t["name"]]
        s = svc.setdefault(t["name"], {})
        s.update(at=stamp, ms=round(took * 1000), error=err)

        if ok:
            if s.get("alerted"):
                msgs.append(f"✅ **{t['name']}** 다시 응답 ({t['what']}) - 약 {_minutes(s.get('down_since', stamp), now)}분 동안 멈춰 있었음")
                print(f"[비서/응답확인] {t['name']} 회복")
            s.update(fails=0, down_since="", alerted="")
            s["slow"] = s.get("slow", 0) + 1 if took > UPTIME_SLOW_SEC else 0
            if s["slow"] >= UPTIME_SLOW_N and not s.get("slow_alerted"):
                s["slow_alerted"] = stamp
                msgs.append(f"🐢 **{t['name']}** 응답이 느림 - {UPTIME_SLOW_N}분째 {UPTIME_SLOW_SEC:g}초 넘게 걸림 (지금 {took:.1f}초, {t['what']})")
            elif s["slow"] == 0:
                s["slow_alerted"] = ""
            continue

        s["fails"] = s.get("fails", 0) + 1
        if s["fails"] == 1:
            s["down_since"] = stamp
        day = now.strftime("%Y-%m-%d")
        s["down_min"] = (s.get("down_min", 0) if s.get("down_day") == day else 0) + 1
        s["down_day"] = day

        if s["fails"] < UPTIME_FAIL_N:
            continue

        last = s.get("alerted")
        stale = True
        if last:
            try:
                stale = (now - datetime.fromisoformat(last)).total_seconds() >= UPTIME_REPEAT_MIN * 60
            except ValueError:
                stale = True

        if stale:
            again = " (계속 멈춰 있음)" if last else ""
            msgs.append(
                f"⛔ **{t['name']}** 응답 없음{again} - {err} · 약 {_minutes(s['down_since'], now)}분째\n"
                f"영향: {t['what']}이 안 될 수 있어요. (`{t['url']}`)"
            )
            if not last and runbook.hint(t["name"]):
                msgs[-1] += "\n" + runbook.hint(t["name"])      # 담당 주민과 대응 문서의 '먼저 할 일'
            s["alerted"] = stamp
            print(f"[비서/응답확인] {t['name']} 응답 없음: {err}")

        fix = _auto_restart(t, s, now, restarter or run_restart)
        if fix:
            msgs.append(fix)

    # 설정에서 제거된 서비스 정리
    curr_names = {t["name"] for t in active_targets}
    for name in [n for n in svc if n not in curr_names]:
        svc.pop(name, None)

    save_state(st)
    return msgs


def status_text(now: datetime | None = None) -> str:
    """현재 서비스 점검 현황 요약 텍스트"""
    now = now or datetime.now()
    st = load_state().get("uptime", {})
    svc = st.get("svc") or {}
    all_targets = targets()

    lines = [f"🛰️ **서비스 응답 확인** ({now:%H:%M}, 매분)"]
    if not ENABLED:
        lines[0] += " - 비서 기능 꺼짐 (PROXMOX_VILLAGE_SECRETARY=0)"

    if not all_targets:
        lines.append("• 확인 대상 없음 (PROXMOX_VILLAGE_UPTIME 환경 변수를 설정해 주세요)")
    else:
        for t in all_targets:
            s = svc.get(t["name"])
            if not s:
                lines.append(f"• {t['name']}: 아직 확인 전")
            elif s.get("fails"):
                down_time = str(s.get("down_since", ""))[11:16]
                lines.append(f"• ⛔ {t['name']}: 응답 없음 {s['fails']}번째 ({s.get('error')}) · {down_time}부터")
            else:
                slow = " 🐢" if s.get("slow", 0) >= UPTIME_SLOW_N else ""
                lines.append(f"• ✅ {t['name']}: {s.get('ms', 0)}ms{slow}")
            lines[-1] += f" - {t['what']}"

    lines.append(
        f"-# {UPTIME_FAIL_N}번 연속(약 {UPTIME_FAIL_N}분) 응답이 없으면 알림을 보냅니다. "
        f"대상 추가는 PROXMOX_VILLAGE_UPTIME에 이름|주소|설명 형식으로 지정하세요."
    )
    return "\n".join(lines)


# ----------------------------------------------------------------------
# 2. 원고 입고 대기열 감시 (GDW Queue)
# ----------------------------------------------------------------------
def gdw_enabled() -> bool:
    return bool(BOA_URL and BOA_TOKEN)


def _target_mcp(name: str) -> tuple[str, str]:
    if name.startswith("tgup_") and TGUP_URL and TGUP_TOKEN:
        return TGUP_URL, TGUP_TOKEN
    return BOA_URL, BOA_TOKEN


def call_tool(name: str, arguments: dict | None = None, timeout: int = 8):
    """MCP JSON-RPC 도구 호출"""
    url, token = _target_mcp(name)
    if not url or not token:
        raise RuntimeError(f"MCP 주소 또는 토큰 미설정 ({name})")
    endpoint = url.rstrip("/") + "/mcp"
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}}
    }).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "village-secretary",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        raise RuntimeError(f"MCP 연결 실패 ({name}): {e}") from e

    result = body.get("result") or {}
    text = next((c.get("text") for c in result.get("content") or [] if c.get("type") == "text"), "") or ""
    if body.get("error") or result.get("isError"):
        err_msg = str((body.get("error") or {}).get("message") or text or "도구 오류")[:200]
        raise RuntimeError(err_msg)
    data = result.get("structuredContent")
    return data if data is not None else json.loads(text or "{}")


def gdw_fetch(timeout: int = 8) -> dict | None:
    if not gdw_enabled():
        return None
    if _gdw_cache["data"] is not None and time.time() - _gdw_cache["at"] < 60:
        return _gdw_cache["data"]
    try:
        data = call_tool("gdw_status", timeout=timeout)
    except Exception as e:
        print(f"[비서/원고입고] 대기열 읽기 실패: {e}")
        return None
    _gdw_cache.update(at=time.time(), data=data)
    return data


def gdw_digest(status: dict | None, now: datetime | None = None) -> dict | None:
    if not isinstance(status, dict):
        return None
    now = now or datetime.now()
    counts = status.get("counts") or {}
    det = status.get("pending_detail") or {}
    pending = int(counts.get("pending") or 0) + int(counts.get("waiting") or 0)
    failed = int(counts.get("failed") or 0) + int(counts.get("timeout") or 0)
    oldest_min = 0
    if det.get("oldest"):
        try:
            oldest_dt = datetime.fromisoformat(str(det["oldest"])[:19])
            oldest_min = max(0, int((now.replace(tzinfo=None) - oldest_dt.replace(tzinfo=None)).total_seconds() // 60))
        except ValueError:
            oldest_min = 0

    alive = bool((status.get("worker") or {}).get("alive"))
    level = 0
    for lv, n, minutes in GDW_LEVELS:
        if pending >= n or (pending and oldest_min >= minutes):
            level = lv

    return {
        "pending": pending,
        "failed": failed,
        "oldest_min": oldest_min,
        "alive": alive,
        "level": level,
        "buffering": int(det.get("buffering") or 0),
        "ready": int(det.get("ready") or 0) + int(det.get("screening") or 0),
        "waiting": int(det.get("waiting") or 0),
        "activity": str((status.get("worker") or {}).get("activity") or "")[:60],
        "warnings": [str(w)[:160] for w in (status.get("warnings") or [])][:3],
    }


def _age(minutes: int) -> str:
    return f"{minutes // 60}시간 {minutes % 60}분" if minutes >= 60 else f"{minutes}분"


def gdw_line(d: dict | None) -> str:
    if not d:
        return ""
    if not d.get("alive"):
        return "입고 워커가 멈춰 있음" + (f" · 대기 {d['pending']}건" if d.get("pending") else "")
    bits = [
        f"입고 대기 {d['pending']}건" + (f"(가장 오래된 것 {_age(d['oldest_min'])})" if d["pending"] and d["oldest_min"] else "")
        if d.get("pending") else "입고 대기 없음"
    ]
    if d.get("failed"):
        bits.append(f"실패 {d['failed']}건")
    return " · ".join(bits)


def gdw_notice(d: dict, prev: dict) -> str | None:
    """상태 변화 감지 -> 운영 알림 텍스트 반환 (변화 없으면 None)"""
    was = {"level": int(prev.get("level") or 0), "dead": bool(prev.get("dead")), "fail": bool(prev.get("fail"))}
    dead = not d["alive"]
    fail = d["failed"] >= GDW_FAIL

    if dead and not was["dead"]:
        return f"📦 원고 입고 워커가 멈췄어요 (대기 {d['pending']}건). 확인이 필요합니다."
    if was["dead"] and not dead:
        return f"📦 원고 입고 워커가 다시 돌기 시작했어요 (대기 {d['pending']}건)."
    if d["level"] > was["level"]:
        word = "많이 밀렸어요" if d["level"] >= 2 else "밀리기 시작했어요"
        extra_fail = f", 실패 {d['failed']}건" if d['failed'] else ""
        return f"📦 원고 입고 대기열이 {word} (대기 {d['pending']}건, 가장 오래된 원고 {_age(d['oldest_min'])}{extra_fail})."
    if fail and not was["fail"]:
        return f"⚠️ 원고 입고에서 실패가 {d['failed']}건 쌓였어요. 확인이 필요합니다."
    if was["level"] and d["level"] == 0 and not dead:
        return "📦 밀렸던 원고 입고 대기열이 정상으로 돌아왔어요."
    return None


def gdw_check(now: datetime | None = None, fetch=None) -> list[str]:
    """[GDW_CHECK_MIN분마다 실행] 대기열 상태 확인 및 변화 감지"""
    if not gdw_enabled():
        return []
    now = now or datetime.now()
    fetch_fn = fetch or gdw_fetch
    d = gdw_digest(fetch_fn(), now)
    if not d:
        return []

    st = load_state()
    prev = st.get("gdw") or {}
    msg = gdw_notice(d, prev)

    st["gdw"] = {
        "level": d["level"],
        "dead": not d["alive"],
        "fail": d["failed"] >= GDW_FAIL,
        "at": now.isoformat(timespec="minutes"),
        "last": d,
    }
    save_state(st)

    return [msg] if msg else []


# ----------------------------------------------------------------------
# 3. 하루 운영 요약 (Ops Digest)
# ----------------------------------------------------------------------
def digest_due(now: datetime) -> bool:
    if not DIGEST_ENABLED or now.hour != DIGEST_HOUR:
        return False
    st = load_state().get("digest") or {}
    return st.get("day") != now.strftime("%Y-%m-%d")


def digest_mark(now: datetime) -> None:
    st = load_state()
    dig = st.setdefault("digest", {})
    dig["day"] = now.strftime("%Y-%m-%d")
    save_state(st)


def _safe_digest_part(fn, label: str) -> str:
    try:
        return fn()
    except Exception as e:
        print(f"[비서/운영요약] {label} 읽기 실패: {e}")
        return f"**{label}** 못 읽음"


def _digest_services(now: datetime) -> str:
    st = load_state().get("uptime", {})
    svc = st.get("svc") or {}
    today = now.strftime("%Y-%m-%d")
    parts = []
    tlist = targets()
    if not tlist:
        return "**서비스** 확인 대상 없음"

    for t in tlist:
        s = svc.get(t["name"]) or {}
        state = "❌ 응답 없음" if s.get("fails", 0) >= UPTIME_FAIL_N else "✅"
        extra = []
        if s.get("restart_day") == today and s.get("restarts"):
            extra.append(f"자동 복구 {s['restarts']}번")
        if s.get("down_day") == today and s.get("down_min"):
            extra.append(f"멈춤 약 {s['down_min']}분")
        parts.append(f"{t['name']} {state}" + (f" ({', '.join(extra)})" if extra else ""))
    return "**서비스** " + " · ".join(parts)


def _digest_webtoon(now: datetime, boa_fn) -> str:
    # MCP 글자 상한(60000자) 안에 들도록 100건만 (500건이면 잘려서 JSON 이 깨진다)
    hist = boa_fn("wtm_history", {"limit": 100}) or []
    since = (now - timedelta(hours=24)).timestamp()
    got = [
        h for h in hist
        if isinstance(h, dict)
        and h.get("type") in ("download", "manual_download")
        and float(h.get("ts") or 0) >= since
    ]
    kakao = sum(1 for h in got if str(h.get("platform") or "").startswith("kakao"))
    fails = sum(
        1 for h in hist
        if isinstance(h, dict) and "fail" in str(h.get("type") or "") and float(h.get("ts") or 0) >= since
    )
    stamps = [float(h.get("ts") or 0) for h in hist if isinstance(h, dict) and h.get("ts")]
    more = "+" if len(hist) >= 100 and stamps and min(stamps) >= since else ""   # 100건이 24시간을 다 못 덮음
    return (
        f"**웹툰** 지난 24시간 {len(got)}{more}화 받음 (네이버 {len(got) - kakao} · 카카오 {kakao})"
        + (f" · 실패 {fails}" if fails else "")
    )


def _digest_telegram(boa_fn) -> str:
    st = boa_fn("tgup_status", {"limit": 20}) or {}
    recent = [r for r in (st.get("recent") or []) if (r.get("ago_min") or 0) <= 24 * 60]
    ok = sum(1 for r in recent if r.get("result") == "올림")
    fail = sum(1 for r in recent if "실패" in str(r.get("result") or ""))
    line = (
        f"**텔레그램** 진행 목록 {st.get('queue_total', 0)} · 다시 시도 {len(st.get('retry') or [])} · "
        f"자막 기다림 {len(st.get('waiting_subs') or [])} · 최근 기록 중 24시간 안 올림 {ok}/실패 {fail}"
    )
    if st.get("throttle_warnings"):
        line += " · ⚠️ 속도 제한 " + "; ".join(st["throttle_warnings"])[:120]
    return line


def _digest_manuscripts(now: datetime, boa_fn) -> str:
    status = boa_fn("gdw_status", {})
    d = gdw_digest(status, now)
    if not d:
        return "**원고 입고** 못 읽음"
    worker_status = "" if d.get("alive", True) else " · ⚠️ 워커 멈춤"
    return f"**원고 입고** 대기 {d.get('pending', 0)} · 실패 {d.get('failed', 0)}{worker_status}"


def digest_build(now: datetime | None = None, boa=None) -> str:
    now = now or datetime.now()
    boa_fn = boa or (lambda name, args=None: call_tool(name, args or {}, timeout=20))

    lines = [   # 제목(⚙️ 하루 운영 요약 · 날짜)은 notify 가 붙인다
        _safe_digest_part(lambda: _digest_services(now), "서비스"),
        _safe_digest_part(lambda: _digest_webtoon(now, boa_fn), "웹툰"),
        _safe_digest_part(lambda: _digest_telegram(boa_fn), "텔레그램"),
        _safe_digest_part(lambda: _digest_manuscripts(now, boa_fn), "원고 입고"),
    ]
    return "\n".join(x for x in lines if x)


# ----------------------------------------------------------------------
# 4. 알림 전송 (Discord Webhook & Village add_event)
# ----------------------------------------------------------------------
def notify(texts: list[str], title: str, add_event=None, post=None) -> None:
    if not texts:
        return
    lines = []
    for t in texts:                    # 담당 주민이 있으면 지휘 체계(앱 → 서버 관리자 → 비서, 지시는 거꾸로)도 남긴다
        try:
            way = chain.note(t, add_event or (lambda _e: None))
        except Exception as e:  # noqa: BLE001  — 체계 표시 때문에 알림이 막히면 안 된다
            print(f"[비서/알림] 체계 표시 실패: {type(e).__name__}")
            way = ""
        lines.append(t + (f"\n-# {way}" if way else ""))
    full_body = "\n".join(lines)
    content = f"-# {title}\n{full_body}"
    if len(content) > 1990:
        content = content[:1990] + "…"

    # 1) 디스코드 전송
    if post is not None:
        try:
            post(content)
        except Exception as e:
            print(f"[비서/알림] 사용자 post 실패: {e}")
    elif DISCORD_WEBHOOK:
        try:
            d = {"username": NAME, "content": content, "allowed_mentions": {"parse": []}}
            try:
                import chat_relay      # 비서 초상화를 아바타로 (대화 중계와 같은 주소)
                if chat_relay.avatar_for(NAME):
                    d["avatar_url"] = chat_relay.avatar_for(NAME)
            except Exception:  # noqa: BLE001
                pass
            payload = json.dumps(d).encode("utf-8")
            req = urllib.request.Request(
                DISCORD_WEBHOOK,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "village-secretary"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception as e:
            print(f"[비서/알림] 디스코드 웹훅 전송 실패: {e}")

    # 2) 빌리지 대화/일지 피드 연동
    if add_event is not None:
        for t in texts:
            clean = re.sub(r"[*`]|^-#\s*", "", t).strip()
            # 첫 번째 이모지 추출 시도
            m = _RE_EMOJI.match(clean)
            icon = m.group(1) if m else "🛰️"
            try:
                add_event({
                    "from": NAME,
                    "to": "",
                    "kind": "ops_note",
                    "icon": icon,
                    "say": clean,
                })
            except Exception as e:
                print(f"[비서/알림] add_event 전달 실패: {e}")


# ----------------------------------------------------------------------
# 5. 백그라운드 스레드 러너
# ----------------------------------------------------------------------
def _loop(add_event=None):
    print(f"[{NAME}] 백그라운드 감시 루프 시작됨 (주기: 응답확인 1분, 원고입고 {GDW_CHECK_MIN}분, 요약 {DIGEST_HOUR}시)")
    gdw_counter = 0

    while True:
        try:
            now = datetime.now()

            # 1) 서비스 응답 확인 (매분)
            try:
                uptime_msgs = uptime_step(now)
                if uptime_msgs:
                    notify(uptime_msgs, f"🛰️ 서비스 응답 확인 · {now:%H:%M}", add_event)
            except Exception as e:
                print(f"[{NAME}] uptime_step 오류: {e}")

            # 2) 원고 입고 대기열 감시
            gdw_counter += 1
            if gdw_counter >= GDW_CHECK_MIN:
                gdw_counter = 0
                try:
                    gdw_msgs = gdw_check(now)
                    if gdw_msgs:
                        st = load_state().get("gdw") or {}
                        line = gdw_line(st.get("last"))
                        title = f"📦 원고 입고 · {now:%H:%M}" + (f" · {line}" if line else "")
                        notify(gdw_msgs, title, add_event)
                except Exception as e:
                    print(f"[{NAME}] gdw_check 오류: {e}")

            # 3) 하루 운영 요약 발송
            try:
                if digest_due(now):
                    report = digest_build(now)
                    notify([report], f"⚙️ 하루 운영 요약 · {now:%m/%d %H:%M}", add_event)
                    digest_mark(now)
            except Exception as e:
                print(f"[{NAME}] digest 실행 오류: {e}")

        except Exception as e:
            print(f"[{NAME}] 루프 예외: {e}")

        time.sleep(60)


def start(add_event=None) -> bool:
    """비서 기능을 백그라운드 스레드로 구동"""
    if not ENABLED:
        return False

    t_list = targets()
    features = [f"서비스 {len(t_list)}개 응답확인"]
    if gdw_enabled():
        features.append(f"원고입고 대기열 감시({GDW_CHECK_MIN}분 간격)")
    if DIGEST_ENABLED:
        features.append(f"매일 {DIGEST_HOUR}시 하루 운영요약")
    if DISCORD_WEBHOOK:
        features.append("디스코드 웹훅 알림")

    print(f"[{NAME}] 비서 활성화: " + ", ".join(features))

    th = threading.Thread(target=_loop, args=(add_event,), name="village-secretary", daemon=True)
    th.start()
    return True


# ----------------------------------------------------------------------
# CLI 커맨드 지원
# ----------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"

    if cmd == "digest":
        print(f"-# ⚙️ 하루 운영 요약 · {datetime.now():%m/%d %H:%M}\n" + digest_build())
    elif cmd == "status":
        print(status_text())
    else:
        print("사용법: python3 secretary.py [digest|status]")
