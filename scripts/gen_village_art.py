# -*- coding: utf-8 -*-
"""
Proxmox Village - 오리지널 도트 캐릭터/배경 생성기 (여성 던전·판타지 모험가 20종).

특정 작품의 캐릭터를 베끼지 않은 '장르 느낌'의 오리지널 치비 캐릭터를 PIL 로 그려
web/art/<char>/{idle,work,walkA,walkB,raise,sleep,portrait}.png 와 background.png 를 만든다.
로직 해상도에서 그린 뒤 NEAREST 로 확대해 픽셀감을 유지한다.

  python3 scripts/gen_village_art.py           # 전체 생성
  python3 scripts/gen_village_art.py --sheet    # 검수용 콘택트시트만(contact_idle.png)
"""
import os, sys, math, random
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = os.path.join(ROOT, "web", "art")
S = 7  # 업스케일 배수

OUT = (38, 28, 46, 255)      # 공통 외곽선
WHITE = (255, 255, 255, 255)

def P(hexs, a=255):
    hexs = hexs.lstrip("#")
    return (int(hexs[0:2], 16), int(hexs[2:4], 16), int(hexs[4:6], 16), a)

def shade(c, d=-28):
    return (max(0, min(255, c[0]+d)), max(0, min(255, c[1]+d)), max(0, min(255, c[2]+d)), c[3])

def new(w, h):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)

def upscale_save(im, path):
    w, h = im.size
    big = im.resize((w*S, h*S), Image.NEAREST)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    big.save(path)

# ---- 공통 부품 (로직 좌표) --------------------------------------------------
# 치비 비율. 서 있는 스프라이트 기준 캔버스 LW x LH.
LW, LH = 40, 72

def oval(dr, box, fill, outline=OUT, ow=1):
    dr.ellipse(box, fill=fill, outline=outline, width=ow)

def rect(dr, box, fill, outline=OUT, ow=1):
    dr.rectangle(box, fill=fill, outline=outline, width=ow)

def draw_hair_back(dr, spec, cx, hy0, hy1, length):
    """머리 뒤로 흘러내리는 머리카락(긴 머리 느낌)."""
    hc = spec["hair"]; hs = shade(hc, -30)
    # 뒤쪽 큰 덩어리
    dr.ellipse([cx-13, hy0+3, cx+13, hy1+length], fill=hs, outline=OUT, width=1)

