# -*- coding: utf-8 -*-
"""
Proxmox Village - 독립 실행형 웹앱 (읽기 전용)

Proxmox 호스트에서 지금 돌고 있는 "프로세스"를 마을 주민으로, "게스트(CT/VM)"를
마을 구역으로 그려서 보여 준다. 상태를 바꾸는 명령은 전혀 없다(읽기 전용).

데이터는 호스트에 ssh로 붙어 `top` 한 가지만 부른다. 이 ssh 대상/키는 discord_bot_v2가
쓰는 것과 똑같은 것을 재사용하면 된다(봇의 키는 호스트의 village-ctl.sh에 묶여 `top`
출력만 돌려준다). 따라서 이 앱도 서버 상태를 바꿀 방법이 없다.

표준 라이브러리만 쓴다(설치할 의존성 없음). Python 3.9+.

[환경 변수]
  PROXMOX_VILLAGE_SSH     호스트에 붙는 ssh 대상 (예: "zeeps" 또는 "user@host").
                          없으면 STATUS_HOST_SSH, PORING_LOADSHED_ZEEPS_SSH 순으로 찾는다.
  PROXMOX_VILLAGE_ENV     위 값을 읽어 올 .env 파일 경로(선택). 봇의 .env를 그대로 가리켜도 된다.
  PROXMOX_VILLAGE_TOP_CMD ssh 대신 돌릴 로컬 명령(선택, 테스트용). 설정하면 ssh를 쓰지 않는다.
  PROXMOX_VILLAGE_PORT    수신 포트 (기본 8770)
  PROXMOX_VILLAGE_HOST    바인드 주소 (기본 127.0.0.1 - 로컬에서만 접속)
  PROXMOX_VILLAGE_TTL     top 캐시 수명 초 (기본 3). 같은 창을 여러 개 열어도 이 간격보다
                          자주 ssh하지 않는다.
  PROXMOX_VILLAGE_SSH_TIMEOUT  ssh 연결 제한 초 (기본 5)
  PROXMOX_VILLAGE_SHOW_NO_CHAR  apps.json 에서 char 가 없는(또는 없는 캐릭터 이름인) 주민도 보일지 (기본 0 = 숨김)
  PROXMOX_VILLAGE_SHOW_AUTO     top 프로세스로 자동 생성되는 주민을 보일지 (기본 0 = 숨김)

[캐릭터 상태·대화 (선택)]
  roster.json 의 주민에 status / chat 를 넣으면 세부창에 '현재 상태'(MCP/HTTP)와
  '대화창'(litellm)이 생긴다. 엔드포인트·헤더·키는 서버만 들고 있고, 브라우저에는
  has_status/has_chat 같은 사실만 내려 준다. 대화의 공통 연결은 아래 env 로 받는다.
  PROXMOX_VILLAGE_LITELLM_URL    litellm(OpenAI 호환) 베이스 URL. 예: http://127.0.0.1:4000
  PROXMOX_VILLAGE_LITELLM_KEY    Bearer 로 보낼 API 키
  PROXMOX_VILLAGE_LITELLM_MODEL  chat.model 이 없을 때 쓸 기본 모델
  PROXMOX_VILLAGE_STATUS_TIMEOUT 상태(MCP/HTTP) 조회 제한 초 (기본 6)
  PROXMOX_VILLAGE_CHAT_TIMEOUT   litellm 응답 제한 초 (기본 60)
"""
import base64
import hmac
import ipaddress
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import appsource
import auth
import cooling
import cronrun
import chain
import daylog
import layout
import life
import mcpview
import runbook
import scanview
import theater

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
APPS_PATH = os.path.join(BASE_DIR, "apps.json")


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------
def _dotenv(path: str, key: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep and k.strip() == key:
                    v = re.split(r"\s+#", v, maxsplit=1)[0].strip().strip("'\"")
                    return v
    except OSError:
        pass
    return ""


def _ssh_target() -> str:
    env_path = os.getenv("PROXMOX_VILLAGE_ENV", "").strip()
    for key in ("PROXMOX_VILLAGE_SSH", "STATUS_HOST_SSH", "PORING_LOADSHED_ZEEPS_SSH"):
        v = os.getenv(key, "").strip()
        if not v and env_path:
            v = _dotenv(env_path, key)
        if v:
            return v
    return ""


def _int_env(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, "").strip() or default)
    except ValueError:
        return default


def _clean_env(key: str) -> str:
    """환경변수 값에서 '같은 줄 끝 주석'(공백+#...)과 둘러싼 따옴표·공백을 제거한다.
    systemd EnvironmentFile 은 줄 끝 주석을 값에 그대로 넣으므로(예:
    'http://host:4000   # 설명'), 이를 안 떼면 URL 의 # 가 fragment 로 잘려 엉뚱한
    주소로 요청이 간다. 공백 없는 # 는 키 값에 들어갈 수 있어 건드리지 않는다."""
    return re.split(r"\s+#", os.getenv(key, ""), maxsplit=1)[0].strip().strip("'\"")


def _bool_env(key: str, default: bool) -> bool:
    v = _clean_env(key).lower()
    if not v:
        return default
    return v not in ("0", "false", "no", "off")


PORT = _int_env("PROXMOX_VILLAGE_PORT", 8770)
BIND_HOST = os.getenv("PROXMOX_VILLAGE_HOST", "127.0.0.1").strip() or "127.0.0.1"
CACHE_TTL = max(1, _int_env("PROXMOX_VILLAGE_TTL", 3))
SSH_TIMEOUT = max(2, _int_env("PROXMOX_VILLAGE_SSH_TIMEOUT", 5))
TOP_CMD = os.getenv("PROXMOX_VILLAGE_TOP_CMD", "").strip()
# 마을에 누구를 보일지. 기본은 'char 를 지정한 주민만'(자동 주민·char 없는 주민 숨김).
# 브라우저가 주민을 만들므로 /api/apps 응답의 display 로 내려 준다.
DISPLAY = {
    "show_no_char": _bool_env("PROXMOX_VILLAGE_SHOW_NO_CHAR", False),
    "show_auto": _bool_env("PROXMOX_VILLAGE_SHOW_AUTO", False),
}
# 다른 컨테이너에서 도는 앱 수집기(같은 앱)의 주소들. 각자 자기 /proc 만 보므로,
# 메인 마을이 이웃 컨테이너의 /api/apps 를 받아 합친다. 예:
#   PROXMOX_VILLAGE_APP_PEERS="http://192.168.0.27:8770,http://plex01:8770"
# 베이스 URL 을 적으면 되고(뒤에 /api/apps 는 서버가 붙인다), 실수로 /api/apps 를
# 붙여 적어도 동작하도록 끝의 경로를 정규화한다.
def _norm_peer(u):
    u = u.strip().rstrip("/")
    for suffix in ("/api/apps", "/api"):
        if u.endswith(suffix):
            u = u[: -len(suffix)].rstrip("/")
            break
    return u
APP_PEERS = [_norm_peer(u) for u in os.getenv("PROXMOX_VILLAGE_APP_PEERS", "").split(",") if u.strip()]

# litellm(OpenAI 호환 프록시) 대화창 설정 — 비밀값은 커밋하지 않는 env 로만 받는다.
#   PROXMOX_VILLAGE_LITELLM_URL   예: http://127.0.0.1:4000  (/v1/chat/completions 는 서버가 붙임)
#   PROXMOX_VILLAGE_LITELLM_KEY   Bearer 로 보낼 API 키
#   PROXMOX_VILLAGE_LITELLM_MODEL 캐릭터가 모델을 지정하지 않을 때 쓸 기본 모델
LITELLM_URL = _clean_env("PROXMOX_VILLAGE_LITELLM_URL")
LITELLM_KEY = _clean_env("PROXMOX_VILLAGE_LITELLM_KEY")
LITELLM_MODEL = _clean_env("PROXMOX_VILLAGE_LITELLM_MODEL")
ROSTER_PATH = os.path.join(BASE_DIR, "roster.json")
STATUS_TIMEOUT = max(2, _int_env("PROXMOX_VILLAGE_STATUS_TIMEOUT", 6))   # MCP/HTTP 상태 조회 제한(초)
CHAT_TIMEOUT = max(5, _int_env("PROXMOX_VILLAGE_CHAT_TIMEOUT", 60))      # litellm 응답 제한(초)
CHAT_BODY_MAX = 65536                                                    # POST /api/chat 본문 상한(바이트)


# ---------------------------------------------------------------------------
# top 수집 + 파싱 (discord_bot_v2 scripts/server_status_mcp.py 와 같은 포맷)
# ---------------------------------------------------------------------------
def parse_top(out: str):
    """village-ctl.sh top 출력 -> {"cores", "guests":[...], "processes":[...]} 또는 None.

    cpu_percent 는 코어 1개 = 100 기준. machine_percent 는 머신 전체 대비 %.
    """
    cores, guests, procs = None, [], []
    for line in (out or "").splitlines():
        parts = line.split()
        try:
            if parts[:1] == ["cores"] and len(parts) == 2:
                cores = int(parts[1])
            elif parts[:1] == ["guest"] and len(parts) == 3:
                kind, gid, name = (parts[1].split(":", 2) + ["", ""])[:3]
                guests.append({"kind": kind, "id": gid, "name": name,
                               "cpu_percent": float(parts[2])})
            elif parts[:1] == ["proc"] and len(parts) >= 4:
                kind, gid, name = (parts[1].split(":", 2) + ["", ""])[:3]
                procs.append({"guest": f"{kind}:{gid}:{name}",
                              "guest_kind": kind, "guest_id": gid, "guest_name": name,
                              "name": " ".join(parts[2:-1]),
                              "cpu_percent": float(parts[-1])})
        except (ValueError, IndexError):
            continue
    if cores is None and not guests:
        return None
    cores_div = cores or 1
    for g in guests:
        g["machine_percent"] = round(g["cpu_percent"] / cores_div, 1)
    for p in procs:
        p["machine_percent"] = round(p["cpu_percent"] / cores_div, 1)
    guests.sort(key=lambda g: g["cpu_percent"], reverse=True)
    procs.sort(key=lambda p: p["cpu_percent"], reverse=True)
    # 호스트 전체 CPU(%) — 게스트 합을 코어 수로 나눠 머신 대비로. 게스트가 없으면
    # 최상위 프로세스 합으로 근사. 분수대 물높이·헤더 표시에 쓰인다.
    base = guests if guests else procs
    host_percent = None
    if base is not None:
        host_percent = round(min(100.0, sum(x["cpu_percent"] for x in base) / cores_div), 1)
    return {"cores": cores, "guests": guests, "processes": procs,
            "host_percent": host_percent}


def _collect_top():
    """(data|None, reason). 상태를 바꾸지 않는 읽기 전용 호출."""
    if TOP_CMD:
        try:
            p = subprocess.run(TOP_CMD, shell=True, capture_output=True,
                               text=True, timeout=SSH_TIMEOUT + 10)
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, f"로컬 명령 실패: {type(e).__name__}"
        data = parse_top(p.stdout) if p.returncode == 0 else None
        if not data:
            err = (p.stderr.strip().splitlines() or [""])[-1][:160]
            return None, f"top 출력을 읽지 못함: {err or p.returncode}"
        return data, ""

    ssh = _ssh_target()
    if not ssh:
        return None, ("호스트 접속이 설정되지 않음 - PROXMOX_VILLAGE_SSH "
                      "(또는 STATUS_HOST_SSH / PORING_LOADSHED_ZEEPS_SSH) 를 설정하세요")
    try:
        p = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT}", ssh, "top"],
            capture_output=True, text=True, timeout=SSH_TIMEOUT + 10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"호스트에 접속하지 못함: {type(e).__name__}"
    data = parse_top(p.stdout) if p.returncode == 0 else None
    if not data:
        err = (p.stderr.strip().splitlines() or [""])[-1][:160]
        if "허용되지 않은" in err:
            return None, "호스트가 top을 지원하지 않음 (village-ctl.sh 갱신 필요)"
        return None, f"호스트 응답을 읽지 못함: {err or p.returncode}"
    return data, ""


# ---------------------------------------------------------------------------
# 캐시 (여러 창이 붙어도 TTL 안에서는 ssh 한 번만)
# ---------------------------------------------------------------------------
_lock = threading.Lock()
_cache = {"ts": 0.0, "payload": None}


def get_snapshot():
    now = time.time()
    with _lock:
        cached = _cache["payload"]
        if cached and now - _cache["ts"] < CACHE_TTL:
            return cached
        data, reason = _collect_top()
        payload = {
            "ok": data is not None,
            "reason": reason,
            "ts": now,
            "ttl": CACHE_TTL,
            "source": "local" if TOP_CMD else ("ssh:" + (_ssh_target() or "?")),
            **(data or {"cores": None, "guests": [], "processes": [], "host_percent": None}),
        }
        # ssh가 잠깐 실패하면 직전 성공 스냅샷을 stale 표시로 유지한다.
        if data is None and cached and cached.get("ok"):
            stale = dict(cached)
            stale["stale"] = True
            stale["reason"] = reason
            stale["ts"] = now
            _cache["ts"] = now
            _cache["payload"] = payload  # 다음 요청은 다시 실제 시도
            return stale
        _cache["ts"] = now
        _cache["payload"] = payload
        return payload


# ---------------------------------------------------------------------------
# 앱 수집기 (/api/apps) — 로컬 /proc 읽기 전용
# ---------------------------------------------------------------------------
_apps_lock = threading.Lock()
_apps_cache = {"ts": 0.0, "payload": None}
_apps_cfg = {"mtime": None, "apps": []}

# peer(이웃 수집기) 응답을 "끈끈하게" 캐시한다. 한 번 성공하면 그 앱 목록을 들고
# 있다가, 다음 조회가 타임아웃·지연되어 실패해도 직전 성공분을 그대로 보여 준다.
# (그래야 주민이 깜빡깜빡 나타났다 사라지지 않는다.)
_peer_cache = {}            # url -> {"ts", "apps", "host"}
PEER_TIMEOUT = 8            # 이웃 /api/apps HTTP 타임아웃(초). docker stats 가 느릴 수 있어 넉넉히.
PEER_STICKY_TTL = 90        # 실패 시 직전 성공분을 이 시간(초)까지 유지.


def _load_apps_cfg():
    # apps.json 과 그것이 참조하는 behavior 파일(config)들의 최신 수정시각을 본다
    # — behavior 파일만 고쳐도 자동 리로드되도록.
    mtime = appsource.source_mtime(APPS_PATH)
    if mtime is None:
        _apps_cfg["mtime"] = None
        _apps_cfg["apps"] = []
        return _apps_cfg["apps"]
    if mtime != _apps_cfg["mtime"]:
        _apps_cfg["apps"] = appsource.load_apps(APPS_PATH)
        _apps_cfg["mtime"] = mtime
    return _apps_cfg["apps"]


