#!/usr/bin/env python3
# Turn each single standing reference sprite into the 7 poses the village needs.
# python3 -I poses.py <cells_dir> <out_art_dir>
import sys, os
from PIL import Image

CELLS = sys.argv[1]
OUT = sys.argv[2]

# cell index -> folder name (existing 20 kept + 10 new)
MAP = {
    0: "ad_sword", 1: "ad_goddess", 2: "ad_hunter", 3: "ad_warrior", 4: "ad_fox",
    5: "ad_dancer", 6: "ad_paladin", 7: "ad_spear", 8: "ad_mage", 9: "ad_berserk",
    10: "ad_amazon", 11: "ad_rookie", 12: "ad_beast", 13: "ad_priest", 14: "ad_bard",
    15: "ad_elf", 16: "ad_maid", 17: "ad_cook", 18: "ad_clerk", 19: "ad_darkmg",
    20: "ad_captain", 21: "ad_spirit", 22: "ad_rogue", 23: "ad_cat", 24: "ad_smith",
    25: "ad_ranger", 26: "ad_support", 27: "ad_alche", 28: "ad_noble", 29: "ad_dragon",
}

def trim(im):
    bb = im.getbbox()
    return im.crop(bb) if bb else im

def squash(im, fy, dx=0, dy=0):
    """vertical squash by factor fy, anchored at feet; optional shift."""
    w, h = im.size
    nh = max(1, int(round(h * fy)))
    s = im.resize((w, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (w + abs(dx), h), (0, 0, 0, 0))
    canvas.alpha_composite(s, (max(0, dx), h - nh + dy))
    return trim(canvas)

def shear_top(im, k):
    """lean: top shifted horizontally by k*height (feet fixed)."""
    w, h = im.size
    pad = int(abs(k) * h) + 2
    canvas = Image.new("RGBA", (w + 2 * pad, h), (0, 0, 0, 0))
    canvas.alpha_composite(im, (pad, 0))
    # affine: x' = x + k*(h - y)   -> coeffs (1, -k, k*h? ) PIL uses inverse map
    a, b, c = 1, k, -k * h
    d, e, f = 0, 1, 0
    canvas = canvas.transform(canvas.size, Image.AFFINE, (a, b, c, d, e, f),
                              resample=Image.BICUBIC)
    return trim(canvas)

for idx, name in MAP.items():
    src = os.path.join(CELLS, "c%02d.png" % idx)
    base = trim(Image.open(src).convert("RGBA"))
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    w, h = base.size

    poses = {}
    poses["idle"] = base
    poses["walkA"] = squash(base, 0.97, dx=-1)   # subtle step bob
    poses["walkB"] = squash(base, 0.97, dx=1)
    poses["work"] = shear_top(base, 0.06)        # lean into work
    poses["raise"] = squash(base, 1.0, dy=-max(2, h // 40))  # slight hop up
    poses["sleep"] = squash(base, 0.82)          # crouch / rest
    for pose, img in poses.items():
        img.save(os.path.join(d, pose + ".png"))

    # portrait: head + shoulders (big chibi head ~ top 44%)
    hb = base.getbbox()
    top, bot = hb[1], hb[3]
    cut = top + int((bot - top) * 0.46)
    head = trim(base.crop((hb[0], top, hb[2], cut)))
    head.save(os.path.join(d, "portrait.png"))
    print("done", name, "from c%02d" % idx, base.size)
print("ALL DONE", len(MAP))
