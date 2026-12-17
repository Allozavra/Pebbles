"""
Pebbles — lightweight desktop frog pond widget (Python + Tkinter + Pillow).
"""

import colorsys
import ctypes
from ctypes import wintypes
from datetime import datetime
import glob
import json
import math
import os
import random
import sys
import time
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw

if hasattr(sys, "_MEIPASS"):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
FROG_DIR = os.path.join(ASSETS_DIR, "frog")
POND_DIR = os.path.join(ASSETS_DIR, "pond")
PAT_EFFECT_DIR = os.path.join(ASSETS_DIR, "effects", "pat")

SAVE_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Pebbles")
SAVE_PATH = os.path.join(SAVE_DIR, "pond_state.json")
MAX_MEMORY_FROGS = 60
MAX_RESIDENTS = 8

SCALE = 1.5
W, H = 320, 200
WIN_W, WIN_H = int(W * SCALE), int(H * SCALE)


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class LayeredWindowRenderer:
    """Native Win32 per-pixel alpha renderer via UpdateLayeredWindow (zero magenta key!)."""
    def __init__(self, hwnd: int, width: int, height: int):
        self.hwnd = hwnd
        self.width = width
        self.height = height
        self.user32 = ctypes.windll.user32
        self.gdi32 = ctypes.windll.gdi32

        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        style = self.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        self.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)

        self.hdc_screen = self.user32.GetDC(0)
        self.hdc_mem = self.gdi32.CreateCompatibleDC(self.hdc_screen)

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = width
        bmi.biHeight = -height  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        self.bits = ctypes.c_void_p()
        self.hbm = self.gdi32.CreateDIBSection(
            self.hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0
        )
        self.gdi32.SelectObject(self.hdc_mem, self.hbm)

        self.pt_src = wintypes.POINT(0, 0)
        self.size = wintypes.SIZE(width, height)
        self.blend = _BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, AC_SRC_ALPHA

    def update(self, rgba_img: Image.Image, win_x: int, win_y: int):
        raw = rgba_img.convert("RGBa").tobytes("raw", "BGRa")
        ctypes.memmove(self.bits, raw, len(raw))
        pt_dst = wintypes.POINT(int(win_x), int(win_y))
        self.user32.UpdateLayeredWindow(
            self.hwnd,
            self.hdc_screen,
            ctypes.byref(pt_dst),
            ctypes.byref(self.size),
            self.hdc_mem,
            ctypes.byref(self.pt_src),
            0,
            ctypes.byref(self.blend),
            2,  # ULW_ALPHA
        )

    def close(self):
        try:
            self.gdi32.DeleteObject(self.hbm)
            self.gdi32.DeleteDC(self.hdc_mem)
            self.user32.ReleaseDC(0, self.hdc_screen)
        except Exception:
            pass

# 24-hour pond color keyframes: (hour, water_rgb, ripple_rgb, splash_rgb)
TIME_KEYFRAMES = [
    (0.0,  (46,  66,  108), (128, 168, 224), (172, 204, 248)),  # Midnight (dreamy indigo)
    (5.5,  (124, 128, 174), (255, 206, 214), (255, 228, 234)),  # Dawn (rose-lavender mist)
    (8.5,  (88,  178, 168), (204, 246, 238), (232, 255, 250)),  # Morning (sage turquoise)
    (13.0, (78,  172, 196), (206, 244, 252), (234, 252, 255)),  # Midday (serene lagoon)
    (18.0, (132, 108, 146), (255, 198, 146), (255, 226, 186)),  # Sunset (twilight plum & warm amber)
    (21.0, (62,  86,  136), (154, 186, 234), (192, 216, 250)),  # Dusk (calm periwinkle)
    (24.0, (46,  66,  108), (128, 168, 224), (172, 204, 248)),  # Wrap to Midnight
]


# Exact lookup table for art/pebbles_tech.gpl -> (channel_idx 0..3, tone_idx 0..3)
# Channels: 0=Primary, 1=Secondary, 2=Accent, 3=Detail.
# Tones:    0=Highlight, 1=Base, 2=Shadow, 3=Outline/Deep.
# Row 5 (Fixed) & any unlisted RGB (e.g. tongue red) stay untouched!
TECH_PALETTE: dict[tuple[int, int, int], tuple[int, int]] = {
    # Row 1: Primary (Leaf/Sage Green)
    (194, 232, 155): (0, 0),
    (118, 184, 108): (0, 1),
    ( 68, 130,  90): (0, 2),
    ( 36,  74,  60): (0, 3),
    # Row 2: Secondary (Warm Cream/Sand)
    (255, 247, 214): (1, 0),
    (242, 216, 155): (1, 1),
    (201, 158, 103): (1, 2),
    (125,  87,  56): (1, 3),
    # Row 3: Accent (Soft Coral/Berry)
    (255, 181, 168): (2, 0),
    (230, 110, 103): (2, 1),
    (240, 120, 113): (2, 1),  # Slight variant in Color stencil -> Accent Base
    (173,  62,  79): (2, 2),
    ( 94,  32,  52): (2, 3),
    # Row 4: Detail (Sky/Periwinkle)
    (205, 232, 255): (3, 0),
    (125, 178, 232): (3, 1),
    ( 77, 116, 184): (3, 2),
    ( 45,  63, 115): (3, 3),
}

# Hand-crafted 4-tone pixel-art color ramps: (Highlight, Base, Shadow, Outline)
# Each ramp has intentional hue-shifting from warm light to cool/deep shadow.
COLOR_RAMPS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    # Greens
    "leaf":       ((194, 232, 155), (118, 184, 108), ( 68, 130,  90), ( 36,  74,  60)),
    "mint":       ((202, 248, 224), (118, 214, 178), ( 62, 156, 140), ( 32,  86,  86)),
    "moss":       ((184, 212, 142), (126, 158,  92), ( 78, 108,  72), ( 42,  62,  48)),
    "jade":       ((156, 232, 206), ( 72, 178, 156), ( 40, 118, 118), ( 22,  66,  74)),
    "lime":       ((226, 246, 148), (166, 214,  88), ( 98, 156,  68), ( 50,  88,  46)),
    # Warm & Earthy
    "cream":      ((255, 247, 214), (242, 216, 155), (201, 158, 103), (125,  87,  56)),
    "peach":      ((255, 222, 198), (246, 166, 138), (204, 106,  98), (122,  54,  62)),
    "coral":      ((255, 181, 168), (230, 110, 103), (173,  62,  79), ( 94,  32,  52)),
    "strawberry": ((255, 190, 206), (238, 114, 146), (178,  64, 106), (102,  32,  66)),
    "terracotta": ((244, 184, 144), (208, 118,  82), (154,  70,  58), ( 88,  38,  38)),
    "honey":      ((255, 238, 162), (244, 194,  82), (202, 132,  54), (118,  68,  34)),
    "apricot":    ((255, 214, 156), (246, 154,  84), (198,  94,  62), (114,  48,  42)),
    "cinnamon":   ((218, 176, 144), (168, 118,  88), (116,  74,  62), ( 68,  42,  40)),
    "sand":       ((242, 232, 206), (208, 192, 158), (156, 136, 110), ( 92,  76,  64)),
    # Cool & Dreamy
    "sky":        ((205, 232, 255), (125, 178, 232), ( 77, 116, 184), ( 45,  63, 115)),
    "lagoon":     ((172, 238, 248), ( 84, 194, 218), ( 48, 130, 168), ( 28,  72, 108)),
    "cobalt":     ((164, 202, 255), ( 88, 136, 224), ( 56,  84, 168), ( 34,  46, 104)),
    "lavender":   ((228, 208, 255), (178, 146, 228), (122,  92, 178), ( 68,  48, 112)),
    "lilac":      ((248, 206, 242), (218, 148, 208), (162,  92, 160), ( 92,  48,  98)),
    "plum":       ((198, 156, 206), (138,  88, 154), ( 90,  52, 110), ( 50,  28,  68)),
    "midnight":   ((138, 164, 218), ( 78, 102, 162), ( 48,  64, 116), ( 28,  36,  72)),
    # Neutrals
    "pebble":     ((218, 222, 218), (164, 170, 168), (112, 118, 122), ( 62,  66,  74)),
    "pearl":      ((255, 253, 248), (232, 228, 222), (186, 180, 182), (116, 108, 118)),
    "charcoal":   ((142, 146, 158), ( 94,  98, 112), ( 60,  62,  76), ( 34,  34,  46)),
}

RAMP_GROUPS = {
    "light":   ["cream", "sand", "pearl", "mint", "peach", "honey", "sky", "lavender", "lilac", "lime"],
    "mid":     ["leaf", "jade", "moss", "coral", "strawberry", "terracotta", "apricot", "lagoon", "cobalt", "pebble", "cinnamon"],
    "dark":    ["midnight", "plum", "charcoal", "moss", "cinnamon", "cobalt", "jade"],
    "accents": ["coral", "strawberry", "honey", "apricot", "peach", "sky", "lagoon", "lavender", "lilac", "mint", "lime", "cream"],
    "details": ["sky", "honey", "coral", "mint", "lavender", "apricot", "strawberry", "lagoon", "cream", "lime"],
}


def generate_frog_ramp_names() -> list[str]:
    """Pick 4 cohesive, artist-curated color ramps [Primary, Secondary, Accent, Detail]
    so every frog looks hand-painted with clear contrast and zero muddy colors."""
    # Occasional iconic default frog palette
    if random.random() < 0.08:
        return ["leaf", "cream", "coral", "sky"]

    # Pick primary across rich, light, and deep frogs
    tier = random.choices(("mid", "light", "dark"), weights=(55, 25, 20))[0]
    p_name = random.choice(RAMP_GROUPS[tier])

    # Pair secondary for crisp contrast against primary
    if tier == "light":
        sec_pool = [r for r in RAMP_GROUPS["mid"] + RAMP_GROUPS["dark"] if r != p_name]
    elif tier == "dark":
        sec_pool = [r for r in RAMP_GROUPS["light"] + ["coral", "lagoon", "apricot"] if r != p_name]
    else:
        # Mid primary looks super cozy with light/cream or contrasting accent secondary
        sec_pool = [r for r in RAMP_GROUPS["light"] + ["cream", "cream", "pearl", "peach"] if r != p_name]
    s_name = random.choice(sec_pool)

    # Pick vibrant distinct accent (for mutations & 3rd pattern color)
    acc_pool = [r for r in RAMP_GROUPS["accents"] if r not in (p_name, s_name)]
    a_name = random.choice(acc_pool)

    # Pick bright legible detail (for eyes & fine accents)
    det_pool = [r for r in RAMP_GROUPS["details"] if r not in (p_name,)]
    d_name = random.choice(det_pool)

    return [p_name, s_name, a_name, d_name]


def remap_tech_sprite(
    img: Image.Image,
    ramps: tuple[tuple, tuple, tuple, tuple],
) -> Image.Image:
    """Remap any sprite painted with art/pebbles_tech.gpl to the frog's 4 color ramps.
    Fixed Row-5 colors and unlisted colors (like tongue red) stay untouched."""
    src = img.convert("RGBA")
    px = src.load()
    w, h = src.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    opx = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if not a:
                continue
            hit = TECH_PALETTE.get((r, g, b))
            if hit is not None:
                ch, tone = hit
                nr, ng, nb = ramps[ch][tone]
                opx[x, y] = (nr, ng, nb, a)
            else:
                opx[x, y] = (r, g, b, a)
    return out


