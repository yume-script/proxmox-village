#!/usr/bin/env python3
"""work.png 한 장 -> 일하는 움직임 프레임 work2.png work3.png work4.png (work.png 가 첫 프레임).

새로 그리지 않고, 캐릭터마다 손·도구·머리의 자리를 표(CHARS)에 적어 그 부분만 부드럽게 밀거나 돌린다.
크기는 work.png 와 같게 둔다(프레임이 바뀔 때 발·이름표가 튀지 않게).

  python3 scripts/work_frames.py [캐릭터 ...]      (Pillow·numpy 필요: 호스트 /root/work/venv-rembg)

좌표는 그림 가로·세로를 각각 10 으로 나눈 값, 반지름은 세로의 1/10, 이동은 세로 150px 기준 px.
"""
import math
import os
import sys

import numpy as np
from PIL import Image

ART = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "art")
UP = 4   # 이만큼 키워서 옮긴 뒤 줄인다(번지지 않게)


# 부분 = (가운데 x, y, 반지름, 프레임 2·3·4 의 (dx, dy[, 각도, 축x, 축y]))
def head(x, y, r=3.6, d=1.6):
    return (x, y, r, [(0, d), (0, d), (0, 0)])


def write(x, y, r=1.7):          # 글쓰기: 펜 쥔 손이 줄을 따라 갔다가 돌아온다
    return (x, y, r, [(4, -2), (7, 1), (3, 3)])


def rub(x, y, dx, dy, r=1.7):    # 닦기·갈기: 날을 따라 왔다 갔다
    return (x, y, r, [(dx, dy), (0, 0), (-dx, -dy)])


def lift(x, y, d=4, r=2.2):      # 들어 올리기
    return (x, y, r, [(0, -d), (0, -d / 2), (0, 1)])


def swing(x, y, r, deg, px, py):  # 축을 두고 좌우로 흔들기
    return (x, y, r, [(0, 0, deg, px, py), (0, 0, 0, px, py), (0, 0, -deg, px, py)])


def pound(x, y, r, d):           # 망치가 내려와 있는 그림: 들었다가 내리친다
    return (x, y, r, [(-d * .3, -d * .7), (-d * .5, -d), (0, 0)])


