"""샤이니 — Shyni 미디어 서버의 재생 상태. Shyni 의 Plex 호환 웹훅을 받아 '지금 재생 중'을 기억한다.

Shyni(설정 > 웹훅) → POST /api/shyni?token=… → 여기 메모리에만 보관 → 샤이니 주민의 status.http (GET /api/shyni, 이 서버 안에서만)
계정 이름·IP·기기 이름·파일 경로는 저장하지 않는다. SKIP 에 적은 말이 든 보관함은 제목 대신 "비공개 영상"으로만 남긴다.

  PROXMOX_VILLAGE_SHYNI_TOKEN    웹훅 토큰 (비우면 기능 꺼짐)
  PROXMOX_VILLAGE_SHYNI_URL      Shyni 주소 (기본 http://127.0.0.1:8000)
  PROXMOX_VILLAGE_SHYNI_SKIP     제목을 숨길 보관함 이름의 일부, 쉼표로 (기본 "🔞,성인")
  PROXMOX_VILLAGE_SHYNI_CONTAINER  접속자 수를 물을 도커 컨테이너 (기본 shyni, "off" 면 세지 않음)
새로 등록된 영상(library.new)은 NEWS_ONLY 보관함 것만 골라 비서가 있는 마을의 POST /api/plex 로 넘긴다(plexnews.py 가 묶어 보고).

  PROXMOX_VILLAGE_SHYNI_NEWS_URL    비서가 있는 마을 주소 (비우면 새 영상 소식 꺼짐)
  PROXMOX_VILLAGE_SHYNI_NEWS_TOKEN  그 마을의 PROXMOX_VILLAGE_MAIL_TOKEN 값
  PROXMOX_VILLAGE_SHYNI_NEWS_ONLY   알릴 보관함 이름의 일부, 쉼표로 (기본 "방송중,영화>최신")
  PROXMOX_VILLAGE_SHYNI_SCANLOG  스캔 기록 파일 (기본 /var/log/shyni-scan.log)
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from email.parser import BytesParser

TOKEN = os.getenv("PROXMOX_VILLAGE_SHYNI_TOKEN", "").strip()
URL = (os.getenv("PROXMOX_VILLAGE_SHYNI_URL", "").strip() or "http://127.0.0.1:8000").rstrip("/")
SKIP = [s.strip().lower() for s in os.getenv("PROXMOX_VILLAGE_SHYNI_SKIP", "🔞,성인").split(",") if s.strip()]
SCANLOG = os.getenv("PROXMOX_VILLAGE_SHYNI_SCANLOG", "").strip() or "/var/log/shyni-scan.log"
CONTAINER = os.getenv("PROXMOX_VILLAGE_SHYNI_CONTAINER", "").strip() or "shyni"
NEWS_URL = os.getenv("PROXMOX_VILLAGE_SHYNI_NEWS_URL", "").strip().rstrip("/")
NEWS_TOKEN = os.getenv("PROXMOX_VILLAGE_SHYNI_NEWS_TOKEN", "").strip()
NEWS_ONLY = [s.strip().lower() for s in os.getenv("PROXMOX_VILLAGE_SHYNI_NEWS_ONLY", "방송중,영화>최신").split(",") if s.strip()]
NEWS_RETRY = 30          # 못 넘긴 소식을 다시 보내기까지 초
HIDDEN = "비공개 영상"
BODY_MAX = 1_000_000
MAX_SESSIONS = 50
GRACE = 3600             # 남은 재생 시간이 지나고도 '끝' 소식이 없을 때 더 기다리는 초
UNKNOWN_TTL = 6 * 3600   # 길이를 모르거나 멈춰 둔 재생을 지우는 시간
HEALTH_SEC = 20
USERS_SEC = 60           # 접속자 수를 다시 묻는 간격
ONLINE_MIN = 10          # 로그인한 화면을 이 시간(분) 안에 열었으면 접속 중으로 본다

_lock = threading.Lock()
_sessions = {}           # 기기 -> {"title", "state", "until", "poster", "video"}
_last = {"title": "", "ts": 0}
_health = {"ts": 0, "ok": False, "version": ""}
_users = {"ts": 0, "n": 0}


def parse_multipart(content_type, raw):
    """multipart/form-data 의 payload 칸(JSON 객체)을 꺼낸다. 쓸 수 없으면 None"""
    try:
        msg = BytesParser().parsebytes(b"Content-Type: " + str(content_type).encode("latin-1") + b"\r\n\r\n" + raw)
        for part in msg.get_payload() if msg.is_multipart() else []:
            if part.get_param("name", header="content-disposition") == "payload":
                d = json.loads(part.get_payload(decode=True).decode("utf-8"))
                return d if isinstance(d, dict) else None
    except (ValueError, TypeError, AttributeError, LookupError):
        pass
    return None


def _text(v, n=120):
    return re.sub(r"[\x00-\x1f\x7f\s]+", " ", str(v if v is not None else "")).strip()[:n]


def _num(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e12 else None


def title_of(m):
    lib = _text(m.get("librarySectionTitle")).lower()
    if not lib or any(s in lib for s in SKIP):     # 보관함을 모르면 거를 수 없어 숨긴다
        return HIDDEN
    title, show = _text(m.get("title")), _text(m.get("grandparentTitle"), 90)
    if m.get("type") == "episode" and show:
        s, e = _num(m.get("parentIndex")), _num(m.get("index"))
        return show + (" S%d·E%d" % (s, e) if s is not None and e is not None else " " + title)[:30]
    year = _num(m.get("year"))
    return (title + (" (%d)" % year if year and m.get("type") == "movie" else "")) or "제목 없음"


def poster_of(m):
    """포스터 주소(회차는 작품 포스터 먼저). 제목을 숨기는 보관함이면 빈 글자"""
    if title_of(m) == HIDDEN:
        return ""
    keys = ("grandparentThumb", "parentThumb", "thumb") if m.get("type") == "episode" else ("thumb",)
    return next((m[k] for k in keys if isinstance(m.get(k), str) and m[k] and len(m[k]) <= 2000), "")


def playing(now=None):
    """극장 스크린에 띄울 것: 재생 중인 영상의 제목·포스터 주소, 최근 것부터"""
    now = now or time.time()
    with _lock:
        return [{"title": s["title"], "poster": s["poster"]} for s in reversed(list(_sessions.values()))
                if s["state"] == "재생 중" and s["until"] >= now and s["video"]]


def event(d, now=None):
    """웹훅 하나를 반영한다. 반환: 재생 상태에 썼는지"""
    ev, m, p = d.get("event"), d.get("Metadata"), d.get("Player")
    if ev not in ("media.play", "media.resume", "media.pause", "media.stop") or not isinstance(m, dict):
        return False
    now = now or time.time()
    key = _text(p.get("uuid")) if isinstance(p, dict) else ""
    with _lock:
        if ev == "media.stop":
            return _sessions.pop(key, None) is not None
        ttl, dur = UNKNOWN_TTL, _num(m.get("duration"))
        if ev != "media.pause" and dur:
            ttl = max(0, dur - (_num(m.get("viewOffset")) or 0)) / 1000 + GRACE
        s = {"title": title_of(m), "state": "일시정지" if ev == "media.pause" else "재생 중", "until": now + ttl,
             "poster": poster_of(m), "video": m.get("type") != "track"}
        _sessions.pop(key, None)                   # 다시 넣어 가장 최근 것이 뒤로 가게
        _sessions[key] = s
        while len(_sessions) > MAX_SESSIONS:
            _sessions.pop(next(iter(_sessions)))
        _last.update(title=s["title"], ts=now)
    return True


def news_item(d):
    """library.new 웹훅에서 알릴 것만 추린다(파일 경로·계정은 넣지 않는다). 알리지 않을 것은 None"""
    m = d.get("Metadata")
    if d.get("event") != "library.new" or not isinstance(m, dict):
        return None
    lib = _text(m.get("librarySectionTitle"))
    low = lib.lower()
    if not any(s in low for s in NEWS_ONLY) or any(s in low for s in SKIP):
        return None
    ep = m.get("type") == "episode"
    return {"source": "shyni", "library": lib, "type": _text(m.get("type"), 20), "title": _text(m.get("title")),
            "show": _text(m.get("grandparentTitle")) if ep else "", "year": _num(m.get("year")),
            "season": _num(m.get("parentIndex")) if ep else None, "episode": _num(m.get("index")) if ep else None}


_news = deque(maxlen=3000)
_news_wake = threading.Event()
_news_thread = None


def news(d):
    """새 영상 소식을 보낼 줄에 세운다. 전송은 뒤에서 하므로 Shyni 를 기다리게 하지 않는다. 반환: 담았는지"""
    global _news_thread
    it = news_item(d) if NEWS_URL and NEWS_TOKEN else None
    if not it:
        return False
    with _lock:
        _news.append(it)
        if not (_news_thread and _news_thread.is_alive()):
            _news_thread = threading.Thread(target=_news_loop, name="shyninews", daemon=True)
            _news_thread.start()
    _news_wake.set()
    return True


def _send_news(it):
    """하나를 넘긴다. 반환: 끝났는지(False 면 다시 보낸다). 토큰·제목은 기록하지 않는다."""
    req = urllib.request.Request(NEWS_URL + "/api/plex", data=json.dumps(it).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Village-Token": NEWS_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=10):
            return True
    except urllib.error.HTTPError as e:
        print("[shyni] 새 영상 소식 전달 실패: HTTP %d" % e.code, file=sys.stderr)
        return e.code < 500
    except OSError as e:
        print("[shyni] 새 영상 소식 전달 실패: %s" % type(e).__name__, file=sys.stderr)
        return False


def _news_loop():
    while True:
        _news_wake.wait()
        _news_wake.clear()
        while _news:
            it = _news.popleft()
            try:
                ok = _send_news(it)
            except Exception as e:  # noqa: BLE001
                print("[shyni] 새 영상 소식 오류: %s" % type(e).__name__, file=sys.stderr)
                ok = True
            if not ok:
                if len(_news) < _news.maxlen:
                    _news.appendleft(it)
                time.sleep(NEWS_RETRY)


def _server(now):
    if now - _health["ts"] > HEALTH_SEC:
        ok, ver = False, _health["version"]
        try:
            with urllib.request.urlopen(URL + "/health/ready", timeout=3) as r:
                d = json.loads(r.read(20000))
            ok, ver = d.get("status") == "ready", _text(d.get("version"), 30)
        except (OSError, ValueError, AttributeError):
            pass
        _health.update(ts=now, ok=ok, version=ver)
    return _health["ok"], _health["version"]


# 로그인 세션 표에서 사람 수만 센다(YMP 가 쓰는 계정 연결은 뺀다). 비밀번호는 컨테이너 안에서만 읽어 쓴다.
_USERS_SH = """export PGPASSWORD="$(tr '\\0' '\\n' < /proc/1/environ | sed -n 's/^POSTGRES_PASSWORD=//p')"
exec psql -h 127.0.0.1 -U shyni -d shyni -tAc "select count(distinct user_id) from sessions
where last_active_at > now() - interval '%d min' and expires_at > now() and coalesce(app_name,'') <> 'YMPlayer'"
""" % ONLINE_MIN


def _online(now):
    if CONTAINER != "off" and now - _users["ts"] > USERS_SEC:
        n = 0
        try:
            r = subprocess.run(["docker", "exec", "-i", CONTAINER, "sh", "-s"], input=_USERS_SH, capture_output=True, text=True, timeout=5)
            n = int(r.stdout.strip() or 0) if r.returncode == 0 else 0
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        _users.update(ts=now, n=n)
    return _users["n"]


def _when(ts):
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


def _scan():
    try:
        with open(SCANLOG, "rb") as f:
            f.seek(max(0, os.path.getsize(SCANLOG) - 4096))
            lines = [x for x in f.read().decode("utf-8", "replace").splitlines() if x.strip()]
        return "%s (%s)" % (_text(lines[-1], 200), _when(os.path.getmtime(SCANLOG))) if lines else "기록 없음"
    except OSError:
        return "기록 없음"


def status(now=None):
    now = now or time.time()
    ok, ver = _server(now)
    with _lock:
        for k in [k for k, s in _sessions.items() if s["until"] < now]:
            del _sessions[k]
        # 재생 중인 것을 앞에, 그 안에서는 최근 것부터
        rows = sorted(reversed(list(_sessions.values())), key=lambda s: s["state"] != "재생 중")
        last = dict(_last)
    return {"users": _online(now), "playing": sum(s["state"] == "재생 중" for s in rows),
            "sessions": [{"title": s["title"], "state": s["state"]} for s in rows],
            "서버": "정상" if ok else "응답 없음", "버전": ver or "모름",
            "마지막 재생": "%s (%s)" % (last["title"], _when(last["ts"])) if last["ts"] else "없음",
            "마지막 스캔": _scan()}
