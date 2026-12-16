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
"""
import json
import os
import re
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import appsource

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


PORT = _int_env("PROXMOX_VILLAGE_PORT", 8770)
BIND_HOST = os.getenv("PROXMOX_VILLAGE_HOST", "127.0.0.1").strip() or "127.0.0.1"
CACHE_TTL = max(1, _int_env("PROXMOX_VILLAGE_TTL", 3))
SSH_TIMEOUT = max(2, _int_env("PROXMOX_VILLAGE_SSH_TIMEOUT", 5))
TOP_CMD = os.getenv("PROXMOX_VILLAGE_TOP_CMD", "").strip()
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
    try:
        mtime = os.path.getmtime(APPS_PATH)
    except OSError:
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
            for a in apps:
                a["host"] = host
            payload = {"ok": True, "configured": len(cfg), "host": host,
                       "ts": now, "ttl": CACHE_TTL, "apps": apps, "peers": peers}
        except Exception as e:  # /proc 읽기 실패 등은 치명적이지 않게
            payload = {"ok": False, "reason": f"{type(e).__name__}", "host": host,
                       "ts": now, "ttl": CACHE_TTL, "apps": [], "peers": peers}
        # 이웃 컨테이너의 앱 수집기 합치기(읽기 전용 HTTP). 실패하면 직전 성공분을
        # 재사용해 주민이 깜빡이지 않게 한다("sticky").
        for url in APP_PEERS:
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


def _clip(s, n=40):
    return str(s or "")[:n]


def add_event(d):
    global _event_seq
    now = time.time()
    host = socket.gethostname()
    with _events_lock:
        _event_seq += 1
        ev = {"id": f"{host}:{_event_seq}", "ts": now,
              "from": _clip(d.get("from")), "to": _clip(d.get("to")),
              "kind": _clip(d.get("kind"), 24), "icon": _clip(d.get("icon"), 8),
              "say": _clip(d.get("say"), 60), "reply": _clip(d.get("reply"), 60)}
        _events.append(ev)
        # 오래된 것·초과분 정리
        cutoff = now - EVENT_TTL
        del _events[:max(0, len(_events) - EVENT_MAX)]
        while _events and _events[0]["ts"] < cutoff:
            _events.pop(0)
    return ev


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
    return {"ok": True, "ts": now, "events": out[-EVENT_MAX:]}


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


class Handler(BaseHTTPRequestHandler):
    server_version = "ProxmoxVillage"

    def log_message(self, *args):  # 조용히
        pass

    def _send(self, code, body, ctype):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/event":
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > EVENT_BODY_MAX:
            self._send(400, json.dumps({"ok": False, "reason": "bad length"}), "application/json")
            return
        try:
            d = json.loads(self.rfile.read(n).decode("utf-8", "replace"))
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            self._send(400, json.dumps({"ok": False, "reason": "bad json"}), "application/json")
            return
        ev = add_event(d)
        self._send(200, json.dumps({"ok": True, "id": ev["id"]}), "application/json")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/top":
            self._send(200, json.dumps(get_snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/apps":
            self._send(200, json.dumps(get_apps_snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/events":
            self._send(200, json.dumps(get_events_snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
            return
        if path == "/api/health":
            self._send(200, json.dumps({"ok": True}), "application/json")
            return
        # 사용자 편집용 로스터(선택). 앱 폴더에 두면 주민 이름/종류/캐릭터를 덮어쓴다.
        if path == "/roster.json":
            try:
                with open(os.path.join(BASE_DIR, "roster.json"), "rb") as f:
                    self._send(200, f.read(), "application/json; charset=utf-8")
            except OSError:
                self._send(404, "{}", "application/json; charset=utf-8")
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
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
        httpd.shutdown()


if __name__ == "__main__":
    main()
