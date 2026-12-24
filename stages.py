"""서버 부하 숫자로 경보 단계(0~5)를 정하는 규칙 엔진 (LLM 없이).

- parse_probe(): 호스트 `village-ctl.sh probe` 출력 → CPU%·남은 메모리%·스왑·PSI.
- Ladder.update(): 1분마다 숫자를 넣으면 단계를 정한다. 올릴 땐 바로(여러 칸도), 내릴 땐 아래 단계 조건이
  DOWN_MIN 분 이어질 때마다 한 칸씩. 5단계(메모리 비상)는 메모리가 MEMOK% 이상으로 DOWN_MIN 분 회복돼야 4로.
- 영상을 보는 중이면(probe 의 playing, CT105 village-playback 이 잰다) 바로 3단계로 배경 작업을 늦추고, 재생 서비스가
  CPU 를 기다리면 4단계. 아무도 안 보면 CPU 가 꽉 차도 1단계까지만(배경 작업이 남는 힘을 다 쓴다).
  재생 여부를 모르면 CPU·압력 숫자로만 정하는 예전 규칙을 쓴다. 메모리 비상은 언제나 5단계.
- 문턱은 PROXMOX_VILLAGE_STAGE_* 환경 변수로 바꾼다 (README '자율 운영' 절).
"""
from __future__ import annotations
import os
import re

def _f(key: str, default: float) -> float:
    try:
        return float(os.environ.get(key, "").strip() or default)
    except ValueError:
        return float(default)

CPU1 = _f("PROXMOX_VILLAGE_STAGE_CPU1", 60)
CPU2 = _f("PROXMOX_VILLAGE_STAGE_CPU2", 75)
CPU3 = _f("PROXMOX_VILLAGE_STAGE_CPU3", 85)
CPU4 = _f("PROXMOX_VILLAGE_STAGE_CPU4", 95)
PSI1 = _f("PROXMOX_VILLAGE_STAGE_PSI1", 10)
PSI2 = _f("PROXMOX_VILLAGE_STAGE_PSI2", 20)
PSI3 = _f("PROXMOX_VILLAGE_STAGE_PSI3", 30)
PSI4 = _f("PROXMOX_VILLAGE_STAGE_PSI4", 50)
# IO 압력은 rclone 마운트(네트워크 대기)도 섞여 평소 30% 안팎이라 문턱을 따로, 높게 둔다.
IO1 = _f("PROXMOX_VILLAGE_STAGE_IO1", 30)
IO2 = _f("PROXMOX_VILLAGE_STAGE_IO2", 60)
# 보는 중일 때: 재생 서비스(Plex·YM 플레이어)가 CPU 를 기다린 비율이 이만큼이면 4단계
PLAY4 = _f("PROXMOX_VILLAGE_STAGE_PLAY4", 20)
MEM5 = _f("PROXMOX_VILLAGE_STAGE_MEM5", 10)
MEMOK = _f("PROXMOX_VILLAGE_STAGE_MEMOK", 20)
MEMFULL5 = _f("PROXMOX_VILLAGE_STAGE_MEMFULL5", 5)
SWAP5 = _f("PROXMOX_VILLAGE_STAGE_SWAP5", 4096)
# 스왑에는 예전에 밀려난 내용이 그대로 남는다. 많이 쓰였어도 남은 메모리가 이만큼 있고 압력이 없으면 비상이 아니다.
SWAPMEM = _f("PROXMOX_VILLAGE_STAGE_SWAPMEM", 25)
SWAPFULL = _f("PROXMOX_VILLAGE_STAGE_SWAPFULL", 1)
DOWN_MIN = _f("PROXMOX_VILLAGE_STAGE_DOWN_MIN", 10)
STUCK_MIN = _f("PROXMOX_VILLAGE_STAGE_STUCK_MIN", 15)

def parse_probe(text: str) -> dict | None:
    """호스트 probe 출력을 파싱하여 메트릭을 반환한다."""
    lines = text.splitlines()
    cpu_lines = [l for l in lines if l.startswith("cpu ")]
    if len(cpu_lines) < 2: return None
    
    def get_cpu_data(line):
        parts = [int(x) for x in line.split()[1:]]
        total = sum(parts)
        idle = parts[3] + parts[4]
        return total, idle

    t1, i1 = get_cpu_data(cpu_lines[0])
    t2, i2 = get_cpu_data(cpu_lines[1])
    dt, di = t2 - t1, i2 - i1
    if dt <= 0: return None
    cpu_pct = round(100 * (1 - di / dt), 1)

    mem_total = next((int(l.split()[1]) for l in lines if "MemTotal:" in l), None)
    mem_avail = next((int(l.split()[1]) for l in lines if "MemAvailable:" in l), None)
    swap_total = next((int(l.split()[1]) for l in lines if "SwapTotal:" in l), None)
    swap_free = next((int(l.split()[1]) for l in lines if "SwapFree:" in l), None)
    
    mem_avail_pct = round(mem_avail / mem_total * 100, 1) if mem_total and mem_avail is not None else None
    swap_used_mb = (swap_total - swap_free) // 1024 if swap_total is not None and swap_free is not None else None

    def get_psi(key):
        m = re.search(rf"^{re.escape(key)} \w+ [^\n]*?avg60=([\d.]+)", text, re.M)
        return float(m.group(1)) if m else 0.0

    playing = re.search(r"^playing (\d+)$", text, re.M)
    return {
        "playing": int(playing.group(1)) if playing else None,      # None = 모름
        "psi_play": max([float(x) for x in re.findall(r"^play_\S+ some [^\n]*?avg60=([\d.]+)", text, re.M)] or [0.0]),
        "cpu": cpu_pct,
        "mem_avail_pct": mem_avail_pct,
        "swap_used_mb": swap_used_mb,
        "psi_cpu": get_psi("psi_cpu"),
        "psi_io": get_psi("psi_io"),
        "mem_full": get_psi("psi_memory_full"),
    }

