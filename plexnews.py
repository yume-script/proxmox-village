"""PLEX·샤이니 새 영상 소식 — 영상마다 하나씩 오는 '새로 추가됨'을 출처별로 모아 비서에게 한 번에 보고한다.

Tautulli(새로 추가됨 알림) → POST /api/plex → 여기서 모음 → Tautulli 주민이 비서에게 걸어가 보고(kind=gas_report)
Shyni(library.new 웹훅) → 그 서버의 마을 shyni.py 가 추려 넘김(source=shyni) → 위와 같음, 샤이니 주민이 보고
한꺼번에 수백 편이 올라와도 보고는 한 번: 소식이 QUIET 초 동안 없거나, 처음 소식 뒤 MAX_WAIT 초가 지나면 묶어 보낸다.
대화 창은 디스코드로도 중계되므로 SKIP 에 적은 말이 든 보관함(기본: 🔞, 성인)은 아예 받지 않는다.

  PROXMOX_VILLAGE_PLEX_NAME      보고하는 주민 이름 (기본 Tautulli)
  PROXMOX_VILLAGE_SHYNI_NAME     샤이니 소식을 보고하는 주민 이름 (기본 샤이니)
  PROXMOX_VILLAGE_PLEX_SKIP      빼는 보관함 이름의 일부, 쉼표로 (기본 "🔞,성인")
  PROXMOX_VILLAGE_PLEX_MUTE      1 이면 PLEX 새 영상은 보고하지 않는다(샤이니가 같은 영상을 알릴 때). 샤이니 소식은 그대로
  PROXMOX_VILLAGE_PLEX_QUIET     조용해진 뒤 기다리는 초 (기본 180)
  PROXMOX_VILLAGE_PLEX_MAX_WAIT  처음 소식 뒤 가장 오래 기다리는 초 (기본 900)
"""
import json
import os
import re
import sys
import threading
import time


def _int(key, default):
    try:
        return int(os.getenv(key, "").strip() or default)
    except ValueError:
        return default


NAME = os.getenv("PROXMOX_VILLAGE_PLEX_NAME", "").strip() or "Tautulli"
QUIET = _int("PROXMOX_VILLAGE_PLEX_QUIET", 180)
MAX_WAIT = _int("PROXMOX_VILLAGE_PLEX_MAX_WAIT", 900)
SKIP = [s.strip().lower() for s in os.getenv("PROXMOX_VILLAGE_PLEX_SKIP", "🔞,성인").split(",") if s.strip()]
PATH = os.getenv("PROXMOX_VILLAGE_PLEX_FILE", "") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "plexnews.json")
SHYNI_NAME = os.getenv("PROXMOX_VILLAGE_SHYNI_NAME", "").strip() or "샤이니"
SHYNI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shyninews.json")
MAX_ITEMS = 3000
MUTE = os.getenv("PROXMOX_VILLAGE_PLEX_MUTE", "").strip() == "1"
NAMES_PER_LIB = 4
TEXT_MAX = 900

_thread = None


def _text(v, n):
    return re.sub(r"[\x00-\x1f\x7f\s]+", " ", str(v if v is not None else "")).strip()[:n]


def _num(v):
    s = _text(v, 8)
    return int(s) if s.isdecimal() else None


def clean(d):
    """받은 소식을 정리한다. 빼는 보관함이거나 쓸 수 없으면 None"""
    lib = _text(d.get("library"), 40)
    title, show = _text(d.get("title"), 120), _text(d.get("show"), 120)
    if not lib or any(s in lib.lower() for s in SKIP) or not (title or show):   # 보관함을 모르면 거를 수 없어 받지 않는다
        return None
    year = _text(d.get("year"), 4)
    return {"library": lib, "type": _text(d.get("type"), 20).lower(), "title": title, "show": show,
            "season": _num(d.get("season")), "episode": _num(d.get("episode")),
            "year": year if re.fullmatch(r"\d{4}", year) else ""}


