#!/usr/bin/env python3
"""원본.png(7포즈 시트: idle portrait raise sleep walkA walkB work + 아래 라벨) -> 포즈별 PNG.
- 배경 제거: rembg 모델 마스크(시트 배경이 흰색/회색 질감/검정 등 제각각이라)
- 7열 분할: 내용 폭을 7등분한 뒤 각 경계를 가장 비어 있는 세로줄로 보정
- 열마다 본체(가장 큰 덩어리) 기준으로 라벨·워터마크(본체 아래) 제거, 반짝이·zZ는 유지
- 발밑 바닥 그림자 제거(렌더러가 그림자를 따로 그림)
- 알파 bbox 타이트 크롭, idle 높이 160 기준 동일 배율 축소(발=하단)
usage: (rembg 필요: pip install "rembg[cpu]")
  python3 scripts/split_pose_sheet.py [--model M] [--out DIR] <char_dir> ...
"""
import argparse, os
import numpy as np
from PIL import Image
from scipy import ndimage
from rembg import remove, new_session

POSES = ["idle", "portrait", "raise", "sleep", "walkA", "walkB", "work"]
IDLE_H = 160

ap = argparse.ArgumentParser()
ap.add_argument("--model", default="isnet-general-use")
ap.add_argument("--out", default=None, help="출력 폴더(기본: 각 char_dir)")
ap.add_argument("dirs", nargs="+")
args = ap.parse_args()
session = new_session(args.model)
session2 = new_session("isnet-anime")


def column_cuts(binm):
    W = binm.shape[1]
    proj = binm.sum(0).astype(float)
    xs = np.where(proj > 0)[0]
    L, R = xs.min(), xs.max()
    cuts = [0]
    for i in range(1, 7):
        x = L + (R - L) * i / 7
        lo, hi = int(x - 45), int(x + 45)
        win = ndimage.uniform_filter1d(proj, 5)[lo:hi]
        # 최솟값이 여러 개면 명목 위치에 가장 가까운 것
        cand = np.where(win <= win.min() + 0.5)[0] + lo
        cuts.append(int(cand[np.argmin(abs(cand - x))]))
    cuts.append(W)
    return cuts