# 효과 = (종류, x, y, 나올 프레임)
CHARS = {
    "ad_aine": ([head(5.2, 1.8, 3), write(3.2, 4.3, 1.4)], []),
    "ad_alche": ([head(5, 2.6), write(1.1, 4.7, 1.8), lift(6, 5.8, 2)], []),
    "ad_amazon": ([head(5, 2.4), rub(2, 6.5, 5, 1.6, 1.6)], [("glint", 1.6, 5.9, 4)]),
    "ad_animal_cat": ([head(7, 3, 3), swing(1.1, 1.6, 4.2, 9, 2, 5), swing(7.6, 6.8, 2.4, 7, 7.6, 4.8)], []),
    "ad_animal_dog": ([head(7, 3, 3), swing(1.8, 1.4, 3.4, 10, 2.4, 3.8), swing(8, 7, 2.4, 7, 8, 5)], []),
    "ad_bard": ([head(5, 2.6), lift(6.8, 6, 5, 2.4)], []),
    "ad_beast": ([lift(4.8, 3.8, 4, 5), swing(8.4, 7, 2, 12, 6.6, 8.2)], []),
    "ad_berserk": ([head(4.6, 2, 3), pound(5.5, 5.2, 1.6, 8)], [("spark", 6, 6.8, 4), ("spark", 7, 6.5, 2)]),
    "ad_captain": ([head(5.4, 2.2, 2.8)], [("chip", 3.2, 4.2, 3)]),
    "ad_carrera": ([head(5.5, 2.2), write(3.1, 4.8)], []),
    "ad_cat": ([head(4.8, 2.6), rub(2, 5.7, 5, 2.4, 1.6), swing(8.4, 8.3, 1.6, 8, 7, 9.2)], [("glint", 1, 5.8, 4)]),
    "ad_cat_female": ([head(4.8, 2.6), rub(2, 5.7, 5, 2.4, 1.6)], [("glint", 1, 5.8, 4)]),
    "ad_chloe": ([head(5.3, 2.3), write(3.1, 5.3, 1.5)], []),
    "ad_clerk": ([head(5, 2.5), write(5.6, 5.4, 1.1), lift(8.2, 5.4, 2, 1.6)], []),
    "ad_cook": ([head(4.7, 2, 3), (4.9, 5.4, 1.7, [(5, -1), (8, 2), (3, 3)]), (7.7, 5.1, 1.4, [(-3, 1), (-5, 0), (-2, -1)])],
                [("steam", 6.4, 5, 2), ("steam", 7.2, 4.3, 3), ("steam", 6.8, 3.6, 4)]),
    "ad_dancer": ([head(5, 2.6), rub(7.8, 5, 5, -4)], [("glint", 9.3, 3.9, 4)]),
    "ad_darkmg": ([head(5.2, 2.5), (3.4, 5.4, 1.3, [(2, -1), (4, 0), (2, 2)])], [("glint", 1.4, 5.4, 3)]),
    "ad_dragon": ([head(4, 3), swing(1.6, 8.3, 2, 9, 2, 6.6), lift(6.3, 7, 4, 2)], []),
    "ad_elf": ([head(5.3, 2.8), (3.6, 6.3, 2.6, [(0, 0, 5, 6.6, 7.4), (0, 1, -4, 6.6, 7.4), (0, 0, 2, 6.6, 7.4)])], [("leaf", 2, 7.2, 3)]),
    "ad_fox": ([head(4.5, 3), swing(6.2, 8.6, 3, 11, 3, 6)], [("leaf", 3.4, 9, 2), ("leaf", 8.4, 9, 4)]),
    "ad_gabiru": ([head(5.4, 2, 2.8), swing(8.6, 4, 2, 7, 8, 3)], [("bubble", 8.6, 2, 2), ("bubble", 8.9, 1.3, 3)]),
    "ad_gazel": ([head(5.2, 3, 3), write(2.8, 5.4)], []),
    "ad_goddess": ([head(5, 3), lift(2.7, 5.7, 5, 2), swing(6.7, 7.2, 1.9, 7, 6.4, 5.8)], []),
    "ad_guy": ([head(4.4, 2.8, 3), (8.2, 3.9, 2, [(-4, 1), (-7, 3), (-3, 4)]), lift(3.2, 4.2, 3, 1.4)], []),
    "ad_hayuru": ([head(4.2, 2.2, 3), rub(7.6, 4.6, 5, -4)], [("glint", 9.2, 3, 4)]),
    "ad_hinata": ([head(4.8, 2.2, 3.4), write(3.3, 5.1), lift(7.6, 5, 2, 1.6)], []),
    "ad_hunter": ([head(4.6, 3), (2.9, 6.5, 2.4, [(3, -2), (4, 0), (0, 2)])], []),
    "ad_kaijin": ([head(5.3, 2.4, 2.6)], [("spark", 3, 5.7, 3), ("spark", 4.2, 5.4, 4)]),
    "ad_kurobe": ([head(5.6, 2.4, 2.8)], [("spark", 2.8, 6, 3), ("spark", 4.4, 5.8, 4)]),
    "ad_leon": ([head(5.5, 2.2), write(2.7, 4.6)], []),
    "ad_luminous": ([head(5.6, 2.4), write(3.7, 4.9, 1.3)], []),
    "ad_mage": ([head(5, 2.4), swing(5.8, 6.8, 2, 12, 6.8, 6.2)], [("drop", 4.4, 7.2, 2), ("drop", 4.2, 7.7, 3), ("drop", 4.3, 8.1, 4)]),
    "ad_maid": ([head(5, 2.6), (2.7, 5.2, 1.4, [(5, -5), (9, -1), (4, 1)]), lift(5.8, 6, 3, 1.4)], []),
    "ad_milim": ([head(5.2, 2.3, 3.2), swing(1.8, 8.4, 3.2, 6, 5, 5.6)], [("dust", .7, 8, 2), ("dust", 3.4, 9.4, 4)]),
    "ad_noble": ([head(4.8, 2.4), rub(5.3, 6.5, 6, 2.4, 1.6)], [("glint", 7.6, 7.2, 2)]),
    "ad_paladin": ([head(5, 2.5), rub(8, 5.4, 4, -3.4, 1.8)], [("glint", 9.3, 4.2, 4)]),
    "ad_priest": ([head(4.2, 2.6), lift(3.9, 5.8, 3, 1.8), swing(7.8, 2.6, 2.6, 4, 6.8, 5.4)], [("glint", 7.7, 2.6, 3), ("glint", 7.3, 6.2, 2)]),
    "ad_ramiris": ([head(4.8, 2.6, 3.2), swing(8.4, 2.4, 3, 6, 6, 5)], [("spark", 2.2, 6.9, 3), ("glint", 3, 6.6, 4)]),
    "ad_ranger": ([head(4.8, 2.6, 3.2), (3, 6, 2.2, [(3, -2), (4, 0), (0, 2)])], []),
    "ad_reiri": ([head(5, 1.6, 2.4), (3.2, 4, .9, [(4, 0), (6, -1), (2, 1)]), (6.8, 4, .9, [(-1, 1), (-4, 0), (-5, -1)])], []),
    "ad_rigurd": ([head(4.8, 2.3, 3), (3.6, 4.7, 1.5, [(0, -4), (2, -3), (0, 1)])], []),
    "ad_rimuru": ([head(5.4, 2.4), write(4, 4.8, 1.4)], []),
    "ad_rogue": ([head(4.8, 2.6), rub(7.4, 5.9, 5, -3.6)], [("glint", 9.2, 4.9, 4)]),
    "ad_rookie": ([head(4.8, 2.6, 3.2), rub(3.6, 6.6, -6, 2.4)], [("glint", 1.6, 7.6, 4)]),
    "ad_shion": ([head(5, 2.8, 3.4), write(3.6, 5, 1.2)], [("steam", 1.7, 4.9, 2), ("steam", 2, 4.3, 3)]),
    "ad_shuna": ([head(5, 2.6), (1.5, 4.7, 1.7, [(4, 5), (7, 9), (1, 3)])], []),
    "ad_slime": ([(5, 4, 7, [(0, 3), (0, 0), (0, -2)]), swing(1.2, 5.6, 2.6, 13, 1.4, 6.6), lift(6.2, 7.8, 3, 1.6)], []),
    "ad_smith": ([head(4.8, 2.4, 3.2), pound(4.5, 5.7, 1.5, 7)], [("spark", 5.6, 6.9, 4), ("spark", 7, 6.4, 2)]),
    "ad_souei": ([head(4.8, 2.6, 3.2), write(2.6, 5.8, 1.5)], []),
    "ad_souka": ([head(5.2, 2.6, 3.4), write(3.1, 6.4, 1.8)], []),
    "ad_spear": ([head(5, 2.6), rub(2.4, 5.6, 4, 2.4, 1.6)], [("glint", .9, 5.4, 4)]),
    "ad_spirit": ([head(5.3, 2.4, 3.2), rub(7.4, 4.6, 5, -4, 1.6)], [("glint", 9.2, 3.2, 4)]),
    "ad_support": ([head(4.8, 2.4), write(1.7, 5.2)], []),
    "ad_sword": ([head(5, 2.4), rub(7.7, 5.7, 4, -2.8, 1.5)], [("glint", 9.2, 5, 4)]),
    "ad_sword_female": ([head(5, 2.4), rub(7.4, 5.7, 4, -2.8, 1.5)], [("glint", 9.2, 5, 4)]),
    "ad_sylvia": ([head(5, 2, 3), write(2.9, 4.4, 1.3)], []),
    "ad_testarossa": ([head(5.2, 2.3, 3.4), write(2.9, 4.9)], []),
    "ad_treyni": ([head(5, 2.4), (8, 5.2, 1.8, [(1, -4), (0, -6), (-1, -2)]), lift(6.2, 6.6, -2, 1.4)],
                  [("glow", 8.6, 3.4, 2), ("glow", 7.4, 6, 3), ("glow", 9.2, 4, 4)]),
    "ad_ultima": ([head(4.6, 2.5, 3.4), (6.3, 4.7, 1.3, [(-3, 2), (-5, 4), (-2, 3)])], [("glint", 8.4, 4.5, 3)]),
    "ad_warrior": ([head(4.8, 2, 3.2), rub(5, 5.9, -4, 6, 1.5)], [("glint", 3.2, 8.2, 2)]),
    "ad_yurishia": ([head(5, 1.6, 2.4), write(2.7, 3.6, .9)], []),
    "ad_yuuki": ([head(5.2, 2.2, 3.4), write(3.1, 5)], []),
}
# 떼어 옮기기: 배경이 비어 있는 곳에 든 망치. (외곽선, 축, 프레임별 (각도, dx, dy)). 각도 +는 시계 방향
CUT = {
    "ad_kaijin": ([(0, 0), (3.35, 0), (3.3, 1.45), (2.5, 1.9), (2.4, 3.2), (2.7, 3.8), (2.3, 4.4), (0, 4)], (2.4, 4), [(-8, 0, 2), (-26, 14, 13), (-12, 5, 5)]),
    "ad_kurobe": ([(0, 3), (2.7, 3), (3.2, 4.5), (3.6, 5), (3.6, 5.9), (2.4, 6.05), (0, 5.2)], (3.1, 5.5), [(10, 0, -3), (-42, 6, 0), (-14, 2, 0)]),
    "ad_captain": ([(0, 1), (3.15, 1), (3.1, 2.8), (2.9, 4.1), (1.9, 4.5), (1, 4.2), (0, 3.4)], (2.4, 4.2), [(-8, 0, -2), (24, 5, 7), (8, 2, 2)]),
    "ad_ramiris": ([(0, 3.4), (1.3, 3.4), (1.85, 4), (1.9, 4.6), (2.2, 5), (2.6, 5.5), (2.4, 6.1), (1.2, 6.5), (0, 5)], (2.4, 5.9), [(6, 0, 0), (-28, 6, 2), (-12, 3, 0)]),
}
FX = {"spark": ["#fff2a8", "#ffb02e", "#ff7a1a"], "chip": ["#d9d4c4", "#9a968c", "#6d6a63"], "leaf": ["#e08a2c", "#7fb04a", "#c9671f"],
      "dust": ["#cdb48a", "#b89a6c", "#e0cda6"], "drop": ["#9fe0ff", "#4fb4f0", "#d8f4ff"], "bubble": ["#a8ffd9", "#4fd8a0", "#e6fff5"],
      "glow": ["#c8ff9a", "#7be05a", "#f2ffd8"]}
