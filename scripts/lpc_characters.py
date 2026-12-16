#!/usr/bin/env python3
# LPC compositor -> proxmox-village character art.
# Run: python3 -I lpc_characters.py <lpc_spritesheets_dir> <out_art_dir>
import sys, os
from PIL import Image

LPC = sys.argv[1]
OUT = sys.argv[2]
SCALE = 6

def sheet(path):
    return Image.open(os.path.join(LPC, path)).convert("RGBA")

def south_row(im):
    return 2 if im.height // 64 >= 4 else 0

def frame(im, col):
    r = south_row(im)
    n = im.width // 64
    col = min(col, n - 1)
    return im.crop((col * 64, r * 64, col * 64 + 64, r * 64 + 64))

def hue_shift(im, deg):
    if deg % 360 == 0:
        return im
    r, g, b, a = im.split()
    hsv = Image.merge("RGB", (r, g, b)).convert("HSV")
    h, s, v = hsv.split()
    shift = int(round(deg / 360.0 * 255)) % 256
    h = h.point(lambda p: (p + shift) % 256)
    rgb = Image.merge("HSV", (h, s, v)).convert("RGB")
    r2, g2, b2 = rgb.split()
    return Image.merge("RGBA", (r2, g2, b2, a))

# pose -> (anim, column)
POSES = {
    "idle":  ("walk", 0),
    "walkA": ("walk", 2),
    "walkB": ("walk", 6),
    "work":  ("thrust", 3),
    "raise": ("spellcast", 5),
    "sleep": ("hurt", 5),
}

def layer_paths(torso_color, anim):
    return [
        ("body/bodies/female/%s.png" % anim, 0),
        ("legs/skirts/belle/thin/%s.png" % anim, 0),
        ("feet/boots/basic/thin/%s.png" % anim, 0),
        ("torso/clothes/blouse/female/%s/%s.png" % (anim, torso_color), 0),
        ("eyes/human/adult/neutral/%s/green.png" % anim, 0),
        ("hair/long/adult/%s.png" % anim, None),  # None => hue shift
    ]

def composite_frame(torso_color, hair_deg, anim, col):
    comp = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for path, hue in layer_paths(torso_color, anim):
        im = sheet(path)
        fr = frame(im, col)
        if hue is None:
            fr = hue_shift(fr, hair_deg)
        comp = Image.alpha_composite(comp, fr)
    return comp

# 20 residents: name, torso color, hair hue rotation (deg)
CHARS = [
    ("ad_sword",   "slate",    200),
    ("ad_goddess", "white",     40),
    ("ad_smith",   "brown",      0),
    ("ad_mage",    "purple",   270),
    ("ad_elf",     "forest",   110),
    ("ad_support", "sky",      190),
    ("ad_warrior", "red",      350),
    ("ad_rogue",   "charcoal", 230),
    ("ad_paladin", "navy",      50),
    ("ad_bard",    "teal",      20),
    ("ad_alche",   "green",    160),
    ("ad_beast",   "tan",       15),
    ("ad_spear",   "maroon",   340),
    ("ad_darkmg",  "charcoal", 290),
    ("ad_dancer",  "pink",     320),
    ("ad_priest",  "lavender", 260),
    ("ad_berserk", "red",        5),
    ("ad_spirit",  "lavender", 150),
    ("ad_captain", "blue",     210),
    ("ad_rookie",  "gray",      30),
]

def union_bbox(frames):
    box = None
    for f in frames:
        b = f.getbbox()
        if b is None:
            continue
        if box is None:
            box = list(b)
        else:
            box[0] = min(box[0], b[0]); box[1] = min(box[1], b[1])
            box[2] = max(box[2], b[2]); box[3] = max(box[3], b[3])
    return tuple(box) if box else (0, 0, 64, 64)

for name, color, deg in CHARS:
    d = os.path.join(OUT, name)
    os.makedirs(d, exist_ok=True)
    # build body poses sharing one union bbox so feet/center stay aligned
    raw = {}
    for pose, (anim, col) in POSES.items():
        raw[pose] = composite_frame(color, deg, anim, col)
    bbox = union_bbox(list(raw.values()))
    for pose, img in raw.items():
        cr = img.crop(bbox)
        up = cr.resize((cr.width * SCALE, cr.height * SCALE), Image.NEAREST)
        up.save(os.path.join(d, pose + ".png"))
    # portrait: head crop from idle (walk f0)
    idle = composite_frame(color, deg, "walk", 0)
    hb = idle.getbbox()
    top = hb[1]
    head = idle.crop((hb[0], top, hb[2], min(top + 22, 64)))
    head = head.crop(head.getbbox())
    ph = head.resize((head.width * SCALE, head.height * SCALE), Image.NEAREST)
    ph.save(os.path.join(d, "portrait.png"))
    print("done", name)
print("ALL DONE")
