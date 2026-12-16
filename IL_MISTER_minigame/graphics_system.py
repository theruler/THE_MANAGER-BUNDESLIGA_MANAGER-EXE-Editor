import math
import os
import sys
import pygame

from game_utils import clamp


def _hex_palette(s, scale=1): # Decode a hexadecimal RGB palette and optionally scale its channel values.
    return [
        (min(255, int(s[i:i + 2], 16) * scale),
         min(255, int(s[i + 2:i + 4], 16) * scale),
         min(255, int(s[i + 4:i + 6], 16) * scale))
        for i in range(0, len(s) - 5, 6)
    ]


PAL_DEFAULT = _hex_palette("0000002828302020281C1C2418182014141C1010180C0C1400001C241C142C282034302C141804181C0818200C1C24101800042400042C0008301C082818081C10040C10303C3C002C281C24201420181018100C140C083C3C3C300C300000003F00003B00003800003500003200002F00002C00002900002600002200001F00001C00001900001600001300001000003F36363F2E2E3F27273F1F1F3F17173F10103F08083F00003F2A173F26103F22083F1E00391B003318002D15002713003F3F363F3F2E3F3F273F3F1F3F3E173F3D103F3D083F3D003936003331002D2B002727002121001C1B00161500101000343F17313F102D3F08283F002439002033001D2D00182700363F362F3F2E273F27203F1F183F17103F10083F08003F00003F00003B00003800003500013200012F00012C00012900012600012200011F00011C00011900011600011300011000363F3F2E3F3F273F3F1F3F3E173F3F103F3F083F3F003F3F003939003333002D2D002727002121001C1C001616001010172F3F102C3F082A3F00273F002339001F33001B2D00172736363F2E2F3F27273F1F203F17183F10103F08093F00013F00003F00003B00003800003500003200002F00002C00002900002600002200001F00001C0000190000160000130000103C363F392E3F36273F341F3F32173F2F103F2D083F2A003F2600392000331D002D18002714002111001C0D00160A00103F363F3F2E3F3F273F3F1F3F3F173F3F103F3F083F3F003F3800393200332D002D2700272100211B001C1600161000103F3A373F38343F36313F352F3F332C3F31293F2F273F2E243F2C203F291C3F27183C25173A2316372215342014321F132F1E122D1C112A1A1028190F27180E24170D22160C20140B1D130A1B1209171008150F07120E06100C060E0B050A0803000000000000000000000000000000000000000000000000310A0A31130A311D0A31270A31310A27310A1D310A13310A0A310C0A31170A31220A312D0A2A310A1F310A14310B0A31160A31210A312C0A31310A2B310A20310A15310A0A00000000", scale=4) # Fallback RGB palette used when an asset does not provide its own palette.
PAL_TITLE = _hex_palette("000000F0F0F0D0E0F0B0D0F090C0F080A0E04070C03060B0105090103070001060001040001030608030407010406010305010304010809090606060304050203040706010F0C0B0F0B090F09070E08060C06040B04030903020701000501000", scale=1) # Palette of the main-menu picture 47.CP (32 colours; the rest is black).
_ALPHA_LUT = bytes([0] + [255] * 255)

CELL_W, CELL_H = 12, 11 # Sprite-sheet cell width/height in source pixels.
SHEET_COLS = 24 # Number of sprite cells per row in the source sheet.
GOAL_Y0, GOAL_Y1 = 18, 28 # Upper/Lower source-image row of the goal opening.
GOAL_FRONT_X = (23, 296) # Left and right source-image x coordinates of the goal front.
BOARD_GOAL_L = (158, 82, 185, 101) # Source rectangle containing the left scoreboard goal display.
BOARD_GOAL_R = (188, 82, 215, 101) # Source rectangle containing the right scoreboard goal display.
PIC_EVENTS, PIC_DIGITS, PIC_ICONS = "8", "38", "1" # Required VGA files (besides the sprite sheet 27): event pictures + clock, scoreboard digits, roster icon.
BOARD_CLOCK = (163, 102, 175, 114) # 8.VGA: rectangle (inclusive) containing the scoreboard clock.
YELLOW_PIC = (1, 103, 38, 140) # 8.VGA: yellow card; shown instead of the logo of the team that caused it.
RED_PIC = (42, 103, 79, 140) # 8.VGA: red card / sending off; shown instead of the logo of the team that caused it.
FOUL_PIC = (83, 103, 120, 140) # 8.VGA: injury; shown instead of the logo of the team with the injured player.
GOAL_PIC = (124, 103, 161, 140) # 8.VGA: goal; shown instead of the logo of the scoring team.
BOARD_ROSTER_ICON = (21, 21, 36, 36) # 1.VGA: rectangle (inclusive) containing the roster toggle icon.
PIC_YESNO, PIC_BUTTON = "33", "31" # Required VGA files of the OPTIONS page: YES / NO pictures, number button.
YES_ON = (148, 0, 171, 16) # 33.VGA: YES lit.
YES_OFF = (100, 0, 123, 16) # 33.VGA: YES unlit.
NO_ON = (172, 0, 195, 16) # 33.VGA: NO lit.
NO_OFF = (124, 0, 147, 16) # 33.VGA: NO unlit.
BUTTON_SPEEDS = (0, 0, 99, 18) # 33.VGA: long button with "-" on the left and "+" on the right (the value is written in the middle).
BUTTON_GENERIC = (96, 47, 143, 62) # 31.VGA: background of every other OPTIONS button (stretched in the middle to fit the width).
BUTTON = (60, 0, 89, 22) # 31.VGA: empty button for the minute / second / speed numbers (no pressed version).
UI_SCALE = 2 # Integer nearest-neighbour zoom of the OPTIONS pictures.
MENU_BG = {"title": ("47", PAL_TITLE), "options": ("22", None)} # Menu backgrounds: PIC\\47.CP (own palette), PIC\\22.CP (default palette).
GOAL_SCROLL_STEP = 2 # Pixel step used when scrolling the animated goal display.
GOAL_SCROLL_INTERVAL = 0.05 # Seconds between goal-display scroll steps.
CROWD_FRAMES = 8 # Number of animation frames available for the crowd.