SCATTER = {"spark": [(-7, -3), (-4, -8), (1, -5), (6, -9), (8, -2), (3, -12), (-9, -9)], "chip": [(-6, -4), (0, -7), (6, -5), (9, 0), (-9, 1)],
           "leaf": [(-5, -3), (3, -7), (7, 0)], "dust": [(-5, -2), (0, -5), (5, -1), (3, 2)], "drop": [(-2, -3), (1, 0), (-1, 4), (3, 3)],
           "bubble": [(-2, 0), (3, -3), (0, -6)], "glow": [(-4, 2), (0, -5), (5, 0), (2, 6), (-6, -4)]}


def weight(t):
    """가운데 1, 가장자리 0 으로 부드럽게"""
    t = np.clip((t - .45) / .55, 0, 1)
    return 1 - t * t * (3 - 2 * t)


def warp(im, parts, f):
    w, h = im.size
    big = np.asarray(im.resize((w * UP, h * UP), Image.NEAREST))
    yy, xx = np.mgrid[0:h * UP, 0:w * UP].astype(np.float32) / UP
    dx, dy = np.zeros_like(xx), np.zeros_like(yy)
    s = h / 150
    for x, y, r, mv in parts:
        m = mv[f]
        cx, cy, rr = x * w / 10, y * h / 10, r * h / 10
        k = weight(np.hypot(xx - cx, yy - cy) / rr)
        dx += k * m[0] * s
        dy += k * m[1] * s
        if len(m) > 2:
            a = k * math.radians(m[2])
            ox, oy = xx - m[3] * w / 10, yy - m[4] * h / 10
            dx += ox - (ox * np.cos(a) + oy * np.sin(a))
            dy += oy - (-ox * np.sin(a) + oy * np.cos(a))
    # 발밑(맨 아래 3%)은 움직이지 않는다
    still = np.clip((h - yy) / (h * .06), 0, 1)
    sx = np.clip(((xx - dx * still) * UP).round().astype(int), 0, w * UP - 1)
    sy = np.clip(((yy - dy * still) * UP).round().astype(int), 0, h * UP - 1)
    out = Image.fromarray(big[sy, sx])
    return shrink(out, w, h)