def _lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def get_pond_colors_for_hour(hour: float):
    hour = hour % 24.0
    for i in range(len(TIME_KEYFRAMES) - 1):
        h0, w0, r0, s0 = TIME_KEYFRAMES[i]
        h1, w1, r1, s1 = TIME_KEYFRAMES[i + 1]
        if h0 <= hour <= h1:
            t = (hour - h0) / (h1 - h0) if h1 > h0 else 0.0
            return _lerp_rgb(w0, w1, t), _lerp_rgb(r0, r1, t), _lerp_rgb(s0, s1, t)
    _, w0, r0, s0 = TIME_KEYFRAMES[0]
    return w0, r0, s0


def get_max_luma(img: Image.Image) -> int:
    src = img.convert("RGBA")
    mx = max((r for r, _, _, a in src.getdata() if a > 0), default=255)
    return mx if mx > 0 else 255


def tint_grayscale(img: Image.Image, rgb: tuple[int, int, int], max_luma: int | None = None) -> Image.Image:
    """Normalize grayscale luminance to its peak and tint cleanly, preserving alpha."""
    r_t, g_t, b_t = rgb
    src = img.convert("RGBA")
    if max_luma is None:
        max_luma = get_max_luma(src)
    px = src.load()
    w, h = src.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    opx = out.load()
    for y in range(h):
        for x in range(w):
            r, _, _, a = px[x, y]
            if a:
                f = min(1.0, r / max_luma)
                opx[x, y] = (int(r_t * f), int(g_t * f), int(b_t * f), a)
    return out


def make_wobbly_water_frame(
    water_raw: Image.Image,
    rgb: tuple[int, int, int],
    max_luma: int,
    phase: float,
    amp: float = 1.5,
) -> Image.Image:
    """Create a tinted water frame whose internal color-band boundaries gently wobble
    while keeping the pond's outer shore silhouette rock-solid."""
    r_t, g_t, b_t = rgb
    src = water_raw.convert("RGBA")
    px = src.load()
    w, h = src.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    opx = out.load()

    for y in range(h):
        dx = int(round(math.sin(y * 0.16 + phase) * amp))
        for x in range(w):
            orig_r, _, _, a = px[x, y]
            if not a:
                continue
            sx = x + dx
            if 0 <= sx < w and px[sx, y][3] > 200:
                luma = px[sx, y][0]
            else:
                luma = orig_r
            f = min(1.0, luma / max_luma)
            opx[x, y] = (int(r_t * f), int(g_t * f), int(b_t * f), a)
    return out


def tint_emotion_frame(
    img: Image.Image,
    palette: tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]],
    has_two_tones: bool,
) -> Image.Image:
    """Colorize a Pat emotion silhouette/two-tone sprite using the frog's palette."""
    c_prim, c_sec, c_acc = palette
    src = img.convert("RGBA")
    px = src.load()
    w, h = src.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    opx = out.load()
    for y in range(h):
        for x in range(w):
            r, _, _, a = px[x, y]
            if a:
                if has_two_tones:
                    col = c_sec if r > 50 else c_acc
                else:
                    col = c_acc
                opx[x, y] = (col[0], col[1], col[2], a)
    return out


def composite_frog_layers(
    body_img: Image.Image,
    pattern_img: Image.Image,
    eyes_img: Image.Image,
    mouth_img: Image.Image,
    mutation_img: Image.Image | None,
    ramps: tuple[tuple, tuple, tuple, tuple],
) -> tuple[Image.Image, Image.Image]:
    """Composite a frog painted with art/pebbles_tech.gpl:
    - Body supplies silhouette, outline (tone 3), and shading tone (0..2).
    - Color pattern switches the channel (Primary/Secondary/Accent/Detail) while
      inheriting Body's exact lighting tone and clipping cleanly inside Body.
    - Mutation, Eyes, and Mouth remap all 4 tech-palette channels while preserving Fixed colors.
    Returns (body_and_mutation_layer, crisp_face_layer)."""
    w, h = body_img.size
    bpx = body_img.convert("RGBA").load()
    ppx = pattern_img.convert("RGBA").load()

    body_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fpx = body_layer.load()

    for y in range(h):
        for x in range(w):
            br, bg, bb, ba = bpx[x, y]
            if not ba:
                continue
            b_hit = TECH_PALETTE.get((br, bg, bb))
            if b_hit is None:
                fpx[x, y] = (br, bg, bb, ba)
                continue

            ch, tone = b_hit
            # Keep outer Body outline (tone 3) unified in Primary Outline;
            # interior pixels (Highlight/Base/Shadow) inherit channel from Color pattern.
            if tone != 3:
                pr, pg, pb, pa = ppx[x, y]
                if pa:
                    p_hit = TECH_PALETTE.get((pr, pg, pb))
                    if p_hit is not None:
                        ch = p_hit[0]

            nr, ng, nb = ramps[ch][tone]
            fpx[x, y] = (nr, ng, nb, ba)

    if mutation_img is not None:
        mut_remapped = remap_tech_sprite(mutation_img, ramps)
        body_layer.alpha_composite(mut_remapped)

    face_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    face_layer.alpha_composite(remap_tech_sprite(eyes_img, ramps))
    face_layer.alpha_composite(remap_tech_sprite(mouth_img, ramps))

    return body_layer, face_layer


def load_folder_images_named(path: str) -> dict[str, Image.Image]:
    files = sorted(glob.glob(os.path.join(path, "*.png")))
    return {os.path.basename(p): Image.open(p).convert("RGBA") for p in files}


