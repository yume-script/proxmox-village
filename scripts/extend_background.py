#!/usr/bin/env python3
# Extend the village background outward: village art centered in a 2x canvas,
# grassy outskirts (roads leading out, trees, vignette) around it. The outskirts
# are off-screen in normal play; they hold characters "sent outside".
# python3 -I bg_extend.py <village.png> <out.png>
import sys, random, math
from PIL import Image, ImageDraw, ImageFilter

V = Image.open(sys.argv[1]).convert("RGBA")
VW, VH = V.size
EW, EH = VW * 2, VH * 2
VX, VY = (EW - VW) // 2, (EH - VH) // 2
random.seed(11)

GRASS = (120, 173, 74)
GLT = (168, 198, 92)
GDK = (92, 146, 66)
ROAD = (234, 196, 126)
ROADE = (203, 170, 104)

E = Image.new("RGBA", (EW, EH), GRASS + (255,))
dr = ImageDraw.Draw(E)

# mottled grass
for _ in range(2600):
    x, y = random.randint(0, EW), random.randint(0, EH)
    r = random.randint(16, 70)
    col = random.choice([GLT, GDK, GRASS])
    a = random.randint(22, 55)
    dr.ellipse([x - r, y - r // 2, x + r, y + r // 2], fill=col + (a,))

# roads out from each village edge midpoint
cx, cy = EW // 2, EH // 2
RW = 150
def road(x0, y0, x1, y1):
    if x0 == x1:
        dr.rectangle([x0 - RW // 2, min(y0, y1), x0 + RW // 2, max(y0, y1)], fill=ROAD + (255,))
        dr.rectangle([x0 - RW // 2, min(y0, y1), x0 - RW // 2 + 6, max(y0, y1)], fill=ROADE + (255,))
        dr.rectangle([x0 + RW // 2 - 6, min(y0, y1), x0 + RW // 2, max(y0, y1)], fill=ROADE + (255,))
    else:
        dr.rectangle([min(x0, x1), y0 - RW // 2, max(x0, x1), y0 + RW // 2], fill=ROAD + (255,))
        dr.rectangle([min(x0, x1), y0 - RW // 2, max(x0, x1), y0 - RW // 2 + 6], fill=ROADE + (255,))
        dr.rectangle([min(x0, x1), y0 + RW // 2 - 6, max(x0, x1), y0 + RW // 2], fill=ROADE + (255,))
road(cx, VY, cx, 0)              # top
road(cx, VY + VH, cx, EH)        # bottom
road(VX, cy, 0, cy)             # left
road(VX + VW, cy, EW, cy)       # right

# trees — denser toward the outer frame, avoid village rect + roads
def tree(x, y, s):
    dr.ellipse([x - s, y - s * 0.35, x + s, y + s * 0.5], fill=(40, 70, 40, 70))   # shadow
    dr.ellipse([x - s, y - s * 1.6, x + s, y + s * 0.3], fill=(44, 92, 52, 255))    # canopy
    dr.ellipse([x - s * 0.7, y - s * 1.7, x + s * 0.5, y - s * 0.4], fill=(70, 128, 70, 255))
    dr.ellipse([x - s * 0.45, y - s * 1.7, x + s * 0.1, y - s * 0.9], fill=(120, 170, 96, 220))

def in_village(x, y):
    return VX - 40 < x < VX + VW + 40 and VY - 40 < y < VY + VH + 40
def on_road(x, y):
    return (abs(x - cx) < RW and (y < VY or y > VY + VH)) or \
           (abs(y - cy) < RW and (x < VX or x > VX + VW))

placed = 0
tries = 0
while placed < 150 and tries < 6000:
    tries += 1
    x, y = random.randint(20, EW - 20), random.randint(20, EH - 20)
    # probability higher near frame
    edge = min(x, EW - x, y, EH - y)
    if edge > EW * 0.16 and random.random() < 0.7:
        continue
    if in_village(x, y) or on_road(x, y):
        continue
    tree(x, y, random.randint(26, 46))
    placed += 1

# a few rocks / flower specks
for _ in range(240):
    x, y = random.randint(0, EW), random.randint(0, EH)
    if in_village(x, y):
        continue
    if random.random() < 0.5:
        dr.ellipse([x, y, x + random.randint(6, 14), y + random.randint(5, 10)], fill=(150, 150, 158, 220))
    else:
        c = random.choice([(240, 240, 250), (245, 210, 90), (230, 140, 180), (170, 140, 220)])
        dr.ellipse([x, y, x + 5, y + 5], fill=c + (230,))

# vignette toward the outer edge (forest shade)
vig = Image.new("L", (EW, EH), 0)
ImageDraw.Draw(vig).ellipse([-EW * 0.18, -EH * 0.18, EW * 1.18, EH * 1.18], fill=255)
vig = vig.filter(ImageFilter.GaussianBlur(220))
dark = Image.new("RGBA", (EW, EH), (18, 32, 20, 255))
dark.putalpha(vig.point(lambda p: int((255 - p) * 0.6)))
E = Image.alpha_composite(E, dark)

# feather the village's outer border so the rectangle seam softens
feat = V.copy()
mask = Image.new("L", (VW, VH), 255)
md = ImageDraw.Draw(mask)
F = 34
for i in range(F):
    a = int(255 * (i / F))
    md.rectangle([i, i, VW - 1 - i, VH - 1 - i], outline=a)
feat.putalpha(Image.composite(feat.split()[3], Image.new("L", (VW, VH), 0), mask) if False else mask)
E.alpha_composite(feat, (VX, VY))
# then paste the crisp village center on top (keep interior pristine, only border feathered)
inner = V.crop((F, F, VW - F, VH - F))
E.alpha_composite(inner, (VX + F, VY + F))

E.convert("RGB").save(sys.argv[2])
print("saved", sys.argv[2], E.size, "village at", (VX, VY, VW, VH))