def decode_vga(path): # Decode a VGA image file into its dimensions and indexed pixel data.
    try:
        with open(path, "rb") as f:
            data = f.read()
        header_len = 6
        if len(data) < header_len:
            return None
        width = data[0] | (data[1] << 8)
        height = data[2] | (data[3] << 8)
        payload_len = data[4] | (data[5] << 8)
        if width <= 0 or height <= 0 or width > 1280 or height > 960:
            return None
        payload_end = header_len + payload_len - 1
        if payload_end < header_len or payload_end >= len(data):
            return None
        offset = data[payload_end] - 1
        if offset < 1:
            return None
        pixels = bytearray()
        i = header_len
        target = width * height
        while i < payload_end and len(pixels) < target:
            b = data[i]
            if b > offset + 1:
                if i + 1 >= payload_end:
                    return None
                pixels.extend((data[i + 1],) * (b - offset))
                i += 2
            elif b == offset + 1:
                i += 1
            else:
                count = b + 1
                if i + count >= payload_end:
                    return None
                pixels.extend(data[i + 1:i + 1 + count])
                i += count + 1
        if len(pixels) != target:
            return None
        return width, height, bytes(pixels)
    except (OSError, ValueError, IndexError):
        return None

def vga_surface(img, palette, transparent0): # Convert indexed VGA pixels into a Pygame surface using the supplied palette.
    w, h, pix = img
    pal = list(palette) + [(0, 0, 0)] * (256 - len(palette))
    out = bytearray(w * h * 4)
    out[0::4] = pix.translate(bytes(c[0] for c in pal[:256]))
    out[1::4] = pix.translate(bytes(c[1] for c in pal[:256]))
    out[2::4] = pix.translate(bytes(c[2] for c in pal[:256]))
    out[3::4] = pix.translate(_ALPHA_LUT) if transparent0 else b"\xff" * (w * h)
    return pygame.image.frombuffer(bytes(out), (w, h), "RGBA").convert_alpha()

def bundled_sheet(): # 27.VGA shipped inside the program (PyInstaller --add-data -> sys._MEIPASS; from source: next to this file or in ./data). The PIC folder copy is never used.
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    for folder in (base, os.path.join(base, "data")):
        p = find_file(folder, "27")
        if p:
            return p
    return None

def find_file(folder, stem, ext=".vga"): # Find an asset by case-insensitive filename stem (and extension) inside a folder.
    if folder and os.path.isdir(folder):
        for fn in os.listdir(folder):
            if fn.lower() == stem.lower() + ext:
                return os.path.join(folder, fn)
    return None

class LoMetrics: # Text measurement adapter for the legacy bitmap font.
    def __init__(self, font, ps): # Store the font and pixel scale used by the text metrics adapter.
        self.font, self.ps = font, ps

    def size(self, text): # Measure text and return its width and fixed line height in logical units.
        return self.font.size(text)[0] / float(self.ps), 6