def shrink(im, w, h):
    a = np.asarray(im).astype(np.float32)
    al = a[..., 3:] / 255
    a = np.concatenate([a[..., :3] * al, a[..., 3:]], 2).reshape(h, UP, w, UP, 4).mean((1, 3))
    al = np.maximum(a[..., 3:] / 255, 1e-6)
    return Image.fromarray(np.concatenate([a[..., :3] / al, a[..., 3:]], 2).round().clip(0, 255).astype(np.uint8))


def cut(im, name):
    """망치 든 팔을 떼어 (나머지, 떼어 낸 조각)"""
    from PIL import ImageDraw
    w, h = im.size
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).polygon([(x * w / 10, y * h / 10) for x, y in CUT[name][0]], fill=255)
    clear = Image.new("RGBA", im.size, (0, 0, 0, 0))
    return Image.composite(clear, im, mask), Image.composite(im, clear, mask)


def place(piece, name, f):
    w, h = piece.size
    (px, py), (deg, dx, dy) = CUT[name][1], CUT[name][2][f]
    s = h / 150 * UP
    big = piece.resize((w * UP, h * UP), Image.NEAREST).rotate(
        -deg, Image.NEAREST, center=(px * w * UP / 10, py * h * UP / 10), translate=(round(dx * s), round(dy * s)))
    return shrink(big, w, h)