def get_apps_snapshot():
    now = time.time()
    with _apps_lock:
        cached = _apps_cache["payload"]
        if cached and now - _apps_cache["ts"] < CACHE_TTL:
            return cached
        host = socket.gethostname()
        cfg = _load_apps_cfg()
        peers = []
        try:
            apps = appsource.scan(cfg) if cfg else []
            cfg_by_name = {a.get("name"): a for a in cfg}
            for a in apps:
                a["host"] = host
                # 이 앱에 status/chat 설정이 있으면 세부창에 상태창·대화창을 띄울 수 있게 표시.
                # 엔드포인트·키는 서버만 들고 있고, cid(=a#이름) 로만 조회받는다.
                c = cfg_by_name.get(a.get("name"))
                if c:
                    cid = "a#" + str(a.get("name"))
                    annotate_status_chat(a, c, cid)
                    # 역할(예: 비서=메신저). 브라우저가 '누가 심부름꾼인지' 알게 한다.
                    if c.get("role"):
                        a["role"] = str(c["role"])[:24]
                if c and isinstance(c.get("place"), str) and c["place"].strip():
                    a["place"] = c["place"].strip()[:20]         # 일터가 있는 배경에서 설 앞마당
                if c and isinstance(c.get("village"), str) and c["village"].strip():
                    a["village"] = c["village"].strip()[:20]     # 여러 마을 배경에서 사는 마을
                if c and appsource.web_url(c.get("web")):
                    a["web"] = appsource.web_url(c["web"])       # 창의 [🌐 웹 열기] 단추
                if c and c.get("home") == "outside":
                    a["home"] = "outside"
                if c and isinstance(c.get("patrol"), dict):
                    tm = c["patrol"].get("top_match")
                    if isinstance(tm, str): tm = [tm]
                    if isinstance(tm, list):
                        pat = [str(x).strip()[:40] for x in tm if str(x).strip()]
                        if pat: a["patrol"] = {"top_match": pat[:5]}
                    if c["patrol"].get("host_cpu") is True:      # 호스트 전체 CPU 만큼 돈다
                        a["patrol"] = {"host_cpu": True}
                if c and isinstance(c.get("guest"), str) and c["guest"].strip():
                    a["guest"] = c["guest"].strip()[:40]         # 서버(게스트·호스트) 자체를 나타내는 주민
                if c and isinstance(c.get("schedule"), str):
                    a["schedule"] = c["schedule"][:60]
                if scanview.enabled(c):
                    a["has_scan"] = True                         # 창에 [스캔] 탭
                    note = scanview.note(c)                      # 머리 위 표시. 기다리지 않는다
                    if note:
                        a["busy_note"] = note
                    a["cid"] = cid
                if c and c.get("type") == "cron" and (isinstance(c.get("run"), dict) or a.get("name") in cronrun.jobs()):
                    a["can_run"] = True                          # 프로필에 [수동 실행] 버튼
                    a["cid"] = cid                               # 상태·대화가 없는 주민도 지목할 수 있게
                if c and isinstance(c.get("trend"), dict) and c["trend"].get("file"):
                    a["has_trend"] = True                        # 창에 [📈 추이] 탭
                    a["cid"] = cid
                if c and c.get("router") is True:
                    a["has_router"] = True                       # 창에 [공유기] 탭 (원격 관리 포트 켜고 끄기)
                if c and c.get("cooling") is True and auth.ENABLED:
                    a["has_cooling"] = True                      # 창에 [과열] 탭 (뜨거우면 덜 쓰는 앱부터 멈춤)
                if c:
                    # status.live 가 있으면 "지금 재생 중" 같은 상태를 서버가 백그라운드로
                    # 가볍게 확인해 live(true/false)만 실어 준다(머리 위 오버레이용). 세부
                    # 내용(사용자 등)은 내보내지 않는다.
                    dyn = get_app_dynamic(cid, c)
                    if dyn is not None:
                        if dyn.get("has_live"):
                            a["has_live"] = True   # live 추적 켜진 앱: 오버레이는 live 기준만(CPU 무관)
                        if dyn.get("live") is not None:
                            a["live"] = dyn["live"]
                        if dyn.get("live_title"):
                            a["live_title"] = dyn["live_title"]   # 재생 중 제목(머리 위 뱃지)
                        if dyn.get("live") and theater.showing(cid):
                            a["showing"] = theater.showing(cid)   # 극장 스크린: [{title, poster 번호}]
                        if dyn.get("users"):
                            a["users"] = dyn["users"]             # 접속 중인 사람 수(이름은 안 나간다)
                        if dyn.get("goto"):
                            a["goto"] = dyn["goto"]
            payload = {"ok": True, "configured": len(cfg), "host": host,
                       "ts": now, "ttl": CACHE_TTL, "apps": apps, "peers": peers}
        except Exception as e:  # /proc 읽기 실패 등은 치명적이지 않게
            payload = {"ok": False, "reason": f"{type(e).__name__}", "host": host,
                       "ts": now, "ttl": CACHE_TTL, "apps": [], "peers": peers}
        # 이웃 컨테이너의 앱 수집기 합치기(읽기 전용 HTTP). 실패하면 직전 성공분을
        # 재사용해 주민이 깜빡이지 않게 한다("sticky").
        for pidx, url in enumerate(APP_PEERS):
            info = {"url": url, "ok": False}
            peer_apps = None
            try:
                import urllib.request
                with urllib.request.urlopen(url + "/api/apps", timeout=PEER_TIMEOUT) as r:
                    pj = json.loads(r.read().decode("utf-8", "replace"))
                phost = pj.get("host") or url
                peer_apps = []
                for a in (pj.get("apps") or []):
                    a.setdefault("host", phost)
                    # 다른 컨테이너 앱의 상태/대화는 그 peer 가 설정을 들고 있다. 메인은
                    # cid 에 peer 번호를 붙여 두고, 조회 시 그 peer 로 프록시한다.
                    if a.get("cid"):
                        a["cid"] = "p#" + str(pidx) + "#" + a["cid"]
                    peer_apps.append(a)
                _peer_cache[url] = {"ts": now, "apps": peer_apps, "host": phost}
                info.update(ok=True, host=phost, count=len(peer_apps))
            except Exception as e:
                # 실패: 직전 성공분이 아직 신선하면 그대로 사용(깜빡임 방지)
                cached_peer = _peer_cache.get(url)
                if cached_peer and now - cached_peer["ts"] < PEER_STICKY_TTL:
                    peer_apps = cached_peer["apps"]
                    info.update(ok=True, stale=True, host=cached_peer["host"],
                                count=len(peer_apps), reason=type(e).__name__)
                else:
                    info["reason"] = type(e).__name__
            if peer_apps:
                payload["apps"].extend(peer_apps)
            peers.append(info)
        for a in payload["apps"]:
            if a.get("schedule"):
                a["cron"] = cron_state(a.get("name"))     # 보고는 메인 마을로만 오므로 이웃 것도 여기서 채운다
            if daylog.ENABLED:
                a["has_log"] = True                       # 창에 [일지]·[대응] 탭
            if WORK_URL and WORK_TOKEN and auth.ENABLED and str(a.get("role") or "").lower() == "secretary":
                a["has_work"] = True                      # 비서 창에 [업무] 탭
            if DRAW_URL and DRAW_TOKEN and auth.ENABLED and str(a.get("role") or "").lower() == "secretary":
                a["has_draw"] = True                      # 비서 창에 [그림] 탭
            if a.get("has_router") and not (WORK_URL and WORK_TOKEN and auth.ENABLED):
                a.pop("has_router")
        payload["display"] = DISPLAY
        _apps_cache["ts"] = now
        _apps_cache["payload"] = payload
        return payload


# ---------------------------------------------------------------------------
# 생활 이벤트 (/api/event 수집, /api/events 조회) — 읽기 전용 연출용
#   다른 프로세스/봇이 "rclone 이 책을 받아 북오아시스에게 넘김" 같은 사건을
#   POST /api/event {from,to,kind,icon} 로 알려 주면, 마을에서 캐릭터 간 전달
#   애니메이션으로 보여 준다. (CPU 기반 자동 연출은 클라이언트가 따로 만든다.)
# ---------------------------------------------------------------------------
_events_lock = threading.Lock()
_events = []            # [{id, ts, from, to, kind, icon}]
_event_seq = 0
EVENT_MAX = 120         # 보관 최대 개수
EVENT_TTL = 120         # 이보다 오래된 이벤트는 버린다(초)
EVENT_BODY_MAX = 4096   # 요청 본문 상한(바이트)
# 이벤트 id 에 서버 시작 시각을 넣어, 재시작 뒤 번호가 다시 1부터 시작해도 겹치지 않게 한다.
_EVENT_BOOT = format(int(time.time()), "x")

# 크론 주민의 '비서에게 보고'(kind=cron_done)는 이벤트(2분)보다 오래 남긴다. 화면을 안 보고
# 있을 때 들어온 보고도 나중에 대화 창에서 볼 수 있게 파일(reports.json)에 최근 것만 보관한다.
REPORT_KINDS = ("cron_done", "gas_report", "ops_note")   # ops_note: 비서(secretary.py)의 운영 알림
REPORT_MAX = 300
REPORT_TTL = 7 * 86400
REPORTS_PATH = os.getenv("PROXMOX_VILLAGE_REPORTS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports.json"))
_reports_lock = threading.Lock()


def _load_reports():
    try:
        with open(REPORTS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return [r for r in data if isinstance(r, dict) and r.get("id")] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


_reports = _load_reports()


def _save_reports_locked():
    tmp = REPORTS_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_reports, f, ensure_ascii=False)
        os.replace(tmp, REPORTS_PATH)
    except OSError:
        pass


def _add_report(ev):
    cutoff = time.time() - REPORT_TTL
    with _reports_lock:
        _reports.append(dict(ev))
        del _reports[:max(0, len(_reports) - REPORT_MAX)]
        while _reports and _reports[0]["ts"] < cutoff:
            _reports.pop(0)
        _save_reports_locked()


def get_reports_snapshot(since=0.0):
    cutoff = max(float(since or 0), time.time() - REPORT_TTL)
    with _reports_lock:
        out = [r for r in _reports if r.get("ts", 0) > cutoff]
    return {"ok": True, "reports": out}

# 외부(RSS 게이트웨이 등)가 보내는 '편지' 수신. 아무나 못 넣게 토큰이 필요하며,
# 토큰(PROXMOX_VILLAGE_MAIL_TOKEN)이 설정되지 않으면 엔드포인트는 비활성이다.
MAIL_TOKEN = os.getenv("PROXMOX_VILLAGE_MAIL_TOKEN", "").strip()
MAIL_CHAIR = os.getenv("PROXMOX_VILLAGE_MAIL_CHAIR", "비서").strip() or "비서"
GAS_NAME = os.getenv("PROXMOX_VILLAGE_GAS_NAME", "G.A.S통신").strip() or "G.A.S통신"
MAIL_BODY_MAX = 16384   # 편지 본문 상한(바이트)
MAIL_MAX_ITEMS = 10     # 한 번에 받을 편지 최대 개수


# 예약 작업 주민이 지금 일하는지: 시작(cron_start) 보고에서 완료(cron_done) 보고까지. 이벤트는 2분이면 사라져
# 화면을 늦게 열면 알 수 없으므로 서버가 기억한다(재시작해도 이어지게 파일로). 겹쳐 돌면 개수만큼 센다.
CRON_RUN_TTL = 6 * 3600      # 완료 보고가 끝내 안 오면(서버가 꺼짐 등) 이 뒤엔 쉬는 것으로 본다
CRON_RUNS_PATH = os.path.join(os.path.dirname(REPORTS_PATH), "cron_runs.json")
_cron_lock = threading.Lock()


def _load_cron_runs():
    try:
        with open(CRON_RUNS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): [float(t) for t in v] for k, v in data.items() if isinstance(v, list)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


_cron_runs = _load_cron_runs()


def _note_cron(ev):
    with _cron_lock:
        runs = [t for t in _cron_runs.get(ev["from"], []) if ev["ts"] - t < CRON_RUN_TTL]
        if ev["kind"] == "cron_start":
            runs.append(ev["ts"])
        elif runs:
            runs.pop(0)
        elif ev["from"] not in _cron_runs:
            return                                        # 시작 보고 없이 말만 전한 주민(village-tell 등)
        if runs:
            _cron_runs[ev["from"]] = runs
        else:
            _cron_runs.pop(ev["from"], None)
        try:
            with open(CRON_RUNS_PATH + ".tmp", "w", encoding="utf-8") as f:
                json.dump(_cron_runs, f, ensure_ascii=False)
            os.replace(CRON_RUNS_PATH + ".tmp", CRON_RUNS_PATH)
        except OSError:
            pass


def cron_state(name):
    """{working: 지금 도는 개수, since, last: 마지막 완료 보고 {ts, icon, say}}"""
    now = time.time()
    with _cron_lock:
        runs = [t for t in _cron_runs.get(str(name), []) if now - t < CRON_RUN_TTL]
    out = {"working": len(runs), "since": min(runs, default=0)}
    with _reports_lock:
        last = next((r for r in reversed(_reports) if r.get("kind") == "cron_done" and r.get("from") == name), None)
    if last:
        out["last"] = {"ts": last.get("ts", 0), "icon": last.get("icon", ""), "say": last.get("say", "")}
    return out


def _clip(s, n=40):
    return str(s or "")[:n]


def add_event(d):
    global _event_seq
    now = time.time()
    host = socket.gethostname()
    with _events_lock:
        _event_seq += 1
        ev = {"id": f"{host}:{_EVENT_BOOT}:{_event_seq}", "ts": now,
              "from": _clip(d.get("from")), "to": _clip(d.get("to")),
              "kind": _clip(d.get("kind"), 24), "icon": _clip(d.get("icon"), 8),
              # say/reply 는 일지·대화창에 전문을 쌓기 위해 넉넉히 둔다(말풍선은 클라이언트가 줄임).
              "say": _clip(d.get("say"), 1200 if d.get("kind") == "ops_note" or d.get("long") else 300), "reply": _clip(d.get("reply"), 300),
              "link": _clip(d.get("link"), 300), "source": _clip(d.get("source"), 40)}
        _events.append(ev)
        # 오래된 것·초과분 정리
        cutoff = now - EVENT_TTL
        del _events[:max(0, len(_events) - EVENT_MAX)]
        while _events and _events[0]["ts"] < cutoff:
            _events.pop(0)
        if ev["kind"] == "life" and isinstance(d.get("lines"), list):      # 주민 잡담(life.py 가 만든 것만)
            ev["lines"] = [{"who": _clip(x.get("who")), "say": _clip(x.get("say"), 80)} for x in d["lines"][:6] if isinstance(x, dict)]
            ev["news"] = _clip(d.get("news"), 100)
            ev["bond"] = _clip(d.get("bond"), 80)
            ev["third"], ev["story"] = _clip(d.get("third")), _clip(d.get("story"), 60)
            ev["share"] = d.get("share") is not False                     # 디스코드로도 보낼지(chat_relay)
    chained = daylog.ENABLED and chain.wants(ev)
    if chained:                                           # 상관에게 보고하고, 모두에게는 비서가 알린다
        ev["to"], ev["share"] = chain.path(ev["from"])[1], False
    elif (ev["source"] == chain.SOURCE or d.get("share") is False) and isinstance(d.get("share"), bool):      # share: false 는 하루 로그에만 남길 보고
        ev["share"] = d["share"]
    if ev["kind"] in REPORT_KINDS:
        _add_report(ev)
    if ev["kind"] in ("cron_start", "cron_done"):
        _note_cron(ev)
        _apps_cache["ts"] = 0.0                           # 다음 조회에 바로 반영
    daylog.on_event(ev, MAIL_CHAIR)                       # 주민별 하루 로그 (꺼져 있으면 아무것도 안 함)
    try:
        import chat_relay      # 대화 창 → 디스코드 (켜져 있을 때만, 바로 돌아온다)
        chat_relay.offer(ev)
    except Exception:  # noqa: BLE001
        pass
    if chained:
        chain.up(ev["from"], ev["say"], ev["icon"], add_event)
    return ev


def _web_version():
    """화면 파일(html·js·css)의 지문. 서버가 켜질 때 한 번만 잰다: git pull 뒤 재시작이 끝나야 화면이 새로 고쳐지게."""
    import hashlib
    h = hashlib.sha1()
    for n in sorted(os.listdir(WEB_DIR)):
        if n.endswith((".html", ".js", ".css")):
            with open(os.path.join(WEB_DIR, n), "rb") as f:
                h.update(n.encode() + b"\0" + f.read())
    return h.hexdigest()[:12]


try:
    WEB_VERSION = _web_version()
except OSError:
    WEB_VERSION = ""