def process(char_dir, out_dir):
    src = os.path.join(char_dir, "원본.png")
    img = Image.open(src).convert("RGB")
    rgb = np.array(img).astype(int)
    alpha = np.maximum(np.array(remove(img, session=session, only_mask=True)),
                       np.array(remove(img, session=session2, only_mask=True))).astype(float)
    binm = alpha > 110
    # 작은 잡티 제거
    lab, n = ndimage.label(binm)
    sizes = ndimage.sum(binm, lab, range(1, n + 1))
    binm = np.isin(lab, np.where(sizes >= 15)[0] + 1)
    cuts = column_cuts(binm)

    mx, mn = rgb.max(2), rgb.min(2)
    lum = rgb.mean(2)
    sat = mx - mn
    # 라벨 줄 위치: 열마다 본체 아래에 떨어진 납작한 덩어리들의 top 중앙값
    lab_tops = []
    for i in range(7):
        m = binm[:, cuts[i]:cuts[i + 1]]
        lab, n = ndimage.label(m)
        if not n:
            continue
        sizes = ndimage.sum(m, lab, range(1, n + 1))
        ys = np.where(lab == int(np.argmax(sizes)) + 1)[0]
        for sl in ndimage.find_objects(lab):
            hh = sl[0].stop - sl[0].start
            if sl[0].start > ys.max() + 2 and hh < 40:
                lab_tops.append(sl[0].start)
    label_top = int(np.median(lab_tops)) if lab_tops else rgb.shape[0]
    res = {}
    for i, pose in enumerate(POSES):
        x0, x1 = cuts[i], cuts[i + 1]
        m = binm[:, x0:x1].copy()
        a = alpha[:, x0:x1].copy()
        # 라벨 줄 아래는 통째로 버림
        m[max(0, label_top - 2):] = False
        # 배경색과 같은 픽셀이 바깥에서 이어져 들어온 것(마스크 번짐) 제거
        sub = rgb[:, x0:x1]
        bgc = np.median(sub[~binm[:, x0:x1]].reshape(-1, 3), axis=0)
        bgl = (np.abs(sub - bgc).sum(2) < 30) & m
        outside = ~m
        for _ in range(80):
            grow = ndimage.binary_dilation(outside) & bgl & ~outside
            if not grow.any():
                break
            outside |= grow
        m &= ~outside
        # 라벨 줄에 걸친 납작한 덩어리(글자) 제거
        lab, n = ndimage.label(m)
        for k, sl in enumerate(ndimage.find_objects(lab), 1):
            if sl[0].start >= label_top - 4 and sl[0].stop - sl[0].start < 40:
                m[lab == k] = False
        # 몸 안쪽 구멍: 배경색과 다르면 메움(검은 갑옷·흰 옷이 반투명으로 빠지는 것 방지)
        filled = ndimage.binary_fill_holes(m)
        holes = filled & ~m
        hl, hn = ndimage.label(holes)
        for k in range(1, hn + 1):
            hk = hl == k
            d = np.abs(sub[hk] - bgc).sum(1)
            if np.median(d) > 45:
                m |= hk
                a[hk] = 255
        lab, n = ndimage.label(m)
        sizes = ndimage.sum(m, lab, range(1, n + 1))
        main = int(np.argmax(sizes)) + 1
        ys, xs = np.where(lab == main)
        top, bot = ys.min(), ys.max()
        h = bot - top
        keep = np.zeros_like(m)
        for k in range(1, n + 1):
            yk, xk = np.where(lab == k)
            # 본체와 세로로 겹치거나 본체 위쪽 근처(반짝이·zZ·무기 끝) → 유지
            if yk.min() >= top - 0.45 * h and yk.max() <= bot + 3:
                keep |= lab == k
        # 바닥 그림자: 본체 하단 띠의 저채도·중간 밝기 + 바깥(투명)과 이어진 것
        if pose != "portrait":
            sub = rgb[:, x0:x1]
            band = np.zeros_like(m)
            band[max(0, bot - int(0.14 * h)): bot + 1] = True
            L, S = lum[:, x0:x1], sat[:, x0:x1]
            warm = sub[..., 0] - sub[..., 2]
            shadow_c = (L > 160) & (L < 242) & (S >= 6) & (S < 65) & (warm >= 8)
            bg_c = np.abs(sub - bgc).sum(2) < 40
            sh = band & keep & (shadow_c | bg_c)
            outside = ~keep
            for _ in range(60):
                grow = ndimage.binary_dilation(outside) & sh & ~outside
                if not grow.any():
                    break
                outside |= grow
            keep &= ~outside
            # 그림자를 지운 뒤 떨어져 나간 작은 조각 정리
            lab2, n2 = ndimage.label(keep)
            if n2:
                s2 = ndimage.sum(keep, lab2, range(1, n2 + 1))
                keep = np.isin(lab2, np.where(s2 >= 15)[0] + 1)
        av = np.where(keep, a, 0)
        av = np.where(av < 40, 0, av)
        # 소프트 알파: 마스크 경계 안쪽은 불투명으로
        core = ndimage.binary_erosion(keep, iterations=1)
        av = np.where(core, 255, av).astype(np.uint8)
        rgba = np.dstack([rgb[:, x0:x1].astype(np.uint8), av])
        im = Image.fromarray(rgba, "RGBA")
        res[pose] = im.crop(im.getbbox())

    scale = IDLE_H / res["idle"].height
    os.makedirs(out_dir, exist_ok=True)
    for pose, im in res.items():
        w, h = im.size
        o = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        o = o.crop(o.getbbox())
        o.save(os.path.join(out_dir, f"{pose}.png"), optimize=True)
    print(os.path.basename(char_dir), {p: res[p].size for p in POSES}, "cuts", cuts)


for d in args.dirs:
    process(d, os.path.join(args.out, os.path.basename(d.rstrip("/"))) if args.out else d)
