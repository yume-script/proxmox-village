# -*- coding: utf-8 -*-
"""로그인 — 계정과 세션(YMP·BOA 의 auth.py 와 같은 방식). PROXMOX_VILLAGE_LOGIN=1 일 때만 켜진다.

- 계정: DATA_DIR/users.json. 비밀번호는 PBKDF2-SHA256(20만 번) 해시로만 저장한다.
- 세션: 서명 쿠키 하나 = 아이디|만료|pw_ver + HMAC-SHA256(secret.key). 비밀번호를 바꾸면 기존 로그인은 모두 끊긴다.
- 첫 계정: 마을은 인터넷에 공개되므로 1회용 설치 코드(setup.code)를 아는 사람만 만들 수 있다.
- 실패가 주소마다 10분에 10번이면 잠시 막는다.

서버에서:  python3 auth.py code            설치 코드 보기(계정이 없을 때)
           python3 auth.py passwd <아이디>  비밀번호 바꾸기(새 비밀번호는 화면에 안 보이게 묻는다)
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

ENABLED = os.getenv("PROXMOX_VILLAGE_LOGIN", "").strip() == "1"
DATA_DIR = os.getenv("PROXMOX_VILLAGE_DATA", "").strip() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
COOKIE = "village_session"
SESSION_SEC = 12 * 3600
REMEMBER_SEC = 30 * 86400
ITERATIONS = 200_000
FAIL_WINDOW_SEC, FAIL_LIMIT, FAIL_KEYS_MAX = 600, 10, 5000
USERNAME_RE = re.compile(r"[A-Za-z0-9_.@가-힣-]{2,32}")

_lock = threading.RLock()
_fails = {}
_key = None


class AuthError(Exception):
    """화면에 그대로 보여 줄 수 있는 오류."""


def _path(name):
    return os.path.join(DATA_DIR, name)


def _read(name):
    try:
        with open(_path(name), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return b""


def _write(name, data):
    os.makedirs(DATA_DIR, mode=0o700, exist_ok=True)
    tmp = _path(name) + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _path(name))


def _secret():
    global _key
    with _lock:
        if not _key:
            _key = _read("secret.key")
            if len(_key) < 32:
                _key = secrets.token_bytes(32)
                _write("secret.key", _key)
        return _key


def _users():
    """파일이 없으면 빈 목록. 깨졌으면 예외 — '계정 없음'으로 보고 새로 만들게 두지 않는다."""
    raw = _read("users.json")
    return json.loads(raw.decode("utf-8")) if raw else []


def _save(users):
    _write("users.json", json.dumps(users, ensure_ascii=False, indent=2).encode("utf-8"))


def _find(username):
    name = str(username or "").strip().lower()
    return next((u for u in _users() if u["username"].lower() == name), None)


def needs_setup():
    return not _users()


def setup_code():
    with _lock:
        code = _read("setup.code").decode("ascii", "replace").strip()
        if not code:
            code = "-".join("".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(4)) for _ in range(3))
            _write("setup.code", code.encode("ascii"))
        return code


def _hash(password, salt, iterations=ITERATIONS):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8", "surrogatepass"), salt, iterations).hex()


def _secret_fields(password):
    if not isinstance(password, str) or not 8 <= len(password) <= 200:
        raise AuthError("비밀번호는 8자 이상이어야 합니다.")
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "hash": _hash(password, salt), "iterations": ITERATIONS, "pw_ver": secrets.token_hex(4)}


def create_first(username, password, code):
    """첫 계정 만들기. 계정이 하나도 없고 설치 코드가 맞을 때만."""
    username = str(username or "").strip()
    with _lock:
        if not needs_setup():
            raise AuthError("이미 계정이 있습니다.")
        if not hmac.compare_digest(str(code or "").strip().upper().encode("utf-8"), setup_code().encode("utf-8")):
            raise PermissionError
        if not USERNAME_RE.fullmatch(username):
            raise AuthError("아이디는 2~32자의 영문·숫자·한글과 _ . @ - 만 쓸 수 있습니다.")
        user = {"username": username, **_secret_fields(password), "created": int(time.time())}
        _save([user])
        try:
            os.remove(_path("setup.code"))
        except OSError:
            pass
        return user


def set_password(username, password):
    fields = _secret_fields(password)
    with _lock:
        users = _users()
        user = next((u for u in users if u["username"].lower() == str(username).lower()), None)
        if not user:
            raise AuthError("없는 아이디입니다.")
        user.update(fields)
        _save(users)


def verify(username, password):
    password = password if isinstance(password, str) else ""
    user = _find(username)
    if not user:
        _hash(password[:200], b"\0" * 16)      # 없는 아이디도 같은 시간이 걸리게
        return None
    got = _hash(password[:200], bytes.fromhex(user["salt"]), int(user["iterations"]))
    return user if hmac.compare_digest(got, user["hash"]) else None


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(t):
    return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))


def make_token(user, remember=False):
    body = f"{user['username']}|{int(time.time()) + (REMEMBER_SEC if remember else SESSION_SEC)}|{user['pw_ver']}".encode("utf-8")
    return f"{_b64(body)}.{_b64(hmac.new(_secret(), body, hashlib.sha256).digest())}"


def user_from_cookie(header):
    """Cookie 헤더 -> 사용자(올바르고 만료 안 됐고 비밀번호가 안 바뀐 쿠키) 또는 None."""
    for part in str(header or "").split(";"):
        k, _, token = part.strip().partition("=")
        if k != COOKIE:
            continue
        try:
            body, sig = (_unb64(x) for x in token.split(".", 1))
            if not hmac.compare_digest(hmac.new(_secret(), body, hashlib.sha256).digest(), sig):
                continue
            name, expires, pw_ver = body.decode("utf-8").split("|")
            user = _find(name) if int(expires) > time.time() else None
        except ValueError:
            continue
        if user and hmac.compare_digest(user["pw_ver"], pw_ver):
            return user
    return None


def throttled(key):
    now = time.time()
    with _lock:
        _fails[key] = [t for t in _fails.get(key, []) if now - t < FAIL_WINDOW_SEC]
        if not _fails[key]:
            del _fails[key]
            return False
        return len(_fails[key]) >= FAIL_LIMIT


def record_failure(key):
    now = time.time()
    with _lock:
        _fails[key] = (_fails.get(key, []) + [now])[-FAIL_LIMIT:]
        if len(_fails) > FAIL_KEYS_MAX:
            for k in sorted(_fails, key=lambda k: _fails[k][-1])[:len(_fails) - FAIL_KEYS_MAX]:
                del _fails[k]


def clear_failures(key):
    with _lock:
        _fails.pop(key, None)


if __name__ == "__main__":
    import getpass
    import sys
    if sys.argv[1:] == ["code"]:
        print(setup_code() if needs_setup() else "이미 계정이 있습니다.")
    elif len(sys.argv) == 3 and sys.argv[1] == "passwd":
        pw = getpass.getpass("새 비밀번호: ")
        if pw != getpass.getpass("한 번 더: "):
            sys.exit("두 비밀번호가 다릅니다.")
        try:
            set_password(sys.argv[2], pw)
        except AuthError as e:
            sys.exit(str(e))
        print("바꿨습니다. 기존 로그인은 모두 끊깁니다.")
    else:
        sys.exit(__doc__)