class Graphics: # VGA assets, field graphics, sprites, and crowd animation resources.
    def __init__(self, pic_dir, field_path, board_path, sheet_path, field_size, field_x0, y_offset, translate): # Load field, sprite sheet, scoreboard, and crowd assets.
        self.pic_dir = pic_dir
        self.translate = translate
        self.field_x0 = field_x0
        self.y_offset = y_offset
        fw, fh = field_size
        self.board_path = board_path
        img = decode_vga(sheet_path)
        if img is None:
            raise OSError(self.translate("err.gfx_unreadable", path=sheet_path))
        self.sheet = vga_surface(img, PAL_DEFAULT, True)
        try:
            field = pygame.image.load(field_path).convert()
        except pygame.error as ex:
            raise OSError(self.translate("err.gfx_unreadable_ex", path=field_path, reason=ex))
        if field.get_size() != (fw, fh):
            field = pygame.transform.scale(field, (fw, fh))
        self.field = field
        self._cache = {}
        self._logos = {}
        try:
            raw = pygame.image.load(board_path).convert_alpha()

            def crop(box): # Crop a rectangular region from the supplied image or pixel buffer.
                return raw.subsurface(pygame.Rect(box[0], box[1], box[2] - box[0] + 1, box[3] - box[1] + 1)).copy()
            gl, gr = crop(BOARD_GOAL_L), crop(BOARD_GOAL_R)
        except (ValueError, pygame.error) as ex:
            raise OSError(self.translate("err.board_area", reason=ex))
        ev = self._load_pic(PIC_EVENTS, True) # 8.VGA: clock + event pictures (index 0 = transparent for the clock, opaque tiles for the pictures).
        ev_opaque = self._load_pic(PIC_EVENTS, False)
        dg = self._load_pic(PIC_DIGITS, True) # 38.VGA: scoreboard digits.
        ic = self._load_pic(PIC_ICONS, True) # 1.VGA: roster icon.
        box = lambda b: pygame.Rect(b[0], b[1], b[2] - b[0] + 1, b[3] - b[1] + 1) # Inclusive (x0, y0, x1, y1) -> Rect.
        try:
            self.clock_icon = ev.subsurface(box(BOARD_CLOCK)).copy()
            self.event_pics = {"yellow": ev_opaque.subsurface(box(YELLOW_PIC)).copy(), "red": ev_opaque.subsurface(box(RED_PIC)).copy(),
                               "injury": ev_opaque.subsurface(box(FOUL_PIC)).copy(), "goal": ev_opaque.subsurface(box(GOAL_PIC)).copy()}
            self.digits = [dg.subsurface(pygame.Rect(i * DIGIT_PITCH, DIGIT_Y, DIGIT_W, DIGIT_H)).copy() for i in range(10)]
            ri = ic.subsurface(box(BOARD_ROSTER_ICON)).copy()
            self.roster_icon = ri.subsurface(ri.get_bounding_rect()).copy()
        except (ValueError, pygame.error) as ex:
            raise OSError(self.translate("err.board_area", reason=ex))
        yn = self._load_pic(PIC_YESNO, False) # 33.VGA / 31.VGA: OPTIONS widgets. Each entry is (normal, darkened).
        bt = self._load_pic(PIC_BUTTON, False)
        try:
            self.ui = {}
            for name, src, rc, scale in (
                ("yes_on", yn, YES_ON, 3), ("yes_off", yn, YES_OFF, 3),
                ("no_on", yn, NO_ON, 3), ("no_off", yn, NO_OFF, 3),
                ("speeds", yn, BUTTON_SPEEDS, UI_SCALE),
                ("button", bt, BUTTON, UI_SCALE),
                ("generic", bt, BUTTON_GENERIC, UI_SCALE)
            ):
                im = src.subsurface(box(rc)).copy()
                im = pygame.transform.scale(im, (im.get_width() * scale, im.get_height() * scale))
                dark = im.copy()
                dark.fill((85, 85, 85), special_flags=pygame.BLEND_RGB_MULT)
                self.ui[name] = (im, dark)
        except (ValueError, pygame.error) as ex:
            raise OSError(self.translate("err.board_area", reason=ex))
        self._menu_bg = {}
        self._generic = {}
        gy = GOAL_Y1 + self.y_offset + 10 + 1
        self.goals = ((gl, (GOAL_FRONT_X[0] + self.field_x0 - gl.get_width(), gy - gl.get_height())),
                      (gr, (GOAL_FRONT_X[1] + self.field_x0, gy - gr.get_height())))
        self.shadow_top = self.sprite(145).get_bounding_rect().top
        self._shadow_anchor = {}
        self.crowd = self._build_crowd()

    def _load_pic(self, stem, transparent0, palette=None): # Load a required VGA file of the PIC folder as a surface.
        p = find_file(self.pic_dir, stem)
        img = decode_vga(p) if p else None
        if img is None:
            raise OSError(self.translate("err.gfx_unreadable", path=p or (stem + ".vga")))
        return vga_surface(img, palette or PAL_DEFAULT, transparent0)

    def pic_surface(self, stem): # Whole VGA file of the PIC folder (default palette, opaque) for cutting button pictures out of it; None when missing / unreadable.
        try:
            return self._load_pic(stem, False)
        except Exception:
            return None

    def make_generic_button(self, w, dark=False): # BUTTON_GENERIC at width w: the two end caps stay as they are, the middle is stretched.
        key = (int(w), bool(dark))
        if key not in self._generic:
            base = self.ui["generic"][1 if dark else 0]
            bw, bh = base.get_size()
            cap = min(8 * UI_SCALE, bw // 2)
            if w <= bw:
                out = pygame.transform.scale(base, (int(w), bh))
            else:
                out = pygame.Surface((int(w), bh), pygame.SRCALPHA)
                out.blit(base, (0, 0), pygame.Rect(0, 0, cap, bh))
                out.blit(base, (int(w) - cap, 0), pygame.Rect(bw - cap, 0, cap, bh))
                mid = base.subsurface(pygame.Rect(cap, 0, bw - 2 * cap, bh))
                out.blit(pygame.transform.scale(mid, (int(w) - 2 * cap, bh)), (cap, 0))
            self._generic[key] = out
        return self._generic[key]

    def menu_background(self, which, size): # Menu picture ("title" = 47.CP, "options" = 22.CP) shown whole (letterboxed) in a size = (W, H) window with nearest-neighbour scaling; None when missing / unreadable. Returns the surface only; the caller centres it.
        key = (which, size)
        if self._menu_bg.get("key") == key:
            return self._menu_bg["surf"]
        stem, pal = MENU_BG[which]
        surf = None
        for ext in (".cp", ".vga"):
            p = find_file(self.pic_dir, stem, ext)
            img = decode_vga(p) if p else None
            if img:
                src = vga_surface(img, pal or PAL_DEFAULT, False)
                k = min(size[0] / float(src.get_width()), size[1] / float(src.get_height()))
                surf = pygame.transform.scale(src, (max(1, int(src.get_width() * k)), max(1, int(src.get_height() * k)))) # No smoothing: crisp pixels.
                break
        self._menu_bg = {"key": key, "surf": surf} # Only the last size is kept (the window can be resized).
        return surf

    def _build_crowd(self): # Create the crowd animation frames from the loaded sprite sheet.
        rect = pygame.Rect(0, 0, min(480, self.field.get_width()), min(33, self.field.get_height()))
        tob = getattr(pygame.image, "tobytes", None) or pygame.image.tostring
        fromb = getattr(pygame.image, "frombytes", None) or pygame.image.fromstring
        raw = tob(self.field.subsurface(rect).copy(), "RGB")
        px = [raw[i:i + 3] for i in range(0, len(raw), 3)]
        uniq = sorted(set(px), key=lambda c: 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2])
        n = len(uniq)
        reach = max(1, min(2, n // 100))
        frames = []
        for f in range(CROWD_FRAMES):
            mp = {}
            for r, c in enumerate(uniq):
                sh = int(round(reach * math.sin(2.0 * math.pi * (f / CROWD_FRAMES + (r * 0.61803) % 1.0))))
                mp[c] = uniq[max(0, min(n - 1, r + sh))]
            frames.append(fromb(b"".join(mp[c] for c in px), rect.size, "RGB").convert())
        return frames

    def crowd_frame(self): # Return the crowd frame selected by the current animation state.
        return self.crowd[(pygame.time.get_ticks() // 280) % len(self.crowd)]


    def sprite(self, sid): # Return a sprite surface for the requested sprite ID.
        s = self._cache.get(sid)
        if s is None:
            col, row = sid % SHEET_COLS, sid // SHEET_COLS
            x0, w = col * CELL_W, CELL_W
            if 142 <= sid <= 147: # Ball + ball shadow: 4 px wide. 148 (player shadow) keeps the full 12 px cell.
                x0, w = x0 + 4, 4
            s = self._cache[sid] = self.sheet.subsurface(pygame.Rect(x0, row * CELL_H, w, CELL_H)).copy()
        return s

    def shadow_anchor(self, prev_sid): # (cx, base_row) of the shadow baked in the previous sprite: lowest opaque row and the centre of its opaque pixels; cell-local.
        a = self._shadow_anchor.get(prev_sid)
        if a is None:
            spr = self.sprite(prev_sid)
            mask = pygame.mask.from_surface(spr)
            y = spr.get_bounding_rect().bottom - 1
            xs = [x for x in range(spr.get_width()) if mask.get_at((x, y))]
            a = self._shadow_anchor[prev_sid] = ((min(xs) + max(xs)) / 2.0 if xs else CELL_W / 2.0, y)
        return a

    def logo(self, logo_id): # Return the logo image mapped to a team logo ID.
        if logo_id in self._logos:
            return self._logos[logo_id]
        surf = None
        if logo_id is not None and logo_id >= 0:
            for stem in (str(logo_id), "%02d" % logo_id, "%03d" % logo_id):
                p = find_file(self.pic_dir, stem)
                img = decode_vga(p) if p else None
                if img:
                    surf = vga_surface(img, PAL_DEFAULT, False)
                    break
        self._logos[logo_id] = surf
        return surf

BOARD_W, BOARD_H, BOARD_SRC = 320, 81, (320, 112) # BOARD_W: rendered width; BOARD_H: rendered height; BOARD_SRC: source dimensions.
DIGIT_W, DIGIT_H, DIGIT_Y, DIGIT_PITCH = 11, 15, 114, 14 # Digits are read from 38.VGA. DIGIT_W: digit width; DIGIT_H: height; DIGIT_Y: source y; DIGIT_PITCH: spacing.
BOARD_LOGO, LOGO_SZ = ((104, 35), (183, 35)), 38 # BOARD_LOGO: logo positions; LOGO_SZ: crop size.
NAME_Y, NAME_MAXW, GOAL_Y = 8, 52, 16 # NAME_Y: team-name y; NAME_MAXW: max name width; GOAL_Y: score y.
INFO_X, INFO_Y0, INFO_DY = (149, 172), 35, 8 # INFO_X: column x positions; INFO_Y0: first row y; INFO_DY: row spacing.
ROSTER_X, ROSTER_W, ROSTER_HDR_Y, ROSTER_Y0, ROSTER_DY = (4, 229), 88, 3, 13, 6 # ROSTER_X: column x; ROSTER_W: column width; ROSTER_HDR_Y: header y; ROSTER_Y0: first row y; ROSTER_DY: row spacing.
ROSTER_BALL_PX = 8 # Horizontal offset of the ball marker in a roster row.
ROSTER_BALL_CY = 2 # Vertical offset of the ball marker relative to a roster row.
BAR_DH = 58 # Height of the bottom status bar in virtual pixels.
SB_DW = 1040 # Virtual width used by scoreboard scaling calculations.


# --- UI button pictures (formerly ui_art.py) ---
# Button pictures cut from 3.VGA (inclusive pixel coordinates x1, y1, x2, y2 of the original sheet).
# Each name maps to a list of rectangles: the three tab pictures have one per division (SERIE A, B, C).

ART_SHEET = "3" # Stem of the picture file (3.VGA).

ART_RECTS = {
    "tab_table": ((0, 48, 31, 70), (33, 48, 64, 70), (66, 48, 97, 70)), # CLASSIFICA, serie A / B / C
    "tab_cal": ((99, 48, 130, 70), (132, 48, 163, 70), (165, 48, 196, 70)), # CALENDARIO
    "tab_squad": ((0, 72, 31, 94), (33, 72, 64, 94), (66, 72, 97, 94)), # SQUADRA
    "play": ((99, 24, 130, 46),), # GIOCA
    "sim": ((33, 144, 64, 166),), # SIMULA
    "fast": ((66, 96, 97, 118),), # SIMULA VELOCE
    "now": ((0, 24, 31, 46),), # SIMULA SUBITO
    "save": ((66, 120, 97, 142),), # SALVA
    "slot": ((33, 120, 64, 142),), # SLOT
    "back": ((165, 120, 196, 142),), # INDIETRO
    "menu_champ": ((33, 0, 64, 22),), # Main menu: CAMPIONATO
    "menu_quick": ((99, 72, 130, 94),), # PARTITA VELOCE
    "menu_options": ((132, 120, 163, 142),), # OPZIONI
    "menu_exit": ((165, 0, 196, 22),), # USCITA
    "menu_exit_sure": ((0, 31, 31, 53),), # USCITA while "Sei sicuro?" is asked (37.VGA)
    "frame": ((0, 0, 49, 40),), # Frame of every button picture (24.VGA) ...
    "frame_down": ((0, 0, 49, 40),), # ... and the same frame while the mouse button is held down (25.VGA).
    "banner": ((0, 0, 319, 68),), # Championship header (23.VGA).
    "arrow_left": ((132, 144, 163, 166),), # Previous page of the slots (3.VGA).
    "arrow_right": ((99, 144, 130, 166),), # Next page of the slots (3.VGA).
    "manager_frame": ((0, 57, 57, 134),), # Frame of the manager: face above, name below (35.VGA).
}
ART_SHEET_OF = {"menu_exit_sure": "37", "frame": "24", "frame_down": "25", "banner": "23", "manager_frame": "35"} # Pictures that live in another file than ART_SHEET.
FRAME_W, FRAME_H = 50, 41 # Size of the button frame; the buttons (32x23, back 26x23) are centred inside it.
MANAGER_BOXES = dict(face=(7, 7, 49, 48), name=(7, 63, 49, 69)) # Empty (black) areas of the manager frame (inclusive): the face (40x40 picture, centred) and the typed name.
BANNER_BOXES = dict(face=(15, 18, 54, 57), chart=(63, 24, 177, 43), logo=(185, 17, 226, 58), title=(74, 9, 165, 18), lower=(62, 49, 178, 58), sheet=(243, 12, 303, 63)) # Empty areas of the banner (inclusive).


def art_size(name): # (width, height) in original pixels.
    x1, y1, x2, y2 = ART_RECTS[name][0]
    return x2 - x1 + 1, y2 - y1 + 1

NO_TRIM = ("frame", "frame_down", "banner", "manager_frame") # Every other picture has a 1-pixel black border that is cut away (the picture is stretched back over the frame's free space).


# --- Window/view layout (formerly layout.py) ---
HUD_H = 76 # Height reserved for the bottom match HUD.


def board_scale(view_w): # Calculate the scoreboard scale for the current view width.
    return clamp(view_w / float(SB_DW), 0.4, 1.12)


def compute_layout(zoom, scroll): # Calculate the field viewport layout for the requested zoom and scroll.
    from geometry import FH, FW, WIN_H, WIN_W # Imported here: geometry itself imports graphics_system (circular import otherwise).
    vw, vh = (WIN_W, WIN_H) if scroll else (FW, FH)
    view_w, view_h = vw * zoom, vh * zoom
    s = board_scale(view_w)
    kb = max(1, int(view_w // BOARD_W))
    bh = BOARD_H * kb
    bar_h = int(round(BAR_DH * s))
    return dict(vw=vw, vh=vh, view_w=view_w, view_h=view_h, bs=s, kb=kb, bh=bh, bar_h=bar_h, W=view_w, H=bh + view_h + bar_h + HUD_H)


SU_W, SU_H = 1024, 768 # Virtual width/height of the substitution interface.

class Scoreboard: # Scoreboard, team roster, and match-information rendering.
    BG, FRAME = (13, 17, 38), (72, 82, 138)
    LIT, WHITE, DIM = (154, 164, 228), (228, 232, 252), (104, 112, 160)

    def __init__(self, board_path, fonts, role_tag, team_col, team_names, translate): # Initialize scoreboard, fonts, role labels, colors, and team names.
        self.fonts = fonts
        self.role_tag = role_tag
        self.team_col = team_col
        self.team_names = team_names
        self.translate = translate
        self.hit_rows, self.hit_form = [], []
        self.rect = pygame.Rect(0, 0, 0, 0)
        self.lo = pygame.Surface((BOARD_W, BOARD_H))
        self._logo = {}
        self._fit_cache = {}
        self._roster_icon_cache = {}
        self._clock_icon_cache = {}
        self._scaled_board_cache = {}
        self.base, self.goal_letters = self._load_board(board_path, translate)
        self.gfx_icon = None


    def font(self, px): # Get a cached font for the requested pixel size.
        return self.fonts.get(px)

    def fit(self, text, font, maxw): # Fit scoreboard text within the supplied width.
        base_font = getattr(font, "font", font)
        font_scale = getattr(font, "ps", getattr(font, "scale", 1))
        key = (text, int(maxw), id(base_font), int(font_scale))
        cached = self._fit_cache.get(key)
        if cached is not None:
            return cached
        if font.size(text)[0] <= maxw:
            result = text
        else:
            while text and font.size(text + "...")[0] > maxw:
                text = text[:-1]
            result = text + "..."
        if len(self._fit_cache) > 2048:
            self._fit_cache.clear()
        self._fit_cache[key] = result
        return result

    @staticmethod
    def put(surf, img, cx=None, cy=None, left=None, top=None): # Place a scoreboard image using centre or top-left coordinates.
        r = img.get_rect()
        if cx is not None:
            r.centerx = int(cx)
        if cy is not None:
            r.centery = int(cy)
        if left is not None:
            r.left = int(left)
        if top is not None:
            r.top = int(top)
        surf.blit(img, r)


    @staticmethod
    def _load_board(path, translate): # Load the scoreboard source image and prepare its drawing surface.
        try:
            img = pygame.image.load(path).convert_alpha()
        except pygame.error as ex:
            raise OSError(translate("err.gfx_unreadable_ex", path=path, reason=ex))
        if img.get_size() != BOARD_SRC:
            img = pygame.transform.scale(img, BOARD_SRC)
        base = img.subsurface(pygame.Rect(0, 0, BOARD_W, BOARD_H)).copy()
        goal_letters = [img.subsurface(pygame.Rect(243 + i * DIGIT_PITCH, 84, DIGIT_W, DIGIT_H)).copy()
                        for i in range(4)]
        return base, goal_letters

    def _logo_img(self, g, t): # Resolve the correct logo image for the supplied team.
        td = g.team_data[t]
        key = (t, td["logo"], td["name"])
        if key in self._logo:
            return self._logo[key]
        img = g.gfx.logo(td["logo"])
        im = None
        if img is not None:
            iw, ih = img.get_size()
            k = min(LOGO_SZ / float(iw), LOGO_SZ / float(ih))
            im = pygame.transform.scale(img, (max(1, int(iw * k)), max(1, int(ih * k))))
        if len(self._logo) > 64:
            self._logo.clear()
        self._logo[key] = im
        return im


    @staticmethod
    def event_pic(g, t): # Picture shown instead of team t's logo while an event it caused is on: goal, yellow / red card, injury; else None.
        pics = getattr(g.gfx, "event_pics", None)
        if not pics:
            return None
        m = g.mode
        if m == "goal":
            gl = getattr(g, "goal", None)
            return pics["goal"] if gl and gl.get("team") == t else None
        if m == "foul":
            f = getattr(g, "foul", None)
            if f and f.get("card") and f.get("shown") and f["off"].team == t:
                return pics["red" if f["card"] == "R" else "yellow"]
            return None
        if m == "injury":
            inj = getattr(g, "injury", None)
            p = inj.get("p") if inj else None
            return pics["injury"] if p is not None and p.team == t else None
        return None

    def text_at(self, lo, f, text, color, x, y, cx=None): # Render aligned text on the scoreboard surface.
        if self.fonts.modern:
            self.defer.append((text, tuple(color[:3]), x, y, cx))
            return
        im = f.render(text, True, color)
        lo.blit(im, ((cx - im.get_width() // 2) if cx is not None else x, y))

    def draw(self, surf, g, W, H): # Draw the scoreboard with current score, time, team, and roster information.

        pixel_scale = max(
            1,
            min(int(W // BOARD_W), int(H // BOARD_H))
        )

        draw_w = BOARD_W * pixel_scale
        draw_h = BOARD_H * pixel_scale


        off_x = int((W - draw_w) // 2)
        off_y = int((H - draw_h) // 2)
        lo = self.lo
        self.ps = pixel_scale
        self.defer = []
        f = LoMetrics(self.fonts.modern_font(self.modern_px(pixel_scale)), pixel_scale) if self.fonts.modern else self.fonts.small(1)
        self._f = f
        lo.fill(self.BG)
        for t in (0, 1):
            x, y = BOARD_LOGO[t]
            lo.fill((8, 10, 24), (x, y, LOGO_SZ, LOGO_SZ))
            im = self.event_pic(g, t) or self._logo_img(g, t)
            if im is not None:
                lo.blit(im, im.get_rect(center=(x + LOGO_SZ // 2, y + LOGO_SZ // 2)))
        lo.blit(self.base, (0, 0))
        mp = pygame.mouse.get_pos()
        mx = (mp[0] - off_x) / pixel_scale
        my = (mp[1] - off_y) / pixel_scale
        for t in (0, 1):
            cx = BOARD_LOGO[t][0] + LOGO_SZ // 2
            name = self.fit(self.team_names[t].upper(), f, NAME_MAXW)
            self.text_at(lo, f, name, self.LIT, 0, NAME_Y, cx=cx)
            score_rect = pygame.Rect(98 if t == 0 else 178, GOAL_Y, 49, DIGIT_H)
            ticker = (g.mode == "goal" and g.goal and g.goal.get("team") == t
                      and g.goal.get("t", 999.0) < ((score_rect.w + 7 * (DIGIT_W + 3)) / GOAL_SCROLL_STEP) * GOAL_SCROLL_INTERVAL)
            if ticker:
                letters = self.goal_letters
                glyphs = [letters[0], letters[1], letters[1], letters[1], letters[1], letters[2], letters[3]]
                step_w = DIGIT_W + 3
                progress = int(g.goal["t"] / GOAL_SCROLL_INTERVAL) * GOAL_SCROLL_STEP
                x = ((score_rect.right + 1) & ~1) - progress
                old_clip = lo.get_clip()
                lo.set_clip(score_rect)
                for glyph in glyphs:
                    lo.blit(glyph, (x, GOAL_Y))
                    x += step_w
                lo.set_clip(old_clip)
            else:
                sc = min(g.score[t], 99)
                digs = [sc // 10, sc % 10] if sc >= 10 else [sc]
                x = cx - (len(digs) * DIGIT_W + len(digs) - 1) // 2
                if t == 1:
                    x -= 1
                for d in digs:
                    lo.blit(g.gfx.digits[d], (x, GOAL_Y))
                    x += DIGIT_W + 1
        st = g.stats
        on = [sum(1 for p in g.team_p[t] if p.state != "out") for t in (0, 1)]
        rows = (st["yellow"], st["red"], st.get("injured", [0, 0]), on, st["shots"])
        for i, vals in enumerate(rows):
            y = INFO_Y0 + i * INFO_DY
            for t in (0, 1):
                txt = str(vals[t])
                dx = -3 if len(txt) >= 2 else 0
                self.text_at(lo, f, txt, self.LIT, INFO_X[t] + dx, y)
        rows_hit, form_hit = [], []
        for t in (0, 1):
            self.draw_roster(lo, g, t, mx, my, rows_hit, form_hit)
        board_size = (draw_w, draw_h)
        scaled_board = self._scaled_board_cache.get(board_size)
        if scaled_board is None:
            scaled_board = pygame.Surface(board_size)
            self._scaled_board_cache[board_size] = scaled_board
        pygame.transform.scale(lo, board_size, scaled_board)
        surf.blit(scaled_board, (off_x, off_y))
        if self.defer:
            mf = self.fonts.modern_font(self.modern_px(pixel_scale))
            for text, col, x, y, cx in self.defer:
                im = mf.render(text, True, col)
                px_ = cx * pixel_scale - im.get_width() // 2 if cx is not None else x * pixel_scale
                surf.blit(im, (off_x + int(px_), off_y + int((y + 3) * pixel_scale) - im.get_height() // 2))
        self.rect = pygame.Rect(off_x, off_y, draw_w, draw_h)


        up = lambda r: pygame.Rect(
            off_x + r.x * pixel_scale,
            off_y + r.y * pixel_scale,
            r.w * pixel_scale,
            r.h * pixel_scale
        )
        self.hit_rows = [(up(r), p) for r, p in rows_hit]
        self.hit_form = [(up(r), t, d) for r, t, d in form_hit]

    @staticmethod
    def modern_px(ps): # Scale a logical font size for the modern font renderer.
        return max(8, int(round(6.5 * ps)))

    def draw_roster(self, lo, g, t, mx, my, rows_hit, form_hit): # Draw both roster columns and register their interactive hit regions.
        f = self._f
        x0, w, col = ROSTER_X[t], ROSTER_W, self.team_col[t]
        hy = ROSTER_HDR_Y
        self.text_at(lo, f, g.form_names[t], self.WHITE, 0, hy, cx=x0 + w // 2)
        for dx, delta, ch in ((0, -1, "<"), (w - 8, 1, ">")):
            r = pygame.Rect(x0 + dx - 1, hy - 2, 10, 9)
            self.text_at(lo, f, ch, (255, 224, 90) if r.collidepoint(mx, my) else self.LIT, r.x + 2, hy)
            form_hit.append((r, t, delta))
        form_hit.append((pygame.Rect(x0 + 10, hy - 2, w - 20, 9), t, 1))
        pygame.draw.line(lo, col, (x0, ROSTER_Y0 - 3), (x0 + w - 1, ROSTER_Y0 - 3))
        for i, p in enumerate(g.team_p[t]):
            y = ROSTER_Y0 + ROSTER_DY * i
            r = pygame.Rect(x0 - 1, y - 1, w + 2, ROSTER_DY)
            out = p.state == "out" or p.red
            sel = g.cp is p
            if sel:
                lo.fill((96, 82, 20), r)
                lo.fill((255, 215, 0), (r.x, r.y, 1, r.h))
            elif r.collidepoint(mx, my) and not out:
                lo.fill((36, 44, 92), r)
            text_y = y - 1
            self.text_at(lo, f, str(p.num), tuple(v // 2 for v in col) if out else col, x0 + (4 if 1 <= p.num <= 9 else 1), text_y)
            right = x0 + w - 1
            fs = None if out else g.fatigue_sign(t, p.sq) if hasattr(g, "fatigue_sign") else None
            if fs:
                lv = g.fat_of(p) if hasattr(g, "fat_of") else (1.0 if fs == "down" else 0.0) # Fatigue level 0..1 decides colour and blinking.
                if fs == "down": # Getting tired: blinking yellow up to 40 %, fixed yellow to 60 %, orange to 80 %, red to 100 %.
                    fc, blink = ((240, 210, 40) if lv < 0.6 else (255, 150, 40) if lv < 0.8 else (232, 62, 62)), lv < 0.4
                else: # Recovering: blinking red from 100 % to 80 %, fixed orange to 60 %, yellow to 40 %, green to 0 %.
                    fc, blink = ((232, 62, 62) if lv >= 0.8 else (255, 150, 40) if lv >= 0.6 else (240, 210, 40) if lv >= 0.4 else (70, 212, 96)), lv >= 0.8
            if fs and not (blink and int(getattr(g, "t_all", 0.0) * 2.5) % 2):
                head, stem = ((y, y + 1, y + 2), (y + 3, y + 4)) if fs == "up" else ((y + 2, y + 3, y + 4), (y, y + 1))
                for k, hy_ in enumerate(head if fs == "up" else head[::-1]): # Arrow head: 1, 3, 5 px wide towards its base.
                    n = 1 + 2 * k
                    lo.fill(fc, (right - 2 - k, hy_, n, 1))
                for sy in stem:
                    lo.fill(fc, (right - 2, sy, 1, 1))
            if fs:
                right -= 7
            if p.red or p.yellow:
                lo.fill((230, 30, 30) if p.red else (240, 240, 0), (right - 1, y, 2, 4))
                right -= 4
            if p.injured and not out:
                lo.fill((235, 25, 25), (right - 4, y + 2, 5, 1))
                lo.fill((235, 25, 25), (right - 2, y, 1, 5))
                right -= 7
            if any(e["out"] is p for e in g.sub_q[t]):
                for j in range(3):
                    lo.fill((255, 150, 40), (right - 4 + j, y + j, 5 - 2 * j, 1))
                right -= 6
            if g.ball.owner is p:
                icon = self.roster_ball()
                lo.blit(icon, (right - icon.get_width() + 1, y + ROSTER_BALL_CY - icon.get_height() // 2))
                right -= icon.get_width() + 2
            c = (110, 70, 80) if p.red else (96, 100, 130) if out else (255, 236, 150) if sel else self.LIT
            nx = x0 + 16
            role = self.role_tag.get(g.natural_role(p.sq), "")
            if role:
                self.text_at(lo, f, role, c, nx, text_y)
                nx += 18
            self.text_at(lo, f, self.fit(p.name, f, max(0, right - nx)), c, nx, text_y)
            if out:
                pygame.draw.line(lo, c, (nx, y + 2), (right - 1, y + 2))
            rows_hit.append((r, p))

    def roster_ball(self): # Return the ball marker used to identify the player in possession.
        icon = self._roster_icon_cache.get(ROSTER_BALL_PX)
        if icon is None:
            src = self.gfx_icon
            h = ROSTER_BALL_PX
            w = max(2, int(round(src.get_width() * h / float(max(1, src.get_height())))))
            icon = pygame.transform.scale(src, (w, h))
            self._roster_icon_cache[ROSTER_BALL_PX] = icon
        return icon

    def click(self, pos, g): # Handle scoreboard and roster clicks and update the corresponding game state.
        for r, t, delta in self.hit_form:
            if r.collidepoint(pos):
                g.change_formation(t, delta)
                return True
        for r, p in self.hit_rows:
            if r.collidepoint(pos):
                g.pick_player(p)
                return True
        return self.rect.collidepoint(pos)

    def draw_bar(self, surf, g, y, W, H): # Render the lower bar with current status and informational text.
        s = g.bs
        S = lambda v: max(1, int(round(v * s)))
        pygame.draw.rect(surf, (6, 6, 12), (0, y, W, H))
        cy = y + H // 2
        label = g.minute_label()
        f = self.fonts.get(S(36))
        txt = f.render(label, True, (206, 212, 246))
        shadow = f.render(label, True, (40, 44, 86))
        gap = S(14)
        gi = S(8)
        ci = g.gfx.clock_icon
        icon_h = max(1, int(round(txt.get_height() * 1.08)))
        icon_w = max(1, int(round(ci.get_width() * icon_h / float(max(1, ci.get_height())))))
        clock_key = (icon_w, icon_h)
        icon = self._clock_icon_cache.get(clock_key)
        if icon is None:
            icon = pygame.transform.scale(ci, clock_key)
            self._clock_icon_cache[clock_key] = icon
        iw = icon.get_width()
        total = iw + gi + txt.get_width() + gi + iw
        x0 = (W - total) // 2
        left = x0 + iw + gi
        surf.blit(icon, icon.get_rect(midleft=(x0, cy)))
        surf.blit(icon, icon.get_rect(midright=(x0 + total, cy)))
        surf.blit(shadow, shadow.get_rect(midleft=(left + 2, cy + 2)))
        surf.blit(txt, txt.get_rect(midleft=(left, cy)))
        m = S(34)
        bh = S(15)
        lb = pygame.Rect(m, cy - bh // 2, x0 - gap - m, bh)
        rb = pygame.Rect(x0 + total + gap, cy - bh // 2, W - m - (x0 + total + gap), bh)
        h1 = min(1.0, g.real_t / g.half_secs) if g.half == 1 else 1.0
        h2 = (min(1.0, g.real_t / g.half_secs) if g.half == 2 else 0.0)
        for rect, frac, from_left in ((lb, h1, True), (rb, h2, False)):
            pygame.draw.rect(surf, (24, 28, 58), rect, border_radius=S(3))
            w = int((rect.w - 4) * frac)
            if w > 0:
                fr = pygame.Rect(rect.left + 2, rect.top + 2, w, rect.h - 4)
                if not from_left:
                    fr.right = rect.right - 2
                pygame.draw.rect(surf, (98, 110, 186), fr, border_radius=S(2))
                pygame.draw.rect(surf, (236, 224, 70), (fr.left, fr.top + max(1, fr.h // 5), fr.w, max(2, fr.h // 4)))
            pygame.draw.rect(surf, (96, 106, 170), rect, max(2, S(2)), border_radius=S(3))
        sf = self.fonts.get(S(20))
        for rect, tx_ in ((lb, self.translate("hud.half_1")), (rb, self.translate("hud.half_2"))):
            t = sf.render(tx_, True, (120, 130, 186))
            surf.blit(t, t.get_rect(midtop=(rect.centerx, rect.bottom + 2)))