def extract_effect_frames(sheet: Image.Image) -> list[Image.Image]:
    """Extract centered animation frames cropped to their combined bounding box."""
    n = max(1, sheet.size[0] // W)
    raw_frames = [sheet.crop((i * W, 0, (i + 1) * W, H)) for i in range(n)]
    x0, y0, x1, y1 = W, H, 0, 0
    for fr in raw_frames:
        bb = fr.getbbox()
        if bb:
            x0 = min(x0, bb[0])
            y0 = min(y0, bb[1])
            x1 = max(x1, bb[2])
            y1 = max(y1, bb[3])
    if x1 <= x0 or y1 <= y0:
        return [Image.new("RGBA", (1, 1), (0, 0, 0, 0))]
    return [fr.crop((x0, y0, x1, y1)) for fr in raw_frames]


def slice_squash_stretch(img: Image.Image, dw: int, dh: int) -> Image.Image:
    """Squash/stretch a pixel-art sprite by removing/duplicating center rows & columns
    (9-slice style) so the 1px outer outline never disappears or doubles."""
    bb = img.getbbox()
    if not bb:
        return img.copy()
    x0, y0, x1, y1 = bb
    mid_x = (x0 + x1) // 2
    mid_y = (y0 + y1) // 2

    # 1. Horizontal adjustment around mid_x
    w, h = img.size
    if dw > 0:
        out_x = Image.new("RGBA", (w + dw, h), (0, 0, 0, 0))
        out_x.paste(img.crop((0, 0, mid_x, h)), (0, 0))
        col = img.crop((mid_x, 0, mid_x + 1, h))
        for i in range(dw):
            out_x.paste(col, (mid_x + i, 0))
        out_x.paste(img.crop((mid_x, 0, w, h)), (mid_x + dw, 0))
    elif dw < 0:
        cut = min(-dw, max(0, (x1 - x0) - 4))
        left_end = mid_x - cut // 2
        right_start = left_end + cut
        out_x = Image.new("RGBA", (w - cut, h), (0, 0, 0, 0))
        out_x.paste(img.crop((0, 0, left_end, h)), (0, 0))
        out_x.paste(img.crop((right_start, 0, w, h)), (left_end, 0))
    else:
        out_x = img.copy()

    # 2. Vertical adjustment around mid_y
    w2, h2 = out_x.size
    if dh > 0:
        out_y = Image.new("RGBA", (w2, h2 + dh), (0, 0, 0, 0))
        out_y.paste(out_x.crop((0, 0, w2, mid_y)), (0, 0))
        row = out_x.crop((0, mid_y, w2, mid_y + 1))
        for i in range(dh):
            out_y.paste(row, (0, mid_y + i))
        out_y.paste(out_x.crop((0, mid_y, w2, h2)), (0, mid_y + dh))
    elif dh < 0:
        cut = min(-dh, max(0, (y1 - y0) - 4))
        top_end = mid_y - cut // 2
        bot_start = top_end + cut
        out_y = Image.new("RGBA", (w2, h2 - cut), (0, 0, 0, 0))
        out_y.paste(out_x.crop((0, 0, w2, top_end)), (0, 0))
        out_y.paste(out_x.crop((0, bot_start, w2, h2)), (0, top_end))
    else:
        out_y = out_x

    return out_y


def make_shadow_sprite(w: int, h: int, alpha: int) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.ellipse((0, 0, w - 1, h - 1), fill=(18, 28, 48, alpha))
    return im


class EffectAnim:
    def __init__(self, x: int, y: int, speed: int = 5, big: bool = False):
        self.x = x
        self.y = y
        self.frame = 0
        self.tick = 0
        self.speed = speed
        self.big = big

    def update(self, max_frames: int) -> bool:
        self.tick += 1
        if self.tick >= self.speed:
            self.tick = 0
            self.frame += 1
        return self.frame < max_frames


class SunGlint:
    def __init__(self, x: int, y: int):
        self.x = x
        self.y = y
        self.age = 0
        self.max_age = random.randint(14, 28)

    def update(self) -> bool:
        self.age += 1
        return self.age < self.max_age

    def alpha(self) -> int:
        t = math.sin(math.pi * self.age / self.max_age)
        return int(170 * t)


class ShootingStar:
    def __init__(self, x: float, y: float):
        self.x = x
        self.y = y
        self.vx = random.choice((-1, 1)) * random.uniform(2.6, 3.8)
        self.vy = random.uniform(1.0, 1.8)
        self.age = 0
        self.max_age = random.randint(12, 18)

    def update(self) -> bool:
        self.x += self.vx
        self.y += self.vy
        self.age += 1
        return self.age < self.max_age


def apply_water_wobble(
    img: Image.Image,
    phase: float,
    mask_alpha: Image.Image,
    amp: float = 1.5,
) -> Image.Image:
    """Apply the exact same sinusoidal horizontal row wobble used on water.png
    to any water-surface reflection/shadow overlay, clipped to mask_alpha."""
    w, h = img.size
    wobbled = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for y in range(h):
        dx = int(round(math.sin(y * 0.16 + phase) * amp))
        row = img.crop((0, y, w, y + 1))
        wobbled.paste(row, (dx, y))
    clipped = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    clipped.paste(wobbled, (0, 0), mask_alpha)
    return clipped


def make_sun_reflection_sprite(is_dawn: bool) -> Image.Image:
    """Concentric chunky pixel-art round sun reflection with rich emotional colors."""
    w, h = 64, 56
    lw, lh = w // 2, h // 2
    cx, cy = lw // 2, lh // 2

    if is_dawn:
        # Tender rose-gold & blush-pink dawn
        rings = [
            (13, 10, (255, 126, 168, 52)),   # Wide blush halo
            ( 9,  7, (255, 174, 138, 112)),  # Warm coral-peach sun disc
            ( 5,  4, (255, 238, 196, 170)),  # Luminous cream-gold core
        ]
    else:
        # Rich crimson-amber & molten gold sunset
        rings = [
            (14, 11, (255, 86,  72,  64)),   # Fiery crimson-coral halo
            ( 9,  7, (255, 148, 56,  128)),  # Deep tangerine-gold sun disc
            ( 5,  4, (255, 228, 138, 185)),  # Molten warm sun core
        ]

    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for rx, ry, rgba in rings:
        mask = Image.new("L", (lw, lh), 0)
        ImageDraw.Draw(mask).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
        big_mask = mask.resize((w, h), Image.Resampling.NEAREST)
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        layer.paste(Image.new("RGBA", (w, h), rgba), (0, 0), big_mask)
        out.alpha_composite(layer)
    return out


def make_window_edge_dither_mask(width: int, height: int, margin_x: int = 30, margin_y: int = 20) -> Image.Image:
    """Solid 255 in the interior, Bayer-dithered fade ONLY along the window edges."""
    mask = Image.new("L", (width, height), 255)
    px = mask.load()
    for y in range(height):
        ey = min(y, height - 1 - y)
        fy = ey / margin_y if ey < margin_y else 1.0
        row_b = BAYER_4X4[y & 3]
        for x in range(width):
            ex = min(x, width - 1 - x)
            fx = ex / margin_x if ex < margin_x else 1.0
            edge_f = fx * fy
            if edge_f < 1.0:
                px[x, y] = 255 if edge_f > (row_b[x & 3] + 0.5) / 16.0 else 0
    return mask


def make_pixel_cloud_sprite(
    width: int,
    height: int,
    rgba: tuple[int, int, int, int],
) -> Image.Image:
    """Generate an organic, sculpted pixel-art cloud silhouette (multi-puff cluster,
    not a plain oval) by compositing varied puffs and trailing wisps on a chunky pixel grid."""
    # Draw at half resolution then upscale 2x NEAREST for authentic lumpy pixel-art edges
    lw, lh = max(16, width // 2), max(10, height // 2)
    mask = Image.new("L", (lw, lh), 0)
    mdraw = ImageDraw.Draw(mask)

    # Main undulating cloud spine (5-7 overlapping puffs of varied sizes & heights)
    n_puffs = random.randint(5, 7)
    for i in range(n_puffs):
        t = (i + 0.5) / n_puffs
        cx = int(lw * (0.14 + 0.72 * t) + random.uniform(-2.0, 2.0))
        arch = math.sin(t * math.pi)
        cy = int(lh * (0.62 - 0.24 * arch) + random.uniform(-2.0, 2.0))
        rx = int(lw * random.uniform(0.11, 0.20) * (0.65 + 0.5 * arch))
        ry = int(lh * random.uniform(0.20, 0.34) * (0.65 + 0.5 * arch))
        mdraw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)

    # Irregular bumpy underside & 1-2 detached tiny wispy puffs
    for _ in range(3):
        cx = random.randint(int(lw * 0.2), int(lw * 0.8))
        cy = random.randint(int(lh * 0.55), int(lh * 0.75))
        rx = random.randint(max(3, lw // 9), max(4, lw // 6))
        ry = random.randint(max(2, lh // 6), max(3, lh // 4))
        mdraw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)

    for _ in range(random.randint(1, 2)):
        side = random.choice((0.08, 0.90))
        wx = int(lw * side + random.uniform(-2, 2))
        wy = int(lh * random.uniform(0.42, 0.68))
        wrx = random.randint(2, 4)
        wry = random.randint(1, 3)
        mdraw.ellipse((wx - wrx, wy - wry, wx + wrx, wy + wry), fill=255)

    # Upscale mask with NEAREST for crisp pixel-art cloud contour
    big_mask = mask.resize((width, height), Image.Resampling.NEAREST)
    out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fill_img = Image.new("RGBA", (width, height), rgba)
    out.paste(fill_img, (0, 0), big_mask)
    return out


BAYER_4X4 = (
    ( 0,  8,  2, 10),
    (12,  4, 14,  6),
    ( 3, 11,  1,  9),
    (15,  7, 13,  5),
)


class CloudBlob:
    """Slowly drifting organic pixel-art cloud (pond shadow or smooth translucent mist)."""
    def __init__(self, kind: str = "shadow", start_x: float | None = None):
        self.kind = kind
        if kind == "mist":
            w = random.randint(175, 250)
            h = random.randint(58, 90)
            col = (224, 236, 248, random.randint(44, 62))
            self.sprite = make_pixel_cloud_sprite(w, h, col)
            self.vx = random.uniform(0.06, 0.13)
            self.y = random.uniform(50.0, 155.0)
        else:
            w = random.randint(76, 124)
            h = random.randint(34, 56)
            col = (16, 28, 54, random.randint(34, 48))
            self.sprite = make_pixel_cloud_sprite(w, h, col)
            self.vx = random.uniform(0.07, 0.14)
            self.y = random.uniform(50.0, 145.0)

        self.w = w
        self.h = h
        self.x = start_x if start_x is not None else float(-w - 10)
        self.vy = random.uniform(-0.01, 0.015)

    def update(self, wind_mult: float = 1.0) -> bool:
        self.x += self.vx * wind_mult
        self.y += self.vy * wind_mult
        return self.x < W + 24

    def composite_onto(self, target: Image.Image):
        dx = int(self.x)
        dy = int(self.y - self.h / 2)
        src_x0 = max(0, -dx)
        src_y0 = max(0, -dy)
        src_x1 = min(self.w, target.size[0] - dx)
        src_y1 = min(self.h, target.size[1] - dy)
        if src_x1 <= src_x0 or src_y1 <= src_y0:
            return
        crop = self.sprite.crop((src_x0, src_y0, src_x1, src_y1))
        target.alpha_composite(crop, (max(0, dx), max(0, dy)))


class Firefly:
    def __init__(self, x: float, y: float):
        self.x = x
        self.y = y
        self.phase = random.uniform(0, math.tau)
        self.vx = random.uniform(-0.25, 0.25)
        self.vy = random.uniform(-0.2, 0.2)

    def update(self):
        self.phase = (self.phase + 0.08) % math.tau
        self.vx += random.uniform(-0.04, 0.04)
        self.vy += random.uniform(-0.04, 0.04)
        self.vx = max(-0.45, min(0.45, self.vx))
        self.vy = max(-0.35, min(0.35, self.vy))
        self.x = max(35.0, min(W - 35.0, self.x + self.vx))
        self.y = max(40.0, min(H - 25.0, self.y + self.vy))


class Frog:
    # Subtle pixel-art breathing stages: (dw, dh, face_dy)
    BREATH_STAGES = [
        (-1,  1, -1),
        ( 0,  0,  0),
        ( 1, -1,  1),
        ( 2, -2,  1),
    ]
    SQUISH_STAGE = ( 3, -3,  2)  # On press / sleeping: squished flat
    DRAG_STAGE   = (-2,  3, -2)  # While dragged: stretched vertically

    # Personality presets: (name, breath_speed_range, idle_range, hop_speed, hop_arc, cursor_mode, sleep_chance)
    PERSONALITIES = [
        ("curious", (0.055, 0.080), (160, 320), 0.10, 11.0, "toward", 0.08),
        ("shy",     (0.065, 0.095), (180, 360), 0.12, 12.0, "away",   0.10),
        ("chill",   (0.032, 0.050), (220, 440), 0.07,  8.5, "ignore", 0.22),
        ("hyper",   (0.080, 0.115), (70,  160), 0.12, 14.0, "ignore", 0.04),
        ("sleepy",  (0.025, 0.040), (260, 500), 0.06,  7.5, "ignore", 0.55),
    ]

    def __init__(
        self,
        body_layer: Image.Image,
        face_layer: Image.Image,
        x: float,
        y: float,
        emotion_frames: list[Image.Image] | None = None,
        genome: dict | None = None,
        is_guest: bool = False,
    ):
        self.x = x
        self.y = y
        self.target_x = x
        self.target_y = y
        self.hop_t = 0.0
        self.hopping = False
        self.start_x = x
        self.start_y = y

        # Persistent genome & guest/resident state
        self.genome = genome or {}
        self.is_guest = is_guest
        self.leaving = False
        self.gone = False
        self.guest_timer = random.randint(1200, 2600) if is_guest else 0  # ~55-120s
        self.residence_sec = float(self.genome.get("residence_sec", 0.0))
        self.bond = float(self.genome.get("bond", 0.0))

        # Emotion animation (played above head when patted/clicked)
        self.emotion_frames = emotion_frames or []
        self.emotion_active = False
        self.emotion_frame = 0
        self.emotion_tick = 0

        # Assign personality from genome or random
        preset = None
        saved_p = self.genome.get("personality")
        if saved_p:
            for p in self.PERSONALITIES:
                if p[0] == saved_p:
                    preset = p
                    break
        if preset is None:
            preset = random.choice(self.PERSONALITIES)
        name, b_rng, i_rng, h_spd, h_arc, c_mode, s_chance = preset
        self.personality = name
        self.genome["personality"] = name
        self.breath_phase = random.uniform(0, math.tau)
        self.breath_speed = random.uniform(*b_rng)
        self.idle_range = i_rng
        self.hop_speed = h_spd
        self.hop_arc = h_arc
        self.cursor_mode = c_mode  # "toward" | "away" | "ignore"
        self.sleep_chance = s_chance

        self.sleeping = (name == "sleepy" and random.random() < 0.5)
        self.sleep_timer = random.randint(180, 420) if self.sleeping else 0
        self.idle_timer = random.randint(*self.idle_range)
        self.cursor_cooldown = 0
        self.interaction = "none"  # "none" | "pressed" | "dragged"

        self.breath_frames: list[Image.Image] = []
        self.squish_frame: Image.Image | None = None
        self.drag_frame: Image.Image | None = None
        self.frame_w = 40
        self.frame_h = 40
        self.rebuild_sprites(body_layer, face_layer, emotion_frames)

    def set_personality(self, name: str):
        for p in self.PERSONALITIES:
            if p[0] == name:
                pname, b_rng, i_rng, h_spd, h_arc, c_mode, s_chance = p
                self.personality = pname
                self.genome["personality"] = pname
                self.breath_speed = random.uniform(*b_rng)
                self.idle_range = i_rng
                self.hop_speed = h_spd
                self.hop_arc = h_arc
                self.cursor_mode = c_mode
                self.sleep_chance = s_chance
                return

    def rebuild_sprites(
        self,
        body_layer: Image.Image,
        face_layer: Image.Image,
        emotion_frames: list[Image.Image] | None = None,
    ):
        if emotion_frames is not None:
            self.emotion_frames = emotion_frames
        bw, bh = body_layer.size
        self.frame_w = bw + 8
        self.frame_h = bh + 8

        def build_stage(dw: int, dh: int, face_dy: int) -> Image.Image:
            frame = Image.new("RGBA", (self.frame_w, self.frame_h), (0, 0, 0, 0))
            squashed_body = slice_squash_stretch(body_layer, dw, dh)
            nw, nh = squashed_body.size
            bx = (self.frame_w - nw) // 2
            by = self.frame_h - nh
            frame.alpha_composite(squashed_body, (bx, by))

            fx = (self.frame_w - bw) // 2
            fy = (self.frame_h - bh) + face_dy
            frame.alpha_composite(face_layer, (fx, fy))
            return frame

        self.breath_frames = [build_stage(*st) for st in self.BREATH_STAGES]
        self.squish_frame = build_stage(*self.SQUISH_STAGE)
        self.drag_frame = build_stage(*self.DRAG_STAGE)

    def hit_test(self, px: float, py: float) -> bool:
        return abs(px - self.x) <= 13 and (self.y - 18) <= py <= (self.y + 10)

    def wake_up(self):
        self.sleeping = False
        self.sleep_timer = 0
        self.idle_timer = random.randint(*self.idle_range)

    def trigger_emotion(self):
        if not self.emotion_frames:
            return
        self.emotion_active = True
        self.emotion_frame = 0
        self.emotion_tick = 0

    def update_emotion(self):
        if not self.emotion_active:
            return
        self.emotion_tick += 1
        if self.emotion_tick >= 2:
            self.emotion_tick = 0
            self.emotion_frame += 1
            if self.emotion_frame >= len(self.emotion_frames):
                self.emotion_active = False
                self.emotion_frame = 0

    def start_hop(self, tx: float, ty: float):
        self.sleeping = False
        self.start_x, self.start_y = self.x, self.y
        self.target_x, self.target_y = tx, ty
        self.hop_t = 0.0
        self.hopping = True

    def start_leave(self, target_x: float, target_y: float):
        self.leaving = True
        self.sleeping = False
        self.interaction = "none"
        self.start_x, self.start_y = self.x, self.y
        self.target_x, self.target_y = target_x, target_y
        self.hop_t = 0.0
        self.hopping = True

    def to_save_dict(self) -> dict:
        d = dict(self.genome)
        d["x"] = round(self.x, 1)
        d["y"] = round(self.y, 1)
        d["residence_sec"] = round(self.residence_sec, 1)
        d["bond"] = round(self.bond, 4)
        return d

    def update(
        self,
        valid_spots: list[tuple[int, int]],
        spawn_ripple_cb,
        cursor_pos: tuple[float, float] | None = None,
        dt_sec: float = 0.045,
    ):
        if self.leaving:
            self.hop_t += 0.07
            if self.hop_t >= 1.0:
                self.x = self.target_x
                self.y = self.target_y
                self.gone = True
            else:
                t = self.hop_t
                self.x = self.start_x + (self.target_x - self.start_x) * t
                self.y = self.start_y + (self.target_y - self.start_y) * t
            return

        if not self.is_guest:
            self.residence_sec += dt_sec
            # Bond grows gently over hours of residence
            self.bond = min(1.0, self.bond + dt_sec / 7200.0)
        elif self.interaction == "none":
            self.guest_timer -= 1
            if self.guest_timer <= 0:
                # Quietly hop off toward nearest screen/pond edge
                dx = -30.0 if self.x < W / 2 else 30.0
                dy = -16.0 if self.y < H / 2 else 16.0
                spawn_ripple_cb(int(self.x), int(self.y))
                self.start_leave(self.x + dx, self.y + dy)
                return

        if self.interaction != "none":
            return

        if self.cursor_cooldown > 0:
            self.cursor_cooldown -= 1

        # Sleeping: stays completely still and compressed
        if self.sleeping:
            self.sleep_timer -= 1
            if self.sleep_timer <= 0:
                self.wake_up()
            return

        self.breath_phase = (self.breath_phase + self.breath_speed) % math.tau

        if self.hopping:
            self.hop_t += self.hop_speed
            if self.hop_t >= 1.0:
                self.x = self.target_x
                self.y = self.target_y
                self.hopping = False
                self.idle_timer = random.randint(*self.idle_range)
                spawn_ripple_cb(int(self.x), int(self.y))
            else:
                t = self.hop_t
                self.x = self.start_x + (self.target_x - self.start_x) * t
                self.y = self.start_y + (self.target_y - self.start_y) * t
            return

        # React eagerly to cursor if curious or shy (much more frequent than random idle hops)
        if cursor_pos is not None and self.cursor_mode != "ignore" and self.cursor_cooldown == 0 and valid_spots:
            cx, cy = cursor_pos
            dist = math.hypot(cx - self.x, cy - self.y)
            if self.cursor_mode == "away" and dist < 76:
                farther = [
                    p for p in valid_spots
                    if 18 <= math.hypot(p[0] - self.x, p[1] - self.y) <= 80
                    and math.hypot(p[0] - cx, p[1] - cy) > dist + 14
                ]
                if farther:
                    tx, ty = random.choice(farther)
                    self.start_hop(tx, ty)
                    self.cursor_cooldown = 8
                    return
            elif self.cursor_mode == "toward" and 18 < dist < 160 and random.random() < 0.35:
                closer = [
                    p for p in valid_spots
                    if 12 <= math.hypot(p[0] - self.x, p[1] - self.y) <= 65
                    and math.hypot(p[0] - cx, p[1] - cy) < dist - 8
                ]
                if closer:
                    tx, ty = random.choice(closer)
                    self.start_hop(tx, ty)
                    self.cursor_cooldown = 12
                    return

        self.idle_timer -= 1
        if self.idle_timer <= 0 and valid_spots:
            if random.random() < self.sleep_chance:
                self.sleeping = True
                self.sleep_timer = random.randint(200, 480)
                return

            candidates = [
                p for p in valid_spots
                if 16 <= abs(p[0] - self.x) + abs(p[1] - self.y) <= 75
            ]
            tx, ty = random.choice(candidates or valid_spots)
            self.start_hop(tx, ty)

    def current_sprite_and_pos(self) -> tuple[Image.Image, int, int]:
        if self.interaction == "pressed" or self.sleeping:
            spr = self.squish_frame
            arc = 0.0
        elif self.interaction == "dragged":
            spr = self.drag_frame
            arc = -5.0
        elif self.hopping:
            spr = self.breath_frames[0]
            arc = -self.hop_arc * 4.0 * self.hop_t * (1.0 - self.hop_t)
        else:
            t = (math.sin(self.breath_phase) + 1.0) * 0.5
            idx = min(len(self.breath_frames) - 1, int(t * len(self.breath_frames)))
            spr = self.breath_frames[idx]
            arc = 0.0
        base_bottom = self.y + 10 + arc
        return spr, int(self.x - self.frame_w / 2), int(base_bottom - self.frame_h)


class PebblesApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Pebbles")
        self.root.overrideredirect(True)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.win_x = sw - WIN_W - 40
        self.win_y = sh - WIN_H - 80
        self.root.geometry(f"{WIN_W}x{WIN_H}+{self.win_x}+{self.win_y}")
        self.root.update_idletasks()

        hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        self.layered = LayeredWindowRenderer(hwnd, WIN_W, WIN_H)
        self.root.bind("<FocusIn>", lambda _e: self.send_to_desktop_bottom())
        self.root.after(50, self.send_to_desktop_bottom)

        # Pre-render sculpted sun reflections (cloud style) & window-edge dither mask for mist
        self.sun_dawn_sprite = make_sun_reflection_sprite(is_dawn=True)
        self.sun_sunset_sprite = make_sun_reflection_sprite(is_dawn=False)
        self.window_edge_dither_mask = make_window_edge_dither_mask(W, H, margin_x=30, margin_y=20)

        # Load pond assets
        self.water_raw = Image.open(os.path.join(POND_DIR, "water.png")).convert("RGBA")
        self.water_max_luma = get_max_luma(self.water_raw)
        self.water_alpha = self.water_raw.split()[3]
        self.water_px = self.water_raw.load()

        ripples_sheet = Image.open(os.path.join(POND_DIR, "ripples.png")).convert("RGBA")
        self.ripple_raw_frames = extract_effect_frames(ripples_sheet)
        self.ripple_max_luma = max(get_max_luma(fr) for fr in self.ripple_raw_frames)

        splash_sheet = Image.open(os.path.join(POND_DIR, "splash.png")).convert("RGBA")
        self.splash_raw_frames = extract_effect_frames(splash_sheet)
        self.splash_max_luma = max(get_max_luma(fr) for fr in self.splash_raw_frames)

        # Shadows for frogs
        self.shadow_normal = make_shadow_sprite(16, 6, 72)
        self.shadow_air = make_shadow_sprite(12, 4, 46)

        # Load frog assets by filename for stable persistence
        self.bodies = load_folder_images_named(os.path.join(FROG_DIR, "Body"))
        first_body = next(iter(self.bodies.values()), None)
        self.body_max_luma = get_max_luma(first_body) if first_body else 255
        self.stencils = load_folder_images_named(os.path.join(FROG_DIR, "Color"))
        self.eyes = load_folder_images_named(os.path.join(FROG_DIR, "Eyes"))
        self.mouths = load_folder_images_named(os.path.join(FROG_DIR, "Mouth"))
        self.mutations = load_folder_images_named(os.path.join(FROG_DIR, "Mutation"))

        # Load Pat emotion 4-frame 16x16 spritesheets by filename (heart 2.png stays 1x)
        self.pat_emotions: dict[str, list[Image.Image]] = {}
        if os.path.isdir(PAT_EFFECT_DIR):
            for path in sorted(glob.glob(os.path.join(PAT_EFFECT_DIR, "*.png"))):
                fname = os.path.basename(path)
                sheet = Image.open(path).convert("RGBA")
                nf = max(1, sheet.size[0] // 16)
                raw = [sheet.crop((i * 16, 0, (i + 1) * 16, 16)) for i in range(nf)]
                x0, y0, x1, y1 = 16, 16, 0, 0
                for fr in raw:
                    bb = fr.getbbox()
                    if bb:
                        x0, y0 = min(x0, bb[0]), min(y0, bb[1])
                        x1, y1 = max(x1, bb[2]), max(y1, bb[3])
                if x1 > x0 and y1 > y0:
                    emo_scale = 1 if fname == "2.png" else 2
                    cw, ch = (x1 - x0) * emo_scale, (y1 - y0) * emo_scale
                    frames = [
                        fr.crop((x0, y0, x1, y1)).resize((cw, ch), Image.Resampling.NEAREST)
                        for fr in raw
                    ]
                    self.pat_emotions[fname] = frames

        # Precompute water coordinates: interior spots (residents) & edge spots (guests)
        self.water_spots = []
        self.frog_spots = []
        self.interior_spots = []
        self.edge_spots = []
        for y in range(20, H - 20, 4):
            for x in range(20, W - 20, 4):
                if (
                    self.water_px[x, y][3] > 200
                    and self.water_px[x - 14, y][3] > 200
                    and self.water_px[x + 14, y][3] > 200
                    and self.water_px[x, y - 10][3] > 200
                    and self.water_px[x, y + 10][3] > 200
                ):
                    self.water_spots.append((x, y))
                    self.frog_spots.append((x, y))
                    is_deep = (
                        x >= 36 and x <= W - 36 and y >= 30 and y <= H - 30
                        and self.water_px[x - 28, y][3] > 200
                        and self.water_px[x + 28, y][3] > 200
                        and self.water_px[x, y - 20][3] > 200
                        and self.water_px[x, y + 20][3] > 200
                    )
                    if is_deep:
                        self.interior_spots.append((x, y))
                    else:
                        self.edge_spots.append((x, y))
        if not self.interior_spots:
            self.interior_spots = list(self.frog_spots)
        if not self.edge_spots:
            self.edge_spots = list(self.frog_spots)

        # Fixed star reflection positions inside the pond
        self.stars: list[tuple[int, int, float, float]] = []
        if self.water_spots:
            chosen = random.sample(self.water_spots, min(14, len(self.water_spots)))
            for sx, sy in chosen:
                self.stars.append((sx, sy, random.uniform(0, math.tau), random.uniform(0.05, 0.12)))

        self.fireflies = [
            Firefly(*random.choice(self.water_spots))
            for _ in range(4)
        ] if self.water_spots else []

        self.cloud_shadows: list[CloudBlob] = [CloudBlob("shadow", start_x=random.uniform(30.0, 160.0))]
        self.mist_clouds: list[CloudBlob] = []
        self.glints: list[SunGlint] = []
        self.shooting_star: ShootingStar | None = None
        self.tick_count = 0

        # Independent weather aspect toggles (no rain by default)
        self.rain_level = "off"       # "off" | "light" | "heavy"
        self.wind = 0.25              # 0.0 (calm) .. 1.0 (strong wind)
        self.wobble_phase = 0.0
        self.show_cloud_shadows = True
        self.show_mist = False
        self.show_glints = True
        self.show_shimmer = True

        self.override_hour: float | None = None  # None = real system time
        self.last_time_bucket = -1
        self.last_wind_bucket = -1
        self.water_frames: list[Image.Image] = []
        self.ripple_color = (206, 244, 252)
        self.debug_win: tk.Toplevel | None = None
        self.debug_selected_frog_id: str | None = None
        self.apply_time_of_day_colors()

        self.ripples: list[EffectAnim] = []
        self.splashes: list[EffectAnim] = []
        self.frogs: list[Frog] = []
        self.memory: list[dict] = []  # Remembered released frogs (capped at MAX_MEMORY_FROGS)
        self.guest_spawn_timer = random.randint(450, 900)  # First guest arrives in ~20-40s
        self.autosave_timer = 1200

        if not self.load_state():
            for _ in range(4):
                self.add_random_frog(save=False)
            self.save_state()

        self.label = tk.Label(self.root, width=WIN_W, height=WIN_H, bd=0, highlightthickness=0)
        self.label.pack(fill="both", expand=True)

        self._drag_start = None
        self._moved = False
        self._active_frog: Frog | None = None
        self._frog_press_pos = (0, 0)
        self.cursor_pos: tuple[float, float] | None = None
        self.label.bind("<Motion>", self.on_mouse_move)
        self.label.bind("<Leave>", self.on_mouse_leave)
        self.label.bind("<ButtonPress-1>", self.on_lmb_down)
        self.label.bind("<B1-Motion>", self.on_lmb_drag)
        self.label.bind("<ButtonRelease-1>", self.on_lmb_up)
        self.label.bind("<Button-3>", self.on_rmb)

        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="+ Add Random Frog", command=self.add_random_frog)
        self.menu.add_command(label="Reroll All Frogs", command=self.reroll_frogs)
        self.menu.add_command(label="Debug (Weather & Time)...", command=self.open_debug_window)
        self.menu.add_separator()
        self.menu.add_command(label="Quit", command=self.quit_app)

        self.loop()

    def quit_app(self):
        self.save_state()
        self.layered.close()
        self.root.destroy()

    def current_hour(self) -> float:
        if self.override_hour is not None:
            return self.override_hour
        now = datetime.now()
        return now.hour + now.minute / 60.0

    def set_override_hour(self, hour: float | None):
        self.override_hour = hour
        self.last_time_bucket = -1
        self.apply_time_of_day_colors()

    def wobble_amp(self) -> float:
        return 0.7 + self.wind * 2.5

    def apply_time_of_day_colors(self):
        hour_float = self.current_hour()
        bucket = int(hour_float * 60)
        wind_bucket = int(round(self.wind * 10))
        if bucket == self.last_time_bucket and wind_bucket == self.last_wind_bucket:
            return
        self.last_time_bucket = bucket
        self.last_wind_bucket = wind_bucket
        water_col, ripple_col, splash_col = get_pond_colors_for_hour(hour_float)
        self.ripple_color = ripple_col
        amp = self.wobble_amp()

        # Pre-cache a smooth 12-frame loop: wind-scaled wobble + ultra-subtle tint drift
        self.water_frames = []
        steps = 12
        for i in range(steps):
            phase = math.tau * i / steps
            s = math.sin(phase)
            shifted = (
                max(0, min(255, int(water_col[0] + s * 2))),
                max(0, min(255, int(water_col[1] + s * 2.5))),
                max(0, min(255, int(water_col[2] - s * 2))),
            )
            self.water_frames.append(
                make_wobbly_water_frame(self.water_raw, shifted, self.water_max_luma, phase, amp)
            )

        self.water_img = self.water_frames[0]
        self.ripple_frames = [tint_grayscale(fr, ripple_col, self.ripple_max_luma) for fr in self.ripple_raw_frames]
        self.big_ripple_frames = [
            fr.resize((fr.size[0] * 2, fr.size[1] * 2), Image.Resampling.NEAREST)
            for fr in self.ripple_frames
        ]
        self.splash_frames = [tint_grayscale(fr, splash_col, self.splash_max_luma) for fr in self.splash_raw_frames]

    def open_debug_window(self):
        if self.debug_win is not None and self.debug_win.winfo_exists():
            self.debug_win.lift()
            return

        win = tk.Toplevel(self.root)
        win.title("Pebbles Debug")
        win.resizable(False, False)
        win.wm_attributes("-topmost", True)
        self.debug_win = win

        def on_close():
            self.debug_selected_frog_id = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", on_close)

        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=6, pady=6)

        tab_wt = tk.Frame(nb)
        tab_frogs = tk.Frame(nb)
        nb.add(tab_wt, text="Weather & Time")
        nb.add(tab_frogs, text="Frogs")

        pad = {"padx": 8, "pady": 4}

        # ================= TAB 1: WEATHER & TIME =================
        wf = tk.LabelFrame(tab_wt, text="Weather", padx=8, pady=6)
        wf.pack(fill="x", **pad)

        rain_var = tk.StringVar(value=self.rain_level)
        tk.Label(wf, text="Rain:").grid(row=0, column=0, sticky="w")
        for col, (lbl, val) in enumerate((("Off", "off"), ("Light", "light"), ("Heavy", "heavy")), start=1):
            tk.Radiobutton(
                wf, text=lbl, variable=rain_var, value=val,
                command=lambda: setattr(self, "rain_level", rain_var.get()),
            ).grid(row=0, column=col, sticky="w")

        shadows_var = tk.BooleanVar(value=self.show_cloud_shadows)
        def on_shadows():
            self.show_cloud_shadows = shadows_var.get()
            if self.show_cloud_shadows and not self.cloud_shadows:
                self.cloud_shadows.append(CloudBlob("shadow", start_x=20.0))
            elif not self.show_cloud_shadows:
                self.cloud_shadows.clear()
        tk.Checkbutton(wf, text="Cloud Shadows", variable=shadows_var, command=on_shadows).grid(
            row=1, column=0, columnspan=4, sticky="w"
        )

        mist_var = tk.BooleanVar(value=self.show_mist)
        def on_mist():
            self.show_mist = mist_var.get()
            if self.show_mist and not self.mist_clouds:
                self.mist_clouds.append(CloudBlob("mist", start_x=20.0))
                self.mist_clouds.append(CloudBlob("mist", start_x=150.0))
            elif not self.show_mist:
                self.mist_clouds.clear()
        tk.Checkbutton(wf, text="Mist", variable=mist_var, command=on_mist).grid(
            row=2, column=0, columnspan=4, sticky="w"
        )

        shimmer_var = tk.BooleanVar(value=self.show_shimmer)
        tk.Checkbutton(
            wf, text="Water Shimmer (splash)", variable=shimmer_var,
            command=lambda: setattr(self, "show_shimmer", shimmer_var.get()),
        ).grid(row=3, column=0, columnspan=4, sticky="w")

        glints_var = tk.BooleanVar(value=self.show_glints)
        tk.Checkbutton(
            wf, text="Sun Glints", variable=glints_var,
            command=lambda: setattr(self, "show_glints", glints_var.get()),
        ).grid(row=4, column=0, columnspan=4, sticky="w")

        wind_var = tk.DoubleVar(value=self.wind)
        wind_lbl = tk.Label(wf, text=f"Wind: {int(self.wind * 100)}%")
        wind_lbl.grid(row=5, column=0, columnspan=4, sticky="w", pady=(6, 0))
        def on_wind(val: str):
            self.wind = float(val)
            wind_lbl.configure(text=f"Wind: {int(self.wind * 100)}%")
        tk.Scale(
            wf, from_=0.0, to=1.0, resolution=0.05, orient="horizontal",
            length=210, showvalue=False, variable=wind_var, command=on_wind,
        ).grid(row=6, column=0, columnspan=4, sticky="we")

        tf = tk.LabelFrame(tab_wt, text="Time of Day", padx=8, pady=6)
        tf.pack(fill="x", **pad)

        auto_var = tk.BooleanVar(value=(self.override_hour is None))
        hour_var = tk.DoubleVar(value=self.current_hour())
        time_lbl = tk.Label(tf, text="")

        def fmt_hour(h: float) -> str:
            hh = int(h) % 24
            mm = int((h - int(h)) * 60)
            return f"{hh:02d}:{mm:02d}"

        def update_time_label():
            mode_txt = "Auto" if auto_var.get() else "Manual"
            time_lbl.configure(text=f"{fmt_hour(self.current_hour())} ({mode_txt})")

        def on_auto():
            if auto_var.get():
                self.set_override_hour(None)
                hour_var.set(self.current_hour())
            else:
                self.set_override_hour(hour_var.get())
            update_time_label()

        def on_slider(val: str):
            h = float(val)
            if auto_var.get():
                auto_var.set(False)
            self.set_override_hour(h)
            update_time_label()

        tk.Checkbutton(tf, text="Auto (Real Time)", variable=auto_var, command=on_auto).pack(anchor="w")
        time_lbl.pack(anchor="w")
        tk.Scale(
            tf, from_=0.0, to=23.95, resolution=0.1, orient="horizontal",
            length=210, showvalue=False, variable=hour_var, command=on_slider,
        ).pack(fill="x")

        qrow = tk.Frame(tf)
        qrow.pack(fill="x", pady=(4, 0))
        for lbl, hval in (("Dawn", 6.0), ("Day", 13.0), ("Sunset", 18.2), ("Night", 23.0)):
            def jump(hv=hval):
                auto_var.set(False)
                hour_var.set(hv)
                self.set_override_hour(hv)
                update_time_label()
            tk.Button(qrow, text=lbl, width=6, command=jump).pack(side="left", padx=2)
        update_time_label()

        # ================= TAB 2: FROGS =================
        act_f = tk.LabelFrame(tab_frogs, text="Pond", padx=8, pady=6)
        act_f.pack(fill="x", **pad)
        stats_lbl = tk.Label(act_f, text="")
        stats_lbl.pack(anchor="w")

        btn_row = tk.Frame(act_f)
        btn_row.pack(fill="x", pady=(4, 0))

        sel_f = tk.LabelFrame(tab_frogs, text="Selected Frog (blinks in pond)", padx=8, pady=6)
        sel_f.pack(fill="x", **pad)

        frog_combo_var = tk.StringVar()
        frog_combo = ttk.Combobox(sel_f, textvariable=frog_combo_var, state="readonly", width=26)
        frog_combo.grid(row=0, column=0, columnspan=2, sticky="we", pady=(0, 6))

        # Parameter variables
        guest_var = tk.BooleanVar()
        pers_var = tk.StringVar()
        body_var = tk.StringVar()
        stencil_var = tk.StringVar()
        eyes_var = tk.StringVar()
        mouth_var = tk.StringVar()
        mut_var = tk.StringVar()
        emo_var = tk.StringVar()
        ramp_p_var = tk.StringVar()
        ramp_s_var = tk.StringVar()
        ramp_a_var = tk.StringVar()
        ramp_d_var = tk.StringVar()
        age_var = tk.DoubleVar(value=0.0)
        bond_var = tk.DoubleVar(value=0.0)

        pers_opts = [p[0] for p in Frog.PERSONALITIES]
        body_opts = sorted(self.bodies.keys())
        stencil_opts = sorted(self.stencils.keys())
        eyes_opts = sorted(self.eyes.keys())
        mouth_opts = sorted(self.mouths.keys())
        mut_opts = ["None"] + sorted(self.mutations.keys())
        emo_opts = ["None"] + sorted(self.pat_emotions.keys())
        ramp_opts = sorted(COLOR_RAMPS.keys())

        _loading_ui = [False]

        def get_selected_frog() -> Frog | None:
            if not self.debug_selected_frog_id:
                return None
            for f in self.frogs:
                if f.genome.get("id") == self.debug_selected_frog_id and not f.leaving:
                    return f
            return None

        def load_frog_into_ui(frog: Frog | None):
            _loading_ui[0] = True
            if frog is None:
                guest_var.set(False)
                pers_var.set("")
                body_var.set("")
                stencil_var.set("")
                eyes_var.set("")
                mouth_var.set("")
                mut_var.set("None")
                emo_var.set("None")
                ramp_p_var.set("")
                ramp_s_var.set("")
                ramp_a_var.set("")
                ramp_d_var.set("")
                age_var.set(0.0)
                bond_var.set(0.0)
            else:
                guest_var.set(frog.is_guest)
                pers_var.set(frog.personality)
                body_var.set(frog.genome.get("body", ""))
                stencil_var.set(frog.genome.get("stencil", ""))
                eyes_var.set(frog.genome.get("eyes", ""))
                mouth_var.set(frog.genome.get("mouth", ""))
                mut_var.set(frog.genome.get("mutation") or "None")
                emo_var.set(frog.genome.get("emotion") or "None")
                rnames = frog.genome.get("ramps") or ["leaf", "cream", "coral", "sky"]
                ramp_p_var.set(rnames[0])
                ramp_s_var.set(rnames[1])
                ramp_a_var.set(rnames[2])
                ramp_d_var.set(rnames[3])
                age_var.set(round(frog.residence_sec / 60.0, 1))
                bond_var.set(round(frog.bond, 2))
            _loading_ui[0] = False

        def refresh_frog_list(select_id: str | None = None):
            active = [f for f in self.frogs if not f.leaving]
            labels = []
            id_map = []
            for idx, f in enumerate(active, start=1):
                role = "Guest" if f.is_guest else "Resident"
                labels.append(f"#{idx} ({role}, {f.personality})")
                id_map.append(f.genome.get("id"))
            frog_combo["values"] = labels
            frog_combo._id_map = id_map  # type: ignore[attr-defined]

            target_id = select_id or self.debug_selected_frog_id
            if target_id in id_map:
                pos = id_map.index(target_id)
                frog_combo.current(pos)
                self.debug_selected_frog_id = target_id
                load_frog_into_ui(active[pos])
            elif active:
                frog_combo.current(0)
                self.debug_selected_frog_id = id_map[0]
                load_frog_into_ui(active[0])
            else:
                frog_combo_var.set("")
                self.debug_selected_frog_id = None
                load_frog_into_ui(None)

        def on_frog_selected(_ev=None):
            idx = frog_combo.current()
            id_map = getattr(frog_combo, "_id_map", [])
            if 0 <= idx < len(id_map):
                self.debug_selected_frog_id = id_map[idx]
                load_frog_into_ui(get_selected_frog())

        frog_combo.bind("<<ComboboxSelected>>", on_frog_selected)

        def apply_edits(_ev=None):
            if _loading_ui[0]:
                return
            frog = get_selected_frog()
            if frog is None:
                return
            frog.is_guest = guest_var.get()
            if pers_var.get():
                frog.set_personality(pers_var.get())
            if body_var.get():
                frog.genome["body"] = body_var.get()
            if stencil_var.get():
                frog.genome["stencil"] = stencil_var.get()
            if eyes_var.get():
                frog.genome["eyes"] = eyes_var.get()
            if mouth_var.get():
                frog.genome["mouth"] = mouth_var.get()
            frog.genome["mutation"] = None if mut_var.get() == "None" else mut_var.get()
            frog.genome["emotion"] = None if emo_var.get() == "None" else emo_var.get()
            if ramp_p_var.get() and ramp_s_var.get() and ramp_a_var.get() and ramp_d_var.get():
                frog.genome["ramps"] = [ramp_p_var.get(), ramp_s_var.get(), ramp_a_var.get(), ramp_d_var.get()]
            try:
                frog.residence_sec = max(0.0, float(age_var.get()) * 60.0)
            except Exception:
                pass
            frog.bond = max(0.0, min(1.0, float(bond_var.get())))
            self.refresh_frog_visuals(frog)
            self.save_state()
            refresh_frog_list(frog.genome.get("id"))

        def reroll_selected_palette():
            frog = get_selected_frog()
            if frog is None:
                return
            frog.genome["ramps"] = generate_frog_ramp_names()
            self.refresh_frog_visuals(frog)
            self.save_state()
            load_frog_into_ui(frog)

        # Build parameter rows
        tk.Checkbutton(sel_f, text="Is Guest", variable=guest_var, command=apply_edits).grid(
            row=1, column=0, columnspan=2, sticky="w"
        )

        rows_spec = [
            ("Personality:", pers_var, pers_opts),
            ("Body:",        body_var, body_opts),
            ("Color mask:",  stencil_var, stencil_opts),
            ("Eyes:",        eyes_var, eyes_opts),
            ("Mouth:",       mouth_var, mouth_opts),
            ("Mutation:",    mut_var, mut_opts),
            ("Emotion:",     emo_var, emo_opts),
            ("Primary:",     ramp_p_var, ramp_opts),
            ("Secondary:",   ramp_s_var, ramp_opts),
            ("Accent:",      ramp_a_var, ramp_opts),
            ("Detail:",      ramp_d_var, ramp_opts),
        ]
        for r_idx, (lbl, var, opts) in enumerate(rows_spec, start=2):
            tk.Label(sel_f, text=lbl).grid(row=r_idx, column=0, sticky="w", pady=1)
            cb = ttk.Combobox(sel_f, textvariable=var, values=opts, state="readonly", width=15)
            cb.grid(row=r_idx, column=1, sticky="we", pady=1)
            cb.bind("<<ComboboxSelected>>", apply_edits)

        # Age in pond (minutes) & Bond
        age_row = 2 + len(rows_spec)
        tk.Label(sel_f, text="Age (min):").grid(row=age_row, column=0, sticky="w", pady=2)
        age_spin = tk.Spinbox(
            sel_f, from_=0, to=99999, increment=10, textvariable=age_var, width=14, command=apply_edits
        )
        age_spin.grid(row=age_row, column=1, sticky="we", pady=2)
        age_spin.bind("<Return>", apply_edits)
        age_spin.bind("<FocusOut>", apply_edits)

        tk.Label(sel_f, text="Bond:").grid(row=age_row + 1, column=0, sticky="w", pady=2)
        tk.Scale(
            sel_f, from_=0.0, to=1.0, resolution=0.05, orient="horizontal",
            length=120, showvalue=True, variable=bond_var, command=lambda _v: apply_edits(),
        ).grid(row=age_row + 1, column=1, sticky="we")

        fbtn = tk.Frame(sel_f)
        fbtn.grid(row=age_row + 2, column=0, columnspan=2, sticky="we", pady=(6, 0))
        tk.Button(fbtn, text="Reroll Colors", command=reroll_selected_palette).pack(side="left", padx=2)
        tk.Button(
            fbtn, text="Emotion",
            command=lambda: (get_selected_frog().trigger_emotion() if get_selected_frog() else None),
        ).pack(side="left", padx=2)

        def do_add_guest():
            self.spawn_guest(force=True)
            if self.frogs:
                refresh_frog_list(self.frogs[-1].genome.get("id"))

        def do_add_resident():
            self.add_random_frog(save=True)
            if self.frogs:
                refresh_frog_list(self.frogs[-1].genome.get("id"))

        def do_clear_all():
            self.frogs.clear()
            self.debug_selected_frog_id = None
            self.save_state()
            refresh_frog_list()

        tk.Button(btn_row, text="+ Guest", command=do_add_guest).pack(side="left", padx=2)
        tk.Button(btn_row, text="+ Resident", command=do_add_resident).pack(side="left", padx=2)
        tk.Button(btn_row, text="Clear All", command=do_clear_all).pack(side="left", padx=2)

        def refresh_stats():
            if not win.winfo_exists():
                return
            res_n = sum(1 for f in self.frogs if not f.is_guest and not f.leaving)
            gst_n = sum(1 for f in self.frogs if f.is_guest and not f.leaving)
            stats_lbl.configure(
                text=f"Residents: {res_n} | Guests: {gst_n} | Memory: {len(self.memory)}/{MAX_MEMORY_FROGS}"
            )
            if nb.index(nb.select()) == 0:
                self.debug_selected_frog_id = None
            elif self.debug_selected_frog_id is None and self.frogs:
                refresh_frog_list()
            win.after(600, refresh_stats)

        refresh_frog_list()
        refresh_stats()

    def resolve_ramps(self, genome: dict) -> tuple[tuple, tuple, tuple, tuple]:
        names = genome.get("ramps")
        if not (isinstance(names, list) and len(names) == 4 and all(n in COLOR_RAMPS for n in names)):
            names = generate_frog_ramp_names()
            genome["ramps"] = names
        return (
            COLOR_RAMPS[names[0]],
            COLOR_RAMPS[names[1]],
            COLOR_RAMPS[names[2]],
            COLOR_RAMPS[names[3]],
        )

    def generate_random_genome(self) -> dict:
        body_k = random.choice(list(self.bodies.keys()))
        stencil_k = random.choice(list(self.stencils.keys()))
        eyes_k = random.choice(list(self.eyes.keys()))
        mouth_k = random.choice(list(self.mouths.keys()))
        mut_k = random.choice(list(self.mutations.keys())) if (self.mutations and random.random() < 0.45) else None
        emo_k = random.choice(list(self.pat_emotions.keys())) if self.pat_emotions else None
        return {
            "id": f"{int(time.time() * 1000)}_{random.randint(100, 999)}",
            "body": body_k,
            "stencil": stencil_k,
            "eyes": eyes_k,
            "mouth": mouth_k,
            "mutation": mut_k,
            "emotion": emo_k,
            "ramps": generate_frog_ramp_names(),
            "residence_sec": 0.0,
            "bond": 0.0,
        }

    def build_frog_from_genome(self, genome: dict, x: float, y: float, is_guest: bool = False) -> Frog:
        body = self.bodies.get(genome.get("body")) or next(iter(self.bodies.values()))
        stencil = self.stencils.get(genome.get("stencil")) or next(iter(self.stencils.values()))
        eyes = self.eyes.get(genome.get("eyes")) or next(iter(self.eyes.values()))
        mouth = self.mouths.get(genome.get("mouth")) or next(iter(self.mouths.values()))
        mut_k = genome.get("mutation")
        mutation = self.mutations.get(mut_k) if mut_k else None

        ramps = self.resolve_ramps(genome)
        body_layer, face_layer = composite_frog_layers(
            body, stencil, eyes, mouth, mutation, ramps
        )

        emotion_frames = []
        emo_k = genome.get("emotion")
        raw_frames = self.pat_emotions.get(emo_k) if emo_k else None
        if raw_frames is None and self.pat_emotions:
            emo_k = random.choice(list(self.pat_emotions.keys()))
            genome["emotion"] = emo_k
            raw_frames = self.pat_emotions[emo_k]
        if raw_frames:
            emo_pal = (ramps[0][1], ramps[1][1], ramps[2][1])
            has_two_tones = any(
                r > 50 for fr in raw_frames for r, _, _, a in fr.getdata() if a > 0
            )
            emotion_frames = [tint_emotion_frame(fr, emo_pal, has_two_tones) for fr in raw_frames]

        return Frog(body_layer, face_layer, x, y, emotion_frames, genome=genome, is_guest=is_guest)

    def save_state(self):
        try:
            os.makedirs(SAVE_DIR, exist_ok=True)
            residents = [f.to_save_dict() for f in self.frogs if not f.is_guest and not f.leaving]
            payload = {
                "win_x": self.win_x,
                "win_y": self.win_y,
                "residents": residents,
                "memory": self.memory[:MAX_MEMORY_FROGS],
            }
            with open(SAVE_PATH, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def load_state(self) -> bool:
        if not os.path.isfile(SAVE_PATH):
            return False
        try:
            with open(SAVE_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data.get("win_x"), int) and isinstance(data.get("win_y"), int):
                self.win_x = data["win_x"]
                self.win_y = data["win_y"]
                self.root.geometry(f"{WIN_W}x{WIN_H}+{self.win_x}+{self.win_y}")
            self.memory = list(data.get("memory", []))[:MAX_MEMORY_FROGS]
            for g in data.get("residents", []):
                x = float(g.get("x", W / 2))
                y = float(g.get("y", H / 2))
                if not self._is_water_pixel(int(x), int(y)):
                    x, y = random.choice(self.interior_spots)
                self.frogs.append(self.build_frog_from_genome(g, float(x), float(y), is_guest=False))
            return len(self.frogs) > 0
        except Exception:
            return False

    def remember_released_frog(self, frog: Frog):
        """Store a released resident in bounded pond memory; longer stay = higher return weight."""
        if frog.residence_sec < 20.0 and frog.bond < 0.01:
            return
        entry = frog.to_save_dict()
        # Return weight grows with residence time & bond (0.25 .. 1.0)
        entry["return_weight"] = round(min(1.0, 0.25 + frog.residence_sec / 1800.0 + frog.bond * 0.5), 4)
        fid = entry.get("id")
        self.memory = [m for m in self.memory if m.get("id") != fid]
        self.memory.append(entry)
        # Keep memory bounded by dropping the lowest-weight entries
        self.memory.sort(key=lambda m: m.get("return_weight", 0.0), reverse=True)
        self.memory = self.memory[:MAX_MEMORY_FROGS]

    def decay_memory_frog(self, frog: Frog):
        """If a returning guest is not kept, gradually fade its return probability."""
        fid = frog.genome.get("id")
        if not fid:
            return
        updated = []
        for m in self.memory:
            if m.get("id") == fid:
                w = m.get("return_weight", 0.25) * 0.65
                if w >= 0.08:
                    m = dict(m)
                    m["return_weight"] = round(w, 4)
                    updated.append(m)
            else:
                updated.append(m)
        self.memory = updated

    def _is_interior_point(self, x: float, y: float) -> bool:
        ix, iy = int(x), int(y)
        return (
            34 <= ix <= W - 34 and 28 <= iy <= H - 28
            and self.water_px[ix, iy][3] > 200
            and self.water_px[ix - 24, iy][3] > 200
            and self.water_px[ix + 24, iy][3] > 200
            and self.water_px[ix, iy - 16][3] > 200
            and self.water_px[ix, iy + 16][3] > 200
        )

    def refresh_frog_visuals(self, frog: Frog):
        g = frog.genome
        body = self.bodies.get(g.get("body")) or next(iter(self.bodies.values()))
        stencil = self.stencils.get(g.get("stencil")) or next(iter(self.stencils.values()))
        eyes = self.eyes.get(g.get("eyes")) or next(iter(self.eyes.values()))
        mouth = self.mouths.get(g.get("mouth")) or next(iter(self.mouths.values()))
        mut_k = g.get("mutation")
        mutation = self.mutations.get(mut_k) if mut_k else None
        ramps = self.resolve_ramps(g)
        body_layer, face_layer = composite_frog_layers(
            body, stencil, eyes, mouth, mutation, ramps
        )
        emotion_frames = []
        emo_k = g.get("emotion")
        raw_frames = self.pat_emotions.get(emo_k) if emo_k else None
        if raw_frames:
            emo_pal = (ramps[0][1], ramps[1][1], ramps[2][1])
            has_two_tones = any(
                r > 50 for fr in raw_frames for r, _, _, a in fr.getdata() if a > 0
            )
            emotion_frames = [tint_emotion_frame(fr, emo_pal, has_two_tones) for fr in raw_frames]
        frog.rebuild_sprites(body_layer, face_layer, emotion_frames)

    def spawn_guest(self, force: bool = False):
        """Spawn a visiting frog at the pond edge (either returning from memory or brand new)."""
        active_guests = sum(1 for f in self.frogs if f.is_guest and not f.leaving)
        if (not force and active_guests >= 2) or not self.edge_spots:
            return

        # Choose returning frog from memory (weighted by return_weight) or a fresh random frog
        active_ids = {f.genome.get("id") for f in self.frogs}
        candidates = [m for m in self.memory if m.get("id") not in active_ids]
        genome = None
        if candidates:
            max_w = max(m.get("return_weight", 0.2) for m in candidates)
            return_chance = min(0.60, 0.20 + max_w * 0.40)
            if random.random() < return_chance:
                weights = [max(0.05, m.get("return_weight", 0.2)) for m in candidates]
                genome = dict(random.choices(candidates, weights=weights, k=1)[0])

        if genome is None:
            genome = self.generate_random_genome()

        x, y = random.choice(self.edge_spots)
        guest = self.build_frog_from_genome(genome, float(x), float(y), is_guest=True)
        self.frogs.append(guest)
        self.spawn_frog_ripple(x, y)

    def add_random_frog(self, save: bool = True):
        if not self.interior_spots:
            return
        x, y = random.choice(self.interior_spots)
        genome = self.generate_random_genome()
        self.frogs.append(self.build_frog_from_genome(genome, float(x), float(y), is_guest=False))
        self.spawn_frog_ripple(x, y)
        if save:
            self.save_state()

    def reroll_frogs(self):
        count = max(1, sum(1 for f in self.frogs if not f.is_guest))
        self.frogs.clear()
        for _ in range(count):
            self.add_random_frog(save=False)
        self.save_state()

    def spawn_ripple(self, x: int, y: int, big: bool = False):
        self.ripples.append(EffectAnim(x, y, speed=random.randint(2, 3), big=big))

    def spawn_frog_ripple(self, x: int, y: int):
        # Larger fast ripple centered under the frog's base so it is clearly visible around the body
        self.spawn_ripple(x, y + 6, big=True)

    def spawn_splash(self, x: int, y: int):
        self.splashes.append(EffectAnim(x, y, speed=random.randint(5, 8)))

    def find_frog_at(self, px: float, py: float) -> Frog | None:
        for frog in sorted(self.frogs, key=lambda f: f.y, reverse=True):
            if frog.hit_test(px, py):
                return frog
        return None

    def nearest_water_spot(self, px: float, py: float) -> tuple[int, int]:
        if not self.frog_spots:
            return int(px), int(py)
        return min(self.frog_spots, key=lambda p: (p[0] - px) ** 2 + (p[1] - py) ** 2)

    def on_mouse_move(self, ev):
        self.cursor_pos = (ev.x / SCALE, ev.y / SCALE)

    def on_mouse_leave(self, _ev):
        self.cursor_pos = None

    def on_lmb_down(self, ev):
        px = ev.x / SCALE
        py = ev.y / SCALE
        frog = self.find_frog_at(px, py)
        if frog is not None and not frog.leaving:
            self._active_frog = frog
            self._frog_press_pos = (ev.x, ev.y)
            frog.hopping = False
            frog.wake_up()
            frog.trigger_emotion()
            if not frog.is_guest:
                frog.bond = min(1.0, frog.bond + 0.02)
            self.spawn_frog_ripple(int(frog.x), int(frog.y))
            frog.interaction = "pressed"
            self._drag_start = None
            return

        self._active_frog = None
        self._drag_start = (ev.x_root, ev.y_root, self.win_x, self.win_y)
        self._moved = False

    def on_lmb_drag(self, ev):
        if self._active_frog is not None:
            dx = ev.x - self._frog_press_pos[0]
            dy = ev.y - self._frog_press_pos[1]
            if self._active_frog.interaction == "pressed" and (abs(dx) > 4 or abs(dy) > 4):
                self._active_frog.interaction = "dragged"
            if self._active_frog.interaction == "dragged":
                self._active_frog.x = max(16.0, min(float(W - 16), ev.x / SCALE))
                self._active_frog.y = max(20.0, min(float(H - 12), ev.y / SCALE + 6.0))
            return

        if not self._drag_start:
            return
        sx, sy, wx, wy = self._drag_start
        dx, dy = ev.x_root - sx, ev.y_root - sy
        if abs(dx) > 3 or abs(dy) > 3:
            self._moved = True
        self.win_x = wx + dx
        self.win_y = wy + dy
        self.root.geometry(f"+{self.win_x}+{self.win_y}")

    def on_lmb_up(self, ev):
        if self._active_frog is not None:
            frog = self._active_frog
            was_dragged = (frog.interaction == "dragged")
            frog.interaction = "none"
            frog.idle_timer = random.randint(90, 240)
            if was_dragged:
                if not self._is_water_pixel(int(frog.x), int(frog.y)):
                    # Dragged past the pond shore -> release frog!
                    dx = -28.0 if frog.x < W / 2 else 28.0
                    dy = -14.0 if frog.y < H / 2 else 14.0
                    if frog.is_guest:
                        self.decay_memory_frog(frog)
                    else:
                        self.remember_released_frog(frog)
                    self.spawn_frog_ripple(int(frog.x), int(frog.y))
                    frog.start_leave(frog.x + dx, frog.y + dy)
                    self.save_state()
                    self._active_frog = None
                    return
                elif frog.is_guest and self._is_interior_point(frog.x, frog.y):
                    # Guest dragged into the pond interior -> keep as resident!
                    res_count = sum(1 for f in self.frogs if not f.is_guest and not f.leaving)
                    if res_count < MAX_RESIDENTS:
                        frog.is_guest = False
                        fid = frog.genome.get("id")
                        self.memory = [m for m in self.memory if m.get("id") != fid]
                        frog.trigger_emotion()
                        self.save_state()
                nx, ny = self.nearest_water_spot(frog.x, frog.y)
                frog.x, frog.y = float(nx), float(ny)
            self.spawn_frog_ripple(int(frog.x), int(frog.y))
            self._active_frog = None
            return

        if not self._moved:
            px = int(ev.x / SCALE)
            py = int(ev.y / SCALE)
            self.spawn_ripple(px, py)
        else:
            self.save_state()
        self._drag_start = None
        self.send_to_desktop_bottom()

    def send_to_desktop_bottom(self):
        """Keep the pond behind all normal windows (on the desktop layer)."""
        try:
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            HWND_BOTTOM = 1
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            ctypes.windll.user32.SetWindowPos(
                hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
            )
        except Exception:
            pass

    def on_rmb(self, ev):
        self.menu.tk_popup(ev.x_root, ev.y_root)

    def _is_water_pixel(self, x: int, y: int) -> bool:
        return 0 <= x < W and 0 <= y < H and self.water_px[x, y][3] > 200

    def draw_water_atmosphere(self, canvas: Image.Image, hour: float, wobble_phase: float):
        """Draw time-of-day reflections & cloud shadows using the EXACT same water wobble
        as water.png, clipped strictly to the pond water surface."""
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        is_dawn = 4.8 <= hour <= 7.8
        is_sunset = 17.0 <= hour <= 20.2
        is_night = hour >= 20.2 or hour < 4.8
        is_day = 7.8 < hour < 17.0

        # 0. Passing sculpted pixel-art cloud shadows
        if self.show_cloud_shadows:
            for cs in self.cloud_shadows:
                cs.composite_onto(overlay)

        # 1. Dawn / Sunset sculpted pixel-art sun reflection (same style as clouds)
        if is_dawn or is_sunset:
            sun_spr = self.sun_dawn_sprite if is_dawn else self.sun_sunset_sprite
            sx = 186 if is_dawn else 78
            sy = 72 if is_dawn else 76
            overlay.alpha_composite(sun_spr, (sx, sy))

        # 2. Daytime soft sun glints
        if is_day and self.show_glints:
            for g in self.glints:
                a = g.alpha()
                if a > 10:
                    draw.rectangle((g.x, g.y, g.x + 1, g.y), fill=(245, 255, 255, a))

        # 3. Night star reflections + rare shooting star reflection
        if is_night:
            for sx, sy, phase, speed in self.stars:
                tw = (math.sin(self.tick_count * speed + phase) + 1.0) * 0.5
                a = int(55 + 145 * tw)
                draw.point((sx, sy), fill=(224, 238, 255, a))
                if tw > 0.88:
                    draw.point((sx - 1, sy), fill=(190, 215, 255, a // 3))
                    draw.point((sx + 1, sy), fill=(190, 215, 255, a // 3))

            if self.shooting_star is not None:
                st = self.shooting_star
                fade = 1.0 - (st.age / st.max_age)
                for step in range(5):
                    px = int(st.x - st.vx * step * 0.65)
                    py = int(st.y - st.vy * step * 0.65)
                    if self._is_water_pixel(px, py):
                        a = int(220 * fade * (1.0 - step / 5.0))
                        draw.point((px, py), fill=(245, 250, 255, a))

        # Unified water wobble (same phase & wind amplitude as water_frames!) + clip to pond alpha
        wobbled = apply_water_wobble(overlay, wobble_phase, self.water_alpha, self.wobble_amp())
        canvas.alpha_composite(wobbled)

    def render_frame(self):
        hour = self.current_hour()
        # True transparent canvas (alpha = 0, no magenta key!)
        canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))

        # Cycle through pre-cached wobbly water frames driven by wind-scaled wobble_phase
        if self.water_frames:
            n_wf = len(self.water_frames)
            w_idx = int((self.wobble_phase / math.tau) * n_wf) % n_wf
            wobble_phase = math.tau * w_idx / n_wf
            canvas.alpha_composite(self.water_frames[w_idx])
        else:
            wobble_phase = 0.0
            canvas.alpha_composite(self.water_img)

        # Time-of-day reflections & cloud shadows with unified water wobble
        self.draw_water_atmosphere(canvas, hour, wobble_phase)

        # Draw ripples (normal and large frog ripples)
        for rip in self.ripples:
            frames = self.big_ripple_frames if rip.big else self.ripple_frames
            fr = frames[rip.frame]
            rw, rh = fr.size
            canvas.alpha_composite(fr, (rip.x - rw // 2, rip.y - rh // 2))

        # Draw water shimmers (splash.png)
        for sp in self.splashes:
            fr = self.splash_frames[sp.frame]
            sw, sh = fr.size
            canvas.alpha_composite(fr, (sp.x - sw // 2, sp.y - sh // 2))

        # Draw frogs sorted by Y (with water shadows underneath)
        for frog in sorted(self.frogs, key=lambda f: (1 if f.interaction == "dragged" else 0, f.y)):
            in_air = frog.hopping or frog.interaction == "dragged"
            sh = self.shadow_air if in_air else self.shadow_normal
            canvas.alpha_composite(sh, (int(frog.x - sh.size[0] / 2), int(frog.y + 4)))

            fspr, fx, fy = frog.current_sprite_and_pos()
            # Blink selected frog in Debug -> Frogs tab
            if (
                self.debug_selected_frog_id is not None
                and frog.genome.get("id") == self.debug_selected_frog_id
                and (self.tick_count // 6) % 2 == 0
            ):
                # Subtle bright blink (semi-transparent white tint over opaque frog pixels)
                blink = Image.new("RGBA", fspr.size, (255, 255, 255, 95))
                masked = Image.new("RGBA", fspr.size, (0, 0, 0, 0))
                masked.paste(blink, (0, 0), fspr.split()[3])
                hi = fspr.copy()
                hi.alpha_composite(masked)
                canvas.alpha_composite(hi, (fx, fy))
            else:
                canvas.alpha_composite(fspr, (fx, fy))

            # Subtle wordless shimmer dot above visiting guests
            if frog.is_guest and not frog.leaving:
                pulse = (math.sin(self.tick_count * 0.14 + frog.breath_phase) + 1.0) * 0.5
                a_dot = int(90 + 135 * pulse)
                dx_g = int(frog.x)
                dy_g = int(fy + 1)
                if 0 <= dx_g < W and 0 <= dy_g < H:
                    dot_layer = Image.new("RGBA", (3, 3), (0, 0, 0, 0))
                    dd = ImageDraw.Draw(dot_layer)
                    dd.point((1, 1), fill=(240, 250, 255, a_dot))
                    canvas.alpha_composite(dot_layer, (max(0, dx_g - 1), max(0, dy_g - 1)))

            # Draw active pat emotion centered above the frog's head
            if frog.emotion_active and frog.emotion_frame < len(frog.emotion_frames):
                emo = frog.emotion_frames[frog.emotion_frame]
                ex = int(frog.x - emo.size[0] / 2)
                ey = int(fy + 4 - emo.size[1] / 2)
                canvas.alpha_composite(emo, (ex, ey))

        # Smooth translucent mist (no dithering inside!), dithered fade ONLY at window edges
        if self.show_mist and self.mist_clouds:
            mist_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            for mc in self.mist_clouds:
                mc.composite_onto(mist_layer)
            mist_edged = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            mist_edged.paste(mist_layer, (0, 0), self.window_edge_dither_mask)
            canvas.alpha_composite(mist_edged)

        # Night fireflies floating freely above the pond (true alpha glow!)
        if hour >= 20.2 or hour < 4.8:
            ff_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            fdraw = ImageDraw.Draw(ff_layer)
            for ff in self.fireflies:
                glow = (math.sin(ff.phase) + 1.0) * 0.5
                ix, iy = int(ff.x), int(ff.y)
                a_outer = int(45 + 75 * glow)
                a_core = int(130 + 125 * glow)
                fdraw.rectangle((ix - 1, iy - 1, ix + 1, iy + 1), fill=(225, 255, 130, a_outer))
                fdraw.point((ix, iy), fill=(255, 255, 210, a_core))
            canvas.alpha_composite(ff_layer)

        scaled = canvas.resize((WIN_W, WIN_H), Image.Resampling.NEAREST)
        self.layered.update(scaled, self.win_x, self.win_y)

    def loop(self):
        self.tick_count += 1
        # Advance wobble phase faster with stronger wind
        self.wobble_phase = (self.wobble_phase + 0.035 + self.wind * 0.14) % math.tau
        self.apply_time_of_day_colors()
        hour = self.current_hour()

        if self.water_spots:
            # Rain ripples
            if self.rain_level == "light":
                if random.random() < 0.24:
                    rx, ry = random.choice(self.water_spots)
                    self.spawn_ripple(rx, ry)
            elif self.rain_level == "heavy":
                if random.random() < 0.62:
                    rx, ry = random.choice(self.water_spots)
                    self.spawn_ripple(rx, ry)
                if random.random() < 0.28:
                    rx, ry = random.choice(self.water_spots)
                    self.spawn_ripple(rx, ry)

            # Water shimmer waves (splash.png) — more frequent with stronger wind!
            if self.show_shimmer:
                shimmer_chance = 0.06 + self.wind * 0.36
                if random.random() < shimmer_chance:
                    rx, ry = random.choice(self.water_spots)
                    self.spawn_splash(rx, ry)
                if self.wind > 0.45 and random.random() < (self.wind - 0.35) * 0.35:
                    rx, ry = random.choice(self.water_spots)
                    self.spawn_splash(rx, ry)

            # Passing sculpted cloud shadows
            if self.show_cloud_shadows and len(self.cloud_shadows) < 2 and random.random() < (0.008 + self.wind * 0.012):
                self.cloud_shadows.append(CloudBlob("shadow"))

            # Drifting mist clouds across the window
            if self.show_mist and len(self.mist_clouds) < 3 and random.random() < (0.010 + self.wind * 0.015):
                self.mist_clouds.append(CloudBlob("mist"))

            # Daytime sun glints
            if 7.8 < hour < 17.0 and self.show_glints and random.random() < 0.18:
                gx, gy = random.choice(self.water_spots)
                self.glints.append(SunGlint(gx, gy))

            # Very rare night shooting star reflection
            if (hour >= 20.2 or hour < 4.8) and self.shooting_star is None and random.random() < 0.002:
                sx, sy = random.choice(self.water_spots)
                self.shooting_star = ShootingStar(float(sx), float(sy))

        wind_mult = 0.5 + self.wind * 3.2
        self.cloud_shadows = [cs for cs in self.cloud_shadows if cs.update(wind_mult)]
        self.mist_clouds = [mc for mc in self.mist_clouds if mc.update(wind_mult)]
        self.glints = [g for g in self.glints if g.update()]
        if self.shooting_star is not None and not self.shooting_star.update():
            self.shooting_star = None

        if hour >= 20.2 or hour < 4.8:
            for ff in self.fireflies:
                ff.update()

        n_rip = len(self.ripple_frames)
        self.ripples = [r for r in self.ripples if r.update(n_rip)]

        n_sp = len(self.splash_frames)
        self.splashes = [s for s in self.splashes if s.update(n_sp)]

        # Periodic guest arrival & autosave
        self.guest_spawn_timer -= 1
        if self.guest_spawn_timer <= 0:
            self.guest_spawn_timer = random.randint(1200, 2600)
            if sum(1 for f in self.frogs if f.is_guest and not f.leaving) < 1:
                self.spawn_guest()

        self.autosave_timer -= 1
        if self.autosave_timer <= 0:
            self.autosave_timer = 1300
            self.save_state()

        still_here = []
        for frog in self.frogs:
            frog.update_emotion()
            spots = self.edge_spots if frog.is_guest else self.interior_spots
            frog.update(spots, self.spawn_frog_ripple, self.cursor_pos)
            if frog.gone:
                if frog.is_guest:
                    self.decay_memory_frog(frog)
                    self.save_state()
            else:
                still_here.append(frog)
        self.frogs = still_here

        self.render_frame()
        self.root.after(45, self.loop)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    PebblesApp().run()
