#!/usr/bin/python3
"""ipTIME 공유기(새 화면, 펌웨어 15.x)의 '원격 관리 포트'를 보고 켜고 끈다. Proxmox 호스트에서만 쓴다.

  iptime_remote.py status | on | off

village-work.py 가 문지기 창 [공유기] 탭의 요청을 받아 부른다(켜고 끄기는 승인번호 확인 뒤).
  * 공유기 아이디·암호는 이 호스트의 파일에만 있다(첫 줄 아이디, 둘째 줄 암호, 권한 600). 마을 서버로 보내지 않는다.
  * 로그인이 한 번 거절되면 그 파일을 고칠 때까지 다시 시도하지 않는다(3번 틀리면 공유기가 보안문자를 요구한다).
  * 원격 관리 말고 다른 설정은 읽지도 바꾸지도 않는다.
"""
import contextlib
import fcntl
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request

E = os.environ.get
URL = E("IPTIME_URL", "http://192.168.0.1").rstrip("/")
LOGIN = E("IPTIME_LOGIN_FILE", "/root/.config/iptime-login")
STATE = E("IPTIME_STATE", "/var/lib/village-work")
TIMEOUT = 4


class RouterError(Exception):
    """화면에 그대로 보여 줘도 되는 말만 담는다."""


def _call(opener, method, params=None):
    d = {"method": method}
    if params is not None:
        d["params"] = params
    req = urllib.request.Request(URL + "/cgi/service.cgi", data=json.dumps(d).encode("utf-8"),
                                 headers={"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"})
    try:
        with opener.open(req, timeout=TIMEOUT) as r:
            out = json.loads(r.read(262144).decode("utf-8", "replace"))
    except (OSError, ValueError):
        raise RouterError("공유기가 응답하지 않아요") from None
    if not isinstance(out, dict):
        raise RouterError("공유기가 모르는 답을 보냈어요")
    return out.get("result"), out.get("error")


def _credentials():
    try:
        st = os.stat(LOGIN)
        if st.st_mode & 0o077:
            raise RouterError("공유기 로그인 파일을 다른 사용자도 읽을 수 있어요. 권한을 600으로 바꿔 주세요")
        with open(LOGIN, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        raise RouterError("공유기 로그인 정보가 호스트에 없어요") from None
    if len(lines) < 2 or not lines[0] or not lines[1]:
        raise RouterError("공유기 로그인 정보가 비어 있어요")
    return lines[0], lines[1], str(st.st_mtime_ns)


@contextlib.contextmanager
def _session():
    """로그인한 공유기. 한 번에 하나만 쓰고, 끝나면 로그아웃한다."""
    with open(os.path.join(STATE, "iptime.lock"), "w") as lock:
        deadline = time.time() + 8
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > deadline:
                    raise RouterError("다른 요청을 처리하는 중이에요. 잠시 뒤에 다시 해 주세요") from None
                time.sleep(0.2)
        user, pw, stamp = _credentials()
        refused = os.path.join(STATE, "iptime.refused")
        with contextlib.suppress(OSError):
            with open(refused, encoding="utf-8") as f:
                if f.read().strip() == stamp:
                    raise RouterError("공유기가 로그인을 거절했어요. 호스트의 로그인 정보를 고쳐 주세요")
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                         urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        res, err = _call(op, "session/login", {"id": user, "pw": pw})
        if err or not res:
            with open(refused, "w", encoding="utf-8") as f:
                f.write(stamp)
            code = err.get("code") if isinstance(err, dict) else None
            raise RouterError(f"공유기가 로그인을 거절했어요(코드 {code}). 호스트의 로그인 정보를 고쳐 주세요")
        try:
            yield op
        finally:
            with contextlib.suppress(RouterError):
                _call(op, "session/logout")


def _read(op):
    c, err = _call(op, "http/config")
    if err or not isinstance(c, dict) or not isinstance(c.get("remotehttp_flag"), bool):
        raise RouterError("공유기의 원격 관리 설정을 읽지 못했어요")
    return c


def _view(c):
    http_on, https_on = c["remotehttp_flag"], c.get("remotehttps_flag") is True
    return {"ok": True, "on": http_on or https_on, "port": c.get("remotehttp_port"),
            "https": https_on, "https_port": c.get("remotehttps_port") if https_on else None}


def status():
    with _session() as op:
        return _view(_read(op))


def switch(on):
    """켜기: 정해져 있는 HTTP 원격 관리 포트를 연다. 끄기: HTTP·HTTPS 를 모두 닫는다. 바꾼 뒤 다시 읽어 확인한다."""
    with _session() as op:
        c = _read(op)
        want = []
        if c["remotehttp_flag"] != on:
            want.append({"remotehttp_flag": on, "remotehttp_port": c["remotehttp_port"], "commit": True})
        if not on and c.get("remotehttps_flag") is True:
            want.append({"remotehttps_flag": False, "remotehttps_port": c["remotehttps_port"], "commit": True})
        for p in want:
            _, err = _call(op, "http/config", p)
            if err:
                raise RouterError("공유기가 설정을 받아 주지 않았어요")
        for _ in range(4):                       # 웹 서버가 다시 뜨는 동안은 잠깐 끊길 수 있다
            with contextlib.suppress(RouterError):
                v = _view(_read(op))
                if v["on"] == on:
                    return {**v, "changed": bool(want)}
            time.sleep(1)
    raise RouterError("바꾼 뒤 확인하지 못했어요. 공유기 화면에서 직접 확인해 주세요")


if __name__ == "__main__":
    if sys.argv[1:] not in (["status"], ["on"], ["off"]):
        sys.exit("usage: iptime_remote.py status | on | off")
    try:
        print(json.dumps(status() if sys.argv[1] == "status" else switch(sys.argv[1] == "on"), ensure_ascii=False))
    except RouterError as e:
        sys.exit(f"iptime_remote: {e}")