def get_events_snapshot():
    now = time.time()
    cutoff = now - EVENT_TTL
    with _events_lock:
        local = [e for e in _events if e["ts"] >= cutoff]
    out = list(local)
    # 이웃(peer)의 최근 이벤트도 합친다(실패는 조용히 무시, 짧은 타임아웃).
    for url in APP_PEERS:
        try:
            import urllib.request
            with urllib.request.urlopen(url + "/api/events", timeout=2) as r:
                pj = json.loads(r.read().decode("utf-8", "replace"))
            for e in (pj.get("events") or []):
                out.append(e)
        except Exception:
            pass
    out.sort(key=lambda e: e.get("ts", 0))
    return {"ok": True, "ts": now, "web": WEB_VERSION, "events": out[-EVENT_MAX:]}


def _ingest_mail(items):
    """외부가 보낸 편지 목록을 마을 이벤트로 바꾼다. 비서가 '도착' 요약을 알리고,
    편지마다 '우체통→비서' 카드(kind=mail)를 남겨 대화창에 뜨게 한다. 제목/링크만
    쓰고 제어는 하지 않는다(읽기 전용). 반환: 실제로 넣은 편지 수."""
    good = []
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        title = _clip(it.get("title"), 300).strip()
        link = _clip(it.get("link"), 300).strip()
        source = _clip(it.get("source"), 40).strip()
        if not title and not link:
            continue
        good.append((title, link, source))
        if len(good) >= MAIL_MAX_ITEMS:
            break
    if not good:
        return 0
    add_event({"from": MAIL_CHAIR, "to": "모두", "kind": "mail", "icon": "📬",
               "say": f"📬 새 편지 {len(good)}통이 도착했어요.", "reply": ""})
    for title, link, source in good:
        add_event({"from": f"📮 {source or '우체통'}", "to": MAIL_CHAIR,
                   "kind": "mail", "icon": "✉️", "say": title, "reply": link})
    return len(good)


def _ingest_gas(items):
    """G.A.S통신 입력 처리. 각 항목은 title, link, source, text 를 가질 수 있다."""
    good = []
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        title = _clip(it.get("title"), 300).strip()
        text = _clip(it.get("text"), 300).strip()
        link = _clip(it.get("link"), 300).strip()
        source = _clip(it.get("source"), 40).strip()
        if not title and not text and not link:
            continue
        say = title
        if title and text:
            say = f"{title} — {text}"
        elif text:
            say = text
        good.append({"say": say, "link": link, "source": source, "title": title, "text": text})
        if len(good) >= MAIL_MAX_ITEMS:
            break
    for g in good:
        add_event({"from": GAS_NAME, "to": MAIL_CHAIR, "kind": "gas_report", "icon": "📡",
                   "say": g["say"], "reply": "", "link": g["link"], "source": g["source"]})
        _gas_autorun(g)
    return len(good)


def _gas_autorun(g):
    """"다운로드 완료 (총 N장)" 보고면 그 앨범만 압축하도록 호스트에 맡긴다.
    apps.json 주민의 run: {"host": "run-albumzip", "gas": "<보고의 source 앞부분>"} 이 있을 때만. source 는 "<이름> / <분류>"."""
    m = re.match(r"다운로드 완료 \(총 (\d{1,5})장", g["text"])
    name, sep, category = (x.strip() for x in g["source"].partition(" / "))
    if not (m and sep and category and g["title"]) or "/" in category + g["title"]:
        return
    who = next((e.get("name") for e in _load_apps_cfg()
                if isinstance(e.get("run"), dict) and e["run"].get("host") == "run-albumzip" and e["run"].get("gas") == name), None)
    if not who or not _ssh_target():
        return
    b64 = base64.urlsafe_b64encode(f"{category}/{g['title']}".encode()).decode().rstrip("=")

    def go():
        ok, out = _ops_ssh_run(_ssh_target(), f"run-albumzip {m.group(1)} {b64}")
        if not ok and "already" not in out:
            add_event({"from": who, "to": MAIL_CHAIR, "kind": "cron_done", "icon": "⚠️",
                       "say": "받은 앨범의 압축을 시작하지 못했어요. [수동 실행]으로 다시 할 수 있어요.", "reply": ""})
    threading.Thread(target=go, daemon=True).start()


# ---------------------------------------------------------------------------
# 캐릭터 상태(MCP / HTTP) + 대화(litellm) — 세부창에서 쓴다.
#   roster.json 의 각 주민에 선택적으로 status / chat 를 둘 수 있다(roster.json 은
#   공개 저장소에 커밋되지 않는다). 상태의 엔드포인트·헤더는 서버만 들고 있고,
#   브라우저에는 "상태/대화가 있다"는 사실과 라벨만 내려 준다(엔드포인트·키 미노출).
#     "status": {"mcp": {"url","tool","args","headers"}, "label", "refresh"}   또는
#               mcp 에 tool 대신 "tools": [...] 를 적으면 여러 도구를 묶어 글로 보여 준다(mcpview.py)
#     "status": {"http": {"url","headers"}, "label", "refresh"}
#     "chat":   {"model","system","context_status": true}   # 있으면 대화창 표시
# ---------------------------------------------------------------------------
_roster_lock = threading.Lock()
_roster_cfg = {"mtime": None, "entries": [], "public": None, "shape": "list", "only_named": False}


def _load_roster_cfg():
    """roster.json 을 읽어 (서버용 원본 entries, 브라우저용 정제본)을 캐시한다."""
    with _roster_lock:
        try:
            mtime = os.path.getmtime(ROSTER_PATH)
        except OSError:
            _roster_cfg.update(mtime=None, entries=[], public=None, shape="list", only_named=False)
            return _roster_cfg
        if mtime == _roster_cfg["mtime"] and _roster_cfg["public"] is not None:
            return _roster_cfg
        try:
            with open(ROSTER_PATH, encoding="utf-8") as f:
                j = json.load(f)
        except (OSError, ValueError):
            _roster_cfg.update(mtime=mtime, entries=[], public=None, shape="list", only_named=False)
            return _roster_cfg
        if isinstance(j, list):
            raw, shape, only_named = j, "list", False
        elif isinstance(j, dict):
            raw, shape = (j.get("residents") or []), "object"
            only_named = bool(j.get("only_named"))
        else:
            raw, shape, only_named = [], "list", False
        entries, public = [], []
        for i, e in enumerate(raw):
            if not isinstance(e, dict):
                continue
            entries.append(e)
            pub = {k: v for k, v in e.items() if k not in ("status", "chat")}
            annotate_status_chat(pub, e, "r#" + str(len(entries) - 1))
            public.append(pub)
        out = {"residents": public, "only_named": only_named} if shape == "object" else public
        _roster_cfg.update(mtime=mtime, entries=entries, public=out,
                           shape=shape, only_named=only_named)
        return _roster_cfg


def _private_bot(e):
    """chat.bot.private 주민(클로드 등)의 봇 설정. 아니면 None. 로그인한 사람의 브라우저에서만 대화할 수 있다."""
    chat = e.get("chat") if isinstance(e, dict) else None
    bot = chat.get("bot") if isinstance(chat, dict) else None
    return bot if isinstance(bot, dict) and bot.get("private") else None


def annotate_status_chat(pub, e, cid):
    """설정 e 의 status/chat 여부를 브라우저용 dict(pub)에 표시한다(엔드포인트·키는 빼고).
    상태나 대화가 하나라도 있으면 cid(상태/대화 조회용 식별자)를 붙인다."""
    has = False
    st = e.get("status")
    if isinstance(st, dict) and (st.get("mcp") or st.get("http")):
        pub["has_status"] = True
        has = True
        # 상태 소스 종류만 알려 준다(엔드포인트·키는 서버 전용). mcp 는 상태창에 수동 갱신 버튼을 단다.
        pub["status_kind"] = "mcp" if st.get("mcp") else "http"
        if st.get("label"):
            pub["status_label"] = str(st["label"])[:40]
        try:
            pub["status_refresh"] = max(2, int(st.get("refresh") or 6))
        except (ValueError, TypeError):
            pub["status_refresh"] = 6
    if isinstance(e.get("chat"), (dict, bool)) and e.get("chat"):
        pub["has_chat"] = True
        if _private_bot(e):
            pub["chat_hint"] = str((e.get("chat") or {}).get("hint") or "")[:200]
            pub["chat_private"] = True      # 로그인한 화면에서만, 답은 나중에 받아 보는 대화
        has = True
    if has:
        pub["cid"] = cid
    return pub


def roster_public_json():
    cfg = _load_roster_cfg()
    if cfg["public"] is None:
        return None
    return json.dumps(cfg["public"], ensure_ascii=False)


def _roster_entry(idx):
    cfg = _load_roster_cfg()
    try:
        return cfg["entries"][int(idx)]
    except (ValueError, TypeError, IndexError):
        return None


def _app_entry(name):
    """apps.json 설정에서 표시 이름이 name 인 항목(status/chat 포함)을 찾는다."""
    for a in _load_apps_cfg():
        if a.get("name") == name:
            return a
    return None


def _secretary_name():
    """role=="secretary" 인 주민(메신저)의 표시 이름. 없으면 None."""
    for a in _load_apps_cfg():
        if str(a.get("role") or "").lower() == "secretary" and a.get("name"):
            return str(a["name"])
    for e in _load_roster_cfg()["entries"]:
        if str(e.get("role") or "").lower() == "secretary" and e.get("name"):
            return str(e["name"])
    return None


def _find_cid_by_name(name):
    """표시 이름(또는 그 일부)으로 주민을 찾아 (cid, 표시이름) 을 돌려준다.
    /api/apps 스냅샷(로컬 + 다른 컨테이너 peer 가 병합된 목록)에서 cid 가 붙은
    (= 상태/대화를 열어 둔) 주민을 본다. 그래서 peer 주민(cid 가 p#…)도 이름으로
    찾을 수 있고, chat_complete 가 그 peer 로 프록시한다. 대화(chat) 가능한 주민을
    먼저, 없으면 상태만 있는 주민을 고른다. 정확 일치 우선·부분 일치 허용.
    못 찾으면 (None, None)."""
    want = str(name or "").strip().lower()
    if not want:
        return (None, None)
    try:
        apps = (get_apps_snapshot() or {}).get("apps") or []
    except Exception:
        apps = []

    def pick(pred):
        for a in apps:   # 정확 일치
            if a.get("cid") and str(a.get("name") or "").lower() == want and pred(a):
                return (str(a["cid"]), str(a["name"]))
        for a in apps:   # 부분 일치(한쪽이 다른 쪽을 포함)
            n = str(a.get("name") or "").lower()
            if a.get("cid") and n and (want in n or n in want) and pred(a):
                return (str(a["cid"]), str(a["name"]))
        return (None, None)

    hit = pick(lambda a: a.get("has_chat"))        # 대화 가능한 주민 우선
    if hit[0]:
        return hit
    hit = pick(lambda a: True)                      # 그 외 상태만 있는 주민
    if hit[0]:
        return hit
    # 보조: 로컬 로스터(top 프로세스 꾸밈)에만 있는 주민
    for i, e in enumerate(_load_roster_cfg()["entries"]):
        n = str(e.get("name") or "").lower()
        if n and (n == want or want in n or n in want) and (e.get("chat") or e.get("status")):
            return ("r#" + str(i), str(e["name"]))
    return (None, None)


def _cid_display_name(cid):
    """cid 가 가리키는 주민의 표시 이름(모르면 None)."""
    kind, data = _resolve_cid(cid)
    if kind == "local" and isinstance(data, dict):
        return data.get("name")
    return None


def ask_relay(to, text, guest=False):
    """'비서' 가 대상 주민에게 가서 질문하고 답을 받아 오는 중계.
    - to: 주민 cid(a#/r#/p#) 또는 표시 이름.
    - 반환: {ok, reply, to(표시이름), cid}. 답을 받은 뒤 /api/event 로 '비서→대상'
      전달 연출을 남겨, 마을(브라우저)에서도 비서가 다녀오는 모습이 보이게 한다.
    """
    text = str(text or "").strip()
    if not text:
        return {"ok": False, "error": "질문이 비어 있습니다"}
    to = str(to or "").strip()
    if to[:2] in ("a#", "r#", "p#"):
        cid = to
        disp = _cid_display_name(cid) or to
    else:
        cid, disp = _find_cid_by_name(to)
    if not cid:
        return {"ok": False, "error": f"대상 주민을 찾을 수 없습니다: {to[:40]}"}
    out = chat_complete(cid, [{"role": "user", "content": text[:4000]}], guest=guest)
    reply = out.get("reply") if isinstance(out, dict) else None
    # 답을 받은 뒤 전달 연출을 기록(비서가 대상에게 다녀온 모습). 비서가 없으면 생략.
    sec = _secretary_name()
    if sec and disp and sec != disp:
        add_event({"from": sec, "to": disp, "kind": "ask", "icon": "❓",
                   "say": text, "reply": reply or "", "source": "ask_relay"})
    if isinstance(out, dict):
        out.setdefault("to", disp)
        out.setdefault("cid", cid)
    return out


# ---- MCP 클라이언트 (Streamable HTTP, JSON-RPC) ---------------------------
_mcp_lock = threading.Lock()
_mcp_sessions = {}          # url -> {"sid","proto","ts"}
MCP_SESSION_TTL = 120


def _parse_sse(raw):
    """text/event-stream 본문에서 JSON-RPC 응답(result/error 가진 것)을 찾아 돌려준다."""
    found = None
    for block in re.split(r"\n\n+", raw.replace("\r\n", "\n")):
        datas = [ln[5:].lstrip() for ln in block.split("\n") if ln.startswith("data:")]
        if not datas:
            continue
        try:
            msg = json.loads("\n".join(datas))
        except ValueError:
            continue
        if isinstance(msg, dict) and ("result" in msg or "error" in msg):
            found = msg
    return found or {}


def _mcp_post(url, headers, payload, timeout):
    import urllib.request
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        ct = (r.headers.get("Content-Type") or "").lower()
        raw = r.read().decode("utf-8", "replace")
        sid = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id")
    if "text/event-stream" in ct:
        return _parse_sse(raw), sid
    return (json.loads(raw) if raw.strip() else {}), sid


