#!/usr/bin/env python3
# Top-down dungeon floor background for proxmox-village.
# python3 -I dungeon_bg.py <out.png>
import sys, math, random
from PIL import Image, ImageDraw, ImageFilter

W, H = 1672, 941
TILE = 118
random.seed(7)

img = Image.new("RGBA", (W, H), (26, 24, 33, 255))
dr = ImageDraw.Draw(img)

def shade(base, d):
    return tuple(max(0, min(255, c + d)) for c in base[:3]) + (255,)

STONE = (74, 72, 86)      # cool grey-violet flagstone
GROUT = (34, 32, 42)

# flagstone grid
for gy in range(0, H, TILE):
    for gx in range(0, W, TILE):
        # per-tile value jitter
        v = random.randint(-14, 10)
        col = shade(STONE, v)
        x0, y0 = gx + 3, gy + 3
        x1, y1 = gx + TILE - 3, gy + TILE - 3
        dr.rectangle([x0, y0, x1, y1], fill=col)
        # bevel: light top-left, dark bottom-right
        dr.line([(x0, y0), (x1, y0)], fill=shade(col, 26), width=3)
        dr.line([(x0, y0), (x0, y1)], fill=shade(col, 20), width=3)
        dr.line([(x0, y1), (x1, y1)], fill=shade(col, -24), width=3)
        dr.line([(x1, y0), (x1, y1)], fill=shade(col, -24), width=3)
        # occasional crack
        if random.random() < 0.22:
            cx, cy = random.randint(x0 + 10, x1 - 10), random.randint(y0 + 10, y1 - 10)
            pts = [(cx, cy)]
            for _ in range(random.randint(2, 4)):
                cx += random.randint(-20, 20); cy += random.randint(-16, 16)
                pts.append((max(x0, min(x1, cx)), max(y0, min(y1, cy))))
            dr.line(pts, fill=shade(col, -30), width=2)
        # moss specks
        if random.random() < 0.16:
            for _ in range(random.randint(3, 8)):
                mx, my = random.randint(x0, x1), random.randint(y0, y1)
                dr.ellipse([mx, my, mx + random.randint(2, 5), my + random.randint(2, 5)],
                           fill=(58, 86, 54, 180))

# grout lines
for gy in range(0, H + TILE, TILE):
    dr.line([(0, gy), (W, gy)], fill=GROUT, width=5)
for gx in range(0, W + TILE, TILE):
    dr.line([(gx, 0), (gx, H)], fill=GROUT, width=5)

# ---- central magic summoning circle ----
cx, cy = W // 2, H // 2
circ = Image.new("RGBA", (W, H), (0, 0, 0, 0))
cd = ImageDraw.Draw(circ)
GLOW = (120, 180, 255)
for rr, wdt, al in [(230, 6, 200), (170, 4, 170), (120, 3, 150), (250, 3, 120)]:
    cd.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=GLOW + (al,), width=wdt)
# rune ticks around the outer ring
for k in range(24):
    a = k / 24 * 2 * math.pi
    x1 = cx + math.cos(a) * 205; y1 = cy + math.sin(a) * 205
    x2 = cx + math.cos(a) * 250; y2 = cy + math.sin(a) * 250
    cd.line([(x1, y1), (x2, y2)], fill=GLOW + (160,), width=3)
# inner triangle / sigil
for off in range(3):
    a0 = -math.pi / 2 + off * 2 * math.pi / 3
    pts = []
    for t in range(3):
        a = a0 + t * 2 * math.pi / 3
        pts.append((cx + math.cos(a) * 150, cy + math.sin(a) * 150))
    cd.line(pts + [pts[0]], fill=GLOW + (120,), width=3)
circ = circ.filter(ImageFilter.GaussianBlur(1.2))
glow = circ.filter(ImageFilter.GaussianBlur(14))
img = Image.alpha_composite(img, glow)
img = Image.alpha_composite(img, circ)

# ---- torches + warm glow in a ring near edges ----
dr = ImageDraw.Draw(img)
torch_pts = [(140, 140), (W - 140, 140), (140, H - 140), (W - 140, H - 140),
             (W // 2, 90), (W // 2, H - 90), (120, H // 2), (W - 120, H // 2)]
tlayer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
tl = ImageDraw.Draw(tlayer)
for (tx, ty) in torch_pts:
    tl.ellipse([tx - 70, ty - 70, tx + 70, ty + 70], fill=(255, 150, 40, 70))
tlayer = tlayer.filter(ImageFilter.GaussianBlur(26))
img = Image.alpha_composite(img, tlayer)
dr = ImageDraw.Draw(img)
for (tx, ty) in torch_pts:
    dr.rectangle([tx - 5, ty - 2, tx + 5, ty + 20], fill=(40, 30, 24, 255))     # bracket
    dr.ellipse([tx - 9, ty - 20, tx + 9, ty + 4], fill=(255, 190, 70, 255))     # flame
    dr.ellipse([tx - 5, ty - 26, tx + 5, ty - 6], fill=(255, 240, 160, 255))    # flame core

# ---- vignette ----
vig = Image.new("L", (W, H), 0)
vd = ImageDraw.Draw(vig)
vd.ellipse([-W * 0.25, -H * 0.25, W * 1.25, H * 1.25], fill=255)
vig = vig.filter(ImageFilter.GaussianBlur(160))
dark = Image.new("RGBA", (W, H), (8, 7, 12, 255))
inv = vig.point(lambda p: 255 - p)
dark.putalpha(inv.point(lambda p: int(p * 0.72)))
img = Image.alpha_composite(img, dark)

img.convert("RGB").save(sys.argv[1])
print("saved", sys.argv[1], img.size)