class News:
    """한 출처(PLEX·샤이니)의 소식을 모으는 통"""

    def __init__(self, name, label, path):
        self.name, self.label, self.path = name, label, path
        self._lock = threading.Lock()
        self._buf = None      # {"items": [...], "more": 넘친 수, "first": 처음 시각, "last": 마지막 시각}

    @staticmethod
    def _empty():
        return {"items": [], "more": 0, "first": 0, "last": 0}

    def _load(self):
        """모으던 것을 파일에서 이어받는다(다시 켜져도 잃지 않게). _lock 안에서 부른다."""
        if self._buf is None:
            self._buf = self._empty()
            try:
                with open(self.path, encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict) and isinstance(d.get("items"), list):
                    self._buf.update({k: d.get(k) or self._buf[k] for k in self._buf})
            except (OSError, ValueError):
                pass
        return self._buf

    def _save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._buf, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def add(self, d, now=None):
        """소식 하나를 모은다. 반환: 새로 담았는지"""
        it = clean(d)
        if not it:
            return False
        now = now or time.time()
        with self._lock:
            b = self._load()
            if it in b["items"]:
                return False
            if len(b["items"]) < MAX_ITEMS:
                b["items"].append(it)
            else:
                b["more"] += 1
            b["first"], b["last"] = b["first"] or now, now
            self._save()
        return True

    def take(self, now=None):
        """보고할 때가 됐으면 모은 것을 비우고 문장으로, 아니면 None"""
        now = now or time.time()
        with self._lock:
            b = self._load()
            if not b["items"] or (now - b["last"] < QUIET and now - b["first"] < MAX_WAIT):
                return None
            self._buf = self._empty()
            self._save()
        return message(b["items"], b["more"], self.label)


SOURCES = {"plex": News(NAME, "PLEX", PATH), "shyni": News(SHYNI_NAME, "샤이니", SHYNI_PATH)}


def add(d, now=None):
    """소식 하나를 출처에 맞는 통에 담는다(Tautulli 소식에는 source 가 없다)"""
    if MUTE and d.get("source") != "shyni":
        return False
    return SOURCES["shyni" if d.get("source") == "shyni" else "plex"].add(d, now)


def _runs(nums):
    """[3, 4, 5, 9] -> '3~5, 9화' (구간이 많으면 앞의 셋만)"""
    runs = []
    for n in sorted(set(nums)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    text = ["%d" % a if a == b else "%d~%d" % (a, b) for a, b in runs]
    return ", ".join(text) + "화" if len(text) <= 4 else ", ".join(text[:3]) + "화 외"


def _shows(items):
    """회차를 작품·시즌별로 묶은 이름들"""
    groups, seasons = {}, {}
    for it in items:
        name = it["show"] or it["title"]
        groups.setdefault((name, it["season"]), []).append(it["episode"])
        seasons.setdefault(name, set()).add(it["season"])
    out = []
    for (name, season), eps in groups.items():
        if season is not None and (season > 1 or len(seasons[name]) > 1):
            name += " 시즌%d" % season if season else " 스페셜"
        nums = [e for e in eps if e is not None]
        out.append("%s %s" % (name, _runs(nums) if nums else "새 회차 %d개" % len(eps)))
    return out


def message(items, more=0, label="PLEX"):
    libs = {}
    for it in items:
        libs.setdefault(it["library"], []).append(it)
    lines = ["{}에 새 영상 {:,}개가 올라왔어요!".format(label, len(items) + more)]
    for lib, its in libs.items():
        eps = [i for i in its if i["show"] or i["type"] in ("episode", "season", "show")]
        names = _shows(eps) + [i["title"] + (" (%s)" % i["year"] if i["year"] else "") for i in its if i not in eps]
        rest = len(names) - NAMES_PER_LIB
        lines.append("%s: %s%s" % (lib, ", ".join(names[:NAMES_PER_LIB]),
                                   " 외 %d%s" % (rest, "작품" if eps else "편") if rest > 0 else ""))
    out = lines[0]
    for n, line in enumerate(lines[1:], 1):
        if len(out) + len(line) + 3 > TEXT_MAX:
            return out + "\n…"
        out += "\n" + line
    return out


def start(add_event, chair="비서"):
    """15초마다 살펴 보고할 때가 되면 비서에게 보고한다"""
    global _thread
    if _thread and _thread.is_alive():
        return

    def loop():
        while True:
            for src in SOURCES.values():
                try:
                    say = src.take()
                    if say:
                        add_event({"from": src.name, "to": chair, "kind": "gas_report", "icon": "🎬", "say": say,
                                   "reply": "새 영상 소식 고마워요, 잘 적어 둘게요!", "long": True})
                except Exception as e:  # noqa: BLE001
                    print(f"[plexnews] {type(e).__name__}: {e}", file=sys.stderr)
            time.sleep(15)
    _thread = threading.Thread(target=loop, name="plexnews", daemon=True)
    _thread.start()