def _mcp_initialize(url, base_headers, timeout):
    msg, sid = _mcp_post(url, base_headers, {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "proxmox-village", "version": "1"}},
    }, timeout)
    proto = ((msg.get("result") or {}).get("protocolVersion")) or "2025-06-18"
    if sid:   # 세션을 쓰는 서버면 initialized 통지를 보낸다.
        h = dict(base_headers); h["Mcp-Session-Id"] = sid; h["MCP-Protocol-Version"] = proto
        try:
            _mcp_post(url, h, {"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout)
        except Exception:
            pass
    return {"sid": sid, "proto": proto, "ts": time.time()}


def _mcp_text_from_result(msg):
    if msg.get("error"):
        return False, str((msg["error"] or {}).get("message") or msg["error"])[:400]
    result = msg.get("result") or {}
    parts = [c.get("text", "") for c in (result.get("content") or [])
             if isinstance(c, dict) and c.get("type") == "text"]
    text = "\n".join(p for p in parts if p).strip()
    if not text:
        sc = result.get("structuredContent")
        text = json.dumps(sc if sc is not None else result, ensure_ascii=False, indent=2)[:4000]
    return True, text


def _mcp_stdio_call(mcp, timeout):
    """stdio MCP 서버를 잠깐 띄워 initialize → tools/call 후 종료한다 (ok, text).
    설정: {"command": "...", "args": [...], "env": {...}, "tool": "...", "args"는 명령 인자이므로
    도구 인자는 "arguments" 로 준다}. 다른 호스트의 서버는 command 를 ssh 로 감싸면 된다."""
    import subprocess
    import select
    cargs = mcp.get("args")
    cmd = [str(mcp["command"])] + ([str(a) for a in cargs] if isinstance(cargs, list) else [])
    tool = mcp.get("tool")
    if not tool:
        return False, "mcp 설정에 tool 이 없습니다"
    targs = mcp.get("arguments") or (cargs if isinstance(cargs, dict) else {})
    env = dict(os.environ)
    for k, v in (mcp.get("env") or {}).items():
        env[str(k)] = str(v)
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=env, start_new_session=True)
    except OSError as e:
        return False, f"MCP 실행 실패: {type(e).__name__}"
    deadline = time.time() + timeout
    buf = b""

    def send(obj):
        p.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        p.stdin.flush()

    def recv(want_id):
        nonlocal buf
        while True:
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    continue   # 서버가 stdout 에 찍는 잡음은 건너뜀
                if isinstance(msg, dict) and msg.get("id") == want_id:
                    return msg
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError
            r, _, _ = select.select([p.stdout], [], [], left)
            if not r:
                raise TimeoutError
            chunk = os.read(p.stdout.fileno(), 65536)
            if not chunk:
                raise EOFError
            buf += chunk

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "proxmox-village", "version": "1"}}})
        recv(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": tool, "arguments": targs}})
        return _mcp_text_from_result(recv(2))
    except TimeoutError:
        return False, "MCP(stdio) 응답 시간 초과"
    except (EOFError, BrokenPipeError):
        return False, "MCP(stdio) 서버가 응답 없이 종료됨"
    except Exception as e:  # noqa: BLE001
        return False, f"MCP(stdio) 호출 실패: {type(e).__name__}"
    finally:
        try:
            p.stdin.close()
        except Exception:
            pass
        try:
            p.wait(timeout=2)
        except Exception:
            try:
                os.killpg(p.pid, 9)
            except Exception:
                p.kill()
            try:
                p.wait(timeout=2)
            except Exception:
                pass


def mcp_tool_call(mcp, timeout):
    """MCP 서버의 tool 을 호출해 (ok, text). 세션은 짧게 캐시하고 실패 시 1회 재초기화."""
    if mcp.get("command"):
        return _mcp_stdio_call(mcp, timeout)
    url = mcp.get("url")
    tool = mcp.get("tool")
    if not url or not tool:
        return False, "mcp 설정에 url/tool 이 없습니다"
    args = mcp.get("arguments") or mcp.get("args") or {}
    base = {"Content-Type": "application/json",
            "Accept": "application/json, text/event-stream"}
    for k, v in (mcp.get("headers") or {}).items():
        base[str(k)] = str(v)

    def _call(reinit):
        with _mcp_lock:
            sess = _mcp_sessions.get(url)
            if reinit or not sess or time.time() - sess["ts"] > MCP_SESSION_TTL:
                sess = _mcp_initialize(url, base, timeout)
                _mcp_sessions[url] = sess
        h = dict(base)
        if sess.get("sid"):
            h["Mcp-Session-Id"] = sess["sid"]
        h["MCP-Protocol-Version"] = sess["proto"]
        msg, _ = _mcp_post(url, h, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                    "params": {"name": tool, "arguments": args}}, timeout)
        return msg

    import urllib.error
    try:
        try:
            msg = _call(False)
        except urllib.error.HTTPError as he:
            if he.code in (400, 404, 409):   # 세션 만료/무효 → 재초기화 후 1회 재시도
                with _mcp_lock:
                    _mcp_sessions.pop(url, None)
                msg = _call(True)
            else:
                raise
        return _mcp_text_from_result(msg)
    except urllib.error.HTTPError as e:
        # 상태코드·사유·본문 일부를 드러낸다(401/403=인증, 404=경로, 400=요청, 5xx=서버).
        body = ""
        try:
            body = e.read(300).decode("utf-8", "replace")
        except Exception:
            pass
        body = re.sub(r"\s+", " ", body).strip()
        reason = re.sub(r"\s+", " ", str(getattr(e, "reason", "") or "")).strip()
        detail = " ".join(p for p in (reason, body) if p)
        return False, (f"MCP 호출 실패: HTTP {e.code}" + (f" — {detail}" if detail else ""))[:300]
    except urllib.error.URLError as e:
        return False, f"MCP 연결 실패: {re.sub(r'\\s+', ' ', str(getattr(e, 'reason', '') or type(e).__name__)).strip()}"[:200]
    except Exception as e:
        return False, f"MCP 호출 실패: {type(e).__name__}"


# ---- HTTP JSON 상태 폴링 --------------------------------------------------
def http_status_fetch(http, timeout):
    url = http.get("url")
    if not url:
        return False, "http 설정에 url 이 없습니다"
    import urllib.request
    headers = {str(k): str(v) for k, v in (http.get("headers") or {}).items()}
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(262144).decode("utf-8", "replace")
    except Exception as e:
        return False, f"상태 조회 실패: {type(e).__name__}"
    raw = raw.strip()
    try:
        # 전체 JSON 을 그대로(compact) 돌려준다. 표시용 자르기는 호출부에서 한다 —
        # 여기서 자르면 큰 응답(예: Plex /status/sessions)이 깨져 live/제목 판정이 실패한다.
        return True, json.dumps(json.loads(raw), ensure_ascii=False)
    except ValueError:
        return True, raw[:8000]   # JSON 이 아니면 원문 일부


def _resolve_cid(cid):
    """통합 cid 문자열을 해석한다.
      r#<i>          → roster.json 항목 i
      a#<name>       → apps.json 항목(표시 이름 name)
      p#<idx>#<rest> → peer(APP_PEERS[idx]) 에게 넘겨야 하는 원격 cid
    돌려주는 값: ("local", 설정dict) | ("peer", (peer_url, rest_cid)) | (None, None)"""
    cid = str(cid or "")
    if cid.startswith("r#"):
        return ("local", _roster_entry(cid[2:]))
    if cid.startswith("a#"):
        return ("local", _app_entry(cid[2:]))
    if cid.startswith("p#"):
        rest = cid[2:]
        pidx, _, sub = rest.partition("#")
        try:
            url = APP_PEERS[int(pidx)]
        except (ValueError, IndexError):
            return (None, None)
        if not sub:
            return (None, None)
        return ("peer", (url, sub))
    return (None, None)


def _peer_get_json(url, path, timeout):
    import urllib.request
    try:
        req = urllib.request.Request(url.rstrip("/") + path, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(262144).decode("utf-8", "replace"))
    except Exception as e:
        return {"ok": False, "error": f"peer 조회 실패: {type(e).__name__}"}


def _peer_post_json(url, path, body, timeout):
    import urllib.request
    try:
        req = urllib.request.Request(
            url.rstrip("/") + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(262144).decode("utf-8", "replace"))
    except Exception as e:
        return {"ok": False, "error": f"peer 호출 실패: {type(e).__name__}"}


def run_cron(cid):
    """크론 주민의 작업을 지금 한 번 실행. 명령은 받지 않고, 각 서버의 crontab 에 있는 같은 이름의 작업만 돌린다.
    apps.json 의 run: {"peers": true, "host": "run-logclean"} 이면 이웃 마을·호스트(village-ctl.sh)에서도 돌린다."""
    kind, data = _resolve_cid(cid)
    if kind == "peer":
        return _peer_post_json(data[0], "/api/cron/run", {"id": data[1]}, 40)
    if kind != "local" or not data or data.get("type") != "cron":
        return {"ok": False, "error": "예약 작업 주민이 아니에요"}
    name, run = str(data.get("name") or ""), data.get("run")
    run = run if isinstance(run, dict) else {}
    # 호스트에서만 도는 일이면 이 서버의 crontab 은 보지 않는다
    res = [] if run.get("host") in HOST_RUN_VERBS and name not in cronrun.jobs() else [_run_cron_here(name)]
    if run.get("peers") is True:
        for url in APP_PEERS:
            r = _peer_post_json(url, "/api/cron/run", {"name": name}, 40)
            res += r.get("results") or [{"host": urllib.parse.urlparse(url).hostname, "ok": False,
                                         "error": str(r.get("error") or r.get("reason") or "실패")[:100]}]
    if run.get("host") in HOST_RUN_VERBS and _ssh_target():
        ok, out = _ops_ssh_run(_ssh_target(), run["host"])
        res.append({"host": _ssh_target(), "ok": ok,
                    "error": "" if ok else ("이미 실행 중이에요" if "already" in out else "시작하지 못했어요")})
    return {"ok": any(r["ok"] for r in res), "results": res}


HOST_RUN_VERBS = ("run-logclean", "run-albumzip")      # 호스트 village-ctl.sh 가 받는 수동 실행 명령


def _run_cron_here(name):
    ok, err = cronrun.start(name)
    return {"host": socket.gethostname(), "ok": ok, "error": err}


def get_scan_for(cid):
    """주민 창의 '스캔' 탭. 설정(scan)은 그 주민이 사는 마을이 들고 있다."""
    kind, data = _resolve_cid(cid)
    if kind == "peer":
        return _peer_get_json(data[0], "/api/scan?id=" + urllib.parse.quote(data[1]), 12)
    if kind != "local" or not scanview.enabled(data):
        return {"ok": False, "error": "스캔 설정 없음"}
    return scanview.get(data)


def get_trend_for(cid):
    """주민 창의 '추이' 탭."""
    kind, data = _resolve_cid(cid)
    if kind == "peer":
        return _peer_get_json(data[0], "/api/trend?id=" + urllib.parse.quote(data[1]), 12)
    if kind != "local" or not isinstance(data.get("trend"), dict) or not data["trend"].get("file"):
        return {"ok": False, "error": "추이 설정 없음"}
    try:
        with open(data["trend"]["file"], encoding="utf-8") as f:
            return {"ok": True, "rows": json.load(f)}
    except (OSError, ValueError):
        return {"ok": False, "error": "기록을 읽지 못했습니다"}


def get_status_for(cid):
    kind, data = _resolve_cid(cid)
    if kind == "peer":
        url, sub = data
        # 이웃 쪽 주민의 status.timeout 은 여기서 모르므로 최대치까지 기다린다(이웃이 직전 값으로 빨리 답하는 게 보통)
        return _peer_get_json(url, "/api/status?id=" + urllib.parse.quote(sub), STATUS_TIMEOUT_MAX + 2)
    if kind != "local" or not data:
        return {"ok": False, "error": "없는 주민"}
    e = data
    st = e.get("status") or {}
    if not isinstance(st.get("mcp"), dict) and not isinstance(st.get("http"), dict):
        return {"ok": False, "error": "상태 설정 없음"}
    ok, text, stale = _fetch_status(e)
    # status.show 가 있으면 그 필드만 추려 보여 준다(민감한 경로·목록 노출 방지).
    if ok and isinstance(st.get("show"), list):
        text = _apply_show(text, st["show"])
    # 표시용으로만 길이를 제한한다(조회 원문은 이미 live/제목 판정에 쓰였다).
    if ok and isinstance(text, str) and len(text) > 4000:
        text = text[:4000]
    out = {"ok": ok, "ts": time.time()}
    out["text" if ok else "error"] = text
    if ok and stale:
        out["stale"] = int(stale)   # 방금 조회가 실패/지연돼 직전 성공 값을 보여 줌(몇 초 전 값인지)
    return out


# ---- "지금 재생 중" 등 라이브 상태 → 머리 위 오버레이용 boolean ----------------
# status.live 가 있는 앱만, /api/apps 틱에서 가볍게 확인한다. 상태 조회(MCP/HTTP)는
# 느릴 수 있으므로 백그라운드로 갱신하고 직전 값을 바로 돌려줘 메인 피드를 막지 않는다.
# 내보내는 건 live(true/false) 뿐 — 사용자명·제목 등 세부 내용은 내보내지 않는다.
_live_cache = {}          # cid -> {"ts","live","refreshing"}
_live_lock = threading.Lock()


def _truthy(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return v.strip().lower() not in ("", "0", "false", "none", "no", "off")
    if isinstance(v, (list, dict, tuple)):
        return len(v) > 0
    return v is not None


def _dig(data, dotted):
    """점(.)으로 이어진 중첩 경로로 값을 찾는다. 예: "counts.pending".
    배열은 숫자 인덱스로 탄다(0 부터, 음수는 뒤에서부터). 예: "sessions.0.kind".
    찾으면 (True, 값), 없으면 (False, None)."""
    cur = data
    for part in str(dotted).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, (list, tuple)) and part.lstrip("-").isdigit():
            i = int(part)
            if -len(cur) <= i < len(cur):
                cur = cur[i]
            else:
                return (False, None)
        else:
            return (False, None)
    return (True, cur)


def _apply_show(text, show):
    """상태 결과(JSON)에서 show 에 적힌 경로만 추려 {경로: 값} 로 다시 보여 준다.
    JSON 이 아니거나 하나도 못 찾으면 원문을 그대로 둔다."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return text
    out = {}
    for path in show:
        ok, val = _dig(data, path)
        if ok:
            out[str(path)] = val
    if not out:
        return text
    return json.dumps(out, ensure_ascii=False, indent=2)[:4000]


# 재생/활성 자동 감지에 쓰는 흔한 필드(중첩 경로 포함).
#  - Plex(원본):     MediaContainer.size / MediaContainer.Metadata
#  - Tautulli(모니터): response.data.stream_count / response.data.sessions
_LIVE_AUTO_FIELDS = ("playing", "is_playing", "now_playing", "active", "sessions", "count",
                     "MediaContainer.size", "MediaContainer.Metadata",
                     "response.data.stream_count", "response.data.sessions")


def _count_dir(cfg):
    """{"dir": 폴더, "within": 초}: 그 폴더에서 최근 within 초 안에 바뀐 파일 수(앱이 사용자마다 파일 하나를 만져 둔다)."""
    try:
        within = float(cfg.get("within") or 300)
        now = time.time()
        with os.scandir(str(cfg["dir"])) as it:
            return sum(1 for f in it if f.is_file(follow_symlinks=False) and now - f.stat().st_mtime < within)
    except (OSError, ValueError, TypeError):
        return 0


def _eval_users(cfg, text):
    """로그인해 접속 중인 사람 수(머리 위 숫자). status.users 는
    {"field": "users"} 숫자 필드, {"list": "a.b", "key": "User.id"} 목록에서 서로 다른 사람 수. 모르면 0."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return 0
    if cfg.get("list"):
        ok, rows = _dig(data, cfg["list"])
        if not ok or not isinstance(rows, list):
            return 0
        return len({str(v) for ok, v in (_dig(r, cfg.get("key") or "id") for r in rows) if ok and v not in (None, "")})
    ok, val = _dig(data, cfg.get("field") or "users")
    return max(0, int(val)) if ok and isinstance(val, (int, float)) and not isinstance(val, bool) else 0


def _eval_live(status_cfg, text):
    """상태 결과(JSON 문자열)에서 '재생/활성 여부' boolean 을 뽑는다.
    status.live 가 {"field":"playing"} 이면 먼저 그 필드(중첩 경로 "a.b" 도 됨)를 본다.
    그 필드가 없거나(예: Plex 처럼 형식이 다름) live:true 면, 흔한 필드(Plex MediaContainer 포함)를
    순서대로 자동 감지한다. 설정이 아예 없으면 None."""
    live = status_cfg.get("live")
    explicit = live["field"] if (isinstance(live, dict) and live.get("field")) else None
    if explicit is None and live is not True:
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    if explicit is not None:
        ok, val = _dig(data, explicit)
        if ok:
            return bool(_truthy(val))
        # 지정한 필드가 없으면 아래 자동 감지로 폴백(Plex 등 형식이 다른 경우)
    for f in _LIVE_AUTO_FIELDS:
        ok, val = _dig(data, f)
        if ok:
            return bool(_truthy(val))
    return False


