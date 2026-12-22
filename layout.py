# -*- coding: utf-8 -*-
"""주민 위치 및 번호 슬롯 서버 동기화 모듈 (파이썬 표준 라이브러리)."""
import copy
import json
import math
import os
import threading
import time

LAYOUT_PATH = os.getenv("PROXMOX_VILLAGE_LAYOUT", "").strip() or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "layout.json"
)

_lock = threading.Lock()
_state = {
    "seeded": False,
    "pos": {},
    "outside": {},
    "slots": {},  # vk -> {"n": int, "seen": float}
}


def _save_locked():
    """상태를 tmp 파일에 쓰고 원자적으로 교체한다."""
    tmp = LAYOUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_state, f, ensure_ascii=False)
    os.replace(tmp, LAYOUT_PATH)


def _load():
    """시작 시 layout.json을 읽고, 깨졌으면 .bad로 옮긴 뒤 빈 상태로 시작."""
    global _state
    if not os.path.isfile(LAYOUT_PATH):
        return
    try:
        with open(LAYOUT_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("루트 형식이 dict가 아님")
        _state["seeded"] = bool(data.get("seeded"))
        _state["pos"] = {k: v for k, v in (data.get("pos") or {}).items() if isinstance(v, dict)}
        _state["outside"] = {k: v for k, v in (data.get("outside") or {}).items() if isinstance(v, dict)}
        slots = {}
        for k, v in (data.get("slots") or {}).items():
            if isinstance(v, dict) and "n" in v:
                slots[k] = {"n": int(v["n"]), "seen": float(v.get("seen", 0.0))}
        _state["slots"] = slots
    except (OSError, ValueError, TypeError, AttributeError):
        try:
            os.replace(LAYOUT_PATH, LAYOUT_PATH + ".bad")
        except OSError:
            pass
        _state = {"seeded": False, "pos": {}, "outside": {}, "slots": {}}


_load()


def assign_slots(apps, show_no_char=False):
    """주민 앱 목록에 고유 번호(슬롯)를 부여한다. 기존 번호는 유지되고 새 번호는 비어 있는 최소 정수."""
    now = time.time()
    with _lock:
        save_needed = False
        candidates = []
        seen_vks = set()
        for a in (apps or []):
            if not isinstance(a, dict):
                continue
            if not a.get("char") and not show_no_char:
                continue
            name = a.get("name")
            if not name:
                continue
            host = a.get("host") or ""
            vk = f"app||{host}||{name}"
            if vk in seen_vks:
                continue
            seen_vks.add(vk)

            if vk in _state["slots"]:
                entry = _state["slots"][vk]
                if now - entry.get("seen", 0.0) >= 86400:  # 하루 이상 묵은 경우에만 파일 저장 트리거
                    save_needed = True
                entry["seen"] = now  # 메모리는 매번 갱신
            else:
                is_out = bool(a.get("home") == "outside" or a.get("patrol"))
                candidates.append((is_out, vk))

        if candidates:
            # 새 번호를 줄 때만 30일 이상 미확인 vk 제거
            cutoff = now - 30 * 86400
            expired = [vk for vk, entry in _state["slots"].items() if entry.get("seen", 0.0) < cutoff]
            for vk in expired:
                del _state["slots"][vk]

            # 외곽/순찰은 뒤로, 그 다음 vk 알파벳순 정렬
            candidates.sort(key=lambda item: (1 if item[0] else 0, item[1]))

            used_numbers = {entry["n"] for entry in _state["slots"].values()}
            for _, vk in candidates:
                n = 0
                while n in used_numbers:
                    n += 1
                used_numbers.add(n)
                _state["slots"][vk] = {"n": n, "seen": now}
            save_needed = True

        if save_needed:
            try:
                _save_locked()
            except OSError:
                pass


def snapshot():
    """현재 레이아웃 스냅샷 복사본 반환."""
    with _lock:
        return {
            "ok": True,
            "seeded": bool(_state["seeded"]),
            "pos": copy.deepcopy(_state["pos"]),
            "outside": copy.deepcopy(_state["outside"]),
            "slots": {vk: info["n"] for vk, info in _state["slots"].items()},
        }


def _valid_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0 <= x <= 20000


def update(d):
    """pos/outside 부분 갱신 및 seed 설정. 실패 시 (False, 이유), 성공 시 (True, "")."""
    global _state
    if not isinstance(d, dict):
        return False, "요청 데이터가 dict가 아닙니다"

    with _lock:
        # seed가 참이고 이미 seeded 상태면 변경 없이 성공
        if d.get("seed") and _state["seeded"]:
            return True, ""

        clean_pos = {}
        if "pos" in d:
            pos_in = d["pos"]
            if not isinstance(pos_in, dict):
                return False, "pos는 dict여야 합니다"
            for vk, val in pos_in.items():
                if not isinstance(vk, str) or not (1 <= len(vk) <= 200):
                    return False, "유효하지 않은 vk"
                if val is None:
                    clean_pos[vk] = None
                elif isinstance(val, dict):
                    wx, wy = val.get("wx"), val.get("wy")
                    if not _valid_num(wx) or not _valid_num(wy):
                        return False, "유효하지 않은 좌표"
                    item = {"wx": wx, "wy": wy}
                    if val.get("out") is True:
                        item["out"] = True
                    clean_pos[vk] = item
                else:
                    return False, "pos 항목은 dict 또는 null이어야 합니다"

        clean_outside = {}
        if "outside" in d:
            out_in = d["outside"]
            if not isinstance(out_in, dict):
                return False, "outside는 dict여야 합니다"
            for vk, val in out_in.items():
                if not isinstance(vk, str) or not (1 <= len(vk) <= 200):
                    return False, "유효하지 않은 vk"
                if val is None:
                    clean_outside[vk] = None
                elif isinstance(val, dict):
                    wx, wy = val.get("wx"), val.get("wy")
                    if not _valid_num(wx) or not _valid_num(wy):
                        return False, "유효하지 않은 좌표"
                    clean_outside[vk] = {"wx": wx, "wy": wy}
                else:
                    return False, "outside 항목은 dict 또는 null이어야 합니다"

        # 수량 검증 (최대 300개)
        new_pos = dict(_state["pos"])
        for vk, val in clean_pos.items():
            if val is None:
                new_pos.pop(vk, None)
            else:
                new_pos[vk] = val
        if len(new_pos) > 300:
            return False, "pos 항목 초과 (최대 300개)"

        new_outside = dict(_state["outside"])
        for vk, val in clean_outside.items():
            if val is None:
                new_outside.pop(vk, None)
            else:
                new_outside[vk] = val
        if len(new_outside) > 300:
            return False, "outside 항목 초과 (최대 300개)"

        # 적용 및 저장
        old_state = copy.deepcopy(_state)
        _state["pos"] = new_pos
        _state["outside"] = new_outside
        _state["seeded"] = True

        try:
            _save_locked()
        except OSError:
            _state = old_state
            return False, "저장 실패"

        return True, ""
