# -*- coding: utf-8 -*-
"""주민별 대응 문서(data/runbooks/<주민 이름>.md)를 읽는다. 문제가 생기면 담당 주민과 먼저 할 일을 바로 찾기 위한 것.

문서는 이 컴퓨터 안에만 둔다(주소·경로가 들어가므로 저장소에 올리지 않는다). 매번 새로 읽어 고치면 바로 반영된다.
쓰는 약속
  별명: YM_PLAYER, ym_player     감시 목록·컨테이너 이름이 주민 이름과 다를 때
  상관: media                   보고를 받고 지시를 내리는 주민(chain.py). 없으면 맨 위
  ## 먼저 할 일                   서비스가 멈췄다는 알림에 이 절의 앞부분이 붙는다
00_ 로 시작하는 파일은 주민이 아닌 공통 문서(비상 연락망)다.
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.getenv("PROXMOX_VILLAGE_DATA", "").strip() or os.path.join(HERE, "data")
DIR = os.path.join(DATA, "runbooks")


def safe(name):
    """주민 이름 → 파일 이름. 경로를 벗어나지 못하게 한다."""
    s = re.sub(r"[/\\\x00-\x1f\x7f]", "_", str(name or "")).strip()[:60]
    return "_" + s[1:] if s.startswith(".") else s


def text(name):
    s = safe(name)
    if not s:
        return ""
    try:
        with open(os.path.join(DIR, s + ".md"), encoding="utf-8") as f:
            return f.read(20000)
    except (OSError, UnicodeDecodeError):
        return ""


def names():
    try:
        return sorted(f[:-3] for f in os.listdir(DIR) if f.endswith(".md") and not f.startswith("00_"))
    except OSError:
        return []


def owner(service):
    """서비스 이름의 담당 주민. 없으면 ''."""
    want = str(service or "").strip().lower()
    if not want:
        return ""
    all_names = names()
    for n in all_names:
        if n.lower() == want:
            return n
    for n in all_names:
        for line in re.findall(r"^별명:(.*)$", text(n), re.M):
            if want in [x.strip().lower() for x in line.split(",")]:
                return n
    return ""


def boss(name):
    """상관의 이름. 문서 앞머리(첫 ## 전)의 '상관:' 줄에서 읽는다. 없으면 ''."""
    m = re.search(r"^상관:[ \t]*(\S.*?)[ \t]*$", re.split(r"^## ", text(name), maxsplit=1, flags=re.M)[0], re.M)
    return m.group(1) if m else ""


def section(name, title):
    m = re.search(r"^## %s[^\n]*\n(.*?)(?=^## |\Z)" % re.escape(title), text(name), re.M | re.S)
    return m.group(1).strip() if m else ""


def hint(service):
    """장애 알림에 붙일 담당 주민과 먼저 할 일(500자까지, 줄 단위)."""
    who = owner(service)
    if not who:
        return ""
    out, size = [], 0
    for line in section(who, "먼저 할 일").splitlines():
        size += len(line) + 1
        if size > 500:
            break
        out.append(line)
    return "\n".join(["담당: " + who] + (["먼저 할 일:"] + out if out else []))


def prompt(name):
    t = text(name)
    return "[대응 문서]\n" + t[:6000] if t else ""