def _now_title(text):
    """상태 결과(JSON)에서 '지금 재생 중인 제목' 한 줄을 뽑는다(머리 위 뱃지용).
    Plex(MediaContainer.Metadata[0]), Tautulli(response.data.sessions[0]), 흔한 title 필드를 본다.
    카멜(grandparentTitle)·스네이크(grandparent_title) 표기 모두 받는다. 못 뽑으면 "".
    세부(사용자명 등)는 넣지 않고, 제목·시즌/화 정도만 60자 이내로 돌려준다."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return ""
    if not isinstance(data, dict):
        return ""
    item = None
    for path in ("MediaContainer.Metadata", "response.data.sessions", "sessions"):
        ok, arr = _dig(data, path)
        if ok and isinstance(arr, list) and arr and isinstance(arr[0], dict):
            item = arr[0]
            break
    if item is None:
        for k in ("now_playing", "nowPlaying", "current", "playing"):
            v = data.get(k)
            if isinstance(v, dict):
                item = v
                break
    if item is None:
        item = data

    def pick(*keys):
        for k in keys:
            v = item.get(k)
            if v not in (None, ""):
                return v
        return ""
    gp = pick("grandparentTitle", "grandparent_title", "show", "series")
    title = pick("title", "full_title", "name")
    pidx = pick("parentIndex", "parent_media_index")
    idx = pick("index", "media_index")
    parts = []
    if gp:
        parts.append(str(gp))
    if pidx != "" and idx != "":
        try:
            parts.append("S%d·E%d" % (int(pidx), int(idx)))
        except (ValueError, TypeError):
            pass
    if title and str(title) != str(gp):
        parts.append(str(title))
    return " ".join(p for p in parts if p).strip()[:60]


def _eval_goto(status_cfg, text):
    """status.goto 설정에 따라 '이 주민이 가 있어야 할 대상 주민 이름'을 뽑는다.
      goto = {"field":"source",
              "to":{"movie":"미디어서버", "book":"도서관"},
              "default": null,                # 아무 값에도 안 맞을 때(없으면 집)
              "mode":"beside"}                # beside=옆에 서기, visit=가서 대화하고 복귀
    field 값(중첩 경로 "a.b" 가능)을 문자열로 보고 to 에서 매칭되는 대상 이름을 돌려준다.
    (대소문자·공백 무시, 정확 일치 우선, 없으면 부분 포함 매칭)
    내보내는 건 '대상 주민 이름'과 mode 뿐 — 소스 값 등 세부 내용은 내보내지 않는다.
    대상이 정해지면 {"to": 이름, "mode": 모드}, 아니면 None 을 돌려준다."""
    goto = status_cfg.get("goto")
    if not isinstance(goto, dict) or not goto.get("field") or not isinstance(goto.get("to"), dict):
        return None
    mode = goto.get("mode") if goto.get("mode") in ("beside", "visit") else "beside"
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    ok, val = _dig(data, goto["field"])
    target = None
    if ok and val is not None:
        key = str(val).strip().lower()
        to = goto["to"]
        for k, t in to.items():               # 정확 일치
            if str(k).strip().lower() == key:
                target = t
                break
        if target is None:                    # 부분 포함(값 "plex-main" ↔ 키 "plex")
            for k, t in to.items():
                kk = str(k).strip().lower()
                if kk and (kk in key or key in kk):
                    target = t
                    break
    if target is None:
        target = goto.get("default")
    if not target:
        return None
    return {"to": str(target), "mode": mode}


# ---- 상태 조회 공통(세부창·재생중 뱃지·narrate·대화 맥락이 함께 씀) ------------
# 느린 상태 서버(부하가 큰 호스트의 MCP 등)를 견디도록:
#  - status.timeout(초)으로 주민별 제한 시간(기본 PROXMOX_VILLAGE_STATUS_TIMEOUT)
#  - 같은 주민 조회는 한 번에 하나만 나가고(세부창과 백그라운드가 겹쳐 부르지 않게),
#    refresh 주기 안의 결과는 그대로 재사용
#  - 실패·시간 초과면 STATUS_STALE_MAX 초 안의 직전 성공 값을 대신 돌려준다(⚠ 깜빡임 방지)
STATUS_STALE_MAX = 300
STATUS_TIMEOUT_MAX = 60
_status_raw = {}          # 주민 이름 -> {"ts": 성공 시각, "text": 원문}
_status_busy = {}         # 주민 이름 -> threading.Event (진행 중인 조회)
_status_lock = threading.Lock()


def _status_timeout(st):
    try:
        t = int(st.get("timeout") or STATUS_TIMEOUT)
    except (ValueError, TypeError):
        t = STATUS_TIMEOUT
    return min(STATUS_TIMEOUT_MAX, max(2, t))


def _status_refresh(st):
    try:
        return max(2, int(st.get("refresh") or 6))
    except (ValueError, TypeError):
        return 6


def _fetch_status(e):
    """주민 상태 원문 조회 -> (ok, text, stale초). stale>0 이면 직전 성공 값을 대신 준 것."""
    st = e.get("status") or {}
    key = str(e.get("name") or id(e))
    timeout = _status_timeout(st)
    now = time.time()
    with _status_lock:
        last = _status_raw.get(key)
        if last and now - last["ts"] < _status_refresh(st) - 0.5:
            return True, last["text"], 0
        busy = _status_busy.get(key)
        mine = busy is None
        if mine:
            busy = _status_busy[key] = threading.Event()
    if not mine:
        # 누가 이미 묻는 중이면 또 부르지 않는다: 직전 값이 있으면 바로 그것을, 없으면 그 결과를 기다린다
        if not last:
            busy.wait(timeout + 1)
            with _status_lock:
                last = _status_raw.get(key)
        if last:
            age = time.time() - last["ts"]
            if age < _status_refresh(st) + timeout:
                return True, last["text"], 0
            if age < STATUS_STALE_MAX:
                return True, last["text"], age
        return False, "상태 조회가 늦어지고 있습니다(시간 초과)", 0
    try:
        if isinstance(st.get("mcp"), dict):
            ok, text = (mcpview.collect(st["mcp"], mcp_tool_call, timeout) if st["mcp"].get("tools")
                        else mcp_tool_call(st["mcp"], timeout))
        elif isinstance(st.get("http"), dict):
            ok, text = http_status_fetch(st["http"], timeout)
        else:
            return False, "상태 설정 없음", 0
    finally:
        with _status_lock:
            _status_busy.pop(key, None)
        busy.set()
    if ok:
        with _status_lock:
            _status_raw[key] = {"ts": time.time(), "text": text}
        return True, text, 0
    with _status_lock:
        last = _status_raw.get(key)
    if last and time.time() - last["ts"] < STATUS_STALE_MAX:
        return True, last["text"], time.time() - last["ts"]
    return False, text, 0


def _probe_status_text(e):
    st = e.get("status") or {}
    if not isinstance(st.get("mcp"), dict) and not isinstance(st.get("http"), dict):
        return None
    ok, text, stale = _fetch_status(e)
    # 재생중/goto/narrate 판정엔 '지금' 값만 쓴다(직전 값으로 새 일을 했다고 말하지 않게)
    return text if ok and not stale else None


# ---- 상태 변화 → 대화체 한 줄(narrate) -------------------------------------
# status.narrate 가 있으면, 서버가 폴링한 상태에서 watch 필드 값이 '바뀔 때'
# 그 주민이 방금 한 일을 대화체로 한 줄 말한다(대화창에 쌓임). 세부(경로/값)는
# LLM 프롬프트에만 쓰고, 내보내는 건 완성된 '한 문장'(say)뿐이다.
def _narrate_fields(narrate, key):
    v = narrate.get(key)
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [str(x) for x in v if str(x).strip()]
    return []


def _narrate_sig(narrate, data):
    """watch(없으면 field) 필드 값들로 '상태 지문'을 만든다. 하나도 없으면 ''(발화 안 함)."""
    watch = _narrate_fields(narrate, "watch") or _narrate_fields(narrate, "field")
    vals, any_val = [], False
    for f in watch:
        ok, val = _dig(data, f)
        if ok and val not in (None, "", [], {}):
            any_val = True
            vals.append(str(val)[:80])
        else:
            vals.append("")
    return "\u0001".join(vals) if any_val else ""


def _narrate_desc(narrate, data):
    """detail(없으면 watch/field) 필드로 '무슨 일을 했는지' 짧은 설명(경로끝:값)을 만든다."""
    fields = (_narrate_fields(narrate, "detail")
              or _narrate_fields(narrate, "watch") or _narrate_fields(narrate, "field"))
    parts = []
    for f in fields:
        ok, val = _dig(data, f)
        if ok and val not in (None, "", [], {}):
            parts.append("%s=%s" % (str(f).split(".")[-1], str(val)[:60]))
    return ", ".join(parts)


def _make_narration(cid, e, narrate, desc):
    """대화체 한 줄을 만든다: chat(litellm)이 있으면 그걸로, 없거나 실패하면 템플릿."""
    if e.get("chat") and LITELLM_URL:
        prompt = ("방금 다음 일을 했어: " + desc + "\n이걸 너답게 한국어 한 문장(15~40자)으로 "
                  "자연스럽고 생동감 있게 말해. 폴더 경로·토큰·사용자명 같은 민감한 값은 말하지 말고, "
                  "따옴표 없이 말만.")
        try:
            r = chat_complete(cid, [{"role": "user", "content": prompt}])
        except Exception:  # noqa: BLE001
            r = {"ok": False}
        if r.get("ok") and str(r.get("reply") or "").strip():
            return str(r["reply"]).strip().replace("\n", " ")[:200]
    tpl = narrate.get("template")
    if isinstance(tpl, str) and tpl.strip():
        return tpl.strip()[:200]
    clean = ", ".join(p.split("=", 1)[-1] for p in desc.split(", ") if p)
    return ("방금 " + clean + " 처리했어요!")[:200] if clean else ""


def get_app_dynamic(cid, e):
    """status.live / status.goto 가 설정된 앱의 현재 동적 상태.
      - live: "지금 재생/활성" boolean (머리 위 오버레이용). 미설정이면 None.
      - goto: {"to": 대상 주민 이름, "mode": "beside"|"visit"}. 대상 없으면 None.
    둘 다 미설정이면 None. 상태 엔드포인트는 한 번만(백그라운드) 조회해 둘 다 계산하고,
    캐시가 신선하면 그대로, 오래됐으면 직전 값을 즉시 돌려줘 메인 피드를 막지 않는다.
    내보내는 건 live(bool)·goto(대상 이름/모드) 뿐 — 사용자명·제목 등 세부는 내보내지 않는다."""
    st = e.get("status") or {}
    live_on = st.get("live") not in (None, False)
    goto_on = isinstance(st.get("goto"), dict)
    narrate_cfg = st.get("narrate") if isinstance(st.get("narrate"), dict) else None
    users_cfg = st.get("users") if isinstance(st.get("users"), dict) else None
    if users_cfg and users_cfg.get("dir") and not live_on and not goto_on and not narrate_cfg:
        return {"users": _count_dir(users_cfg)}          # 파일만 세면 되는 앱은 상태를 부르지 않는다
    if not st or (not live_on and not goto_on and not narrate_cfg and not users_cfg):
        return None
    try:
        refresh = max(3, int(st.get("refresh") or 6))
    except (ValueError, TypeError):
        refresh = 6
    now = time.time()
    with _live_lock:
        c = _live_cache.get(cid)
        if c and (now - c["ts"] < refresh or c.get("refreshing")):
            return {"live": c.get("live"), "goto": c.get("goto"), "has_live": live_on,
                    "live_title": c.get("live_title") or "", "users": c.get("users") or 0}
        last_live = c.get("live") if c else None
        last_goto = c.get("goto") if c else None
        last_title = c.get("live_title") if c else ""
        last_users = (c.get("users") or 0) if c else 0
        last_nsig = c.get("narrate_sig") if c else None
        last_nts = c.get("narrate_ts") if c else 0
        _live_cache[cid] = {"ts": (c["ts"] if c else 0), "live": last_live, "live_title": last_title, "users": last_users,
                            "goto": last_goto, "refreshing": True,
                            "narrate_sig": last_nsig, "narrate_ts": last_nts}

    def _refresh():
        text = _probe_status_text(e)
        if live_on:
            theater.update(cid, st, text)                # 극장 스크린에 띄울 제목·포스터
        live_val = (_eval_live(st, text) if (live_on and text is not None) else None)
        goto_val = (_eval_goto(st, text) if (goto_on and text is not None) else None)
        # 재생 중일 때만 제목 한 줄을 뽑는다(안 켜졌으면 빈 값 — 세부 노출 방지).
        title_val = (_now_title(text) if (live_on and live_val and text is not None) else "")
        users_val = 0
        if users_cfg:
            users_val = _count_dir(users_cfg) if users_cfg.get("dir") else _eval_users(users_cfg, text) if text is not None else 0
        new_sig, new_ts = last_nsig, last_nts
        if narrate_cfg and text is not None:
            try:
                data = json.loads(text)
            except (ValueError, TypeError):
                data = None
            if isinstance(data, dict):
                sig = _narrate_sig(narrate_cfg, data)
                if sig and sig != last_nsig:
                    try:
                        gap = max(0, int(narrate_cfg.get("min_gap", 15)))
                    except (ValueError, TypeError):
                        gap = 15
                    if last_nsig is None:
                        new_sig = sig            # 첫 관찰은 기준만 잡고 말하지 않는다
                    elif time.time() - (last_nts or 0) >= gap:
                        say = _make_narration(cid, e, narrate_cfg, _narrate_desc(narrate_cfg, data))
                        if say:
                            ov = e.get("overlay") if isinstance(e.get("overlay"), dict) else {}
                            add_event({"from": e.get("name"), "say": say, "kind": "narrate",
                                       "icon": ov.get("icon") or "💬"})
                            new_sig, new_ts = sig, time.time()
                    # gap 안이면 sig 를 그대로 둬 다음 주기에 말하게 한다
        with _live_lock:
            _live_cache[cid] = {"ts": time.time(),
                                "live": (bool(live_val) if live_on else None),
                                "live_title": title_val, "users": users_val,
                                "goto": goto_val, "refreshing": False,
                                "narrate_sig": new_sig, "narrate_ts": new_ts}

    threading.Thread(target=_refresh, daemon=True).start()
    return {"live": last_live, "goto": last_goto, "has_live": live_on, "live_title": last_title,
            "users": last_users}


# ---- litellm 대화 (OpenAI 호환) -------------------------------------------
def _litellm_endpoint():
    # 혹시 값에 공백/조각(#...)이 남아 있어도 base 만 안전하게 쓴다(엉뚱한 주소 방지).
    u = LITELLM_URL.split("#", 1)[0].strip().rstrip("/")
    if u.endswith("/chat/completions"):
        return u
    if u.endswith("/v1"):
        return u + "/chat/completions"
    return u + "/v1/chat/completions"


def _is_guest_addr(peer_ip, real_ip):
    """집 밖(인터넷)에서 온 요청인가. 리버스 프록시가 넣는 X-Real-IP 가 있으면 그것도 사설 주소여야 집 안으로 본다.
    주소를 알 수 없으면 집 밖으로 친다."""
    for ip in ([peer_ip] + ([real_ip] if real_ip else [])):
        try:
            if not ipaddress.ip_address(str(ip).strip()).is_private:
                return True
        except ValueError:
            return True
    return False


def _last_user_text(messages):
    for m in reversed(messages if isinstance(messages, list) else []):
        if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str):
            return m["content"].strip()[:4000]
    return ""


def _peer_name(cid):
    return next((a.get("name") for a in (get_apps_snapshot() or {}).get("apps") or [] if a.get("cid") == cid), None)


def relay_direct_chat(cid, messages, out, guest=False):
    """화면에서 직접 나눈 대화를 디스코드 웹훅으로도 보낸다(chat_relay 가 켜져 있을 때만). 실패해도 대화엔 영향 없음."""
    try:
        import chat_relay
        if _private_bot(_resolve_cid(cid)[1]):
            return
        text = _last_user_text(messages)
        if not text or not (chat_relay.ENABLED and chat_relay.WEBHOOK):
            return
        name = _cid_display_name(cid)
        if not name:      # 이웃(p#) 주민
            name = _peer_name(cid)
        if not name:
            return
        chat_relay.offer_chat(str(name), text, out.get("reply"), bool(out.get("ok")), guest)
    except Exception as e:  # noqa: BLE001
        print(f"[대화 중계] 직접 대화 넣기 실패: {type(e).__name__}")


def _bot_chat(bot, messages, guest):
    """chat.bot 주민: litellm 대신 연결된 봇(디스코드봇 등)에게 마지막 말을 전하고 답을 받는다.
    맥락은 봇이 스스로 기억한다. guest(집 밖 접속)면 봇이 기본 도구만 쓰도록 알린다."""
    import urllib.error
    import urllib.request
    text = _last_user_text(messages)
    if not text:
        return {"ok": False, "error": "보낼 메시지가 없습니다"}
    token = os.getenv(str(bot.get("token_env") or "PROXMOX_VILLAGE_BOT_TOKEN"), "").strip()
    try:
        req = urllib.request.Request(str(bot.get("url") or ""), method="POST",
                                     data=json.dumps({"text": text, "guest": bool(guest)}).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-Village-Token": token})
        with urllib.request.urlopen(req, timeout=max(5, int(bot.get("timeout") or 120))) as r:
            d = json.loads(r.read(262144).decode("utf-8", "replace"))
    except urllib.error.HTTPError as he:
        return {"ok": False, "error": f"봇 응답 오류 HTTP {he.code}"}
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "봇에 연결하지 못했어요 (꺼져 있거나 재시작 중)"}
    if not isinstance(d, dict) or not d.get("ok"):
        return {"ok": False, "error": str((d.get("error") if isinstance(d, dict) else "") or "봇이 답하지 못했어요")[:300]}
    return {"ok": True, "reply": str(d.get("reply") or "")}


def private_chat(cid, payload=None):
    """private 봇과의 대화. payload 가 없으면 지금까지의 대화와 진행 상황, {"text"} 는 질문, {"reset": true} 는 새 대화.
    로그인 확인은 부르는 쪽(Handler._private_chat)이 한다. 답이 오래 걸려서 접수만 하고 바로 돌아온다."""
    import urllib.request
    kind, e = _resolve_cid(cid)
    bot = _private_bot(e) if kind == "local" else None
    if not bot:
        return {"ok": False, "error": "없는 주민"}
    token = os.getenv(str(bot.get("token_env") or "PROXMOX_VILLAGE_CLAUDE_TOKEN"), "").strip()
    try:
        req = urllib.request.Request(str(bot.get("url") or ""), method="GET" if payload is None else "POST",
                                     data=None if payload is None else json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-Village-Token": token})
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read(2097152).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "연결하지 못했어요 (꺼져 있거나 재시작 중)"}
    return d if isinstance(d, dict) else {"ok": False, "error": "잘못된 응답"}


WORK_URL = os.getenv("PROXMOX_VILLAGE_WORK_URL", "").strip().rstrip("/")          # 비서의 업무 지시(scripts/village-work.py)
WORK_TOKEN = os.getenv("PROXMOX_VILLAGE_WORK_TOKEN", "").strip()


def work_order(payload=None, jid=""):
    """비서에게 시킨 업무. payload 가 없으면 목록(또는 jid 하나), 있으면 그대로 호스트 서비스에 넘긴다.
    로그인 확인은 Handler._work 가 한다. 승인번호는 호스트가 확인하며 여기에는 남기지 않는다."""
    import urllib.request
    from urllib.parse import quote
    if not (WORK_URL and WORK_TOKEN):
        return {"ok": False, "error": "업무 지시가 설정되지 않았어요"}
    try:
        req = urllib.request.Request(WORK_URL + "/jobs" + (f"?id={quote(str(jid))}" if jid else ""),
                                     method="GET" if payload is None else "POST",
                                     data=None if payload is None else json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-Village-Token": WORK_TOKEN})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read(4194304).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "업무 서비스에 연결하지 못했어요 (꺼져 있거나 재시작 중)"}
    if not isinstance(d, dict):
        return {"ok": False, "error": "잘못된 응답"}
    if d.get("ok") and payload and payload.get("text") and d.get("job"):      # 비서가 클로드에게 전하러 가는 모습
        sec, to = _secretary_name(), os.getenv("PROXMOX_VILLAGE_WORK_TO", "클로드")
        if sec:
            add_event({"from": sec, "to": to, "kind": "ask", "icon": "📋", "say": f"업무 {d['job']['id']}번을 부탁드려요.",
                       "reply": "네, 살펴보고 알려 드릴게요.", "source": "ask_relay"})
    return d


def debate_call(payload=None, did=""):
    """비서 창 [토론] 탭. 여러 AI 를 부르고 기록하는 일은 호스트(village-work)가 한다."""
    import urllib.request
    from urllib.parse import quote
    if not (WORK_URL and WORK_TOKEN):
        return {"ok": False, "error": "토론이 설정되지 않았어요"}
    try:
        req = urllib.request.Request(WORK_URL + "/debate" + (f"?id={quote(str(did))}" if did else ""),
                                     method="GET" if payload is None else "POST",
                                     data=None if payload is None else json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-Village-Token": WORK_TOKEN})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.loads(r.read(4194304).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "토론 서비스에 연결하지 못했어요 (꺼져 있거나 재시작 중)"}
    return d if isinstance(d, dict) else {"ok": False, "error": "잘못된 응답"}


DRAW_URL = os.getenv("PROXMOX_VILLAGE_DRAW_URL", "").strip().rstrip("/")          # 집 PC 로 그림 그리기(scripts/village-draw.py)
DRAW_TOKEN = os.getenv("PROXMOX_VILLAGE_DRAW_TOKEN", "").strip()


def draw_call(path, payload=None):
    """비서 창 [그림] 탭. 호스트의 village-draw 에 넘긴다. (상태 코드, 형식, 내용)을 돌려준다."""
    import urllib.error
    import urllib.request
    kind = "application/json; charset=utf-8"
    try:
        req = urllib.request.Request(DRAW_URL + path, data=None if payload is None else json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-Village-Token": DRAW_TOKEN})
        with urllib.request.urlopen(req, timeout=20) as r:
            return 200, "image/png" if r.headers.get_content_type() == "image/png" else kind, r.read(33554432)
    except urllib.error.HTTPError as e:
        return e.code if e.code != 403 else 502, kind, e.read(65536)
    except (OSError, ValueError):
        return 200, kind, json.dumps({"ok": False, "error": "그림 서비스에 연결하지 못했어요"}, ensure_ascii=False)


def router_remote(payload=None):
    """공유기 원격 관리 포트 보기(payload 없음)·켜고 끄기. 공유기 암호와 승인번호 확인은 호스트(village-work)가 맡는다."""
    import urllib.request
    if not (WORK_URL and WORK_TOKEN):
        return {"ok": False, "error": "공유기 기능이 설정되지 않았어요"}
    try:
        req = urllib.request.Request(WORK_URL + "/router", method="GET" if payload is None else "POST",
                                     data=None if payload is None else json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "X-Village-Token": WORK_TOKEN})
        with urllib.request.urlopen(req, timeout=45) as r:
            d = json.loads(r.read(65536).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "호스트에 연결하지 못했어요. 바뀌었는지 [새로고침]으로 확인해 주세요"}
    return d if isinstance(d, dict) else {"ok": False, "error": "잘못된 응답"}


def work_note(name):
    """대화에 붙일 그 주민의 대응 문서와 최근 기록. 문서에 서버 주소·경로가 있어 집 안이거나 로그인한 사람과의 대화에만 쓴다."""
    return "\n\n".join(x for x in (runbook.prompt(name), daylog.prompt(name)) if x) if daylog.ENABLED else ""


def chat_complete(cid, messages, guest=False, bond="", note="", notes=False):
    """bond·note: 이웃 마을이 함께 보낸 그 주민의 친밀도·기억, 대응 문서·최근 기록(그쪽에만 있다).
    notes: 문서·기록을 써도 되는 상대인지(집 안이거나 로그인한 사람). 디스코드에서 온 질문은 쓰지 않는다."""
    kind, data = _resolve_cid(cid)
    if kind == "local" and _private_bot(data):
        return {"ok": False, "error": "이 주민은 마을 화면에 로그인한 사람하고만 이야기해요"}
    if kind == "peer":
        url, sub = data
        clean_msgs = []
        for m in (messages or [])[-16:]:
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") \
                    and isinstance(m.get("content"), str):
                clean_msgs.append({"role": m["role"], "content": m["content"][:4000]})
        return _peer_post_json(url, "/api/chat",
                               {"id": sub, "messages": clean_msgs, "via": "peer", "guest": bool(guest),
                                "bond": life.bond_prompt(_peer_name(cid)),
                                "note": work_note(_peer_name(cid)) if notes else ""}, CHAT_TIMEOUT + 4)
    if kind == "local" and data and isinstance(data.get("chat"), dict) and isinstance(data["chat"].get("bot"), dict):
        return _bot_chat(data["chat"]["bot"], messages, guest)
    if not LITELLM_URL:
        return {"ok": False, "error": "litellm 미설정 (PROXMOX_VILLAGE_LITELLM_URL)"}
    if kind != "local" or not data:
        return {"ok": False, "error": "없는 주민"}
    e = data
    chat = e.get("chat")
    if not chat:
        return {"ok": False, "error": "이 주민은 대화 설정이 없습니다"}
    if chat is True:
        chat = {}
    model = (chat.get("model") or LITELLM_MODEL or "").strip()
    if not model:
        return {"ok": False, "error": "모델이 설정되지 않음 (chat.model 또는 PROXMOX_VILLAGE_LITELLM_MODEL)"}
    sys_prompt = chat.get("system") or f"너는 '{e.get('name') or '마을 주민'}' 캐릭터야. 한국어로 친근하고 간결하게 답해."
    msgs = [{"role": "system", "content": str(sys_prompt)[:4000]}]
    who = life.persona_prompt(e.get("name"))
    if who:
        who += " " + (life.bond_prompt(e.get("name")) or bond)
        msgs.append({"role": "system", "content": who + "\n이 성격과 말투로 답하되, 사실과 숫자는 상태에 있는 것만 말해."})
    if chat.get("context_status"):
        st = get_status_for(cid)
        if st.get("ok"):
            msgs.append({"role": "system", "content": "[현재 상태]\n" + str(st.get("text", ""))[:2000]})
    note = (work_note(e.get("name")) or note) if notes else ""
    if note:
        msgs.append({"role": "system", "content": note[:12000] + "\n\n[안내] 문제나 할 일을 물으면 대응 문서와 최근 기록을 근거로 짧게 답해. "
                     "너는 직접 고치지 못하니 고쳤다고 말하지 말고, 사람이 할 명령을 문서에 있는 그대로 알려 줘. 문서에 없는 명령은 지어내지 마."})
    # 사용자/어시스턴트 메시지만 받아들이고 최근 16개·각 4000자로 제한
    clean = []
    for m in (messages or [])[-16:]:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            clean.append({"role": role, "content": content[:4000]})
    if not clean:
        return {"ok": False, "error": "보낼 메시지가 없습니다"}
    msgs.extend(clean)
    payload = {"model": model, "messages": msgs,
               "temperature": chat.get("temperature", 0.6),
               "max_tokens": int(chat.get("max_tokens") or 512), "stream": False}
    # 추론 모델(예: gemini-3.7-flash): chat.reasoning_effort("low"|"medium"|"high")를 litellm 에 넘긴다.
    # 생각 토큰도 max_tokens 에 포함되므로 추론 주민은 max_tokens 를 넉넉히(2048 이상) 둔다.
    if chat.get("reasoning_effort") in ("minimal", "low", "medium", "high"):
        payload["reasoning_effort"] = chat["reasoning_effort"]
    import urllib.request
    import urllib.error
    headers = {"Content-Type": "application/json"}
    if LITELLM_KEY:
        headers["Authorization"] = "Bearer " + LITELLM_KEY
    try:
        req = urllib.request.Request(_litellm_endpoint(),
                                     data=json.dumps(payload).encode("utf-8"),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=CHAT_TIMEOUT) as r:
            resp = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as he:
        # litellm 이 에러를 돌려준 경우: 상태코드 + 본문 메시지를 그대로 보여 준다
        detail = ""
        try:
            raw = he.read().decode("utf-8", "replace")
            try:
                j = json.loads(raw)
                err = j.get("error") if isinstance(j, dict) else None
                detail = (err.get("message") if isinstance(err, dict) else None) or (
                    j.get("message") if isinstance(j, dict) else None) or raw
            except ValueError:
                detail = raw
        except Exception:
            pass
        detail = str(detail).strip().replace("\n", " ")[:300]
        hint = ""
        if he.code == 404 or (detail and ("model" in detail.lower() and "not" in detail.lower())):
            hint = f" · 모델 '{model}' 이 litellm 에 등록돼 있는지 확인하세요"
        elif he.code in (401, 403):
            hint = " · API 키(PROXMOX_VILLAGE_LITELLM_KEY)를 확인하세요"
        return {"ok": False, "error": f"litellm HTTP {he.code}: {detail or '(본문 없음)'}{hint}"}
    except urllib.error.URLError as ue:
        return {"ok": False, "error": f"litellm 연결 실패: {ue.reason} · URL(PROXMOX_VILLAGE_LITELLM_URL) 확인"}
    except Exception as e2:
        return {"ok": False, "error": f"litellm 호출 실패: {type(e2).__name__}"}
    try:
        reply = resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        reply = (resp.get("error") or {}).get("message") if isinstance(resp, dict) else None
        return {"ok": False, "error": str(reply or "litellm 응답 형식을 이해하지 못함")[:300]}
    return {"ok": True, "reply": reply, "model": model}


# ---- 운영자(ops)용 보조: litellm JSON 호출 · ssh 한 줄 실행 ----------------
def _ops_llm_json(system_prompt, user_prompt, model=None, temperature=0.5, max_tokens=700):
    """litellm 에 system+user 를 보내 '순수 JSON' 응답을 받아 dict 로 돌려준다.
    실패하면 None. ops.py 가 회의를 열 때 쓴다(기본 모델/키는 server 가 들고 있음)."""
    if not LITELLM_URL:
        return None
    model = (model or LITELLM_MODEL or "").strip()
    if not model:
        return None
    payload = {"model": model, "stream": False, "temperature": temperature, "max_tokens": max_tokens,
               "messages": [{"role": "system", "content": str(system_prompt)[:4000]},
                            {"role": "user", "content": str(user_prompt)[:8000]}]}
    import urllib.request
    import urllib.error
    headers = {"Content-Type": "application/json"}
    if LITELLM_KEY:
        headers["Authorization"] = "Bearer " + LITELLM_KEY
    try:
        req = urllib.request.Request(_litellm_endpoint(),
                                     data=json.dumps(payload).encode("utf-8"),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=CHAT_TIMEOUT) as r:
            resp = json.loads(r.read().decode("utf-8", "replace"))
        content = resp["choices"][0]["message"]["content"]
    except Exception as e:  # noqa: BLE001
        print(f"[ops] litellm 호출 실패: {type(e).__name__}")
        return None
    # ```json ... ``` 펜스나 앞뒤 잡텍스트가 있어도 첫 { ... } 를 뽑아 파싱한다.
    s = str(content or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", s).strip()
    try:
        return json.loads(s)
    except ValueError:
        m = re.search(r"\{.*\}", s, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                return None
    return None


def _life_llm_json(system_prompt, user_prompt):
    """주민 잡담용. PROXMOX_VILLAGE_LIFE_MODEL 이 있으면 그 모델로(운영·비서의 한도와 섞이지 않게)."""
    return _ops_llm_json(system_prompt, user_prompt, _clean_env("PROXMOX_VILLAGE_LIFE_MODEL"), 0.9, 1000)


def _ops_ssh_run(ssh_target, command):
    """호스트 래퍼(village-ctl.sh)에 한 줄 명령(verb)을 ssh 로 보낸다. get_snapshot 의
    `ssh <target> top` 과 같은 경로·키를 쓴다. 반환 (ok, out). 제어는 ops 가 CONTROL
    설정일 때만 이 함수를 부른다 — server 자체는 여전히 명령을 '결정'하지 않는다."""
    ssh_target = str(ssh_target or "").strip()
    if not ssh_target:
        return (False, "ssh 대상 없음")
    try:
        p = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT}",
             ssh_target, str(command)],
            capture_output=True, text=True, timeout=SSH_TIMEOUT + 15)
    except (OSError, subprocess.TimeoutExpired) as e:
        return (False, f"{type(e).__name__}")
    out = (p.stdout or "").strip() or (p.stderr or "").strip()
    # probe 출력(약 1KB)을 통째로 읽어야 하므로 넉넉히 - 화면에 내는 곳(ops.py)이 따로 자른다
    return (p.returncode == 0, out[:4000])


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
_CTYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}


_BG_RE = re.compile(r"^background[A-Za-z0-9_-]*\.(png|jpe?g|webp)$", re.I)


def list_backgrounds():
    """web/art/ 의 background*.png|jpg|webp 목록(마을 배경 후보). 기본(다섯 마을)이 맨 앞."""
    art = os.path.join(WEB_DIR, "art")
    try:
        names = [n for n in os.listdir(art)
                 if _BG_RE.match(n) and os.path.isfile(os.path.join(art, n))]
    except OSError:
        names = []
    names.sort(key=lambda n: (n.lower() != "background-villages.webp", n.lower()))
    return {"backgrounds": ["art/" + n for n in names]}


def _ctype_for(path: str) -> str:
    _, ext = os.path.splitext(path)
    return _CTYPES.get(ext.lower(), "application/octet-stream")


def _safe_web_path(url_path: str):
    """url 경로 -> web/ 아래 실제 파일 절대경로. 디렉터리 탈출은 None."""
    rel = url_path.lstrip("/") or "index.html"
    full = os.path.normpath(os.path.join(WEB_DIR, rel))
    web_root = os.path.normpath(WEB_DIR)
    if full != web_root and not full.startswith(web_root + os.sep):
        return None
    return full


# 로그인 없이 볼 수 있는 것: 로그인 화면, 살아 있는지 확인, 토큰으로 따로 지키는 외부 입력(구글 앱스 스크립트)
LOGIN_FREE = {"/login.html", "/login.js", "/login.css", "/favicon.svg", "/apple-touch-icon.png",
              "/api/auth/state", "/api/auth/login", "/api/auth/setup", "/api/auth/logout",
              "/api/health", "/api/mail", "/api/gas", "/api/plex"}


class Handler(BaseHTTPRequestHandler):
    server_version = "ProxmoxVillage"

    def log_message(self, *args):  # 조용히
        pass

    def _send(self, code, body, ctype, headers=()):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def _is_guest(self):
        if auth.ENABLED:                 # 로그인한 사람은 어디서 오든 주인
            return not (self._user() or self._direct_lan())
        return _is_guest_addr(self.client_address[0], self.headers.get("X-Real-IP"))

    def _user(self):
        return auth.user_from_cookie(self.headers.get("Cookie"))

    def _private_chat(self, cid, payload=None):
        """private 주민과의 대화 — 집 안에서 왔더라도 로그인한 사람만."""
        if not auth.ENABLED or not self._user():
            code, out = 401, {"ok": False, "error": "로그인이 필요합니다"}
        else:
            code, out = 200, private_chat(cid, payload)
        self._send(code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")

    def _work(self, payload=None, jid=""):
        """비서에게 업무 지시 — 집 안에서 왔더라도 로그인한 사람만."""
        if not auth.ENABLED or not self._user():
            code, out = 401, {"ok": False, "error": "로그인이 필요합니다"}
        else:
            code, out = 200, work_order(payload, jid)
        self._send(code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")

    def _debate(self, payload=None, did=""):
        """여러 AI 의 토론 — 집 안에서 왔더라도 로그인한 사람만."""
        if not auth.ENABLED or not self._user():
            code, out = 401, {"ok": False, "error": "로그인이 필요합니다"}
        else:
            code, out = 200, debate_call(payload, did)
        self._send(code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")

    def _draw(self, path, payload=None):
        """집 PC 로 그림 그리기 — 집 안에서 왔더라도 로그인한 사람만."""
        if not auth.ENABLED or not self._user():
            code, kind, out = 401, "application/json; charset=utf-8", json.dumps({"ok": False, "error": "로그인이 필요합니다"}, ensure_ascii=False)
        elif not (DRAW_URL and DRAW_TOKEN):
            code, kind, out = 200, "application/json; charset=utf-8", json.dumps({"ok": False, "error": "그림 기능이 설정되지 않았어요"}, ensure_ascii=False)
        else:
            code, kind, out = draw_call(path, payload)
        self._send(code, out, kind, [("X-Content-Type-Options", "nosniff")])

    def _router(self, payload=None):
        """공유기 원격 관리 포트 — 집 안에서 왔더라도 로그인한 사람만."""
        if not auth.ENABLED or not self._user():
            code, out = 401, {"ok": False, "error": "로그인이 필요합니다"}
        else:
            code, out = 200, router_remote(payload)
        self._send(code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")

    def _cooling(self, payload=None):
        """과열 대응 설정 — 앱을 멈추게 하는 일이라 집 안에서 왔더라도 로그인한 사람만."""
        if not auth.ENABLED or not self._user():
            code, out = 401, {"ok": False, "error": "로그인이 필요합니다"}
        else:
            code, out = 200, cooling.view() if payload is None else cooling.update(payload)
        self._send(code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")

    def _direct_lan(self):
        """리버스 프록시를 거치지 않고 집 안에서 바로 온 요청(크론 보고·디스코드봇·이웃 마을)."""
        return not (self.headers.get("X-Real-IP") or self.headers.get("X-Forwarded-For")) \
            and not _is_guest_addr(self.client_address[0], None)

    def _login_blocked(self, path):
        """로그인이 필요한 요청이면 응답을 보내고 True. 기본은 막고, 아래 것만 로그인 없이 통과한다."""
        if not auth.ENABLED or path in LOGIN_FREE or self._user():
            return False
        if path.startswith("/api/") and self._direct_lan() \
                and not (self.command == "POST" and path in ("/api/cron/run", "/api/layout")):
            return False
        if path in ("/", "/index.html"):
            self._send(302, "", "text/plain; charset=utf-8", [("Location", "/login.html")])
        else:
            self._send(401, json.dumps({"ok": False, "error": "로그인이 필요합니다"}, ensure_ascii=False),
                       "application/json; charset=utf-8")
        return True

    def _auth_post(self, path):
        js = "application/json; charset=utf-8"

        def reply(code, d, headers=()):
            self._send(code, json.dumps(d, ensure_ascii=False), js, headers)

        def cookie(value, age):
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            life = "" if age is None else f"; Max-Age={age}"
            return [("Set-Cookie", f"{auth.COOKIE}={value}; Path=/; HttpOnly; SameSite=Lax{life}{secure}")]
        if not (self.headers.get("Content-Type") or "").strip().lower().startswith("application/json"):
            return reply(415, {"ok": False, "error": "unsupported media type"})
        if path == "/api/auth/logout":
            return reply(200, {"ok": True}, cookie("", 0))
        if path not in ("/api/auth/login", "/api/auth/setup"):
            return reply(404, {"ok": False, "error": "not found"})
        d, err = self._read_json_body(EVENT_BODY_MAX)
        if err:
            return reply(400, {"ok": False, "error": "잘못된 요청입니다."})
        ip = self.client_address[0]
        if not _is_guest_addr(ip, None):         # 집 안 프록시가 알려 준 진짜 주소
            ip = self.headers.get("X-Real-IP") or ip
        if auth.throttled(ip):
            return reply(429, {"ok": False, "error": "여러 번 틀렸습니다. 10분 뒤에 다시 해 주세요."})
        try:
            if path == "/api/auth/setup":
                user = auth.create_first(d.get("username"), d.get("password"), d.get("code"))
            else:
                user = auth.verify(d.get("username"), d.get("password"))
        except auth.AuthError as e:
            return reply(400, {"ok": False, "error": str(e)})
        except PermissionError:
            auth.record_failure(ip)
            return reply(403, {"ok": False, "error": "설치 코드가 맞지 않습니다."})
        if not user:
            auth.record_failure(ip)
            return reply(403, {"ok": False, "error": "아이디 또는 비밀번호가 맞지 않습니다."})
        auth.clear_failures(ip)
        remember = d.get("remember") is True
        reply(200, {"ok": True}, cookie(auth.make_token(user, remember), auth.REMEMBER_SEC if remember else None))

    def _read_json_body(self, limit):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > limit:
            return None, "bad length"
        try:
            d = json.loads(self.rfile.read(n).decode("utf-8", "replace"))
        except ValueError:
            return None, "bad json"
        if not isinstance(d, dict):
            return None, "bad json"
        return d, ""

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if self._login_blocked(path):
            return
        if auth.ENABLED and path.startswith("/api/auth/"):
            self._auth_post(path)
            return
        if path == "/api/life":
            code, body = 200, {"ok": True}
            if self._is_guest():
                code, body = 403, {"ok": False, "reason": "forbidden"}
            elif not (self.headers.get("Content-Type") or "").strip().lower().startswith("application/json"):
                code, body = 415, {"ok": False, "reason": "unsupported media type"}
            else:
                d, err = self._read_json_body(1024)
                if err or not isinstance(d, dict) or not isinstance(d.get("on"), bool):
                    code, body = 400, {"ok": False, "reason": err or "on 은 true/false"}
                else:
                    life.set_on(d["on"])
            self._send(code, json.dumps(body, ensure_ascii=False), "application/json; charset=utf-8")
            return
        if path == "/api/layout":
            if self._is_guest():
                self._send(403, json.dumps({"ok": False, "reason": "forbidden"}),
                           "application/json; charset=utf-8")
                return
            ct = (self.headers.get("Content-Type") or "").strip().lower()
            if not ct.startswith("application/json"):
                self._send(415, json.dumps({"ok": False, "reason": "unsupported media type"}),
                           "application/json; charset=utf-8")
                return
            d, err = self._read_json_body(65536)
            if err:
                self._send(400, json.dumps({"ok": False, "reason": err}),
                           "application/json; charset=utf-8")
                return
            ok, reason = layout.update(d)
            if not ok:
                self._send(400, json.dumps({"ok": False, "reason": reason}),
                           "application/json; charset=utf-8")
                return
            res = layout.snapshot()
            res["editable"] = True
            self._send(200, json.dumps(res, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        # 크론 주민 수동 실행 — body {id} (이웃 마을끼리는 {name}). 집 안에서만, 명령은 받지 않는다.
        if path == "/api/cron/run":
            js = "application/json; charset=utf-8"
            if self._is_guest():
                self._send(403, json.dumps({"ok": False, "error": "로그인하거나 집 안에서만 실행할 수 있어요"}, ensure_ascii=False), js)
                return
            if not (self.headers.get("Content-Type") or "").strip().lower().startswith("application/json"):
                self._send(415, json.dumps({"ok": False, "error": "unsupported media type"}), js)
                return
            d, err = self._read_json_body(EVENT_BODY_MAX)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}), js)
                return
            if d.get("id"):
                out = run_cron(d["id"])
            else:
                r = _run_cron_here(str(d.get("name") or ""))
                out = {"ok": r["ok"], "results": [r]}
            self._send(200, json.dumps(out, ensure_ascii=False), js)
            return
        if path == "/api/event":
            d, err = self._read_json_body(EVENT_BODY_MAX)
            if err:
                self._send(400, json.dumps({"ok": False, "reason": err}), "application/json")
                return
            ev = add_event(d)
            self._send(200, json.dumps({"ok": True, "id": ev["id"]}), "application/json")
            return
        # 외부(RSS 게이트웨이 등) 편지 수신 — 토큰 필요. body {items:[{title,link,source}]}
        #   또는 단건 {title,link,source}. 비서가 대화창에 띄운다. 제어 없음(읽기 전용).
        if path == "/api/mail":
            if not MAIL_TOKEN:
                self._send(503, json.dumps({"ok": False, "reason": "mail ingest disabled (PROXMOX_VILLAGE_MAIL_TOKEN 미설정)"}, ensure_ascii=False),
                           "application/json; charset=utf-8")
                return
            tok = self.headers.get("X-Village-Token") or ""
            if not tok:
                from urllib.parse import parse_qs, urlparse
                tok = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
            if not hmac.compare_digest(str(tok), MAIL_TOKEN):
                self._send(403, json.dumps({"ok": False, "reason": "forbidden"}), "application/json; charset=utf-8")
                return
            d, err = self._read_json_body(MAIL_BODY_MAX)
            if err:
                self._send(400, json.dumps({"ok": False, "reason": err}), "application/json")
                return
            items = d.get("items")
            if not isinstance(items, list):
                items = [d] if (d.get("title") or d.get("link")) else []
            count = _ingest_mail(items)
            self._send(200, json.dumps({"ok": True, "count": count}, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        # G.A.S통신 입력 수신 — 토큰 필요. body {items:[{title,link,source,text}]}
        #   또는 단건 {title,link,source,text}. G.A.S통신 주민이 비서에게 보고한다.
        if path == "/api/gas":
            if not MAIL_TOKEN:
                self._send(503, json.dumps({"ok": False, "reason": "gas ingest disabled (PROXMOX_VILLAGE_MAIL_TOKEN 미설정)"}, ensure_ascii=False),
                           "application/json; charset=utf-8")
                return
            tok = self.headers.get("X-Village-Token") or ""
            if not tok:
                from urllib.parse import parse_qs, urlparse
                tok = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
            if not hmac.compare_digest(str(tok), MAIL_TOKEN):
                self._send(403, json.dumps({"ok": False, "reason": "forbidden"}), "application/json; charset=utf-8")
                return
            d, err = self._read_json_body(MAIL_BODY_MAX)
            if err:
                self._send(400, json.dumps({"ok": False, "reason": err}), "application/json")
                return
            items = d.get("items")
            if not isinstance(items, list):
                items = [d] if (d.get("title") or d.get("text") or d.get("link")) else []
            count = _ingest_gas(items)
            self._send(200, json.dumps({"ok": True, "count": count}, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        # PLEX 새 영상 소식(Tautulli 웹훅) — 토큰은 헤더로만 받는다. plexnews 가 모아 비서에게 한 번에 보고한다.
        if path == "/api/plex":
            if not MAIL_TOKEN:
                self._send(503, json.dumps({"ok": False, "reason": "plex ingest disabled (PROXMOX_VILLAGE_MAIL_TOKEN 미설정)"}, ensure_ascii=False),
                           "application/json; charset=utf-8")
                return
            if not hmac.compare_digest((self.headers.get("X-Village-Token") or "").encode(), MAIL_TOKEN.encode()):
                self._send(403, json.dumps({"ok": False, "reason": "forbidden"}), "application/json; charset=utf-8")
                return
            d, err = self._read_json_body(MAIL_BODY_MAX)
            if err or not isinstance(d, dict):
                self._send(400, json.dumps({"ok": False, "reason": err or "bad json"}), "application/json")
                return
            import plexnews
            self._send(200, json.dumps({"ok": True, "added": plexnews.add(d)}), "application/json; charset=utf-8")
            return
        # Shyni 재생 소식(Plex 호환 웹훅, multipart) — 토큰은 헤더나 ?token= 으로. 샤이니 주민의 상태가 된다.
        if path == "/api/shyni":
            import shyni
            if not shyni.TOKEN:
                self._send(503, json.dumps({"ok": False, "reason": "shyni disabled (PROXMOX_VILLAGE_SHYNI_TOKEN 미설정)"}, ensure_ascii=False),
                           "application/json; charset=utf-8")
                return
            tok = self.headers.get("X-Village-Token") or ""
            if not tok:
                from urllib.parse import parse_qs, urlparse
                tok = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
            if not hmac.compare_digest(tok.encode(), shyni.TOKEN.encode()):
                self._send(403, json.dumps({"ok": False, "reason": "forbidden"}), "application/json; charset=utf-8")
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if not 1 <= n <= shyni.BODY_MAX:
                self._send(400, json.dumps({"ok": False, "reason": "bad length"}), "application/json")
                return
            d = shyni.parse_multipart(self.headers.get("Content-Type"), self.rfile.read(n))
            if d is None:
                self._send(400, json.dumps({"ok": False, "reason": "bad payload"}), "application/json")
                return
            self._send(200, json.dumps({"ok": True, "used": shyni.event(d) or shyni.news(d)}), "application/json; charset=utf-8")
            return
        # 캐릭터 대화(litellm) — body {id, messages:[{role,content}]}. 서버가 대신
        # litellm(OpenAI 호환)에 물어 답을 돌려준다. 엔드포인트·키는 서버만 가진다.
        if path == "/api/chat":
            d, err = self._read_json_body(CHAT_BODY_MAX)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}), "application/json; charset=utf-8")
                return
            guest = self._is_guest() or bool(d.get("guest"))
            out = chat_complete(d.get("id"), d.get("messages"), guest=guest,
                                bond=" ".join(d["bond"].split())[:600] if d.get("via") == "peer" and isinstance(d.get("bond"), str) and not self._is_guest() else "",
                                note=d["note"][:12000] if d.get("via") == "peer" and isinstance(d.get("note"), str) and not self._is_guest() else "",
                                notes=not guest or bool(self._user()))
            if d.get("via") != "peer":      # 이웃 마을이 넘긴 대화는 그쪽이 디스코드로 보낸다
                relay_direct_chat(d.get("id"), d.get("messages"), out, guest)
            self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            return
        # private 주민(클로드)에게 질문 — body {id, text} 또는 {id, reset:true}. 답은 GET 으로 받아 간다.
        if path == "/api/chat/private":
            d, err = self._read_json_body(CHAT_BODY_MAX)
            if err or not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                self._send(400, json.dumps({"ok": False, "error": err or "bad type"}), "application/json; charset=utf-8")
                return
            self._private_chat(d.get("id"), {"reset": True} if d.get("reset") is True else {"text": str(d.get("text") or "")[:4000]})
            return
        # 비서에게 업무 지시 — {text} 새 업무, {id,text} 덧붙이기, {id,approve,pin}·{id,reject} 승인, {id,stop|delete:true}
        if path == "/api/work":
            d, err = self._read_json_body(CHAT_BODY_MAX)
            if err or not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                self._send(400, json.dumps({"ok": False, "error": err or "bad type"}), "application/json; charset=utf-8")
                return
            self._work({k: d[k] for k in ("id", "text", "approve", "reject", "pin", "stop", "delete") if k in d})
            return
        # 여러 AI 의 토론 — {text, ai, deep} 새 토론, {id, text, …} 이어서 묻기, {id, stop|delete: true}
        if path == "/api/debate":
            d, err = self._read_json_body(CHAT_BODY_MAX)
            if err or not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                self._send(400, json.dumps({"ok": False, "error": err or "bad type"}), "application/json; charset=utf-8")
                return
            self._debate({k: d[k] for k in ("id", "text", "ai", "deep", "stop", "delete") if k in d})
            return
        # 집 PC 로 그림 그리기 — {prompt, size} 새 그림, {id, delete: true}
        if path == "/api/draw":
            d, err = self._read_json_body(CHAT_BODY_MAX)
            if err or not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                self._send(400, json.dumps({"ok": False, "error": err or "bad type"}), "application/json; charset=utf-8")
                return
            if d.get("delete") is True:
                self._draw("/delete", {"id": d.get("id")})
            else:
                self._draw("/draw", {"prompt": d.get("prompt"), "size": d.get("size"), "wake": True, "source": "village"})
            return
        if path == "/api/router":
            d, err = self._read_json_body(1024)
            if err or not (self.headers.get("Content-Type") or "").lower().startswith("application/json") or not isinstance(d.get("on"), bool):
                self._send(400, json.dumps({"ok": False, "error": err or "bad request"}), "application/json; charset=utf-8")
                return
            self._router({"on": d["on"], "pin": str(d.get("pin") or "")[:64]})
            return
        if path == "/api/cooling":
            d, err = self._read_json_body(2048)
            if err or not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                self._send(400, json.dumps({"ok": False, "error": err or "bad type"}), "application/json; charset=utf-8")
                return
            self._cooling(d)
            return
        # 비서 중계 — body {to, text}. 비서가 대상 주민에게 가서 묻고 답을 받아 온다.
        #   to: 주민 cid(a#/r#/p#) 또는 표시 이름. 디스코드 봇 등 외부에서 이 하나만
        #   부르면, 답(reply)을 돌려주고 마을엔 '비서→대상' 전달 연출을 남긴다.
        if path == "/api/ask":
            d, err = self._read_json_body(CHAT_BODY_MAX)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}), "application/json; charset=utf-8")
                return
            out = ask_relay(d.get("to"), d.get("text"), guest=self._is_guest())
            self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            return
        # 마을 운영자 회의를 지금 한 번 연다(수동 트리거). 부하 문턱·간격을 무시하고
        # 즉시 회의→결정→(제어 켜져 있으면)실행. 운영자가 꺼져 있으면 비활성 안내.
        if path == "/api/ops/tick":
            try:
                import ops
                if not ops.ENABLED:
                    self._send(200, json.dumps({"ok": False, "error": "운영자가 꺼져 있습니다 (PROXMOX_VILLAGE_OPS=1)"}),
                               "application/json; charset=utf-8")
                    return
                out = ops.tick_once(force=True) or {"ok": False, "error": "회의를 열지 못했습니다 (litellm/부하 데이터 확인)"}
            except Exception as e:  # noqa: BLE001
                out = {"ok": False, "error": f"{type(e).__name__}"}
            self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            return
        self._send(404, "not found", "text/plain; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if self._login_blocked(path):
            return
        if path == "/api/auth/state":
            u = self._user() if auth.ENABLED else None
            self._send(200, json.dumps({"login": auth.ENABLED, "user": u["username"] if u else None,
                                        "setup": bool(auth.ENABLED and auth.needs_setup())}, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/life":
            self._send(200, json.dumps(life.public(), ensure_ascii=False), "application/json; charset=utf-8")
            return
        if path == "/api/layout":
            apps = (get_apps_snapshot() or {}).get("apps") or []
            layout.assign_slots(apps, DISPLAY.get("show_no_char", False))
            body = layout.snapshot()
            body["editable"] = not self._is_guest()
            self._send(200, json.dumps(body, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/top":
            self._send(200, json.dumps(get_snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/apps":
            self._send(200, json.dumps(get_apps_snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/reports":
            from urllib.parse import parse_qs, urlparse
            try:
                since = float((parse_qs(urlparse(self.path).query).get("since") or ["0"])[0])
            except ValueError:
                since = 0.0
            self._send(200, json.dumps(get_reports_snapshot(since), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/backgrounds":
            self._send(200, json.dumps(list_backgrounds(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/weather":
            import weather
            self._send(200, json.dumps(weather.snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/events":
            self._send(200, json.dumps(get_events_snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/health":
            self._send(200, json.dumps({"ok": True}), "application/json")
            return
        # 샤이니 상태(지금 재생 중 등) — 이 서버 안(status.http)에서만 읽는다.
        if path == "/api/shyni":
            import shyni
            if not shyni.TOKEN:
                self._send(503, json.dumps({"ok": False, "reason": "shyni disabled"}), "application/json; charset=utf-8")
                return
            if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                self._send(403, json.dumps({"ok": False, "reason": "forbidden"}), "application/json; charset=utf-8")
                return
            self._send(200, json.dumps(shyni.status(), ensure_ascii=False), "application/json; charset=utf-8")
            return
        # 마을 자율 운영자의 현재 지시(연출·표시용, 비밀값 없음).
        if path == "/api/directive":
            try:
                import ops
                body = ops.current_directive()
            except Exception:
                body = {"enabled": False}
            self._send(200, json.dumps(body, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        # 캐릭터 상태(MCP/HTTP) 조회 — 세부창이 연 주민만 폴링한다. 엔드포인트·키는
        # 서버만 들고 있고, cid(id) 로만 지목받아 대신 호출해 결과(텍스트)만 돌려준다.
        if path == "/api/chat/private":
            from urllib.parse import parse_qs, urlparse
            self._private_chat((parse_qs(urlparse(self.path).query).get("id") or [""])[0])
            return
        if path == "/api/work":
            from urllib.parse import parse_qs, urlparse
            self._work(jid=(parse_qs(urlparse(self.path).query).get("id") or [""])[0])
            return
        if path == "/api/debate":
            from urllib.parse import parse_qs, urlparse
            self._debate(did=(parse_qs(urlparse(self.path).query).get("id") or [""])[0])
            return
        if path == "/api/draw":
            self._draw("/jobs")
            return
        if path == "/api/draw/image":
            from urllib.parse import parse_qs, quote, urlparse
            self._draw("/image?id=" + quote((parse_qs(urlparse(self.path).query).get("id") or [""])[0], safe=""))
            return
        if path == "/api/router":
            self._router()
            return
        if path == "/api/cooling":
            self._cooling()
            return
        if path == "/api/scan":
            from urllib.parse import parse_qs, urlparse
            cid = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
            self._send(200, json.dumps(get_scan_for(cid), ensure_ascii=False), "application/json; charset=utf-8")
            return
        if path == "/api/trend":
            from urllib.parse import parse_qs, urlparse
            cid = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
            self._send(200, json.dumps(get_trend_for(cid), ensure_ascii=False), "application/json; charset=utf-8")
            return
        if path == "/api/ai-usage":              # 클로드·코덱스·제미나이 사용량 (호스트의 village-ai-usage 가 써 둔 파일)
            try:
                with open(os.path.join(BASE_DIR, "data", "ai_usage.json"), encoding="utf-8") as f:
                    out = {"ok": True, **json.load(f)}
            except (OSError, ValueError, TypeError):
                out = {"ok": False}
            self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            return
        if path in ("/api/daylog", "/api/runbook"):
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            name, day = (q.get("name") or [""])[0], (q.get("day") or [""])[0]
            if not daylog.ENABLED:
                out = {"ok": False, "error": "하루 로그가 꺼져 있습니다"}
            elif path == "/api/daylog":
                out = daylog.read(name, day)
            else:
                out = {"ok": True, "text": runbook.text(name)}
            self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
            return
        # 극장 스크린의 포스터. 재생 중으로 확인해 등록해 둔 번호만 준다(주소는 받지 않는다).
        if path == "/api/poster":
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            key = (q.get("k") or [""])[0][:40]
            where, data = _resolve_cid((q.get("id") or [""])[0])
            kind, body = theater.peer_poster(data[0], data[1], key) if where == "peer" else theater.poster(key)
            self._send(200 if kind else 404, body, kind or "text/plain; charset=utf-8",
                       [("X-Content-Type-Options", "nosniff")])
            return
        if path == "/api/status":
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            cid = (q.get("id") or [""])[0]
            self._send(200, json.dumps(get_status_for(cid), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        # 사용자 편집용 로스터(선택). 주민 이름/종류/캐릭터를 덮어쓴다. status/chat 의
        # 엔드포인트·헤더는 빼고(서버 전용), has_status/has_chat/라벨만 정제해 내려 준다.
        if path == "/roster.json":
            body = roster_public_json()
            self._send(200, body if body is not None else "{}",
                       "application/json; charset=utf-8")
            return
        full = _safe_web_path(path)
        if not full:
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        if os.path.isdir(full):
            full = os.path.join(full, "index.html")
        try:
            with open(full, "rb") as f:
                self._send(200, f.read(), _ctype_for(full))
        except OSError:
            self._send(404, "not found", "text/plain; charset=utf-8")


def main():
    httpd = ThreadingHTTPServer((BIND_HOST, PORT), Handler)
    url = f"http://{BIND_HOST}:{PORT}/"
    src = TOP_CMD and "로컬 명령(PROXMOX_VILLAGE_TOP_CMD)" or (_ssh_target() or "(미설정)")
    print(f"Proxmox Village  →  {url}")
    print(f"  데이터 출처: {src}   (읽기 전용 · top)")
    if not TOP_CMD and not _ssh_target():
        print("  ⚠ 호스트 접속이 설정되지 않았습니다. PROXMOX_VILLAGE_SSH 를 설정하세요.")
    # 주민별 하루 로그(daylog.py): 다른 일꾼보다 먼저 켜서 이전 로그를 이어받는다. PROXMOX_VILLAGE_DAYLOG=1
    try:
        import ops as _ops0
        said = daylog.start(get_apps_snapshot, _ops0.current_directive, APP_PEERS, MAIL_CHAIR, add_event)
        if said:
            print(f"  하루 로그 ON · {said}")
    except Exception as e:  # noqa: BLE001
        print(f"  하루 로그 기동 실패: {type(e).__name__}: {e}")
    # 마을 자율 운영자(ops): 봇이 없어도 마을이 부하를 보고 회의로 결정한다.
    # 기본은 꺼짐. PROXMOX_VILLAGE_OPS=1 로 켜고, 실제 제어는 PROXMOX_VILLAGE_CONTROL=1.
    try:
        import ops
        if ops.start(get_snapshot, add_event, _ops_llm_json, _ops_ssh_run, _ssh_target()):
            print(f"  운영자 ON (주기 {ops.INTERVAL}s · 경보 {ops.HIGH}%)"
                  + ("  · 제어 ON" if ops.CONTROL else "  · 제어 OFF(읽기 전용)"))
    except Exception as e:  # noqa: BLE001
        print(f"  운영자 기동 실패: {type(e).__name__}")
    # 마을 생활(life.py): 주민 성격과 가끔 나누는 잡담. PROXMOX_VILLAGE_LIFE=1 로 켠다(서버 제어는 하지 않는다).
    try:
        import ops as _ops
        import weather
        if life.start(add_event, _life_llm_json, get_apps_snapshot, get_status_for, _ops.current_directive, weather.snapshot):
            print("  마을 생활 ON")
    except Exception as e:  # noqa: BLE001
        print(f"  마을 생활 기동 실패: {type(e).__name__}")
    # 비서(secretary.py): 서비스 응답 확인·원고 대기열 경고·하루 운영 요약. PROXMOX_VILLAGE_SECRETARY=1 로 켠다.
    try:
        import secretary
        if secretary.start(add_event):
            print("  비서 운영 알림 ON" + ("  · 디스코드 웹훅" if secretary.DISCORD_WEBHOOK else ""))
    except Exception as e:  # noqa: BLE001
        print(f"  비서 기동 실패: {type(e).__name__}: {e}")
    if MAIL_TOKEN:
        import plexnews
        plexnews.start(add_event, MAIL_CHAIR)
    # 대화 창 → 디스코드 중계 (PROXMOX_VILLAGE_CHAT_RELAY=1)
    relay_on = False
    try:
        import chat_relay

        def _char_of(name):
            for a in _load_apps_cfg() or []:
                if a.get("name") == name:
                    return a.get("char")
            for a in (get_apps_snapshot() or {}).get("apps") or []:    # 이웃 마을 주민
                if a.get("name") == name:
                    return a.get("char")
            return None
        chat_relay.set_char_lookup(_char_of)
        relay_on = chat_relay.start()
        if relay_on:
            print(f"  대화 창 디스코드 중계 ON ({chat_relay.FLUSH_SEC}초마다 모아 보냄)")
    except Exception as e:  # noqa: BLE001
        print(f"  대화 중계 기동 실패: {type(e).__name__}: {e}")
    # 주민 앱 자동 업데이트 (PROXMOX_VILLAGE_UPDATER=1). 보고는 주민이 비서에게(cron_done) —
    # 대화 중계가 켜져 있으면 그게 디스코드로 가므로 따로 알리지 않는다.
    try:
        import updater
        import secretary as _sec
        note = None if relay_on else (lambda texts, title: _sec.notify(texts, title))
        updater.start(lambda: appsource.load_apps(APPS_PATH), add_event, note, PORT)
    except Exception as e:  # noqa: BLE001
        print(f"  자동 업데이트 기동 실패: {type(e).__name__}: {e}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
        httpd.shutdown()


if __name__ == "__main__":
    main()
