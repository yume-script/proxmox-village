#!/usr/bin/env python3
"""그림 AI(agy)로 받은 4칸 시트 -> work.png work2.png work3.png work4.png

시트는 art-src/work/<캐릭터>.jpg (배경 마젠타 #FF00FF 또는 초록 #00FF00, 가로로 4칸)에 둔다. 배경을 빼고,
지금 있는 work.png 에 크기와 자리를 맞춘 뒤 네 장을 같은 크기로 저장한다(발·이름표가 튀지 않게).

  python3 scripts/work_sheet.py [캐릭터 ...]      (Pillow·numpy·scipy 필요: 호스트 /root/work/venv-rembg)
"""
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = os.path.join(ROOT, "web", "art")
SRC = os.path.join(ROOT, "art-src", "work")
WALK = ("ad_animal_cat", "ad_animal_dog")   # 다리가 움직이는 그림: 발 대신 몸통으로 맞춘다


def sheet(path):
    """배경을 뺀 네 칸(곱해 둔 알파, float RGBA)"""
    im = np.asarray(Image.open(path).convert("RGB")).astype(float)
    # 배경은 마젠타, 분홍·보라 캐릭터는 초록(#00FF00). 모서리 색으로 알아본다
    green = im[:9, :9, 1].mean() > im[:9, :9, 0].mean()
    key = np.array([0., 255., 0.] if green else [255., 0., 255.])
    m = im[..., 1] - np.maximum(im[..., 0], im[..., 2]) if green else np.minimum(im[..., 0], im[..., 2]) - im[..., 1]
    near = ndimage.binary_dilation(m > 100, iterations=6)      # 배경 가까이만 투명하게(안쪽의 분홍·보라는 그대로)
    al = np.where(near, 1 - np.clip((m - 12) / 225, 0, 1), 1)
    al[al < .08] = 0
    rgb = np.clip(im - (1 - al[..., None]) * key, 0, 255 * al[..., None])   # 섞인 배경색을 뺀다
    # 그래도 남은 분홍빛: 붉은 쪽(불꽃·낙엽)은 파랑을, 푸른 쪽은 빨강을 초록 높이까지 낮춘다
    if green:
        rgb[..., 1] = np.where(near, np.minimum(rgb[..., 1], np.maximum(rgb[..., 0], rgb[..., 2])), rgb[..., 1])
    pink = near & (not green) & (np.minimum(rgb[..., 0], rgb[..., 2]) > rgb[..., 1])
    warm = rgb[..., 0] >= rgb[..., 2]
    rgb[..., 2] = np.where(pink & warm, rgb[..., 1], rgb[..., 2])
    rgb[..., 0] = np.where(pink & ~warm, rgb[..., 1], rgb[..., 0])
    lab, n = ndimage.label(ndimage.binary_dilation(al > .5, iterations=3))
    size = ndimage.sum(al > .5, lab, range(1, n + 1))
    box = ndimage.find_objects(lab)
    main = sorted(np.argsort(size)[-4:], key=lambda i: box[i][1].start)
    big = [(box[i][1].start, box[i][1].stop) for i in main]
    if n < 4 or any(sum(b) - sum(a) < im.shape[1] / 4 for a, b in zip(big, big[1:])):
        raise SystemExit("%s: 네 칸으로 나뉘지 않아요" % path)
    # 떨어진 조각(불꽃·낙엽)은 가까운 칸에 붙인다
    out = [np.zeros(im.shape[:2] + (4,)) for _ in big]
    whole = np.dstack([rgb, al * 255])
    far = [ndimage.distance_transform_edt(lab != i + 1) for i in main]
    for i, b in enumerate(box):
        if size[i] < 6:
            continue
        k = min(range(4), key=lambda j: far[j][b][lab[b] == i + 1].min())
        out[k][lab == i + 1] = whole[lab == i + 1]
    pad = 60
    return [np.pad(o[:, max(0, a - 80):b + 80], ((pad, pad), (pad, pad), (0, 0))) for o, (a, b) in zip(out, big)]


def scaled(a, k):
    h, w = round(a.shape[0] * k), round(a.shape[1] * k)
    return np.dstack([np.asarray(Image.fromarray(a[..., c].astype(np.float32)).resize((w, h), Image.BOX)) for c in range(4)])