def effect(im, kind, x, y):
    w, h = im.size
    cx, cy, u = round(x * w / 10), round(y * h / 10), max(1, round(h / 90))
    lay = Image.new("RGBA", im.size, (0, 0, 0, 0))

    def dot(px, py, col, n=u):
        lay.paste(col, (int(px), int(py), int(px) + n, int(py) + n))
    if kind == "glint":
        for i in range(-4, 5):
            c = "#ffffff" if abs(i) < 3 else "#dff1ff"
            dot(cx + i, cy, c, 1)
            dot(cx, cy + i, c, 1)
        dot(cx - 1, cy - 1, "#ffffff", 3)
    elif kind == "steam":
        for i, (ox, oy) in enumerate([(0, 0), (2, -3), (1, -6), (-1, -9)]):
            dot(cx + ox, cy + oy, (255, 255, 255, 200 - i * 35), 3 - i // 2)
    else:
        for i, (ox, oy) in enumerate(SCATTER[kind]):
            dot(cx + ox * h / 150, cy + oy * h / 150, FX[kind][i % 3])
    return Image.alpha_composite(im, lay)


def make(name):
    folder = os.path.join(ART, name)
    im = Image.open(os.path.join(folder, "work.png")).convert("RGBA")
    parts, fx = CHARS[name]
    base, piece = cut(im, name) if name in CUT else (im, None)
    for f in range(3):
        out = warp(base, parts, f)
        if piece:
            out = Image.alpha_composite(out, place(piece, name, f))
        for kind, x, y, at in fx:
            if at == f + 2:
                out = effect(out, kind, x, y)
        out.save(os.path.join(folder, "work%d.png" % (f + 2)), optimize=True)


if __name__ == "__main__":
    # 그림 AI 로 새로 그린 캐릭터(art-src/work)는 work_sheet.py 가 만든 것을 덮어쓰지 않는다
    drawn = os.path.join(os.path.dirname(os.path.dirname(ART)), "art-src", "work")
    for n in sys.argv[1:] or sorted(CHARS):
        if os.path.exists(os.path.join(drawn, n + ".jpg")):
            print(n, "건너뜀(work_sheet.py 로 만든 그림)")
            continue
        make(n)
        print(n)
