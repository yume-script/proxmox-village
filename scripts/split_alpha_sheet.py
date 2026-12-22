#!/usr/bin/env python3
"""배경이 이미 투명한 7포즈 시트(idle portrait raise sleep walkA walkB work + 아래 라벨) -> 포즈별 PNG.
배경이 투명하지 않으면 split_pose_sheet.py(rembg)를 쓴다. 라벨·워터마크(본체 아래)는 버리고 반짝이·zZ 는 가까운 포즈에 붙인다.
idle 높이 160 기준으로 모두 같은 배율로 줄인다. usage: python3 scripts/split_alpha_sheet.py <시트.png> <web/art/ad_이름>
"""
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage as nd

POSES = ["idle", "portrait", "raise", "sleep", "walkA", "walkB", "work"]


def split(path):
    a = np.array(Image.open(path).convert("RGBA"))
    solid = a[..., 3] > 40
    lab, n = nd.label(nd.binary_dilation(solid, iterations=2))
    box, area = nd.find_objects(lab), nd.sum(solid, lab, range(1, n + 1))
    big = sorted(range(n), key=lambda k: -area[k])[:7]
    if len(big) < 7:
        sys.exit(f"포즈 7개를 찾지 못했습니다: {path}")
    big.sort(key=lambda k: box[k][1].start + box[k][1].stop)
    base = max(box[k][0].stop for k in big)
    own = [[k] for k in big]
    for k in range(n):
        y, x = box[k]
        if k in big or y.start > base - 6 or area[k] < 12:
            continue
        c = (x.start + x.stop) / 2
        own[int(np.argmin([max(box[b][1].start - c, c - box[b][1].stop, 0) for b in big]))].append(k)
    out = []
    for ks in own:
        b = a.copy()
        b[~np.isin(lab, [k + 1 for k in ks])] = 0
        im = Image.fromarray(b)
        out.append(im.crop(im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()))
    return out


if __name__ == "__main__":
    src, dst = sys.argv[1:3]
    ims = dict(zip(POSES, split(src)))
    os.makedirs(dst, exist_ok=True)
    k = 160 / ims["idle"].height
    for p, im in ims.items():
        f = min(k, 160 / im.height) if p == "portrait" else k
        im.convert("RGBa").resize((max(1, round(im.width * f)), max(1, round(im.height * f))),
                                  Image.LANCZOS).convert("RGBA").save(f"{dst}/{p}.png", optimize=True)