def match(big, small, part=False):
    """small 이 big 안에서 가장 잘 맞는 (오차, y, x) — 푸리에로 한 번에 계산.
    part: small 이 그림의 일부일 때. 겹친 창 밖의 그림은 오차로 세지 않는다."""
    H, W = big.shape[:2]
    h, w = small.shape[:2]
    if h > H or w > W:
        return (1e18, 0, 0)
    cross = sum(np.fft.irfft2(np.fft.rfft2(big[..., c]) * np.conj(np.fft.rfft2(small[..., c], (H, W))), (H, W)) for c in range(4))
    power = (big ** 2).sum()
    if part:
        s = np.pad((big ** 2).sum(2), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        power = s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]
    e = (small ** 2).sum() + power - 2 * cross[:H - h + 1, :W - w + 1]
    y, x = np.unravel_index(e.argmin(), e.shape)
    return e[y, x], int(y), int(x)


def make(name):
    folder = os.path.join(ART, name)
    ref = np.asarray(Image.open(os.path.join(folder, "work.png")).convert("RGBA")).astype(float)
    ref = np.dstack([ref[..., :3] * ref[..., 3:] / 255, ref[..., 3]])
    cells = sheet(os.path.join(SRC, name + ".jpg"))
    rh, rw = ref.shape[:2]
    tall = max(np.ptp(np.where(c[..., 3].max(1) > 128)[0]) + 1 for c in cells)
    # 원래 그림과 가장 잘 겹치는 배율과 칸을 찾는다
    def look(ks, idx):
        return min((match(np.pad(scaled(cells[i], k), ((20, 20), (20, 20), (0, 0))), ref) + (k, i) for k in ks for i in idx),
                   key=lambda b: b[0])
    k, base = look(np.arange(.92, 1.13, .03) * rh / tall, range(4))[3:]
    _, by, bx, k, base = look(k + np.arange(-.02, .021, .01) * rh / tall, [base])
    by, bx = by - 20, bx - 20
    fr = [scaled(c, k) for c in cells]
    # 나머지 칸은 기준 칸의 아래쪽(발·의자·바위)에 맞춘다
    P = 24
    foot = np.zeros_like(fr[base])
    y0 = by + int(rh * .72)
    part = slice(0, by + int(rh * .55)) if name in WALK else slice(y0, None)
    foot[part] = fr[base][part]
    ys, xs = np.where(foot[..., 3] > 20)
    ya, yb, xa, xb = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    pos = []
    for f in fr:
        # 위아래로는 거의 같은 높이에 그려져 오므로 2px 까지만 찾는다
        _, y, x = match(np.pad(f, ((P, P), (P, P), (0, 0)))[ya + P - 2:yb + P + 2], foot[ya:yb, xa:xb], part=True)
        pos.append((by + int(y) - 2, bx + int(x) - P - xa))         # 원래 그림의 왼쪽 위가 오는 자리
    # 가운데(발 자리)를 지킨 채 네 장이 다 들어가는 크기
    up = side = down = 0
    for f, (y, x) in zip(fr, pos):
        yy, xx = np.where(f[..., 3] > 40)
        up, down = max(up, y - yy.min()), max(down, yy.max() + 1 - y - rh)
        side = max(side, x - xx.min(), xx.max() + 1 - x - rw)
    down = min(down, 3)
    for i, (f, (y, x)) in enumerate(zip(fr, pos)):
        c = np.pad(f, ((60, 60), (60, 60), (0, 0)))[y - up + 60:y + rh + down + 60, x - side + 60:x + rw + side + 60]
        al = c[..., 3:]
        rgb = np.where(al > 0, c[..., :3] * 255 / np.maximum(al, 1), 0)
        al = np.where(al < 24, 0, al)
        Image.fromarray(np.concatenate([rgb, al], 2).round().clip(0, 255).astype(np.uint8)).save(
            os.path.join(folder, "work%s.png" % ("" if i == 0 else i + 1)), optimize=True)
    print(name, "배율 %.3f 기준 %d칸 자리 %s 크기 %dx%d -> %dx%d" % (k, base + 1, pos, rw, rh, rw + 2 * side, rh + up + down))


if __name__ == "__main__":
    for n in sys.argv[1:] or sorted(f[:-4] for f in os.listdir(SRC) if f.endswith(".jpg")):
        make(n)