def draw_head(dr, spec, cx, top, look=0):
    """얼굴 + 앞머리. look: -1 왼쪽,0 정면,1 오른쪽."""
    skin = spec["skin"]; hc = spec["hair"]
    r = 12
    cy = top + r
    # 얼굴
    oval(dr, [cx-r, top, cx+r, top+2*r], skin)
    # 볼터치
    dr.ellipse([cx-9, cy+3, cx-5, cy+6], fill=P("ff9aa6", 150), outline=None)
    dr.ellipse([cx+5, cy+3, cx+9, cy+6], fill=P("ff9aa6", 150), outline=None)
    # 눈
    ex = 5; ey = cy+1; ew = 3; eh = 4
    eye = spec["eyes"]
    for sgn in (-1, 1):
        x = cx + sgn*ex + (look*2)
        dr.rectangle([x-ew//2, ey, x+ew//2, ey+eh], fill=eye, outline=OUT, width=1)
        dr.rectangle([x-ew//2, ey, x-ew//2+1, ey+1], fill=WHITE)  # 하이라이트
    # 입
    dr.rectangle([cx-1+look, cy+7, cx+1+look, cy+8], fill=shade(skin, -60), outline=None)
    # 앞머리 (이마 덮는 뱅)
    bang = spec["hair"]
    dr.ellipse([cx-r, top-2, cx+r, top+10], fill=bang, outline=OUT, width=1)
    # 옆머리
    dr.rectangle([cx-r, top+4, cx-r+3, top+2*r-2], fill=shade(bang,-10), outline=OUT, width=1)
    dr.rectangle([cx+r-3, top+4, cx+r, top+2*r-2], fill=shade(bang,-10), outline=OUT, width=1)
    return cy, r

def draw_legs(dr, spec, cx, hipY, stance=0):
    """stance: 0 서기, 1/2 걷기 두 프레임. 다리+부츠."""
    leg = spec.get("legs", P("f0d2b8"))
    boot = spec["boot"]
    topY = hipY; botY = hipY+12
    if stance == 0:
        offs = [(-5, 0), (5, 0)]
    elif stance == 1:
        offs = [(-8, -2), (4, 2)]   # 왼발 앞으로
    else:
        offs = [(-4, 2), (8, -2)]   # 오른발 앞으로
    for (dx, dz) in offs:
        x = cx+dx
        rect(dr, [x-2, topY, x+2, botY-3+dz], leg)
        rect(dr, [x-3, botY-4+dz, x+3, botY+dz], boot)  # 부츠

def draw_arms(dr, spec, cx, shY, pose="idle"):
    sleeve = spec["top"]; skin = spec["skin"]
    sh = shade(sleeve, -18)
    if pose == "raise":
        # 왼팔 들어올림
        rect(dr, [cx-13, shY-8, cx-9, shY+4], sh)
        oval(dr, [cx-14, shY-11, cx-8, shY-6], skin)
        rect(dr, [cx+9, shY, cx+13, shY+10], sh)
        oval(dr, [cx+9, shY+9, cx+14, shY+14], skin)
    elif pose == "work":
        # 양팔 앞으로 모음
        rect(dr, [cx-11, shY+1, cx-6, shY+9], sh)
        rect(dr, [cx+6, shY+1, cx+11, shY+9], sh)
        oval(dr, [cx-7, shY+7, cx-2, shY+12], skin)
        oval(dr, [cx+2, shY+7, cx+7, shY+12], skin)
    else:
        for sgn in (-1, 1):
            x = cx+sgn*10
            rect(dr, [x-2, shY, x+2, shY+11], sh)
            oval(dr, [x-2, shY+10, x+2, shY+14], skin)

def draw_body(dr, spec, cx, shY, hipY):
    top = spec["top"]; skirt = spec["skirt"]; trim = spec["trim"]
    # 상의
    rect(dr, [cx-8, shY, cx+8, hipY-4], top)
    # 트림(가슴 라인)
    dr.line([cx-8, shY+3, cx+8, shY+3], fill=trim, width=1)
    # 스커트(사다리꼴)
    dr.polygon([cx-7, hipY-5, cx+7, hipY-5, cx+11, hipY+5, cx-11, hipY+5],
               fill=skirt, outline=OUT)
    dr.line([cx-11, hipY+5, cx+11, hipY+5], fill=trim, width=1)

# ---- 장비(아키타입별) -------------------------------------------------------
def acc_halo(dr, cx, top):
    dr.ellipse([cx-9, top-6, cx+9, top-2], outline=P("ffe27a"), width=1)

def acc_hat_witch(dr, spec, cx, top):
    col = spec.get("hat", P("5a3b7a"))
    dr.polygon([cx-14, top+2, cx+14, top+2, cx+6, top-18], fill=col, outline=OUT)
    dr.rectangle([cx-15, top+1, cx+15, top+4], fill=shade(col,-20), outline=OUT)
    dr.ellipse([cx+3, top-20, cx+9, top-14], fill=col, outline=OUT)  # 접힌 끝

def acc_hood(dr, spec, cx, top):
    col = spec.get("hat", P("55617a"))
    dr.chord([cx-14, top-6, cx+14, top+20], 200, 340, fill=col, outline=OUT)

def acc_ears_elf(dr, skin, cx, top):
    dr.polygon([cx-12, top+10, cx-18, top+4, cx-11, top+14], fill=skin, outline=OUT)
    dr.polygon([cx+12, top+10, cx+18, top+4, cx+11, top+14], fill=skin, outline=OUT)

def acc_ears_cat(dr, hc, cx, top):
    dr.polygon([cx-9, top+1, cx-3, top+1, cx-6, top-8], fill=hc, outline=OUT)
    dr.polygon([cx+9, top+1, cx+3, top+1, cx+6, top-8], fill=hc, outline=OUT)

def acc_helm(dr, cx, top):
    dr.chord([cx-13, top-4, cx+13, top+16], 180, 360, fill=P("c7ccd6"), outline=OUT)
    dr.rectangle([cx-1, top-2, cx+1, top+12], fill=P("c7ccd6"), outline=OUT)

def acc_sword_back(dr, cx, shY):
    dr.line([cx+11, shY-10, cx+16, shY+14], fill=P("d9dde6"), width=2)
    dr.line([cx+9, shY+1, cx+15, shY-1], fill=P("8a6a3a"), width=2)

def acc_staff(dr, cx, shY):
    dr.line([cx+12, shY-12, cx+12, shY+16], fill=P("8a6a3a"), width=2)
    dr.ellipse([cx+9, shY-16, cx+15, shY-10], fill=P("7ad0ff"), outline=OUT)

def acc_bow(dr, cx, shY):
    dr.arc([cx-18, shY-8, cx-10, shY+16], 300, 60, fill=P("8a6a3a"), width=2)
    dr.line([cx-12, shY-6, cx-12, shY+14], fill=P("eeeeee"), width=1)

def acc_shield(dr, cx, shY):
    dr.ellipse([cx-18, shY, cx-9, shY+12], fill=P("b7452f"), outline=OUT)
    dr.line([cx-14, shY+2, cx-14, shY+10], fill=P("ffe27a"), width=1)

def acc_hammer(dr, cx, shY):
    dr.line([cx+12, shY-6, cx+12, shY+14], fill=P("8a6a3a"), width=2)
    dr.rectangle([cx+9, shY-11, cx+16, shY-5], fill=P("9aa0ab"), outline=OUT)

def acc_axe(dr, cx, shY):
    dr.line([cx+13, shY-10, cx+13, shY+15], fill=P("8a6a3a"), width=2)
    dr.polygon([cx+13, shY-10, cx+20, shY-6, cx+13, shY-2], fill=P("9aa0ab"), outline=OUT)

def acc_spear(dr, cx, shY):
    dr.line([cx+13, shY-14, cx+13, shY+16], fill=P("8a6a3a"), width=1)
    dr.polygon([cx+13, shY-18, cx+16, shY-12, cx+10, shY-12], fill=P("d9dde6"), outline=OUT)

def acc_book(dr, cx, shY):
    dr.rectangle([cx-16, shY+6, cx-9, shY+13], fill=P("3f6fb0"), outline=OUT)

def acc_lute(dr, cx, shY):
    dr.ellipse([cx+9, shY+4, cx+17, shY+14], fill=P("b5793f"), outline=OUT)
    dr.line([cx+16, shY+5, cx+20, shY-6], fill=P("8a6a3a"), width=2)

def acc_flask(dr, cx, shY):
    dr.polygon([cx-14, shY+5, cx-10, shY+5, cx-9, shY+12, cx-15, shY+12], fill=P("7ad0a0"), outline=OUT)

def acc_orb(dr, cx, shY):
    dr.ellipse([cx+10, shY+4, cx+17, shY+11], fill=P("c69bff"), outline=OUT)

def acc_cape(dr, spec, cx, shY, hipY):
    col = spec.get("cape", P("8a2f3a"))
    dr.polygon([cx-9, shY-1, cx+9, shY-1, cx+12, hipY+3, cx-12, hipY+3], fill=shade(col,-10), outline=OUT)

def acc_tail_cat(dr, hc, cx, hipY):
    dr.arc([cx+8, hipY-2, cx+22, hipY+14], 180, 330, fill=hc, width=2)

def acc_apron(dr, cx, shY, hipY):
    dr.rectangle([cx-6, shY+2, cx+6, hipY+3], fill=P("caa06a"), outline=OUT)

def acc_cross_staff(dr, cx, shY):
    dr.line([cx+12, shY-12, cx+12, shY+16], fill=P("ead7a0"), width=2)
    dr.line([cx+8, shY-8, cx+16, shY-8], fill=P("ead7a0"), width=2)

# ---- 캐릭터 조립 ------------------------------------------------------------
def draw_accessory(dr, spec, cx, top, shY, hipY, phase):
    a = spec["arch"]
    # 뒤쪽/머리 장비는 몸보다 먼저(이미 호출 순서로 처리). 여기선 위에 얹는 것들.
    if a == "goddess": acc_halo(dr, cx, top)
    elif a == "mage": acc_hat_witch(dr, spec, cx, top)
    elif a == "darkmage": acc_hat_witch(dr, spec, cx, top)
    elif a == "rogue": acc_hood(dr, spec, cx, top)
    elif a == "priest": acc_cross_staff(dr, cx, shY)
    elif a == "paladin": acc_helm(dr, cx, top)
    elif a == "elf": acc_ears_elf(dr, spec["skin"], cx, top)
    elif a == "beast": acc_ears_cat(dr, spec["hair"], cx, top)

def draw_hand_item(dr, spec, cx, shY, hipY):
    a = spec["arch"]
    if a in ("sword", "captain"): acc_sword_back(dr, cx, shY)
    elif a in ("mage", "darkmage", "spirit"): acc_staff(dr, cx, shY) if a!="spirit" else acc_orb(dr, cx, shY)
    elif a == "elf": acc_bow(dr, cx, shY)
    elif a == "warrior": acc_shield(dr, cx, shY)
    elif a == "smith": acc_hammer(dr, cx, shY)
    elif a == "berserker": acc_axe(dr, cx, shY)
    elif a == "spear": acc_spear(dr, cx, shY)
    elif a == "support": acc_book(dr, cx, shY)
    elif a == "bard": acc_lute(dr, cx, shY)
    elif a == "alchemist": acc_flask(dr, cx, shY)
    elif a == "priest": acc_cross_staff(dr, cx, shY)

def render_pose(spec, pose):
    im, dr = new(LW, LH)
    cx = LW//2
    top = 6
    shY = top+26
    hipY = shY+16
    # 뒤 머리
    draw_hair_back(dr, spec, cx, top, top+24, length=spec.get("hairlen", 10))
    # 망토(뒤)
    if spec["arch"] in ("captain", "paladin"):
        acc_cape(dr, spec, cx, shY, hipY)
    if spec["arch"] == "beast":
        acc_tail_cat(dr, spec["hair"], cx, hipY)
    # 등에 멘 무기(뒤)
    if spec["arch"] in ("sword", "captain", "elf", "berserker", "spear"):
        draw_hand_item(dr, spec, cx, shY, hipY)

    stance = 0
    if pose == "walkA": stance = 1
    elif pose == "walkB": stance = 2
    draw_legs(dr, spec, cx, hipY+5, stance)
    draw_body(dr, spec, cx, shY, hipY)
    if spec["arch"] == "smith": acc_apron(dr, cx, shY, hipY)
    draw_arms(dr, spec, cx, shY, pose if pose in ("raise","work") else "idle")
    look = 0
    cy, r = draw_head(dr, spec, cx, top, look)
    draw_accessory(dr, spec, cx, top, shY, hipY, 0)
    # 손에 드는 무기(앞)
    if spec["arch"] in ("mage","darkmage","spirit","warrior","smith","support","bard","alchemist","priest"):
        draw_hand_item(dr, spec, cx, shY, hipY)
    return im

def render_sleep(spec):
    # 누운 포즈 (가로로 길고 낮게)
    W, H = 64, 34
    im, dr = new(W, H)
    cx, cy = 40, 20
    # 몸(담요)
    dr.ellipse([14, 14, 54, 30], fill=spec["skirt"], outline=OUT)
    # 머리
    skin = spec["skin"]
    oval(dr, [8, 8, 26, 26], skin)
    # 머리카락
    dr.ellipse([6, 6, 24, 22], fill=spec["hair"], outline=OUT, width=1)
    # 눈 감음
    dr.line([15, 17, 19, 17], fill=OUT, width=1)
    # Z
    dr.text((44, 2), "z", fill=OUT)
    return im

def render_portrait(spec):
    W, H = 46, 52
    im, dr = new(W, H)
    cx = W//2; top = 8
    # 배경 둥근 뱃지
    dr.ellipse([3, 3, W-3, H+6], fill=P("f3ead8"), outline=OUT, width=1)
    draw_hair_back(dr, spec, cx, top, top+26, length=14)
    shY = top+28
    rect(dr, [cx-11, shY, cx+11, H], spec["top"])
    draw_head(dr, spec, cx, top, 0)
    draw_accessory(dr, spec, cx, top, shY, H, 0)
    return im

# ---- 캐릭터 명세(20종, 전원 여성) -------------------------------------------
def mkspec(skin, hair, eyes, top, skirt, trim, boot, arch, **kw):
    d = dict(skin=P(skin), hair=P(hair), eyes=P(eyes), top=P(top), skirt=P(skirt),
             trim=P(trim), boot=P(boot), arch=arch, legs=P("f0d2b8"))
    for k, v in kw.items():
        d[k] = P(v) if isinstance(v, str) else v
    return d

CHARS = {
    # name(폴더)        skin     hair     eyes     top      skirt    trim     boot     arch
    "ad_sword":  mkspec("f6d7bd","b5452f","6fa8d0","d9dde6","3a4a6a","ffe27a","5a3b2a","sword", hairlen=12),
    "ad_goddess":mkspec("f8ddc6","2b2f4a","7ad0ff","ffffff","8fa6d8","ffe27a","b0b7c6","goddess", hairlen=16),
    "ad_smith":  mkspec("e8c09a","8a5a2a","b06a3a","b5793f","6a4a2a","caa06a","3a2a1a","smith", hairlen=8),
    "ad_mage":   mkspec("f6d7bd","7a3bb0","c69bff","5a3b7a","3a2a5a","c69bff","2a2040","mage", hat="5a3b7a", hairlen=14),
    "ad_elf":    mkspec("f3e0c6","6fae6a","6fd0a0","6a9a5a","3a5a3a","d7e7b0","4a3a2a","elf", hairlen=16),
    "ad_support":mkspec("f6d7bd","d08fb0","b06a9a","e7c0d6","7a4a6a","ffe27a","5a3b4a","support", hairlen=12),
    "ad_warrior":mkspec("e8c09a","b5452f","d0a06a","9aa0ab","5a2f2a","ffe27a","3a2a2a","warrior", hairlen=10),
    "ad_rogue":  mkspec("f3dcc0","2f2a3a","7aa0b0","3a3a4a","20202f","8aa0c0","20202a","rogue", hat="40405a", hairlen=12),
    "ad_paladin":mkspec("f6d7bd","d7c27a","7ad0ff","c7ccd6","3a4a6a","ffe27a","5a5a6a","paladin", cape="2f4a8a", hairlen=12),
    "ad_bard":   mkspec("f6d7bd","b5793f","9ad06a","b5452f","caa06a","ffe27a","6a4a2a","bard", hairlen=14),
    "ad_alche":  mkspec("f3e0c6","7ad0a0","6fd0a0","cfe7d6","3a5a4a","d7e7b0","3a4a3a","alchemist", hairlen=12),
    "ad_beast":  mkspec("f6d7bd","e59a3a","c0863a","e7b06a","6a4a2a","ffe27a","4a3a2a","beast", hairlen=10),
    "ad_spear":  mkspec("e8c09a","3a6a8a","7ad0ff","6a8ab0","3a4a5a","d7e7f0","2a3a4a","spear", hairlen=12),
    "ad_darkmg": mkspec("e6c6b0","2a2a3a","c69bff","2a2a3a","1a1a2a","8a6ac0","1a1a24","darkmage", hat="2a2a3a", hairlen=16),
    "ad_dancer": mkspec("e8c09a","b03a6a","d06a9a","d06a9a","8a2f5a","ffe27a","6a2f4a","dancer", hairlen=16),
    "ad_priest": mkspec("f8ddc6","e7dcc0","7ad0ff","e7e0d0","8a8a9a","ffe27a","9a9aa6","priest", hairlen=14),
    "ad_berserk":mkspec("e8c09a","c23a2a","d0a06a","7a2f2a","4a2a2a","ffb07a","3a2020","berserker", hairlen=12),
    "ad_spirit": mkspec("f6d7bd","6a7ad0","9bb0ff","9ba0e0","4a4a7a","c0c6ff","3a3a5a","spirit", hairlen=16),
    "ad_captain":mkspec("f6d7bd","d7c27a","6fa8d0","b7452f","3a3a4a","ffe27a","3a2a2a","captain", cape="8a2f3a", hairlen=12),
    "ad_rookie": mkspec("f6d7bd","6a4a2a","9ad06a","7aa05a","4a5a3a","ffe27a","5a3b2a","rookie", hairlen=12),
}

POSES = ["idle", "work", "walkA", "walkB", "raise", "sleep", "portrait"]

# ---- 배경: 던전 도시 광장 (오리지널) ---------------------------------------
def _lerp(a, b, t):
    return tuple(int(a[i]+(b[i]-a[i])*t) for i in range(3))

def build_background():
    """탑다운 던전 광장: 화면 전체가 돌바닥이라 주민이 어디 서 있어도 자연스럽다.
    위쪽 가장자리에 던전 입구(빛나는 아치) + 성벽, 바닥엔 마법진·횃불·상자 등."""
    BS = 4
    W, H = 418, 235
    im = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    dr = ImageDraw.Draw(im)

    # 돌바닥 타일(전체)
    random.seed(11)
    floor_a, floor_b, grout = (74, 72, 90), (96, 94, 114), (54, 52, 68)
    TS = 14
    for ty in range(0, H, TS):
        for tx in range(0, W, TS):
            off = TS//2 if (ty//TS) % 2 else 0
            x0 = tx+off
            base = _lerp(floor_a, floor_b, random.random())
            dr.rectangle([x0, ty, x0+TS-1, ty+TS-1], fill=base, outline=grout)
            # 약간의 얼룩/이끼
            if random.random() < 0.12:
                dr.point((x0+random.randint(2, TS-3), ty+random.randint(2, TS-3)),
                         fill=(70, 96, 76))

    wallY = 52            # 상단 성벽 높이
    # 성벽(상단) — 던전 구역 느낌
    for y in range(0, wallY):
        t = y/wallY
        dr.line([(0, y), (W, y)], fill=_lerp((30, 28, 44), (52, 50, 70), t))
    random.seed(5)
    for by in range(0, wallY-6, 9):
        for bx in range(0, W, 16):
            off = 8 if (by//9) % 2 else 0
            dr.rectangle([bx+off, by, bx+off+14, by+7], fill=_lerp((40,38,56),(58,56,78),random.random()), outline=(28,26,40))

    # 던전 입구(중앙 아치 + 빛)
    cx = W//2
    dr.rectangle([cx-30, 8, cx+30, wallY+6], fill=(34, 32, 48), outline=(22,20,34))
    dr.chord([cx-24, 6, cx+24, wallY+22], 180, 360, fill=(18, 20, 34), outline=(120,150,210))
    # 아치 안의 던전 빛(푸른 발광)
    for r, a in ((22, 40), (16, 80), (10, 150)):
        dr.chord([cx-r, 10, cx+r, wallY+20], 180, 360, fill=(90, 150, 255, a))
    dr.ellipse([cx-5, wallY-6, cx+5, wallY+4], fill=(190, 220, 255))
    # 입구 양쪽 횃불
    for fx in (cx-40, cx+40):
        dr.rectangle([fx-2, wallY-2, fx+2, wallY+10], fill=(70, 56, 44), outline=(40,32,24))
        dr.ellipse([fx-5, wallY-12, fx+5, wallY], fill=(255, 170, 70))
        dr.ellipse([fx-3, wallY-16, fx+3, wallY-4], fill=(255, 226, 150))

    # 중앙 마법진(소환진) — 광장 중심 장식
    mcx, mcy = cx, int(H*0.60)
    for rr, col in ((46, (70,110,170)), (40, (90,140,210)), (30, (120,170,240))):
        dr.ellipse([mcx-rr, mcy-rr//2, mcx+rr, mcy+rr//2], outline=col, width=1)
    for k in range(8):   # 룬 점
        ang = k*math.pi/4
        px = mcx+int(42*math.cos(ang)); py = mcy+int(20*math.sin(ang))
        dr.rectangle([px-1, py-1, px+1, py+1], fill=(150, 190, 255))

    # 바닥 소품: 횃불 기둥 몇 개 + 상자/배럴(가장자리)
    random.seed(9)
    for (fx, fy) in [(40, 150), (W-40, 150), (70, H-30), (W-70, H-30)]:
        dr.rectangle([fx-2, fy, fx+2, fy+16], fill=(66, 52, 40), outline=(38,30,22))
        dr.ellipse([fx-5, fy-10, fx+5, fy+2], fill=(255, 170, 70))
        dr.ellipse([fx-3, fy-14, fx+3, fy-2], fill=(255, 228, 150))
    for (bx2, by2) in [(24, 96), (W-30, 110), (30, H-60)]:
        dr.rectangle([bx2, by2, bx2+12, by2+12], fill=(120, 92, 58), outline=(70,52,34))
        dr.line([bx2, by2+6, bx2+12, by2+6], fill=(70,52,34))
        dr.line([bx2+6, by2, bx2+6, by2+12], fill=(70,52,34))

    big = im.resize((W*BS, H*BS), Image.NEAREST)
    big.convert("RGBA").save(os.path.join(ART, "background.png"))
    print("background", big.size)

def build_all(only_sheet=False):
    names = list(CHARS.keys())
    if only_sheet:
        cols = 10
        rows = (len(names)+cols-1)//cols
        cell = LW*S
        sheet = Image.new("RGBA", (cols*cell, rows*(LH*S+20)), (30,36,52,255))
        for i, n in enumerate(names):
            im = render_pose(CHARS[n], "idle").resize((LW*S, LH*S), Image.NEAREST)
            x = (i % cols)*cell; y = (i//cols)*(LH*S+20)
            sheet.alpha_composite(im, (x, y))
        sheet.save(os.path.join(ROOT, "scripts", "contact_idle.png"))
        # 포트레이트 시트
        ps = Image.new("RGBA", (cols*46*S, rows*52*S), (30,36,52,255))
        for i, n in enumerate(names):
            im = render_portrait(CHARS[n]).resize((46*S,52*S), Image.NEAREST)
            ps.alpha_composite(im, ((i%cols)*46*S, (i//cols)*52*S))
        ps.save(os.path.join(ROOT, "scripts", "contact_portrait.png"))
        print("contact sheets written")
        return
    for n, spec in CHARS.items():
        d = os.path.join(ART, n)
        for pose in POSES:
            if pose == "sleep":
                im = render_sleep(spec)
            elif pose == "portrait":
                im = render_portrait(spec)
            else:
                im = render_pose(spec, pose)
            upscale_save(im, os.path.join(d, pose+".png"))
        print("ok", n)
    print("chars:", list(CHARS.keys()))

if __name__ == "__main__":
    build_all(only_sheet="--sheet" in sys.argv)