def mem_emergency(m: dict) -> bool:
    """메모리 비상(5단계)인가: 남은 메모리가 바닥이거나, 압력이 높거나, 스왑이 많으면서 실제로 모자랄 때."""
    avail, full = m["mem_avail_pct"], m["mem_full"]
    if (avail is not None and avail < MEM5) or full >= MEMFULL5:
        return True
    return (m["swap_used_mb"] or 0) >= SWAP5 and (avail is None or avail < SWAPMEM or full >= SWAPFULL)

class Ladder:
    def __init__(self):
        self.stage = 0
        self.stage_since = 0.0
        self.below_since = None
        self.samples = []

    def avg(self, now: float, minutes: int) -> float:
        limit = now - minutes * 60
        relevant = [s[1] for s in self.samples if s[0] >= limit]
        return sum(relevant) / len(relevant) if relevant else 0.0

    def want(self, m: dict, now: float) -> tuple[int, str]:
        # IO 압력은 IO 를 쓰는 일(검사·업로드, 1~2단계)만 멈추게 한다. CPU 를 조이는 3~4단계는 CPU 숫자로만.
        pc = m["psi_cpu"]
        io = m["psi_io"]
        c3, c5 = self.avg(now, 3), self.avg(now, 5)
        
        if mem_emergency(m):
            return 5, (f"메모리 비상 - 남은 메모리 {m['mem_avail_pct']}% · 메모리 압력 {m['mem_full']}% · "
                       f"스왑 {m['swap_used_mb'] or 0}MB")
        why = f"CPU 3분 {c3:.0f}% · 5분 {c5:.0f}% · CPU 압력 {pc:.0f}% · IO 압력 {m['psi_io']:.0f}%"
        playing = m.get("playing")
        if playing:
            why = f"영상 재생 중 {playing}개 · 재생 쪽 CPU 대기 {m.get('psi_play', 0):.0f}% · " + why
            return (4 if m.get("psi_play", 0) >= PLAY4 else 3), why
        if playing == 0:        # 보는 사람이 없으면 바쁜 것은 정상이다
            return (1 if c5 >= CPU3 or pc >= PSI3 else 0), "보는 사람 없음 · " + why
        if c5 >= CPU4 or pc >= PSI4: return 4, why
        if c5 >= CPU3 or pc >= PSI3:
            if self.stage == 3 and now - self.stage_since >= STUCK_MIN * 60:
                return 4, f"3단계로 {STUCK_MIN:.0f}분이 지나도 안 내려감 ({why})"
            return 3, why
        if c3 >= CPU2 or pc >= PSI2 or io >= IO2: return 2, why
        if c3 >= CPU1 or pc >= PSI1 or io >= IO1: return 1, why
        return 0, why

    def update(self, m: dict, now: float) -> dict:
        self.samples = [(t, c) for t, c in self.samples if t >= now - 600] + [(now, m["cpu"])]
        w, why = self.want(m, now)
        prev = self.stage
        changed = False

        if w > self.stage:
            self.stage, self.stage_since, self.below_since, changed = w, now, None, True
        elif self.stage == 5 and w < 5:
            if (m["mem_avail_pct"] or 0) >= MEMOK:      # w < 5 이므로 비상 조건은 이미 풀렸다
                if self.below_since is None: self.below_since = now
                elif now - self.below_since >= DOWN_MIN * 60:
                    self.stage, self.stage_since, self.below_since, changed = 4, now, now, True
                    why = f"메모리가 회복됨 (남은 메모리 {m['mem_avail_pct']}%)"
            else: self.below_since = None
        elif w < self.stage:
            if self.below_since is None: self.below_since = now
            elif now - self.below_since >= DOWN_MIN * 60:
                to = w if m.get("playing") == 0 else self.stage - 1      # 보는 사람이 없으면 한 번에 내린다
                why = f"{DOWN_MIN:.0f}분 동안 {self.stage}단계 조건 아래 ({why})"
                self.stage, self.stage_since, self.below_since, changed = to, now, now, True
        else: self.below_since = None
        
        return {"stage": self.stage, "prev": prev, "changed": changed, "reason": why, "metrics": m, "avg3": self.avg(now, 3), "avg5": self.avg(now, 5)}

    def set_stage(self, n: int, now: float):
        self.stage, self.stage_since, self.below_since = n, now, None

