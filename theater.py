"""극장 — 지금 재생 중인 영상의 제목과 포스터를 모아 극장 스크린에 띄울 수 있게 한다.

재생 정보는 주민의 status 조회 결과(PLEX 세션, YM 플레이어 now_watching)와 샤이니 웹훅(shyni.py)에서 얻는다.
브라우저에는 제목과 포스터 번호만 준다. 그림은 GET /api/poster?id=<cid>&k=<번호> 로 이 서버가 대신 받아 준다
(Plex 토큰·원본 주소는 나가지 않고, 여기서 등록한 번호만 받을 수 있다).
성인 보관함(PROXMOX_VILLAGE_SHYNI_SKIP)은 제목을 "비공개 영상"으로 바꾸고 포스터를 싣지 않는다. 사용자 이름은 싣지 않는다.
"""
import hashlib
import ipaddress
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict

import shyni

SHOW_MAX = 6                  # 주민 하나가 띄우는 영상 수
REF_MAX, DATA_MAX = 60, 12    # 기억하는 포스터 주소 / 그림 수
BYTES_MAX = 6_000_000
RETRY = 60                    # 못 받은 포스터를 다시 받기까지 초
TIMEOUT = 8
VIDEO = ("movie", "episode", "clip")

_lock = threading.Lock()
_fetch_lock = threading.Lock()
_now = {}                     # cid -> [{"title", "poster"}]
_refs = OrderedDict()         # 번호 -> (주소, 헤더, 우리 서버인가)
_data = OrderedDict()         # 번호 -> (시각, 종류 또는 None, 그림)


def _register(url, headers=None, ours=False):
    key = hashlib.sha256(url.encode()).hexdigest()[:20]
    with _lock:
        _refs[key] = (url, dict(headers or {}), ours)
        _refs.move_to_end(key)
        while len(_refs) > REF_MAX:
            _refs.popitem(last=False)
    return key


def _item(title, key=None):
    return {"title": title, "poster": key} if key else {"title": title}


def _plex(http, data):
    """Plex /status/sessions. 멈춰 둔 것과 음악은 뺀다"""
    base = urllib.parse.urlsplit(str(http.get("url") or ""))
    out = []
    for m in (data.get("MediaContainer") or {}).get("Metadata") or []:
        if not isinstance(m, dict) or m.get("type") not in VIDEO or (m.get("Player") or {}).get("state") == "paused":
            continue
        thumb, key = shyni.poster_of(m), None
        if thumb.startswith("/") and not thumb.startswith("//"):
            q = {"width": 400, "height": 600, "minSize": 1, "upscale": 0, "url": thumb}
            token = urllib.parse.parse_qs(base.query).get("X-Plex-Token")
            if token:
                q["X-Plex-Token"] = token[0]
            headers = {k: v for k, v in (http.get("headers") or {}).items() if str(k).lower() != "accept"}
            key = _register(f"{base.scheme}://{base.netloc}/photo/:/transcode?" + urllib.parse.urlencode(q), headers, True)
        out.append(_item(shyni.title_of(m), key))
    return out


def _collect(st, text):
    http, mcp = st.get("http"), st.get("mcp")
    if isinstance(http, dict) and urllib.parse.urlsplit(str(http.get("url") or "")).path == "/api/shyni":
        return [_item(s["title"], _register(s["poster"]) if s.get("poster") else None) for s in shyni.playing()]
    data = json.loads(text)
    if not isinstance(data, dict):
        return []
    if isinstance(http, dict) and "MediaContainer" in data:
        return _plex(http, data)
    if isinstance(mcp, dict) and mcp.get("tool") == "now_watching":
        # plex·shyni 는 그 주민이 포스터와 함께 띄우므로 뺀다. 책·팟캐스트는 영상이 아니다.
        return [_item(re.sub(r"\s+", " ", str(s.get("title") or "제목 없음"))[:120]) for s in data.get("sessions") or []
                if isinstance(s, dict) and s.get("kind") in ("telegram", "live")]
    return []


def update(cid, st, text):
    """주민의 상태를 새로 받을 때마다 부른다. 형식이 예상과 달라도 조용히 비운다"""
    try:
        items = _collect(st, text)[:SHOW_MAX] if text is not None else []
    except (ValueError, TypeError, AttributeError, KeyError):
        items = []
    with _lock:
        if items:
            _now[cid] = items
        else:
            _now.pop(cid, None)


def showing(cid):
    with _lock:
        return list(_now.get(cid) or [])


def _public_host(url):
    """바깥 포스터 주소가 집 안(사설·루프백)을 가리키면 받지 않는다"""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        return False
    try:
        found = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80), type=socket.SOCK_STREAM)
        return bool(found) and all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found)
    except (OSError, ValueError):
        return False


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if getattr(req, "ours", False) or not _public_host(newurl):     # 토큰이 든 요청은 옮겨 가지 않는다
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Redirect)


def image_type(b):
    """그림의 앞부분으로 종류를 정한다(보낸 쪽의 Content-Type 은 믿지 않는다). 그림이 아니면 None"""
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def _download(url, headers, ours):
    # 원본(수 MB) 대신 작은 그림
    url = re.sub(r"^(https?://image\.tmdb\.org/t/p/)original/", r"\1w500/", url)
    if not ours and not _public_host(url):
        return None, b""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **headers})
    req.ours = ours
    try:
        with _opener.open(req, timeout=TIMEOUT) as r:
            body = r.read(BYTES_MAX + 1)
    except (OSError, ValueError):
        return None, b""
    kind = image_type(body) if len(body) <= BYTES_MAX else None
    return (kind, body) if kind else (None, b"")


def poster(key):
    """(종류, 그림) 또는 (None, b"")"""
    key = str(key or "")
    with _fetch_lock:                    # 같은 그림을 한꺼번에 여러 번 받지 않게
        with _lock:
            ref, got = _refs.get(key), _data.get(key)
        if got and (got[1] or time.time() - got[0] < RETRY):
            return got[1], got[2]
        if not ref:
            return None, b""
        kind, body = _download(*ref)
        with _lock:
            _data[key] = (time.time(), kind, body)
            _data.move_to_end(key)
            while len(_data) > DATA_MAX:
                _data.popitem(last=False)
        return kind, body


def peer_poster(url, cid, key):
    """이웃 마을 주민의 포스터를 넘겨받는다"""
    q = urllib.parse.urlencode({"id": cid, "k": key})
    return _download(url.rstrip("/") + "/api/poster?" + q, {}, True)