if __name__ == "__main__":
    l = Ladder()
    m = {"cpu": 90, "mem_avail_pct": 50, "swap_used_mb": 0, "psi_cpu": 0, "psi_io": 0, "mem_full": 0}
    for i in range(1, 7): l.update(m, i * 60)
    assert l.stage == 3
    l.stage_since = 0
    for i in range(7, 23): l.update(m, i * 60)
    assert l.stage == 4
    m["mem_avail_pct"] = 5
    l.update(m, 24 * 60)
    assert l.stage == 5
    m["mem_avail_pct"] = 50
    for i in range(25, 36): l.update(m, i * 60)
    assert l.stage == 4
    m["cpu"] = 10
    seen = []
    for i in range(36, 100):
        r = l.update(m, i * 60)
        if r["changed"]: seen.append(r["stage"])
    assert seen == [3, 2, 1, 0], seen
    base = {"cpu": 10, "mem_avail_pct": 72.5, "swap_used_mb": 4252, "psi_cpu": 0, "psi_io": 0, "mem_full": 0}
    assert not mem_emergency(base)                                   # 2026-12-24: 메모리는 넉넉한데 스왑만 남아 있던 때
    assert mem_emergency({**base, "mem_avail_pct": 20})              # 스왑도 많고 메모리도 모자람
    assert mem_emergency({**base, "mem_full": 1.5})                  # 스왑이 많고 실제로 기다림이 생김
    assert mem_emergency({**base, "swap_used_mb": 0, "mem_avail_pct": 9}) and mem_emergency({**base, "swap_used_mb": 0, "mem_full": 6})
    assert mem_emergency({**base, "mem_avail_pct": None})            # 메모리를 못 읽으면 안전하게 비상으로
    s5 = Ladder(); s5.set_stage(5, 0)                                # 스왑이 남아 있어도 10분 뒤 4단계로 내려온다
    for i in range(1, 13): s5.update(base, i * 60)
    assert s5.stage == 4, s5.stage
    real = ("cpu  1 0 1 10 0\ncpu  3 0 1 10 0\npsi_cpu some avg10=33.72 avg60=28.21 avg300=28.49 total=1\n"
            "psi_io some avg10=1.00 avg60=31.37 avg300=2 total=1\npsi_memory some avg10=0 avg60=0.50 avg300=0 total=1\n"
            "psi_memory_full full avg10=0.00 avg60=6.02 avg300=0.00 total=1\n")
    pr = parse_probe(real)
    assert (pr["psi_cpu"], pr["psi_io"], pr["mem_full"]) == (28.21, 31.37, 6.02), pr
    assert parse_probe("cpu  1 0 1 10 0\ncpu  3 0 1 10 0\nMemTotal: 100 kB\nMemAvailable: 5 kB\nSwapTotal: 2048 kB\nSwapFree: 0 kB\n")["swap_used_mb"] == 2
    l3 = Ladder()
    for i in range(1, 8):
        l3.update({"cpu": 12, "mem_avail_pct": 60, "swap_used_mb": 0, "psi_cpu": 5, "psi_io": 86, "mem_full": 0}, i * 60)
    assert l3.stage == 2, l3.stage      # IO 압력만 높으면 2단계까지
    l2 = Ladder(); l2.set_stage(5, 0)
    l2.update({"cpu": 1, "mem_avail_pct": None, "swap_used_mb": None, "psi_cpu": 0, "psi_io": 0, "mem_full": 0}, 60)
    busy = {"cpu": 100, "mem_avail_pct": 60, "swap_used_mb": 0, "psi_cpu": 60, "psi_io": 99, "mem_full": 0}
    p = Ladder()
    for i in range(1, 30): p.update({**busy, "playing": 0}, i * 60)
    assert p.stage == 1, p.stage                                     # 아무도 안 보면 꽉 차도 1단계
    assert p.update({**busy, "cpu": 5, "psi_cpu": 0, "playing": 1, "psi_play": 2}, 1800)["stage"] == 3   # 틀면 바로
    assert p.update({**busy, "playing": 1, "psi_play": 25}, 1860)["stage"] == 4
    for i in range(32, 45): p.update({**busy, "playing": 1, "psi_play": 1}, i * 60)
    assert p.stage == 3, p.stage                                     # 보는 동안은 3 아래로 안 내려간다
    for i in range(45, 57): p.update({**busy, "cpu": 5, "psi_cpu": 0, "playing": 0}, i * 60)
    assert p.stage == 0, p.stage                                     # 다 보면 한 번에
    assert p.update({**busy, "playing": 0, "mem_avail_pct": 5}, 3600)["stage"] == 5
    pr = parse_probe(real + "playing 2\nplay_plexmediaserver.service some avg10=1 avg60=7.50 avg300=1 total=1\n")
    assert (pr["playing"], pr["psi_play"], parse_probe(real)["playing"]) == (2, 7.5, None), pr
    print("ok")
