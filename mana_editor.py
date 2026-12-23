"""
HEADER (984 bytes, 0x0000-0x03D7)
  0x0000  LOGO ID LEAGUE   64 x 1 byte   (img index .\\PIC\\NN.VGA, decimal)
  0x0040  CTF LEAGUE       64 x 3 bytes  (Condition / Technique / Form)
  0x0100  CTF EUROPE      136 x 3 bytes
  0x0298  POINTS LEAGUE    64 x 2 bytes  (byte0=max, byte1=min, range 0-254)
  0x0318  GOALS LEAGUE     64 x 2 bytes
  0x0398  RANK LEAGUE      64 x 1 byte   (initial ranking position)

LEAGUE SECTION (0x03D8, 64 teams x 543 bytes)
  23 bytes  team name  (ASCII, zero-padded)
  20 x 26 bytes  player names

EUROPE SECTION (0x8B98, 136 teams x 23 bytes)
  23 bytes  team name  (ASCII uppercase, zero-padded)
"""

import os
import csv
import copy
import json
import random
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk

HDR_LOGO_OFF = 0x0000
HDR_CTF_L_OFF = 0x0040
HDR_CTF_E_OFF = 0x0100
HDR_PTS_OFF = 0x0298
HDR_GLS_OFF = 0x0318
HDR_RNK_OFF = 0x0398
LEAGUE_START = 0x03D8
TEAM_RECORD = 23 + 20 * 26
EUROPE_START = LEAGUE_START + 64 * TEAM_RECORD
EUROPE_RECORD = 23

N_LEAGUE = 64
N_EUROPE = 136

LEAGUE_BOUNDS = [(0, 18, 18), (18, 20, 20), (38, 20, 20), (58, 6, 6)]

def set_league1_size(n: int):
    n = 20 if n == 20 else 18
    LEAGUE_BOUNDS[:] = [(0, n, n), (n, 20, 20), (n + 20, 20, 20), (n + 40, 24 - n, 24 - n)]

CTF_BASE = (70, 34, 20) 


def _tdiv(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _ctf_group(i: int, l1: int) -> int:
    return 0 if i < l1 else (1 if i < l1 + 20 else 2)


def calc_ctf(teams: list, l1: int = 18, rng=random) -> list:
    sp = [0]*3; sgs = [0]*3; sgc = [0]*3; cnt = [0]*3
    for i, t in enumerate(teams):
        g = _ctf_group(i, l1)
        sp[g] += t["pts"][0]; sgs[g] += t["gls"][0]; sgc[g] += t["gls"][1]
        if t["rank"]:
            cnt[g] += 1
    avg = []
    for g in range(3):
        a = []
        for v in (sp[g], sgs[g], sgc[g]):
            if cnt[g]:
                v //= cnt[g]
            a.append(v if v else 1)
        avg.append(a)
    size = (l1, 20)
    out = []
    for i, t in enumerate(teams):
        g = _ctf_group(i, l1)
        p0, p1 = t["pts"]; gs, gc = t["gls"]; rank = t["rank"]
        if rank and g != 2:
            x = _tdiv(-100*p0, avg[g][0]) + 100 if p0 else 0
            y = (size[g] - rank) - _tdiv(x, 20)
            gcv = _tdiv(-100*gc, avg[g][2]) + 100 if (gs and gc) else 0
            gsv = _tdiv(-100*gs, avg[g][1]) + 100 if (gs and gc) else 0
            b0 = CTF_BASE[g] + _tdiv(gcv, 20) + y;  b0 += _tdiv(b0, 20)
            b1 = CTF_BASE[g] + y;                   b1 += _tdiv(b1, 20)
            b2 = CTF_BASE[g] - _tdiv(gsv, 20) + y;  b2 += _tdiv(b2, 20)
            rnd = False
        else:
            r = rng.randint(0, 25)
            b0, b1, b2 = (rng.randint(0, 5) + CTF_BASE[g] - rng.randint(0, 5) + r for _ in range(3))
            rnd = True
        bs = [b0, b1, b2]
        if g == 1:
            bs = [max(38, min(74, _tdiv(125*b, 100))) for b in bs]
        bs = [max(20, min(95, b)) for b in bs]
        out.append((bs, rnd))
    return out


def guess_league1_size(parsed: dict) -> int:
    teams = parsed["teams"]
    score = {}
    for l1 in (18, 20):
        res = calc_ctf(teams, l1)
        score[l1] = sum(1 for t, (c, rnd) in zip(teams, res) if not rnd and list(t["ctf"]) == c)
    if max(score.values()) >= 5 and score[18] != score[20]:
        return 18 if score[18] > score[20] else 20
    return 20 if (teams[18]["rank"], teams[19]["rank"]) == (19, 20) else 18


UEFA_MIN_MEAN = 79  # Legacy RANDOMIZE threshold; RANK uses the wider band below.
UEFA_MEAN_MIN = 72
UEFA_MEAN_MAX = 85


def uefa_mean(europe: list) -> float:
    vals = [v for e in europe for v in e["ctf"]]
    return sum(vals) / len(vals) if vals else 0.0


def uefa_mean_ok(europe: list) -> bool:
    """Visual warning threshold only; it never blocks saving."""
    vals = [v for e in europe for v in e["ctf"]]
    if not vals:
        return False
    return (sum(vals) / len(vals)) >= UEFA_MIN_MEAN


def generate_ranked_uefa_stats(lo: int, hi: int, rng=random) -> list[list[int]]:
    """Generate an ordered UEFA strength curve spanning the selected range.

    The curve has three deliberately different zones: a more differentiated
    elite group, a broad randomly-shaped middle, and a multi-team lower tail
    that reaches the bottom of the selected range gradually. Equal team means
    are allowed outside the elite group. The global mean is randomized within
    72-85 whenever that is mathematically possible for the selected range.
    """
    if lo > hi:
        lo, hi = hi, lo
    if lo < 0 or hi > 99:
        raise ValueError("UEFA stats range must be between 0 and 99.")

    n = N_EUROPE
    span = hi - lo
    global_min = max(UEFA_MEAN_MIN, lo)
    global_max = min(UEFA_MEAN_MAX, hi)
    if global_min > global_max:
        raise ValueError(
            f"The selected range {hi}-{lo} cannot produce an overall UEFA "
            f"mean between {UEFA_MEAN_MIN} and {UEFA_MEAN_MAX}."
        )
    if span == 0:
        return [[lo, lo, lo] for _ in range(n)]

    # Keep both ends close to the user's limits without forcing an identical
    # 99-99-99 / 10-10-10 triple for the strongest or weakest team.
    bottom_margin_max = min(
        6,
        max(1, 3 * span - 2),
        max(0, int(3 * global_max - 3 * lo - 1)),
    )
    bottom_margin = rng.randint(1, bottom_margin_max) if bottom_margin_max > 0 else 0
    bottom_total = 3 * lo + bottom_margin

    required_top_total = (
        global_min * 3 * n - bottom_total + (n - 2)
    ) // (n - 1)
    top_margin_max = min(
        9,
        max(1, 3 * span - 1),
        max(0, 3 * hi - required_top_total),
        max(0, 3 * hi - bottom_total - 1),
    )
    # Very occasionally allow the absolute maximum, but do not make a
    # three-identical-values maximum the normal outcome.
    rare_maximum = span >= 20 and top_margin_max > 0 and rng.random() < 0.005
    top_margin = 0 if rare_maximum or top_margin_max <= 0 else rng.randint(1, top_margin_max)
    top_total = 3 * hi - top_margin

    if top_total <= bottom_total:
        raise ValueError(
            f"The range {hi}-{lo} is too narrow to create different ranked "
            "team averages while keeping the global mean between 72 and 85."
        )

    # Build a visibly differentiated top group. Each elite step loses at
    # least two points from the three-value sum, with random extra drops.
    initial_steps = min(9, max(0, (top_total - bottom_total) // 12))
    max_drop = min(45, (top_total - bottom_total) // 4)
    base_clearance = min(
        3.0,
        max(0.0, (top_total / 3 - bottom_total / 3) * 0.05),
        max(0.0, (hi - global_min) * 0.25),
    )
    chosen = None

    # For tight ranges relax the elite/middle gap and, only if needed,
    # reduce the number of specially separated top teams.
    for clearance_factor in (1.0, 0.5, 0.0):
        clearance = base_clearance * clearance_factor
        for steps in range(initial_steps, -1, -1):
            min_drop = steps * 2
            local_max_drop = max(min_drop, max_drop)
            if steps == 0:
                drop_candidates = [0]
            else:
                preferred = rng.randint(min_drop, local_max_drop)
                drop_candidates = sorted(
                    range(min_drop, local_max_drop + 1),
                    key=lambda value: (abs(value - preferred), rng.random()),
                )

            for total_drop in drop_candidates:
                elite = [top_total]
                if steps:
                    extra = total_drop - 2 * steps
                    weights = [rng.uniform(0.55, 1.45) for _ in range(steps)]
                    raw = [extra * weight / sum(weights) for weight in weights] if extra else [0] * steps
                    additions = [int(value) for value in raw]
                    remainder = extra - sum(additions)
                    order = sorted(
                        range(steps),
                        key=lambda index: (raw[index] - additions[index], rng.random()),
                        reverse=True,
                    )
                    for index in order[:remainder]:
                        additions[index] += 1
                    for drop in (2 + value for value in additions):
                        elite.append(elite[-1] - drop)

                middle_count = n - len(elite) - 1
                elite_floor = elite[-1]
                elite_sum = sum(elite)
                target_min = max(
                    global_min * 3 * n,
                    elite_sum + bottom_total + middle_count * bottom_total,
                )
                target_max = min(
                    global_max * 3 * n,
                    int(elite_sum + bottom_total + middle_count * (elite_floor - 3 * clearance)),
                )
                if target_min <= target_max:
                    chosen = (elite, middle_count, target_min, target_max, clearance)
                    break
            if chosen:
                break
        if chosen:
            break

    if not chosen:
        raise ValueError(
            f"The range {hi}-{lo} cannot span its endpoints and also keep the "
            f"overall UEFA mean between {UEFA_MEAN_MIN} and {UEFA_MEAN_MAX}."
        )

    elite, middle_count, target_min, target_max, _clearance = chosen
    target_total = rng.randint(target_min, target_max)
    target_mean = target_total / (3 * n)
    elite_floor = elite[-1]
    bottom_mean = bottom_total / 3
    middle_mean = (target_mean * n - sum(elite) / 3 - bottom_mean) / middle_count
    if elite_floor > bottom_total:
        beta_mean = (middle_mean - bottom_mean) / (elite_floor / 3 - bottom_mean)
    else:
        beta_mean = 0.0
    beta_mean = max(0.0, min(1.0, beta_mean))

    # A lower concentration creates a wider, less clustered middle section.
    concentration = rng.uniform(4.5, 8.5)
    if beta_mean <= 0.0:
        samples = [0.0] * middle_count
    elif beta_mean >= 1.0:
        samples = [1.0] * middle_count
    else:
        alpha = max(0.15, beta_mean * concentration)
        beta = max(0.15, (1.0 - beta_mean) * concentration)
        samples = [rng.betavariate(alpha, beta) for _ in range(middle_count)]

    middle_totals = sorted(
        (int(round(bottom_total + value * (elite_floor - bottom_total))) for value in samples),
        reverse=True,
    )

    # Turn the weakest section into a gradual multi-team tail. This prevents
    # the minimum from appearing only as a sudden drop at position 136.
    profile = None
    for tail_count in range(min(12, len(middle_totals)), -1, -1):
        if tail_count == 0:
            core = list(middle_totals)
            tail = []
            floor_value = bottom_total
        else:
            core = middle_totals[:-tail_count]
            tail_start = middle_totals[-tail_count]
            if tail_count == 1:
                tail = [tail_start]
            else:
                tail_end = min(tail_start, bottom_total + 1)
                total_drop = tail_start - tail_end
                weights = [rng.uniform(0.65, 1.35) for _ in range(tail_count - 1)]
                if total_drop > 0:
                    raw_drops = [total_drop * weight / sum(weights) for weight in weights]
                    drops = [int(value) for value in raw_drops]
                    remainder = total_drop - sum(drops)
                    order = sorted(
                        range(len(raw_drops)),
                        key=lambda index: (raw_drops[index] - drops[index], rng.random()),
                        reverse=True,
                    )
                    for index in order[:remainder]:
                        drops[index] += 1
                else:
                    drops = [0] * (tail_count - 1)
                tail = [tail_start]
                for drop in drops:
                    tail.append(tail[-1] - drop)
                tail[-1] = tail_end
            floor_value = tail_start

        fixed_total = sum(elite) + bottom_total + sum(tail)
        if fixed_total + len(core) * floor_value <= target_total <= fixed_total + len(core) * elite_floor:
            profile = (core, tail, floor_value, fixed_total)
            break

    if profile is None:
        raise ValueError(
            f"The range {hi}-{lo} cannot produce a gradual ranked UEFA tail "
            f"while keeping the overall mean between {UEFA_MEAN_MIN} and {UEFA_MEAN_MAX}."
        )

    core, tail, floor_value, fixed_total = profile
    difference = target_total - (fixed_total + sum(core))

    # Correct sampling noise without changing order or flattening the tail.
    while difference:
        if difference > 0:
            available = [index for index, value in enumerate(core) if value < elite_floor]
            if not available:
                raise ValueError("Unable to balance the ranked UEFA values for this range.")
            rng.shuffle(available)
            step = max(1, difference // len(available))
            for index in available:
                amount = min(step, elite_floor - core[index], difference)
                core[index] += amount
                difference -= amount
                if difference <= 0:
                    break
        else:
            available = [index for index, value in enumerate(core) if value > floor_value]
            if not available:
                raise ValueError("Unable to balance the ranked UEFA values for this range.")
            rng.shuffle(available)
            step = max(1, (-difference) // len(available))
            for index in available:
                amount = min(step, core[index] - floor_value, -difference)
                core[index] -= amount
                difference += amount
                if difference >= 0:
                    break

    core.sort(reverse=True)
    team_totals = elite + core + tail + [bottom_total]
    if len(team_totals) != n:
        raise RuntimeError("Invalid internal UEFA ranking length.")

    def _organic_triple(total: int) -> list[int]:
        base, remainder = divmod(total, 3)
        balanced = [base + (1 if index < remainder else 0) for index in range(3)]
        max_deviation = min(9, max(1, span))
        min_spread = 3 if span >= 3 else 1
        candidates = []
        fallback = balanced
        fallback_spread = 0

        for _ in range(120):
            d1 = rng.randint(-max_deviation, max_deviation)
            d2 = rng.randint(-max_deviation, max_deviation)
            d3 = -d1 - d2
            if abs(d3) > max_deviation:
                continue
            candidate = [balanced[0] + d1, balanced[1] + d2, balanced[2] + d3]
            if not all(lo <= value <= hi for value in candidate):
                continue
            spread_value = max(candidate) - min(candidate)
            if spread_value > fallback_spread:
                fallback = candidate
                fallback_spread = spread_value
            if min_spread <= spread_value <= min(12, span):
                candidates.append(candidate)

        stats = list(rng.choice(candidates) if candidates else fallback)
        rng.shuffle(stats)
        return stats

    return [_organic_triple(total) for total in team_totals]


PLAYER_ROLES = ["P"]*2 + ["D"]*5 + ["C"]*8 + ["A"]*5
ROLE_COLOR = {"P": "#2980b9", "D": "#27ae60", "C": "#e67e22", "A": "#c0392b"}

BG = "#F4F6F9"
FG = "#2C3E50"
ACCENT = "#3498DB"
MUTED = "#7F8C8D"
RED = "#C0392B"

LEAGUE_BTN_COLORS = ["#1a6b3c", "#8B0000", "#1a3a6b", "#5a2d82"]
LEAGUE_BTN_ACTIVE = ["#27ae60", "#c0392b", "#2980b9", "#8e44ad"]

def load_vga_image(vga_path: str, palette_path: str = None, game_mode: str = "EM") -> Image.Image | None:
    if not os.path.isfile(vga_path):
        return None
    try:
        with open(vga_path, "rb") as f:
            data = f.read()
        file_size = len(data)
        header_len = 8 if game_mode == "BMH" else 6
        if file_size < header_len + 1:
            return None
        width = data[0] + (data[1] << 8)
        height = data[2] + (data[3] << 8)
        if width <= 0 or height <= 0 or width > 640 or height > 480:
            return None
        if game_mode == "BMH":
            payload_len = data[4] | (data[5] << 8) | (data[6] << 16) | (data[7] << 24)
        else:
            payload_len = data[4] | (data[5] << 8)
        payload_plus_header = payload_len + header_len
        payload_end = payload_plus_header - 1
        if payload_end >= file_size or payload_end < header_len:
            return None
        palette = []
        if file_size > payload_plus_header:
            pal_bytes = data[payload_plus_header:]
            for b in pal_bytes[:768]:
                palette.append(b * 4 if max(pal_bytes[:768]) <= 63 else b)
        elif palette_path and os.path.isfile(palette_path):
            with open(palette_path, "rb") as pf:
                pal_bytes = pf.read()
            for b in pal_bytes[:768]:
                palette.append(b * 4 if max(pal_bytes[:768]) <= 63 else b)
        else:
            for i in range(256):
                palette.extend([i, i, i])
        while len(palette) < 768:
            palette.extend([0, 0, 0])
        palette = palette[:768]
        offset = data[payload_end] - 1
        if offset < 1:
            return None
        pixels = bytearray()
        i = header_len
        target_pixels = width * height
        while i < payload_end and len(pixels) < target_pixels:
            b = data[i]
            if b > (offset + 1):
                if i + 1 >= payload_end:
                    break
                count = b - offset
                val = data[i + 1]
                pixels.extend([val] * count)
                i += 2
            elif b == 0:
                if i + 1 >= payload_end:
                    break
                val = data[i + 1]
                pixels.append(val)
                i += 2
            elif b == (offset + 1):
                i += 1
            else: 
                count = b + 1
                if i + count >= payload_end:
                    break
                pixels.extend(data[i + 1 : i + 1 + count])
                i += count + 1
        if len(pixels) < target_pixels:
            pixels.extend([0] * (target_pixels - len(pixels)))
        else:
            pixels = pixels[:target_pixels]
        img = Image.frombytes("P", (width, height), bytes(pixels))
        img.putpalette(palette)
        return img.convert("RGBA")
    except Exception as e:
        print(f"Errore durante il caricamento del file VGA {vga_path}: {e}")
        return None

_TEXT_FONT = "MICRO4.FON"
_LEGACY_REPLACE = {
    "À": "A", "È": "E", "É": "E", "Ì": "I", "Ò": "O", "Ù": "U",
    "Ä": "AE", "Ö": "OE", "Ü": "UE", "Ñ": "N",
}

class _CharCodec:
    def __init__(self):
        self.games: dict = {}
        self.game: str = ""
        self._dec_maps: dict = {} 
        self._enc_maps: dict = {}
        self.path: str = ""

    @staticmethod
    def _search_paths() -> list:
        paths = []
        try:
            base = os.path.dirname(os.path.abspath(__file__))
            paths.append(os.path.join(base, "data", "char-mapping.json"))
        except Exception:
            pass
        paths += [os.path.join("data", "char-mapping.json"), "char-mapping.json"]
        return paths

    def load(self) -> bool:
        for p in self._search_paths():
            if not os.path.isfile(p):
                continue
            try:
                with open(p, encoding="utf-8-sig") as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict):
                    self.games = raw
                    self.path = p
                    return True
            except Exception as exc:
                print(f"char-mapping.json load error ({p}): {exc}")
        self.games = {}
        return False

    def game_names(self) -> list:
        return list(self.games.keys())

    def set_game(self, name: str):
        self.game = name if name in self.games else ""
        self._dec_maps, self._enc_maps = {}, {}
        if not self.game:
            return
        g = self.games[self.game]
        for font, cmap in (g.get("charmaps") or {}).items():
            d = {}
            for hx, ch in cmap.items():
                try:
                    d[int(hx, 16)] = ch
                except (ValueError, TypeError):
                    continue
            self._dec_maps[font] = d
            self._enc_maps[font] = {ch: b for b, ch in d.items()}

    def font_for_league_index(self, ti: int) -> str:
        return _TEXT_FONT

    def font_for_europe(self) -> str:
        return _TEXT_FONT

    def decode(self, raw: bytes, font: str = "") -> str:
        end = raw.find(b"\x00")
        b = raw[:end if end != -1 else len(raw)]
        dmap = self._dec_maps.get(font) or {}
        out = []
        for x in b:
            if x in dmap:
                out.append(dmap[x])
            else:
                try:
                    out.append(bytes([x]).decode("cp437"))
                except Exception:
                    out.append(bytes([x]).decode("latin-1", errors="replace"))
        return "".join(out)

    def encode(self, name: str, length: int, font: str = "") -> bytes:
        emap = self._enc_maps.get(font) or {}
        out = bytearray()
        for ch in name:
            if ch in emap:
                out.append(emap[ch])
                continue
            piece = _LEGACY_REPLACE.get(ch, ch)
            try:
                out += piece.encode("cp437", errors="replace")
            except Exception:
                out += piece.encode("latin-1", errors="replace")
        return bytes(out[:length - 1]).ljust(length, b"\x00")

DEFAULT_CHAR_GAME = "BUNDESLIGA MANAGER PROFESSIONAL"

_codec = _CharCodec()
_codec.load()
_codec.set_game(DEFAULT_CHAR_GAME)

def get_char_games() -> list:
    return _codec.game_names()

def set_char_game(name: str):
    _codec.set_game(name)

def get_char_game() -> str:
    return _codec.game

def _dec(raw: bytes, font: str = "") -> str:
    return _codec.decode(raw, font)

def _enc(name: str, length: int, font: str = "") -> bytes:
    return _codec.encode(name, length, font)

def parse_mana(data: bytes) -> dict:
    need = EUROPE_START + N_EUROPE * EUROPE_RECORD
    if len(data) < need:
        raise ValueError(f"File too short: {len(data)} bytes (expected at least {need})")
    logo = [data[HDR_LOGO_OFF + i] for i in range(N_LEAGUE)]
    ctfl = [(data[HDR_CTF_L_OFF+i*3], data[HDR_CTF_L_OFF+i*3+1], data[HDR_CTF_L_OFF+i*3+2]) for i in range(N_LEAGUE)]
    ctfe = [(data[HDR_CTF_E_OFF+i*3], data[HDR_CTF_E_OFF+i*3+1], data[HDR_CTF_E_OFF+i*3+2]) for i in range(N_EUROPE)]
    pts = [(data[HDR_PTS_OFF+i*2], data[HDR_PTS_OFF+i*2+1]) for i in range(N_LEAGUE)]
    gls = [(data[HDR_GLS_OFF+i*2], data[HDR_GLS_OFF+i*2+1]) for i in range(N_LEAGUE)]
    rnk = [data[HDR_RNK_OFF+i] for i in range(N_LEAGUE)]
    teams = []
    for i in range(N_LEAGUE):
        base = LEAGUE_START + i * TEAM_RECORD
        fnt = _codec.font_for_league_index(i)
        players = [_dec(data[base+23+p*26: base+23+(p+1)*26], fnt) for p in range(20)]
        teams.append({"name": _dec(data[base: base+23], fnt), "players": players, "logo": logo[i], "ctf": list(ctfl[i]), "pts": list(pts[i]), "gls": list(gls[i]), "rank": rnk[i]})
    europe = []
    for i in range(N_EUROPE):
        base = EUROPE_START + i * EUROPE_RECORD
        europe.append({"name": _dec(data[base: base+23], _codec.font_for_europe()), "ctf": list(ctfe[i])})
    return {"teams": teams, "europe": europe}

def serialize_mana(original: bytes, parsed: dict) -> bytes:
    data = bytearray(original)
    for i, t in enumerate(parsed["teams"]):
        data[HDR_LOGO_OFF + i] = t["logo"] & 0xFF
        data[HDR_CTF_L_OFF+i*3] = t["ctf"][0] & 0xFF
        data[HDR_CTF_L_OFF+i*3+1] = t["ctf"][1] & 0xFF
        data[HDR_CTF_L_OFF+i*3+2] = t["ctf"][2] & 0xFF
        data[HDR_PTS_OFF+i*2] = t["pts"][0] & 0xFF
        data[HDR_PTS_OFF+i*2+1] = t["pts"][1] & 0xFF
        data[HDR_GLS_OFF+i*2] = t["gls"][0] & 0xFF
        data[HDR_GLS_OFF+i*2+1] = t["gls"][1] & 0xFF
        data[HDR_RNK_OFF+i] = t["rank"] & 0xFF
        base = LEAGUE_START + i * TEAM_RECORD
        fnt = _codec.font_for_league_index(i)
        data[base: base+23] = _enc(t["name"], 23, fnt)
        for p, pn in enumerate(t["players"]):
            off = base + 23 + p * 26
            data[off: off+26] = _enc(pn, 26, fnt)
    for i, e in enumerate(parsed["europe"]):
        base = EUROPE_START + i * EUROPE_RECORD
        data[base: base+23] = _enc(e["name"], 23, _codec.font_for_europe())
        data[HDR_CTF_E_OFF+i*3] = e["ctf"][0] & 0xFF
        data[HDR_CTF_E_OFF+i*3+1] = e["ctf"][1] & 0xFF
        data[HDR_CTF_E_OFF+i*3+2] = e["ctf"][2] & 0xFF
    return bytes(data)

def _clamp(v, lo, hi):
    return max(lo, min(hi, v))

def _balance_list(lst: list, target: int, n: int) -> list:
    lst = list(lst)
    diff = target - sum(lst)
    step = 1 if diff > 0 else -1
    i = 0
    while diff != 0:
        idx = i % n
        if step == -1 and lst[idx] <= 1:
            i += 1
            continue
        lst[idx] += step
        diff -= step
        i += 1
    return lst

class _FixedEntry(tk.Entry):
    def __init__(self, parent, lo: int, hi, on_change=None, width=3, **kw):
        self._lo = lo
        self._hi = hi
        self._on_change = on_change
        self._var = tk.StringVar()
        super().__init__(parent, textvariable=self._var, width=width, justify="center", font=("Consolas", 9), **kw)
        
        self.bind("<Key>", self._on_key_press)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", lambda e: self.master.focus_set())

        if on_change:
            self._var.trace_add("write", self._traced_change)

    def _get_hi(self) -> int:
        return self._hi() if callable(self._hi) else self._hi

    def _on_key_press(self, event):
        if event.char.isdigit():
            try:
                if self.selection_present():
                    self.delete(0, "end")
            except Exception:
                pass
        elif event.char and not event.char.isdigit() and ord(event.char) >= 32:
            if not (event.state & 0x4):
                return "break"

    def _traced_change(self, *args):
        val = self._var.get()
        if val == "":
            return
        if val.isdigit() and self._on_change and not getattr(self, '_updating', False):
            self._on_change()

    def _on_focus_in(self, event):
        self.after_idle(lambda: (self.select_range(0, "end"), self.icursor("end")))

    def _on_focus_out(self, event):
        val = self._var.get()
        if not val.isdigit():
            self.set_int(self._lo)
        else:
            self.set_int(int(val))

    def get_int(self) -> int:
        try:
            return int(self._var.get())
        except ValueError:
            return self._lo

    def set_int(self, v: int):
        self._updating = True
        self._var.set(str(_clamp(v, self._lo, self._get_hi())))
        self._updating = False

class _LeagueTab(ttk.Frame):
    def __init__(self, parent, parsed: dict, filepath: str = "", on_dirty=None,
                 on_undo=None, on_redo=None, history_state=None):
        super().__init__(parent)
        self._parsed = parsed
        self._filepath = filepath
        self._on_dirty = on_dirty
        self._on_undo = on_undo
        self._on_redo = on_redo
        self._history_state = history_state
        self._undo_btn = None
        self._redo_btn = None
        self._building = True
        self._team_btns: dict[int, tk.Button] = {}
        self._sel: set[int] = set()
        self._chk_vars: dict[int, tk.BooleanVar] = {}
        self._team_chks: dict[int, tk.Checkbutton] = {}
        self._hdr_vars: dict[int, tk.BooleanVar] = {}
        self._rank_entries: dict[int, _FixedEntry] = {}
        self._drag_src: int | None = None
        self._drag_moved = False
        self._drag_target: int | None = None
        self._drag_mode = "swap"
        self._drop_line = None
        self._drag_overlay = None
        self._drag_canvas = None
        self._drag_rect = None
        self._drag_text = None
        self._drag_ghost_w = 0
        self._drag_ghost_h = 0
        self._widgets: dict[int, dict] = {}
        self._logo_cvs: dict[int, tk.Canvas] = {}
        self._cur_team: int | None = None
        self._points_rule = tk.IntVar(value=3)
        self._auto_ctf_var = tk.BooleanVar(value=True)
        self._l1_size = tk.IntVar(value=guess_league1_size(parsed))
        set_league1_size(self._l1_size.get())
        for _t, (_c, _rnd) in zip(parsed["teams"], calc_ctf(parsed["teams"], self._l1_size.get())):
            if not _rnd and list(_t["ctf"]) != _c and any(_t["ctf"]):
                _t["_manual"] = True
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        left_wrap = ttk.Frame(self)
        left_wrap.grid(row=0, column=0, sticky="ns")
        grid_wrap = ttk.Frame(left_wrap, padding=(6, 6))
        grid_wrap.pack(side="top", fill="both", expand=True)
        self._detail_outer = ttk.Frame(self, padding=(10, 6))
        self._detail_outer.grid(row=0, column=1, sticky="nsew")
        self._grid_frame = grid_wrap
        self._build_grid()
        self._building = False

    def _build_grid(self):
        for w in self._grid_frame.winfo_children():
            w.destroy()
        self._team_btns.clear()
        self._rank_entries.clear()
        self._chk_vars.clear()
        self._team_chks.clear()
        self._hdr_vars.clear()
        col_offset = 0
        for li, (first, count, rank_max) in enumerate(LEAGUE_BOUNDS):
            self._build_column(li, first, count, rank_max, col_offset)
            col_offset += 1
        self._build_tools_frame()
        self._show_placeholder()

    def _pts_max_for_rule(self, ti: int | None = None) -> int:
        rule = 2 if self._points_rule.get() == 2 else 3
        games = 38
        if ti is not None and self._league_of(ti) == 0:
            games = 2 * (self._l1_size.get() - 1)
        return games * rule

    def _build_tools_frame(self):
        if hasattr(self, '_tools_frame') and self._tools_frame.winfo_exists():
            self._tools_frame.destroy()
            
        tools_f = ttk.LabelFrame(self._grid_frame, text="Tools", padding=(6, 4))
        self._tools_frame = tools_f
        rule_f = ttk.Frame(tools_f)
        rule_f.pack(fill="x", pady=(0, 6))
        ttk.Label(rule_f, text="Points rule", font=("Segoe UI", 8, "bold"), foreground=FG).pack(side="left", padx=(0, 6))
        style = ttk.Style()
        bg_color = style.lookup("TFrame", "background")
        style.configure("Tool.TRadiobutton", background=bg_color)
        
        for val in (2, 3):
            rb = ttk.Radiobutton(rule_f, text=str(val), variable=self._points_rule, value=val,style="Tool.TRadiobutton",command=self._on_points_rule_changed)
            rb.pack(side="left", padx=(0, 4))
        l1_f = ttk.Frame(tools_f)
        l1_f.pack(fill="x", pady=(0, 6))
        ttk.Label(l1_f, text="1st league", font=("Segoe UI", 8, "bold"), foreground=FG).pack(side="left", padx=(0, 6))
        for val in (18, 20):
            ttk.Radiobutton(l1_f, text=str(val), variable=self._l1_size, value=val, style="Tool.TRadiobutton", command=self._on_l1_size_changed).pack(side="left", padx=(0, 4))
        ttk.Checkbutton(tools_f, text="Auto stats", variable=self._auto_ctf_var, command=self._on_auto_ctf_toggled).pack(fill="x", pady=(0, 4))
        calc_btn = tk.Button(tools_f, text="CALC STATS", bg="#27ae60", fg="white", activebackground="#2ecc71", activeforeground="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=4, cursor="hand2", command=self._recalc_all_ctf)
        calc_btn.pack(fill="x", pady=(0, 6))
        zero_btn = tk.Button(tools_f, text="RESET STATS", bg="#D35400", fg="white",activebackground="#E67E22", activeforeground="white",font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=4,cursor="hand2", command=self._zero_all_stats)
        zero_btn.pack(fill="x", pady=(0, 2))
        pos_btn = tk.Button(tools_f, text="SHUFFLE TEAMS", bg="#D35400", fg="white",activebackground="#E67E22", activeforeground="white",font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=4,cursor="hand2", command=self._random_positions)
        pos_btn.pack(fill="x", pady=(0, 2))
        rand_btn = tk.Button(tools_f, text="RANDOMIZE STATS", bg="#D35400", fg="white",activebackground="#E67E22", activeforeground="white",font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=4,cursor="hand2", command=self._random_all_stats)
        rand_btn.pack(fill="x", pady=(0, 2))
        ie_f = tk.Frame(tools_f, bg=BG)
        ie_f.pack(fill="x", pady=(0, 2))
        ie_f.columnconfigure(0, weight=1, uniform="ie")
        ie_f.columnconfigure(1, weight=1, uniform="ie")
        for col, (label, action) in enumerate((("IMPORT", "import"), ("EXPORT", "export"))):
            tk.Button(ie_f, text=label, bg="#2980b9", fg="white", activebackground="#3498db", activeforeground="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=4, cursor="hand2", command=lambda a=action: self._open_import_export(a)).grid(row=0, column=col, sticky="ew", padx=(0, 2) if col == 0 else (2, 0))

        history_f = tk.Frame(tools_f, bg=BG)
        history_f.pack(fill="x", pady=(2, 0))
        history_f.columnconfigure(0, weight=1, uniform="history")
        history_f.columnconfigure(1, weight=1, uniform="history")
        self._undo_btn = tk.Button(
            history_f, text="UNDO", bg="#40b0fc", fg="white",
            activebackground="#3498db", activeforeground="white",
            font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=4,
            cursor="hand2", command=self._on_undo if self._on_undo else lambda: None)
        self._undo_btn.grid(row=0, column=0, sticky="ew", padx=(0, 2))
        self._redo_btn = tk.Button(
            history_f, text="REDO", bg="#40b0fc", fg="white",
            activebackground="#3498db", activeforeground="white",
            font=("Segoe UI", 8, "bold"), relief="flat", padx=6, pady=4,
            cursor="hand2", command=self._on_redo if self._on_redo else lambda: None)
        self._redo_btn.grid(row=0, column=1, sticky="ew", padx=(2, 0))
        self.refresh_history_buttons(*(self._history_state() if self._history_state else (False, False)))
        self._grid_frame.after(50, self._place_tools_frame)

    def refresh_history_buttons(self, can_undo: bool, can_redo: bool):
        if self._undo_btn is not None and self._undo_btn.winfo_exists():
            self._undo_btn.config(state=tk.NORMAL if can_undo else tk.DISABLED)
        if self._redo_btn is not None and self._redo_btn.winfo_exists():
            self._redo_btn.config(state=tk.NORMAL if can_redo else tk.DISABLED)

    def _place_tools_frame(self):
        if not hasattr(self, '_tools_frame') or not self._tools_frame.winfo_exists():
            return
        ref_btn = getattr(self, '_league4_name_btn', None)
        if ref_btn is None or not ref_btn.winfo_exists() or ref_btn.winfo_x() == 0:
            self._grid_frame.after(100, self._place_tools_frame)
            return
        ref_x = ref_btn.winfo_x()
        l4_first, l4_count, _ = LEAGUE_BOUNDS[3]
        fe1 = self._rank_entries.get(l4_first)
        fe2 = self._rank_entries.get(l4_first + 1)
        if fe1 is None or not fe1.winfo_exists() or fe1.winfo_y() == 0:
            self._grid_frame.after(100, self._place_tools_frame)
            return
        ref_y_row1 = fe1.winfo_y()
        row_h = (fe2.winfo_y() - ref_y_row1) if (fe2 and fe2.winfo_exists()) else 24
        if row_h <= 0:
            row_h = 24
        target_y = ref_y_row1 + row_h * (l4_count + 2)  
        self._tools_frame.place(x=ref_x-15, y=target_y)

    def _build_column(self, li: int, first: int, count: int, rank_max: int, col_offset: int):
        color = LEAGUE_BTN_COLORS[li]
        active = LEAGUE_BTN_ACTIVE[li]
        base_col = col_offset * 2
        rank_hdr = tk.Button(self._grid_frame, text="↓", bg=color, fg="white", activebackground=active, activeforeground="white", font=("Consolas", 8), relief="flat", width=3, padx=1, cursor="hand2", command=lambda li=li, first=first, count=count: self._sort_by_rank(li, first, count))
        rank_hdr.grid(row=0, column=base_col, padx=(2, 1), pady=(0, 4), sticky="w")
        hdr_f = tk.Frame(self._grid_frame, bg=color)
        hdr_btn = tk.Button(hdr_f, text=f"LEAGUE {li+1}", bg=color, fg="white", activebackground=active, activeforeground="white", font=("Segoe UI", 8, "bold"), relief="flat", padx=4, cursor="hand2")
        hdr_btn.pack(side="left", fill="both", expand=True)
        hdr_var = tk.BooleanVar(value=all(id(self._parsed["teams"][k]) in self._sel for k in range(first, first + count)))
        self._hdr_vars[li] = hdr_var
        hdr_chk = tk.Checkbutton(hdr_f, variable=hdr_var, bg=color, activebackground=color, selectcolor="white", fg="black", activeforeground="black", bd=0, highlightthickness=0, padx=2, cursor="hand2", command=lambda li=li: self._on_hdr_chk(li))
        hdr_chk.pack(side="right", fill="y")
        hdr_f.grid(row=0, column=base_col + 1, padx=(0, 3), pady=(0, 4), sticky="ew")

        for row_i in range(count):
            ti = first + row_i
            t = self._parsed["teams"][ti]
            rank_fe = _FixedEntry(self._grid_frame, 0, rank_max, width=3, on_change=lambda idx=ti: self._rank_changed(idx))
            rank_fe.set_int(t["rank"])
            rank_fe.config(font=("Consolas", 10), relief="solid", bg="#e8ecf0", highlightthickness=0)
            rank_fe.grid(row=row_i + 1, column=base_col, padx=(2, 1), pady=1, sticky="nswe")
            self._rank_entries[ti] = rank_fe
            sel = (ti == self._cur_team)
            row_f = tk.Frame(self._grid_frame, bg=active if sel else color)
            btn = tk.Button(row_f, text=t["name"][:20] or f"Team {ti}", width=18, anchor="w", bg=active if sel else color, fg="white", activebackground=active, activeforeground="white", font=("Consolas", 10), relief="sunken" if sel else "flat", bd=0, padx=4, pady=2, cursor="hand2")
            btn.pack(side="left", fill="both", expand=True)
            chk_var = tk.BooleanVar(value=id(t) in self._sel)
            chk = tk.Checkbutton(row_f, variable=chk_var, bg=active if sel else color, activebackground=active if sel else color, selectcolor="white", fg="black", activeforeground="black", bd=0, highlightthickness=0, padx=2, cursor="hand2", command=lambda idx=ti: self._on_team_chk(idx))
            chk.pack(side="right", fill="y")
            row_f.grid(row=row_i + 1, column=base_col + 1, padx=(0, 3), pady=1, sticky="ew")
            self._chk_vars[ti] = chk_var
            self._team_chks[ti] = chk
            btn.bind("<Button-1>", lambda e, idx=ti: self._btn_press(idx, e))
            btn.bind("<B1-Motion>", lambda e, idx=ti: self._btn_motion(idx, e))
            btn.bind("<ButtonRelease-1>", lambda e, idx=ti: self._btn_release(idx, e))
            self._team_btns[ti] = btn
            if li == 3 and row_i == 0:
                self._league4_name_btn = row_f

    def _selected_indices(self) -> list:
        return [ti for ti, t in enumerate(self._parsed["teams"]) if id(t) in self._sel]

    def _on_team_chk(self, ti: int):
        t = self._parsed["teams"][ti]
        if self._chk_vars[ti].get():
            self._sel.add(id(t))
        else:
            self._sel.discard(id(t))
        self._sync_hdr(self._league_of(ti))

    def _on_hdr_chk(self, li: int):
        first, count, _ = LEAGUE_BOUNDS[li]
        state = self._hdr_vars[li].get()
        for ti in range(first, first + count):
            t = self._parsed["teams"][ti]
            if state:
                self._sel.add(id(t))
            else:
                self._sel.discard(id(t))
            var = self._chk_vars.get(ti)
            if var is not None:
                var.set(state)

    def _sync_hdr(self, li: int):
        var = self._hdr_vars.get(li)
        if var is None:
            return
        first, count, _ = LEAGUE_BOUNDS[li]
        var.set(all(id(self._parsed["teams"][k]) in self._sel for k in range(first, first + count)))

    def _sync_chk_bg(self, ti: int):
        btn = self._team_btns.get(ti)
        chk = self._team_chks.get(ti)
        if btn is None or chk is None:
            return
        try:
            bg = btn.cget("bg")
            chk.config(bg=bg, activebackground=bg)
            chk.master.config(bg=bg)
        except tk.TclError:
            pass

    def _need_selection(self, title: str) -> list:
        sel = self._selected_indices()
        if not sel:
            messagebox.showinfo(title, "No teams selected.\nTick the checkbox of at least one team (or a league header) first.", parent=self)
        return sel

    CSV_FIELDS = (["league", "position", "name", "logo_id", "con", "tec", "for",
                   "pts_scored", "pts_conceded", "gls_scored", "gls_conceded", "rank"]
                  + [f"player_{n}" for n in range(1, 21)])

    def _open_import_export(self, action: str):
        sel = self._selected_indices()
        dlg = tk.Toplevel(self)
        dlg.title("Import teams" if action == "import" else "Export teams")
        dlg.configure(bg=BG)
        dlg.resizable(False, False)
        dlg.transient(self.winfo_toplevel())
        fmt = tk.StringVar(value="json")
        result = {"ok": False}

        body = tk.Frame(dlg, bg=BG, padx=16, pady=12)
        body.pack(fill="both", expand=True)
        tk.Label(body, text=f"Selected teams: {len(sel)}", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 8))

        def _group(title, var, options):
            lf = tk.LabelFrame(body, text=title, bg=BG, fg=FG, font=("Segoe UI", 9, "bold"), padx=10, pady=4)
            lf.pack(fill="x", pady=(0, 8))
            for text, val in options:
                tk.Radiobutton(lf, text=text, variable=var, value=val, bg=BG, activebackground=BG, fg=FG, font=("Segoe UI", 9), anchor="w").pack(fill="x")

        _group("File format", fmt, [("JSON", "json"), ("CSV", "csv")])
        tk.Label(body, text="Export saves logo ID, CON/TEC/FOR, POINTS, GOALS and RANK\nof the selected teams only. Import needs the same number\nof teams selected as contained in the file.", bg=BG, fg=MUTED, font=("Segoe UI", 8), justify="left").pack(anchor="w", pady=(0, 8))

        btns = tk.Frame(body, bg=BG)
        btns.pack(fill="x")

        def _ok():
            result["ok"] = True
            dlg.destroy()

        tk.Button(btns, text="OK", bg="#2980b9", fg="white", activebackground="#3498db", activeforeground="white", font=("Segoe UI", 9, "bold"), relief="flat", padx=14, pady=3, cursor="hand2", command=_ok).pack(side="right")
        tk.Button(btns, text="Cancel", bg="#95a5a6", fg="white", activebackground="#7f8c8d", activeforeground="white", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=3, cursor="hand2", command=dlg.destroy).pack(side="right", padx=(0, 6))

        dlg.update_idletasks()
        top = self.winfo_toplevel()
        x = top.winfo_rootx() + (top.winfo_width() - dlg.winfo_width()) // 2
        y = top.winfo_rooty() + (top.winfo_height() - dlg.winfo_height()) // 3
        dlg.geometry(f"+{max(0, x)}+{max(0, y)}")
        dlg.grab_set()
        self.wait_window(dlg)

        if not result["ok"]:
            return
        if action == "export":
            self._do_export(fmt.get())
        else:
            self._do_import(fmt.get())

    @staticmethod
    def _safe_filename(name: str, fallback: str) -> str:
        cleaned = "".join(ch for ch in name if ch not in '<>:"/\\|?*' and ord(ch) >= 32).strip().strip(".")
        return cleaned or fallback

    def _export_basename(self, sel: list) -> str:
        if len(sel) == 1:
            ti = sel[0]
            return self._safe_filename(self._parsed["teams"][ti]["name"], f"Team_{ti + 1}")
        sel_set = set(sel)
        leagues, full = [], True
        for li, (first, count, _) in enumerate(LEAGUE_BOUNDS):
            members = sel_set & set(range(first, first + count))
            if members:
                leagues.append(li + 1)
                if len(members) != count:
                    full = False
        tag = "LEAGUE" + "-".join(str(n) for n in leagues)
        if full:
            return f"{tag}_all_teams" if len(leagues) == len(LEAGUE_BOUNDS) else f"{tag}_teams"
        return f"{tag}_selected_{len(sel)}_teams"

    def _team_record(self, ti: int) -> dict:
        t = self._parsed["teams"][ti]
        li = self._league_of(ti)
        return {
            "league": li + 1,
            "position": ti - LEAGUE_BOUNDS[li][0] + 1,
            "name": t["name"],
            "logo_id": t["logo"],
            "ctf": list(t["ctf"]),
            "pts": list(t["pts"]),
            "gls": list(t["gls"]),
            "rank": t["rank"],
            "players": list(t["players"]),
        }

    def _do_export(self, fmt: str):
        sel = self._need_selection("Export")
        if not sel:
            return
        records = [self._team_record(ti) for ti in sel]
        ext = ".json" if fmt == "json" else ".csv"
        init_dir = os.path.dirname(os.path.abspath(self._filepath)) if self._filepath else ""
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export teams",
            defaultextension=ext,
            filetypes=[("JSON files", "*.json")] if fmt == "json" else [("CSV files", "*.csv")],
            initialfile=self._export_basename(sel) + ext,
            initialdir=init_dir or None,
        )
        if not path:
            return
        try:
            if fmt == "json":
                payload = {"type": "mana_teams", "version": 1, "count": len(records), "teams": records}
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, indent=2, ensure_ascii=False)
            else:
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    w = csv.writer(fh)
                    w.writerow(self.CSV_FIELDS)
                    for r in records:
                        w.writerow([r["league"], r["position"], r["name"], r["logo_id"],
                                    r["ctf"][0], r["ctf"][1], r["ctf"][2],
                                    r["pts"][0], r["pts"][1], r["gls"][0], r["gls"][1], r["rank"]] + list(r["players"]))
        except Exception as exc:
            messagebox.showerror("Export error", str(exc), parent=self)
            return
        messagebox.showinfo("Export", f"{len(records)} team(s) exported to:\n{os.path.abspath(path)}", parent=self)

    @staticmethod
    def _norm_record(rec: dict) -> dict:
        def _i(v):
            return int(str(v).strip())
        ctf = [_i(v) for v in rec["ctf"]]
        pts = [_i(v) for v in rec["pts"]]
        gls = [_i(v) for v in rec["gls"]]
        if len(ctf) != 3 or len(pts) != 2 or len(gls) != 2:
            raise ValueError("wrong number of CTF/POINTS/GOALS values")
        players = rec.get("players")
        if players is not None:
            players = [str(v) for v in players]
            if len(players) != 20:
                raise ValueError("wrong number of player names")
        try:
            league = _i(rec["league"]) if rec.get("league") not in (None, "") else None
        except ValueError:
            league = None
        name = rec.get("name")
        return {"logo": _i(rec["logo_id"]), "ctf": ctf, "pts": pts, "gls": gls, "rank": _i(rec["rank"]),
                "name": None if name is None else str(name), "players": players, "league": league}

    def _read_records(self, path: str, fmt: str) -> list:
        records = []
        if fmt == "json":
            with open(path, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
            teams = data.get("teams") if isinstance(data, dict) else data
            if not isinstance(teams, list):
                raise ValueError("Invalid JSON: no team list found.")
            for n, rec in enumerate(teams, 1):
                try:
                    records.append(self._norm_record(rec))
                except Exception as exc:
                    raise ValueError(f"Invalid team entry #{n}: {exc}")
        else:
            with open(path, "r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                missing = [c for c in ("logo_id", "con", "tec", "for", "pts_scored", "pts_conceded", "gls_scored", "gls_conceded", "rank") if c not in (reader.fieldnames or [])]
                if missing:
                    raise ValueError("Invalid CSV: missing column(s): " + ", ".join(missing))
                for n, row in enumerate(reader, 1):
                    try:
                        records.append(self._norm_record({
                            "logo_id": row["logo_id"], "rank": row["rank"],
                            "name": row.get("name"), "league": row.get("league"),
                            "players": ([row[f"player_{n}"] or "" for n in range(1, 21)]
                                        if all(f"player_{n}" in row and row[f"player_{n}"] is not None for n in range(1, 21)) else None),
                            "ctf": [row["con"], row["tec"], row["for"]],
                            "pts": [row["pts_scored"], row["pts_conceded"]],
                            "gls": [row["gls_scored"], row["gls_conceded"]],
                        }))
                    except Exception as exc:
                        raise ValueError(f"Invalid team row #{n}: {exc}")
        return records

    def _do_import(self, fmt: str):
        sel = self._need_selection("Import")
        if not sel:
            return
        path = filedialog.askopenfilename(
            parent=self,
            title=f"Import teams ({len(sel)} selected)",
            filetypes=[("JSON files", "*.json")] if fmt == "json" else [("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            records = self._read_records(path, fmt)
        except Exception as exc:
            messagebox.showerror("Import error", f"Cannot read file:\n{exc}", parent=self)
            return
        if len(records) != len(sel):
            messagebox.showerror(
                "Import error",
                f"Team count mismatch.\n\nTeams expected by the file: {len(records)}\nTeams selected: {len(sel)}\n\n"
                "Select the same number of teams and try again.",
                parent=self,
            )
            return
        mismatches = []
        for ti, rec in zip(sel, records):
            dest = self._league_of(ti) + 1
            if rec["league"] is not None and rec["league"] != dest:
                label = rec["name"] or f"team #{len(mismatches) + 1}"
                mismatches.append(f"{label}: file LEAGUE {rec['league']} -> LEAGUE {dest}")
        if mismatches:
            shown = "\n".join(mismatches[:10])
            if len(mismatches) > 10:
                shown += f"\n... and {len(mismatches) - 10} more"
            if not messagebox.askyesno(
                "League mismatch",
                f"WARNING: {len(mismatches)} team(s) in the file originally belong to a different league than the selected destination:\n\n{shown}\n\nImport anyway?",
                icon="warning", parent=self,
            ):
                return
        teams = self._parsed["teams"]
        for ti, rec in zip(sel, records):
            rank_max = LEAGUE_BOUNDS[self._league_of(ti)][2]
            t = teams[ti]
            t["logo"] = _clamp(rec["logo"], 0, 255)
            t["ctf"] = [_clamp(v, 0, 99) for v in rec["ctf"]]
            t["_manual"] = True
            t["pts"] = [_clamp(v, 0, 254) for v in rec["pts"]]
            t["gls"] = [_clamp(v, 0, 254) for v in rec["gls"]]
            t["rank"] = _clamp(rec["rank"], 0, rank_max)
            if rec["name"] is not None:
                t["name"] = rec["name"][:20].upper()
            if rec["players"] is not None:
                t["players"] = [v[:13] for v in rec["players"]]
            self._refresh_btn_label(ti)
        self._auto_ctf()
        if self._cur_team is not None:
            self._show_team(self._cur_team)
        if self._on_dirty:
            self._on_dirty()
        messagebox.showinfo("Import", f"{len(sel)} team(s) imported from:\n{os.path.abspath(path)}", parent=self)

    def _rank_changed(self, ti: int):
        if self._building:
            return
        fe = self._rank_entries.get(ti)
        if fe:
            self._parsed["teams"][ti]["rank"] = fe.get_int()
        w = self._widgets.get(ti)
        if w and "rank" in w and not self._building:
            w["rank"].set_int(self._parsed["teams"][ti]["rank"])
        self._auto_ctf()
        if self._on_dirty:
            self._on_dirty()

    def _sort_by_rank(self, li: int, first: int, count: int):
        rank_max = LEAGUE_BOUNDS[li][2]
        base_col = li * 2
        for widget in self._grid_frame.grid_slaves():
            info = widget.grid_info()
            if info and "column" in info and info["column"] in (base_col, base_col + 1):
                widget.destroy()
        for ti in range(first, first + count):
            self._team_btns.pop(ti, None)
            self._rank_entries.pop(ti, None)

        teams = self._parsed["teams"]
        sel_team = teams[self._cur_team] if self._cur_team is not None else None
        group = teams[first:first + count]
        group.sort(key=lambda t: t["rank"])
        teams[first:first + count] = group
        if sel_team in group:
            self._cur_team = first + group.index(sel_team)
        self._build_column(li, first, count, rank_max, li)
        if self._cur_team is not None and first <= self._cur_team < first + count:
            self._show_team(self._cur_team)
        if self._on_dirty:
            self._on_dirty()

    def _refresh_ctf_widgets(self):
        ti = self._cur_team
        w = self._widgets.get(ti) if ti is not None else None
        if not w or "ctf" not in w:
            return
        t = self._parsed["teams"][ti]
        prev = self._building
        self._building = True
        try:
            for j, fe in enumerate(w["ctf"]):
                fe.set_int(t["ctf"][j])
        finally:
            self._building = prev
        self._refresh_ctf_status(ti)

    def _refresh_ctf_status(self, ti: int):
        w = self._widgets.get(ti)
        if not w or "ctf_status" not in w:
            return
        t = self._parsed["teams"][ti]
        w["ctf_status"].set("manual" if t.get("_manual") else ("auto" if self._auto_ctf_var.get() else ""))

    def _auto_ctf(self):
        if not self._auto_ctf_var.get() or self._building:
            return
        teams = self._parsed["teams"]
        res = calc_ctf(teams, self._l1_size.get())
        for t, (c, rnd) in zip(teams, res):
            if not rnd and not t.get("_manual"):
                t["ctf"] = list(c)
        self._refresh_ctf_widgets()

    def _on_auto_ctf_toggled(self):
        self._auto_ctf()
        if self._cur_team is not None:
            self._refresh_ctf_status(self._cur_team)
        if self._on_dirty:
            self._on_dirty()

    def _ctf_edited(self, ti: int):
        if self._building:
            return
        self._parsed["teams"][ti]["_manual"] = True
        self._writeback(ti)
        self._refresh_ctf_status(ti)

    def _calc_team_ctf(self, ti: int):
        teams = self._parsed["teams"]
        teams[ti].pop("_manual", None)
        teams[ti]["ctf"] = list(calc_ctf(teams, self._l1_size.get())[ti][0])
        self._refresh_ctf_widgets()
        if self._on_dirty:
            self._on_dirty()

    def _recalc_all_ctf(self):
        if not messagebox.askyesno("CALC CTF", "Recalculate CTF for ALL teams?\n\nManual edits are overwritten, and teams without rank (or in leagues 3-4) get new random values.", parent=self):
            return
        teams = self._parsed["teams"]
        for t, (c, _) in zip(teams, calc_ctf(teams, self._l1_size.get())):
            t.pop("_manual", None)
            t["ctf"] = list(c)
        self._refresh_ctf_widgets()
        if self._on_dirty:
            self._on_dirty()

    def _on_l1_size_changed(self):
        set_league1_size(self._l1_size.get())
        self._sel.clear()
        self._cur_team = None
        self._build_grid()
        self._show_placeholder()

    def _on_points_rule_changed(self):
        if self._cur_team is not None:
            self._show_team(self._cur_team)

    def _zero_all_stats(self):
        sel = self._need_selection("RESET STATS")
        if not sel:
            return
        if not messagebox.askyesno("RESET STATS", f"Set all stats of the {len(sel)} selected team(s) to zero?\n(CTF, POINTS, GOALS and RANK)", parent=self):
            return
        teams = self._parsed["teams"]
        for ti in sel:
            t = teams[ti]
            t["ctf"] = [0, 0, 0]
            t.pop("_manual", None)
            t["pts"] = [0, 0]
            t["gls"] = [0, 0]
            t["rank"] = 0
            fe = self._rank_entries.get(ti)
            if fe:
                fe.set_int(0)
        self._auto_ctf()
        if self._cur_team is not None:
            self._show_team(self._cur_team)
        if self._on_dirty:
            self._on_dirty()

    def _random_positions(self):
        sel = self._need_selection("SHUFFLE TEAMS")
        if not sel:
            return
        if not messagebox.askyesno("SHUFFLE TEAMS", f"Shuffle the {len(sel)} selected team(s) within their own league?\n(All stats and player names follow the team)", parent=self):
            return
        teams = self._parsed["teams"]
        cur_obj = teams[self._cur_team] if self._cur_team is not None else None
        moved = []
        for first, count, _ in LEAGUE_BOUNDS:
            slots = [ti for ti in range(first, first + count) if id(teams[ti]) in self._sel]
            if len(slots) < 2:
                continue
            group = [teams[ti] for ti in slots]
            random.shuffle(group)
            for ti, t in zip(slots, group):
                teams[ti] = t
            moved.extend(slots)
        for ti in moved:
            self._refresh_btn_label(ti)
        if cur_obj is not None and any(teams[ti] is cur_obj for ti in moved):
            self._cur_team = next(ti for ti in moved if teams[ti] is cur_obj)
            self._show_team(self._cur_team)
        if self._on_dirty:
            self._on_dirty()

    def _random_all_stats(self):
        sel = self._need_selection("RANDOMIZE STATS")
        if not sel:
            return
        if not messagebox.askyesno("RANDOMIZE STATS", f"Assign random stats (CTF, POINTS, GOALS and RANK)\nto the {len(sel)} selected team(s) based on their current position?", parent=self):
            return

        pts_rule    = self._points_rule.get()
        teams = self._parsed["teams"]
        for li, (first, count, rank_max) in enumerate(LEAGUE_BOUNDS):
            if not any(id(t) in self._sel for t in teams[first:first + count]):
                continue
            n_sim = count if li == 0 else 20
            games        = 2 * (n_sim - 1)
            pts_max_team = games * pts_rule
            top_pts = round(pts_max_team * random.uniform(0.68, 0.78))
            bot_pts = round(pts_max_team * random.uniform(0.08, 0.18))
            pts_list = []
            for i in range(n_sim):
                frac  = i / (n_sim - 1) if n_sim > 1 else 0.0
                base  = top_pts + (bot_pts - top_pts) * (frac ** 0.90)
                noise = random.gauss(0, max(1.0, pts_max_team * 0.03))
                pts_list.append(max(0, min(pts_max_team, round(base + noise))))
            pts_list.sort(reverse=True)
            for i in range(1, n_sim):
                if pts_list[i] >= pts_list[i - 1]:
                    pts_list[i] = max(0, pts_list[i - 1] - random.randint(1, 3))
            goals_per_game = random.uniform(2.10, 2.37)
            total_goals    = round(n_sim * (n_sim - 1) * goals_per_game)
            scale    = games / 38.0
            top_gls  = round(random.uniform(60, 80) * scale)
            bot_gls  = round(random.uniform(20, 30) * scale)
            top_conc = round(random.uniform(20, 35) * scale)
            bot_conc = round(random.uniform(50, 70) * scale)
            gls_scored = []
            for i in range(n_sim):
                frac  = i / (n_sim - 1) if n_sim > 1 else 0.0
                base  = top_gls + (bot_gls - top_gls) * (frac ** 0.80)
                noise = random.gauss(0, max(1.0, top_gls * 0.05))
                gls_scored.append(max(1, round(base + noise)))
            gls_conceded = []
            for i in range(n_sim):
                frac  = i / (n_sim - 1) if n_sim > 1 else 0.0
                base  = top_conc + (bot_conc - top_conc) * (frac ** 0.80)
                noise = random.gauss(0, max(1.0, top_conc * 0.08))
                gls_conceded.append(max(1, round(base + noise)))
            cur = sum(gls_scored)
            if cur:
                gls_scored = [max(1, round(g * total_goals / cur)) for g in gls_scored]
            gls_scored = _balance_list(gls_scored, total_goals, n_sim)
            total_scored = sum(gls_scored)
            cur = sum(gls_conceded)
            if cur:
                gls_conceded = [max(1, round(c * total_scored / cur)) for c in gls_conceded]
            gls_conceded = _balance_list(gls_conceded, total_scored, n_sim)
            if n_sim > count:
                pts_list     = pts_list[:count]
                gls_scored   = gls_scored[:count]
                gls_conceded = gls_conceded[:count]
                total_scored = sum(gls_scored)
                cur = sum(gls_conceded)
                if cur:
                    gls_conceded = [max(1, round(c * total_scored / cur)) for c in gls_conceded]
                gls_conceded = _balance_list(gls_conceded, total_scored, count)
            group = teams[first:first + count]
            for i, t in enumerate(group):
                if id(t) not in self._sel:
                    continue
                t["pts"]  = [pts_list[i], max(0, pts_max_team - pts_list[i])]
                t["gls"]  = [gls_scored[i], gls_conceded[i]]
                t["rank"] = i + 1
                t.pop("_manual", None)
        for ti, (c, _) in enumerate(calc_ctf(teams, self._l1_size.get())):
            if id(teams[ti]) in self._sel:
                teams[ti]["ctf"] = list(c)
        self._auto_ctf()
        for ti, fe in self._rank_entries.items():
            fe.set_int(teams[ti]["rank"])
        if self._cur_team is not None:
            self._show_team(self._cur_team)
        if self._on_dirty:
            self._on_dirty()

    def _build_drag_overlay(self):
        if self._drag_overlay is not None and self._drag_overlay.winfo_exists():
            return

        top = self.winfo_toplevel()
        try:
            overlay = tk.Toplevel(top)
            overlay.overrideredirect(True)
            overlay.withdraw()
            transparent = "#010203"
            overlay.configure(bg=transparent)
            try:
                overlay.wm_attributes("-transparentcolor", transparent)
            except tk.TclError:
                pass
            try:
                overlay.wm_attributes("-topmost", True)
            except tk.TclError:
                pass

            canvas = tk.Canvas(overlay,bg=transparent,highlightthickness=0,bd=0,relief="flat",)
            canvas.pack(fill="both", expand=True)
            if os.name == "nt":
                try:
                    import ctypes
                    ctypes.windll.user32.EnableWindow(int(overlay.winfo_id()), False)
                except Exception:
                    pass

            self._drag_overlay = overlay
            self._drag_canvas = canvas

            def _cleanup(*_):
                self._drag_overlay = None
                self._drag_canvas = None
                self._drag_rect = None
                self._drag_text = None
                self._drag_ghost_w = 0
                self._drag_ghost_h = 0

            overlay.bind("<Destroy>", _cleanup, add="+")
        except tk.TclError:
            self._drag_overlay = None
            self._drag_canvas = None

    def _position_drag_overlay(self):
        overlay = self._drag_overlay
        if overlay is None or not overlay.winfo_exists():
            return False

        top = self.winfo_toplevel()
        top.update_idletasks()
        x = top.winfo_rootx()
        y = top.winfo_rooty()
        w = max(1, top.winfo_width())
        h = max(1, top.winfo_height())
        overlay.geometry(f"{w}x{h}+{x}+{y}")
        return True

    def _show_drag_ghost(self, ti: int, event):
        canvas = self._drag_canvas
        overlay = self._drag_overlay
        if canvas is None or overlay is None:
            return
        ox = overlay.winfo_rootx()
        oy = overlay.winfo_rooty()
        x = event.x_root - ox + 10
        y = event.y_root - oy + 10

        if self._drag_rect is None:
            name = self._parsed["teams"][ti]["name"][:14] or f"Team {ti}"
            ghost_text = f"  {name}  "
            font = ("Consolas", 9)
            self._drag_ghost_w = max(48, len(ghost_text) * 7 + 16)
            self._drag_ghost_h = 25
            pad_x, pad_y = 6, 3
            self._drag_rect = canvas.create_rectangle(x, y,x + self._drag_ghost_w, y + self._drag_ghost_h,fill="#c8dff7", outline="#6f8fad", width=1,)
            self._drag_text = canvas.create_text(x + pad_x, y + pad_y,text=ghost_text, anchor="nw", fill="#1a3a6b", font=font,)
            overlay.deiconify()
            overlay.lift()
            return
        canvas.coords(self._drag_rect,x, y,x + self._drag_ghost_w, y + self._drag_ghost_h,)
        canvas.coords(self._drag_text, x + 6, y + 3)

    def _hide_drag_ghost(self):
        if self._drag_canvas is not None:
            try:
                self._drag_canvas.delete("all")
            except tk.TclError:
                pass
        self._drag_rect = None
        self._drag_text = None
        self._drag_ghost_w = 0
        self._drag_ghost_h = 0
        if self._drag_overlay is not None:
            try:
                self._drag_overlay.withdraw()
            except tk.TclError:
                pass

    def _drag_target_at(self, event):
        top = event.widget.winfo_toplevel()
        widget = top.winfo_containing(event.x_root, event.y_root)
        if widget is not None:
            for idx, btn in self._team_btns.items():
                if widget is btn:
                    return idx
        x, y = event.x_root, event.y_root
        for idx, btn in self._team_btns.items():
            bx, by = btn.winfo_rootx(), btn.winfo_rooty()
            if bx <= x < bx + btn.winfo_width() and by <= y < by + btn.winfo_height():
                return idx
        return None

    def _restore_team_button(self, ti: int):
        btn = self._team_btns.get(ti)
        if not btn:
            return
        li = self._league_of(ti)
        sel = (ti == self._cur_team)
        btn.config(relief="sunken" if sel else "flat",bg=LEAGUE_BTN_ACTIVE[li] if sel else LEAGUE_BTN_COLORS[li],fg="white",)
        self._sync_chk_bg(ti)

    def _btn_press(self, ti: int, event):
        self._drag_src = ti
        self._drag_target = None
        self._drag_moved = False

        self._build_drag_overlay()
        self._position_drag_overlay()

    def _drag_zone(self, target: int, event) -> str:
        btn = self._team_btns.get(target)
        if not btn:
            return "swap"
        h = max(1, btn.winfo_height())
        rel = (event.y_root - btn.winfo_rooty()) / h
        if rel < 0.25:
            return "before"
        if rel > 0.75:
            return "after"
        return "swap"

    def _clear_drop_line(self):
        if self._drop_line is not None:
            try:
                self._drop_line.destroy()
            except Exception:
                pass
            self._drop_line = None

    def _show_drop_line(self, target: int, mode: str):
        self._clear_drop_line()
        btn = self._team_btns.get(target)
        if not btn:
            return
        line = tk.Frame(btn.master, bg="#e74c3c", height=3)
        if mode == "before":
            line.place(x=0, y=0, relwidth=1)
        else:
            line.place(x=0, rely=1.0, anchor="sw", relwidth=1)
        line.lift()
        self._drop_line = line

    def _btn_motion(self, ti: int, event):
        if self._drag_src != ti:
            return

        self._drag_moved = True
        btn = self._team_btns.get(ti)
        if btn:
            btn.config(relief="groove", bg="#b0c8e8", fg="#1a3a6b")
            self._sync_chk_bg(ti)

        target = self._drag_target_at(event)
        if target == ti:
            target = None
        mode = self._drag_zone(target, event) if target is not None else "swap"

        if target != self._drag_target or mode != self._drag_mode:
            if self._drag_target is not None:
                self._restore_team_button(self._drag_target)
            self._clear_drop_line()

            self._drag_target = target
            self._drag_mode = mode
            if target is not None:
                if mode == "swap":
                    target_btn = self._team_btns.get(target)
                    if target_btn:
                        target_btn.config(relief="groove", bg="#d9e8f5", fg="#1a3a6b")
                        self._sync_chk_bg(target)
                else:
                    self._show_drop_line(target, mode)

        self._show_drag_ghost(ti, event)

    def _btn_release(self, ti: int, event):
        if self._drag_src != ti:
            return

        src = self._drag_src
        target = self._drag_target if self._drag_moved else None
        mode = self._drag_mode

        self._drag_src = None
        self._drag_target = None
        self._drag_mode = "swap"
        self._hide_drag_ghost()
        self._clear_drop_line()

        self._restore_team_button(src)
        if target is not None and target != src:
            self._restore_team_button(target)

        if not self._drag_moved:
            self._show_team(ti)
            self._drag_moved = False
            return

        if target is not None and target != src:
            if mode == "swap":
                self._swap_teams(src, target)
            else:
                gap = target if mode == "before" else target + 1
                self._move_team(src, gap)
        self._drag_moved = False

    def _league_of(self, ti: int) -> int:
        for li, (f, c, _) in enumerate(LEAGUE_BOUNDS):
            if f <= ti < f + c:
                return li
        return 0

    def _swap_teams(self, a: int, b: int):
        for child in self._detail_outer.winfo_children():
            child.destroy()
        self._widgets.clear()
        self._logo_cvs.clear()
        t = self._parsed["teams"]
        t[a], t[b] = t[b], t[a]
        self._refresh_btn_label(a)
        self._refresh_btn_label(b)
        if self._cur_team == a:
            self._cur_team = b
        elif self._cur_team == b:
            self._cur_team = a
        self._auto_ctf()
        if self._cur_team in (a, b):
            self._show_team(self._cur_team)
        if self._on_dirty:
            self._on_dirty()

    def _move_team(self, src: int, gap: int):
        dst = gap - 1 if gap > src else gap
        if dst == src:
            return
        for child in self._detail_outer.winfo_children():
            child.destroy()
        self._widgets.clear()
        self._logo_cvs.clear()
        t = self._parsed["teams"]
        t.insert(dst, t.pop(src))
        lo, hi = min(src, dst), max(src, dst)
        for i in range(lo, hi + 1):
            self._refresh_btn_label(i)
        cur = self._cur_team
        if cur == src:
            self._cur_team = dst
        elif cur is not None and lo <= cur <= hi:
            self._cur_team = cur + (1 if dst < src else -1)
        self._auto_ctf()
        if self._cur_team is not None and lo <= self._cur_team <= hi:
            self._show_team(self._cur_team)
        if self._on_dirty:
            self._on_dirty()

    def _refresh_btn_label(self, ti: int):
        btn = self._team_btns.get(ti)
        if btn:
            name = self._parsed["teams"][ti]["name"]
            btn.config(text=name[:20] or f"Team {ti}")
        var = self._chk_vars.get(ti)
        if var is not None:
            var.set(id(self._parsed["teams"][ti]) in self._sel)
        self._sync_hdr(self._league_of(ti))
        fe = getattr(self, '_rank_entries', {}).get(ti)
        if fe:
            fe.set_int(self._parsed["teams"][ti]["rank"])

    def _show_placeholder(self):
        for w in self._detail_outer.winfo_children():
            w.destroy()
        self._widgets.clear()
        self._logo_cvs.clear()
        ttk.Label(self._detail_outer, text="← Click on a team to edit it", foreground=MUTED, font=("Segoe UI", 12, "italic")).pack(expand=True)

    def _show_team(self, ti: int):
        self._building = True
        self._cur_team = ti
        for idx, btn in self._team_btns.items():
            li = self._league_of(idx)
            sel = (idx == ti)
            btn.config(relief="sunken" if sel else "flat", bg=LEAGUE_BTN_ACTIVE[li] if sel else LEAGUE_BTN_COLORS[li])
            self._sync_chk_bg(idx)
        for w in self._detail_outer.winfo_children():
            w.destroy()
        self._widgets.clear()
        self._logo_cvs.clear()
        t = self._parsed["teams"][ti]
        w = {}
        self._widgets[ti] = w
        c = self._detail_outer
        rank_max = 20
        for (first, count, rm) in LEAGUE_BOUNDS:
            if first <= ti < first + count:
                rank_max = rm
                break
        left = ttk.Frame(c)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        name_lf = ttk.LabelFrame(left, text="Team name (max 20)", padding=(4, 2))
        name_lf.pack(fill="x", pady=(0, 4))
        name_var = tk.StringVar(value=t["name"])
        def _limit_name(*_, nv=name_var):
            val = nv.get()
            if len(val) > 20:
                nv.set(val[:20])
        name_ent = ttk.Entry(name_lf, textvariable=name_var, width=20, font=("Consolas", 10))
        name_ent.pack(fill="x")
        name_var.trace_add("write", _limit_name)
        name_var.trace_add("write", lambda *_, idx=ti: self._writeback(idx))
        w["name"] = name_var
        pl_lf = ttk.LabelFrame(left, text="Players (max 13)", padding=(3, 1))
        pl_lf.pack(fill="both", expand=False)
        w["players"] = []
        for p in range(20):
            role = PLAYER_ROLES[p]
            rclr = ROLE_COLOR.get(role, FG)
            row_f = ttk.Frame(pl_lf)
            row_f.pack(fill="x", pady=1)
            tk.Label(row_f, text=role, width=2, anchor="center", bg=rclr, fg="white", font=("Segoe UI", 7, "bold"), relief="flat").pack(side="left", padx=(0, 2))
            pvar = tk.StringVar(value=t["players"][p])
            def _limit_player(*_, pv=pvar):
                val = pv.get()
                if len(val) > 13:
                    pv.set(val[:13])
            ttk.Entry(row_f, textvariable=pvar, width=18, font=("Consolas", 9)).pack(side="left", fill="x", expand=True)
            pvar.trace_add("write", _limit_player)
            pvar.trace_add("write", lambda *_, idx=ti: self._writeback(idx))
            w["players"].append(pvar)
        right = ttk.Frame(c)
        right.grid(row=0, column=1, sticky="n", padx=(0, 0))
        stat = ttk.LabelFrame(right, text="Previous season statistics", padding=(8, 6))
        stat.pack(fill="x", pady=(0, 8))
        for j in range(3):
            stat.columnconfigure(j, weight=1)
        for j, lbl in enumerate(("CON", "TEC", "FOR")):
            ttk.Label(stat, text=lbl, anchor="center", font=("Segoe UI", 7, "bold"), foreground=ACCENT).grid(row=0, column=j, sticky="ew", padx=3, pady=(0, 2))
        w["ctf"] = []
        for j in range(3):
            fe = _FixedEntry(stat, 0, 99, width=3, on_change=lambda: self._ctf_edited(ti))
            fe.set_int(t["ctf"][j])
            fe.grid(row=1, column=j, padx=3, pady=(0, 4))
            w["ctf"].append(fe)
        w["ctf_status"] = tk.StringVar()
        ttk.Label(stat, textvariable=w["ctf_status"], font=("Segoe UI", 7, "bold"), foreground=MUTED).grid(row=0, column=3, padx=(6, 0))
        tk.Button(stat, text="↻ calc", font=("Segoe UI", 7, "bold"), bg="#27ae60", fg="white", activebackground="#2ecc71", activeforeground="white", relief="flat", padx=4, cursor="hand2", command=lambda: self._calc_team_ctf(ti)).grid(row=1, column=3, padx=(6, 0), pady=(0, 4))
        self._refresh_ctf_status(ti)
        ttk.Separator(stat, orient="horizontal").grid(row=2, column=0, columnspan=4, sticky="ew", pady=(2, 8))
        rows_f = ttk.Frame(stat)
        rows_f.grid(row=3, column=0, columnspan=4, sticky="ew")
        rows_f.columnconfigure(0, weight=0, minsize=60)
        rows_f.columnconfigure(1, weight=0)
        rows_f.columnconfigure(2, weight=0)
        rows_f.columnconfigure(3, weight=0)
        rows_f.columnconfigure(4, weight=0)
        LABEL_W = 7
        ttk.Label(rows_f, text="RANK", width=LABEL_W, anchor="e", foreground=MUTED, font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="e", padx=(0, 4), pady=3)
        ttk.Label(rows_f, text=f"(0-{rank_max})", foreground=MUTED, font=("Segoe UI", 8)).grid(row=0, column=1, sticky="e", padx=(0, 2), pady=3)
        rank_fe = _FixedEntry(rows_f, 0, rank_max, width=4, on_change=lambda: self._writeback(ti))
        rank_fe.set_int(t["rank"])
        rank_fe.grid(row=0, column=2, sticky="w", pady=3)
        w["rank"] = rank_fe
        ttk.Label(rows_f, text="POINTS", width=LABEL_W, anchor="e", foreground=MUTED, font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="e", padx=(0, 4), pady=3)
        w["pts"] = []
        def _pts_conc_from_scored(scored: int) -> int:
            total = self._pts_max_for_rule(ti)
            return 0 if scored == 0 else max(0, total - scored)
        def _update_pts_conc(*_, _ti=ti):
            scored = w["pts"][0].get_int() if w.get("pts") else 0
            w["pts_conc_var"].set(str(_pts_conc_from_scored(scored)))
            self._writeback(_ti)
        _keep_p0 = t["pts"][0] 
        pts_max_fe = _FixedEntry(rows_f, 0, lambda: max(self._pts_max_for_rule(ti), _keep_p0), width=4, on_change=lambda: _update_pts_conc())
        pts_max_fe.set_int(t["pts"][0])
        ttk.Label(rows_f, text="scored", foreground=MUTED, font=("Segoe UI", 7)).grid(row=1, column=1, sticky="e", padx=(0, 2), pady=3)
        pts_max_fe.grid(row=1, column=2, sticky="w", pady=3)
        w["pts"].append(pts_max_fe)
        pts_conc_var = tk.StringVar(value=str(t["pts"][1]))
        w["pts_conc_var"] = pts_conc_var
        ttk.Label(rows_f, text="conc.", foreground=MUTED, font=("Segoe UI", 7)).grid(row=1, column=3, sticky="e", padx=(4, 2), pady=3)
        pts_conc_lbl = ttk.Label(rows_f, textvariable=pts_conc_var, width=4, font=("Consolas", 9), foreground="#4a5568", anchor="center", relief="flat", background="#e8ecf0")
        pts_conc_lbl.grid(row=1, column=4, sticky="w", pady=3)
        class _ReadOnlyPts:
            def __init__(self, var): self._var = var
            def get_int(self): return int(self._var.get()) if self._var.get().isdigit() else 0
            def set_int(self, v): self._var.set(str(v))
        w["pts"].append(_ReadOnlyPts(pts_conc_var))
        ttk.Label(rows_f, text="GOALS", width=LABEL_W, anchor="e", foreground=MUTED, font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="e", padx=(0, 4), pady=3)
        w["gls"] = []
        gls_max_fe = _FixedEntry(rows_f, 0, 254, width=4, on_change=lambda: self._writeback(ti))
        gls_max_fe.set_int(t["gls"][0])
        ttk.Label(rows_f, text="scored", foreground=MUTED, font=("Segoe UI", 7)).grid(row=2, column=1, sticky="e", padx=(0, 2), pady=3)
        gls_max_fe.grid(row=2, column=2, sticky="w", pady=3)
        w["gls"].append(gls_max_fe)
        gls_min_fe = _FixedEntry(rows_f, 0, 254, width=4, on_change=lambda: self._writeback(ti))
        gls_min_fe.set_int(t["gls"][1])
        ttk.Label(rows_f, text="conc.", foreground=MUTED, font=("Segoe UI", 7)).grid(row=2, column=3, sticky="e", padx=(4, 2), pady=3)
        gls_min_fe.grid(row=2, column=4, sticky="w", pady=3)
        w["gls"].append(gls_min_fe)
        logo_lf = ttk.LabelFrame(right, text="Team Logo", padding=(10, 8))
        logo_lf.pack(fill="x")
        cvs = tk.Canvas(logo_lf, width=200, height=200, bg="#1a1a2e", highlightthickness=2, highlightbackground=ACCENT)
        cvs.pack(pady=(0, 6))
        self._logo_cvs[ti] = cvs
        self._draw_logo_display(cvs, t["logo"])
        ttk.Label(logo_lf, text="Logo ID", font=("Segoe UI", 8), foreground=MUTED).pack()
        logo_var = tk.StringVar()
        logo_sb = ttk.Spinbox(logo_lf, from_=0, to=255, width=6, textvariable=logo_var, justify="center", command=lambda _ti=ti: self._on_logo_id_change(_ti))
        logo_sb._var = logo_var
        def _get_int():
            val = logo_var.get()
            if val.isdigit():
                return max(0, min(255, int(val)))
            return 0
        logo_sb.get_int = _get_int
        logo_sb.set_int = lambda v: logo_var.set(str(v))
        logo_sb.set_int(t["logo"])
        logo_sb.pack(pady=(2, 8))
        w["logo"] = logo_sb
        logo_var.trace_add("write", lambda *_, _ti=ti: self._on_logo_id_change(_ti))
        c.columnconfigure(0, weight=0)
        c.columnconfigure(1, weight=1)
        c.rowconfigure(0, weight=1)
        self._building = False

    def _writeback(self, ti: int):
        if self._building:
            return
        w = self._widgets.get(ti)
        if not w:
            return
        t = self._parsed["teams"][ti]
        t["name"] = w["name"].get()[:20].upper()
        t["rank"] = w["rank"].get_int()
        t["ctf"] = [fe.get_int() for fe in w["ctf"]]
        p0 = w["pts"][0].get_int()
        p1 = w["pts"][1].get_int()
        t["pts"] = [p0, p1]
        g0, g1 = w["gls"][0].get_int(), w["gls"][1].get_int()
        t["gls"] = [g0, g1]
        t["logo"] = w["logo"].get_int()
        t["players"] = [v.get()[:13] for v in w["players"]]
        self._refresh_btn_label(ti)
        self._auto_ctf()
        if self._on_dirty:
            self._on_dirty()

    def _draw_logo_display(self, cvs: tk.Canvas, logo_id: int):
        W, H = 200, 200
        cvs.delete("all")
        cvs.create_rectangle(0, 0, W, H, fill="#1a1a2e", outline="")
        if self._filepath:
            base_dir = os.path.dirname(os.path.abspath(self._filepath))
        else:
            base_dir = "."
        pic_dir = os.path.join(base_dir, "PIC")
        possible_paths = [os.path.join(pic_dir, f"{logo_id:02d}.VGA"), os.path.join(pic_dir, f"{logo_id}.VGA"), os.path.join(pic_dir, f"{logo_id:02d}.vga"), os.path.join(pic_dir, f"{logo_id}.vga")]
        vga_path = None
        for p in possible_paths:
            if os.path.isfile(p):
                vga_path = p
                break
        pal_path = os.path.join(base_dir, "1.PAL")
        if not os.path.isfile(pal_path):
            pal_path = os.path.join(pic_dir, "1.PAL")
        pil_img = None
        if vga_path:
            pil_img = load_vga_image(vga_path, palette_path=pal_path, game_mode="EM")
        if pil_img:
            pil_resized = pil_img.resize((W, H), Image.NEAREST)
            cvs._photo_ref = ImageTk.PhotoImage(pil_resized)
            cvs.create_image(W // 2, H // 2, image=cvs._photo_ref)
        else:
            cvs.create_oval(16, 16, W - 16, H - 16, outline="#3d5a80", width=3)
            cvs.create_text(W // 2, H // 2 - 14, text=f"VGA #{logo_id}", fill="#e0e0e0", font=("Segoe UI", 16, "bold"))
            cvs.create_text(W // 2, H // 2 + 18, text=f"PIC/{logo_id:02d}.VGA not found", fill="#e74c3c", font=("Consolas", 8))

    def _on_logo_id_change(self, ti: int):
        if self._building:
            return
        self._writeback(ti)
        w = self._widgets.get(ti)
        cvs = self._logo_cvs.get(ti)
        if w and cvs and "logo" in w:
            self._draw_logo_display(cvs, w["logo"].get_int())

class _UefaTab(ttk.Frame):
    COLS = 5
    def __init__(self, parent, parsed: dict, on_dirty=None):
        super().__init__(parent)
        self._parsed = parsed
        self._on_dirty = on_dirty
        self._entries: list[tuple] = []
        self._building = True
        self._db, self._years = self._load_db()
        self._selected_year = tk.StringVar()
        self._build()
        self._building = False
    def _load_db(self):
        search_paths = []
        try:
            base = os.path.dirname(os.path.abspath(__file__))
            search_paths.append(os.path.join(base, "data", "uefa_clubs.json"))
        except Exception:
            pass
        search_paths += [os.path.join("data", "uefa_clubs.json"), "uefa_clubs.json"]
        for p in search_paths:
            if not os.path.isfile(p):
                continue
            try:
                with open(p, encoding="utf-8") as fh:
                    raw = json.load(fh)
                db = {}
                if isinstance(raw, dict):
                    for year, clubs in raw.items():
                        db[str(year)] = self._normalise_list(clubs)
                elif isinstance(raw, list):
                    db["default"] = self._normalise_list(raw)
                years = sorted(db.keys(), reverse=True)
                return db, years
            except Exception:
                pass
        return {}, []

    @staticmethod
    def _normalise_list(lst) -> list:
        if lst and isinstance(lst[0], dict):
            return [d.get("name", "") for d in lst]
        return [str(s) for s in lst]
    def _load_year(self, year: str):
        clubs = self._db.get(year, [])
        if not clubs:
            messagebox.showinfo("UEFA", f"No clubs found for year {year}.", parent=self)
            return
        self._building = True
        for i, (name_var, _) in enumerate(self._entries):
            if i < len(clubs):
                name_var.set(clubs[i][:20].upper())
        self._building = False
        for idx in range(N_EUROPE):
            self._wb(idx, notify=False)
        if self._on_dirty:
            self._on_dirty()
    def _refresh_mean(self):
        mean = uefa_mean(self._parsed["europe"])
        ok = uefa_mean_ok(self._parsed["europe"])
        self._mean_lbl.config(
            text=f"UEFA mean: {mean:.1f}  (min 79.0)  " + ("OK" if ok else "TOO LOW"),
            foreground="#1e8449" if ok else RED)

    def _randomize_all(self):
        lo = self._rnd_min.get_int()
        hi = self._rnd_max.get_int()
        if lo > hi:
            lo, hi = hi, lo
        need = UEFA_MIN_MEAN * N_EUROPE * 3
        if hi * N_EUROPE * 3 < need:
            messagebox.showwarning("UEFA", f"With a maximum of {hi} the mean of the European teams cannot reach {UEFA_MIN_MEAN}\n(the original editor refuses it: UEFA-CUP SONST ZU LEICHT).\n\nRaise the maximum of the range.", parent=self)
            return
        vals = [[random.randint(lo, hi) for _ in range(3)] for _ in range(N_EUROPE)]
        deficit = need - sum(sum(v) for v in vals)
        if deficit > 0:
            cells = [(i, j) for i in range(N_EUROPE) for j in range(3) if vals[i][j] < hi]
            while deficit > 0 and cells:
                k = random.randrange(len(cells))
                i, j = cells[k]
                vals[i][j] += 1
                deficit -= 1
                if vals[i][j] >= hi:
                    cells[k] = cells[-1]
                    cells.pop()
        self._building = True
        for (_, ctf_fes), v in zip(self._entries, vals):
            for fe, x in zip(ctf_fes, v):
                fe.set_int(x)
        self._building = False
        for idx in range(N_EUROPE):
            self._wb(idx, notify=False)
        self._refresh_mean()
        if self._on_dirty:
            self._on_dirty()

    def _rank_all(self):
        lo = self._rnd_min.get_int()
        hi = self._rnd_max.get_int()
        if lo > hi:
            lo, hi = hi, lo
        try:
            vals = generate_ranked_uefa_stats(lo, hi)
        except ValueError as exc:
            messagebox.showwarning("UEFA RANK", str(exc), parent=self)
            return

        self._building = True
        for (_, ctf_fes), team_values in zip(self._entries, vals):
            for fe, value in zip(ctf_fes, team_values):
                fe.set_int(value)
        self._building = False

        for idx in range(N_EUROPE):
            self._wb(idx, notify=False)
        self._refresh_mean()
        if self._on_dirty:
            self._on_dirty()

    def _wb(self, idx: int, notify: bool = True):
        if self._building:
            return
        name_var, ctf_fes = self._entries[idx]
        e = self._parsed["europe"][idx]
        e["name"] = name_var.get()[:20].upper()
        e["ctf"] = [fe.get_int() for fe in ctf_fes]
        if hasattr(self, "_mean_lbl"):
            self._refresh_mean()
        if notify and self._on_dirty:
            self._on_dirty()

    def _build(self):
        tb = ttk.Frame(self, padding=(6, 4))
        tb.pack(fill="x", side="top")
        
        if self._years:
            ttk.Label(tb, text="Year:", foreground=MUTED, font=("Segoe UI", 9)).pack(side="left")
            cmb = ttk.Combobox(tb, textvariable=self._selected_year, values=self._years, width=8, state="readonly", font=("Segoe UI", 9))
            cmb.pack(side="left", padx=(4, 8))
            if self._years:
                cmb.current(0)
                self._selected_year.set(self._years[0])
            ttk.Button(tb, text="Load year", command=lambda: self._load_year(self._selected_year.get())).pack(side="left", padx=(0, 12))
        else:
            ttk.Label(tb, text="⚠ data/uefa_clubs.json not found — year menu unavailable", foreground=RED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 12))
            
        ttk.Label(tb, text="Stats range:", foreground=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(12, 2))
        self._rnd_max = _FixedEntry(tb, 0, 99, width=4)
        self._rnd_max.set_int(99)
        self._rnd_max.pack(side="left")
        ttk.Label(tb, text="–", foreground=MUTED).pack(side="left", padx=2)
        self._rnd_min = _FixedEntry(tb, 0, 99, width=4)
        self._rnd_min.set_int(40)
        self._rnd_min.pack(side="left", padx=(0, 6))
        ttk.Button(tb, text="RANDOMIZE", command=self._randomize_all).pack(side="left")
        ttk.Button(tb, text="RANK", command=self._rank_all).pack(side="left", padx=(4, 0))
        self._mean_lbl = ttk.Label(tb, text="", font=("Segoe UI", 9, "bold"))
        self._mean_lbl.pack(side="left", padx=(16, 0))
        sep_canvas = tk.Canvas(self, height=3, bg="#aab4be", highlightthickness=0)
        sep_canvas.pack(fill="x")
        outer = ttk.Frame(self, padding=(4, 4))
        outer.pack(fill="both", expand=True)
        NCOLS = self.COLS
        rows_per_col = (N_EUROPE + NCOLS - 1) // NCOLS
        for col in range(NCOLS):
            bc = col * 6
            ttk.Label(outer, text="#", width=3, anchor="e", foreground=MUTED, font=("Segoe UI", 7, "bold")).grid(row=0, column=bc, padx=(2, 1))
            ttk.Label(outer, text="TEAM NAME", width=20, anchor="w", font=("Segoe UI", 8, "bold")).grid(row=0, column=bc+1, padx=(0, 2))
            for j, lbl in enumerate(("C", "T", "F")):
                ttk.Label(outer, text=lbl, width=3, anchor="center", font=("Segoe UI", 8, "bold"), foreground=ACCENT).grid(row=0, column=bc+2+j, padx=1)
            if col < NCOLS - 1:
                sep_c = tk.Canvas(outer, width=3, bg="#aab4be", highlightthickness=0)
                sep_c.grid(row=0, column=bc+5, rowspan=rows_per_col + 2, sticky="ns", padx=(3, 3))
        sep_hdr = tk.Canvas(outer, height=3, bg="#aab4be", highlightthickness=0)
        sep_hdr.grid(row=1, column=0, columnspan=NCOLS * 6, sticky="ew", pady=(1, 2))
        europe = self._parsed["europe"]
        for i in range(N_EUROPE):
            col = i // rows_per_col
            row_off = i % rows_per_col
            row = row_off + 2
            bc = col * 6
            e = europe[i]
            field_bg = "#ffffff" if row_off % 2 == 0 else "#e6f2ff"
            ttk.Label(outer, text=f"{i+1}", width=3, anchor="e", foreground=MUTED, font=("Consolas", 8)).grid(row=row, column=bc, padx=(2, 1), pady=0)
            name_var = tk.StringVar(value=e["name"])
            def _limit_uefa_name(*_, nv=name_var):
                v = nv.get()
                if len(v) > 20:
                    nv.set(v[:20])
            ent = tk.Entry(outer, textvariable=name_var, width=20, font=("Consolas", 8), bg=field_bg)
            ent.grid(row=row, column=bc+1, padx=(0, 2), pady=0, sticky="w")
            name_var.trace_add("write", _limit_uefa_name)
            name_var.trace_add("write", lambda *_, idx=i: self._wb(idx))
            ctf_fes = []
            for j in range(3):
                fe = _FixedEntry(outer, 0, 99, width=3, on_change=lambda idx=i: self._wb(idx), bg=field_bg)
                fe.set_int(e["ctf"][j])
                fe.grid(row=row, column=bc+2+j, padx=1, pady=0)
                ctf_fes.append(fe)
            self._entries.append((name_var, ctf_fes))
        self._refresh_mean()

def _apply_ttk_style(widget):
    s = ttk.Style(widget)
    try:
        s.theme_use("clam")
    except Exception:
        pass
    s.configure("TFrame", background=BG)
    s.configure("TLabel", background=BG, foreground=FG, font=("Segoe UI", 10))
    s.configure("TLabelframe", background=BG, foreground=FG, font=("Segoe UI", 10, "bold"))
    s.configure("TLabelframe.Label", background=BG, foreground=FG)
    s.configure("TButton", font=("Segoe UI", 9, "bold"), padding=5, background=ACCENT, foreground="white", borderwidth=0)
    s.map("TButton", background=[("active", "#2980B9"), ("disabled", "#BDC3C7")])
    s.configure("TNotebook", background=BG, tabmargins=[2, 4, 0, 0])
    s.configure("TNotebook.Tab", font=("Segoe UI", 8), padding=(8, 3), foreground="#aaaaaa", background="#d0d4d8")
    s.map("TNotebook.Tab", font=[("selected", ("Segoe UI", 13, "bold"))], padding=[("selected", (22, 9))], foreground=[("selected", FG)], background=[("selected", "white")])
    s.configure("TEntry", fieldbackground="white")
    s.configure("TCombobox", fieldbackground="white")



def _make_game_selector(parent, on_change):
    f = ttk.Frame(parent)
    ttk.Label(f, text="Charset:", foreground=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
    names = ["(cp437)"] + get_char_games()
    var = tk.StringVar(value=get_char_game() or "(cp437)")
    cmb = ttk.Combobox(f, textvariable=var, values=names, width=32, state="readonly", font=("Segoe UI", 9))
    cmb.pack(side="left")
    cmb.bind("<<ComboboxSelected>>", lambda e: on_change(var.get()))
    return f, var

def _reparse_with_game(owner, name: str):
    real = "" if name == "(cp437)" else name
    if real == get_char_game():
        return True
    if owner._original:
        if owner._dirty and not messagebox.askyesno("Unsaved changes", "Changing charset re-reads the file and discards unsaved edits.\nContinue?", parent=owner):
            return False
    prev = get_char_game()
    set_char_game(real)
    if owner._original:
        try:
            owner._parsed = parse_mana(owner._original)
        except Exception as exc:
            set_char_game(prev)
            messagebox.showerror("Charset error", str(exc), parent=owner)
            return False
        owner._dirty = False
        owner._dirty_lbl.config(text="")
        owner._rebuild_tabs()
        owner._reset_history()
    return True

def _rebuild_notebook_tabs(nb, parsed: dict, filepath: str, on_dirty,
                           league_tab_ref: list, uefa_tab_ref: list,
                           on_undo=None, on_redo=None, history_state=None):
    for tab in nb.tabs():
        nb.forget(tab)
    league_tab = _LeagueTab(
        nb, parsed, filepath=filepath, on_dirty=on_dirty,
        on_undo=on_undo, on_redo=on_redo, history_state=history_state)
    nb.add(league_tab, text="  LEAGUE  ")
    uefa_tab = _UefaTab(nb, parsed, on_dirty=on_dirty)
    nb.add(uefa_tab, text="  UEFA  ")
    league_tab_ref[0] = league_tab
    uefa_tab_ref[0] = uefa_tab


class _UndoRedoMixin:
    """Snapshot-based undo/redo shared by the standalone and embedded editors."""

    _HISTORY_LIMIT = 100

    def _init_history(self):
        self._undo_history = []
        self._redo_history = []
        self._saved_state = None

    def _reset_history(self):
        state = copy.deepcopy(self._parsed) if self._parsed else None
        self._undo_history = [state] if state is not None else []
        self._redo_history = []
        self._saved_state = copy.deepcopy(state) if state is not None else None
        self._dirty = False
        if hasattr(self, "_dirty_lbl"):
            self._dirty_lbl.config(text="")
        self._update_history_buttons()

    def _history_state(self):
        return len(self._undo_history) > 1, bool(self._redo_history)

    def _update_history_buttons(self):
        tab = getattr(self, "_league_tab", None)
        if tab is not None and tab.winfo_exists():
            tab.refresh_history_buttons(*self._history_state())

    def _update_dirty_label(self):
        self._dirty = self._saved_state is None or self._parsed != self._saved_state
        if hasattr(self, "_dirty_lbl"):
            self._dirty_lbl.config(text="⚠ Unsaved changes" if self._dirty else "")

    def _mark_dirty(self):
        if not self._parsed:
            return
        state = copy.deepcopy(self._parsed)
        if not self._undo_history:
            self._undo_history = [copy.deepcopy(self._saved_state or state)]
        if state != self._undo_history[-1]:
            self._undo_history.append(state)
            if len(self._undo_history) > self._HISTORY_LIMIT:
                del self._undo_history[0]
            self._redo_history.clear()
        self._update_dirty_label()
        self._update_history_buttons()

    def _mark_saved(self):
        self._saved_state = copy.deepcopy(self._parsed) if self._parsed else None
        self._dirty = False
        if hasattr(self, "_dirty_lbl"):
            self._dirty_lbl.config(text="")

    def _undo(self):
        if len(self._undo_history) <= 1:
            return
        self._redo_history.append(self._undo_history.pop())
        self._parsed = copy.deepcopy(self._undo_history[-1])
        self._rebuild_tabs()
        self._update_dirty_label()
        self._update_history_buttons()

    def _redo(self):
        if not self._redo_history:
            return
        state = self._redo_history.pop()
        self._undo_history.append(copy.deepcopy(state))
        self._parsed = copy.deepcopy(state)
        self._rebuild_tabs()
        self._update_dirty_label()
        self._update_history_buttons()


class ManaEditorWindow(_UndoRedoMixin, tk.Toplevel):
    def __init__(self, parent=None, filepath: str = "", game: str = ""):
        super().__init__(parent)
        if game:
            set_char_game(game)
        self.title("MANA.DAT Editor v1.5.2 - By TheRuler76")
        self.geometry("1230x690")
        self.minsize(1000, 600)
        self.configure(bg=BG)
        self._filepath = filepath
        self._original: bytes = b""
        self._parsed: dict = {}
        self._dirty = False
        self._init_history()
        self._league_tab: _LeagueTab | None = None
        self._uefa_tab: _UefaTab | None = None
        _apply_ttk_style(self)
        self._build_ui()
        if filepath:
            self._load(filepath)

    def _build_ui(self):
        top = ttk.Frame(self, padding=(12, 8, 12, 4))
        top.pack(fill="x")
        ttk.Button(top, text="Open…", command=self.cmd_open).pack(side="left", padx=(0, 4))
        ttk.Button(top, text="Save as…", command=self.cmd_save_as).pack(side="left")
        if get_char_games():
            gf, self._game_var = _make_game_selector(top, self.set_game)
            gf.pack(side="left", padx=(16, 0))
        self._file_lbl = ttk.Label(top, text="No file", foreground=MUTED, font=("Segoe UI", 9, "italic"))
        self._file_lbl.pack(side="left", padx=(16, 0))
        self._dirty_lbl = ttk.Label(top, text="", foreground=RED, font=("Segoe UI", 9, "bold"))
        self._dirty_lbl.pack(side="right")
        ttk.Separator(self, orient="horizontal").pack(fill="x")
        self._nb = ttk.Notebook(self)
        self._nb.pack(fill="both", expand=True, padx=6, pady=6)

    def _rebuild_tabs(self):
        lt, ut = [None], [None]
        _rebuild_notebook_tabs(
            self._nb, self._parsed, self._filepath, self._mark_dirty, lt, ut,
            on_undo=self._undo, on_redo=self._redo, history_state=self._history_state)
        self._league_tab, self._uefa_tab = lt[0], ut[0]
        self._update_history_buttons()

    def set_game(self, name: str):
        if not _reparse_with_game(self, name):
            if hasattr(self, "_game_var"):
                self._game_var.set(get_char_game() or "(cp437)")
            return
        if hasattr(self, "_game_var"):
            self._game_var.set(get_char_game() or "(cp437)")

    def _clear_dirty(self):
        self._dirty = False
        self._dirty_lbl.config(text="")

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        return messagebox.askyesno("Unsaved changes", "There are unsaved changes.\nContinue without saving?", parent=self)

    def cmd_open(self):
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(parent=self, title="Open MANA.DAT", filetypes=[("MANA data", "*.DAT *.dat"), ("All files", "*.*")])
        if path:
            self._load(path)

    def _load(self, path: str):
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
            parsed = parse_mana(raw)
        except Exception as exc:
            messagebox.showerror("Load error", str(exc), parent=self)
            return
        self._filepath = path
        self._original = raw
        self._parsed = parsed
        self._clear_dirty()
        self._rebuild_tabs()
        self._reset_history()
        abspath = os.path.abspath(path)
        self._file_lbl.config(text=f"{abspath} ({len(raw):,} bytes)")

    def cmd_save(self):
        if not self._filepath or not self._original:
            return self.cmd_save_as()
        self._do_save(self._filepath)

    def cmd_save_as(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save MANA.DAT as…",
            defaultextension=".DAT",
            filetypes=[("MANA data", "*.DAT *.dat"), ("All files", "*.*")],
            initialfile=os.path.basename(self._filepath) if self._filepath else "",
            initialdir=os.path.dirname(self._filepath) if self._filepath else "",)
        if path:
            self._do_save(path)

    def _do_save(self, path: str):
        if not self._original:
            messagebox.showwarning("No file", "No file loaded.", parent=self)
            return
        try:
            new_bytes = serialize_mana(self._original, self._parsed)
            with open(path, "wb") as fh:
                fh.write(new_bytes)
            self._filepath = path
            self._original = new_bytes
            self._mark_saved()
            abspath = os.path.abspath(path)
            self._file_lbl.config(text=f"{abspath} ({len(new_bytes):,} bytes)")
            messagebox.showinfo("MANA.DAT Saved",f"File saved successfully:\n{abspath}",parent=self,)
        except Exception as exc:
            messagebox.showerror("Save error", str(exc), parent=self)


class ManaEditorPanel(_UndoRedoMixin, ttk.Frame):
    def __init__(self, parent, game: str = "", **kw):
        super().__init__(parent, **kw)
        if game:
            set_char_game(game)
        self._filepath: str = ""
        self._original: bytes = b""
        self._parsed: dict = {}
        self._dirty = False
        self._init_history()
        self._league_tab: _LeagueTab | None = None
        self._uefa_tab: _UefaTab | None = None
        _apply_ttk_style(self)
        self._build_ui()

    def _build_ui(self):
        status_bar = ttk.Frame(self, padding=(12, 4, 12, 2))
        status_bar.pack(fill="x")
        self._save_as_btn = ttk.Button(status_bar, text="Save as…",command=self._cmd_save_as)
        self._save_as_btn.pack(side="left", padx=(0, 8))
        if get_char_games():
            gf, self._game_var = _make_game_selector(status_bar, self.set_game)
            gf.pack(side="left", padx=(0, 12))
        self._file_lbl = ttk.Label(status_bar, text="No MANA.DAT loaded",foreground=MUTED, font=("Segoe UI", 9, "italic"))
        self._file_lbl.pack(side="left")
        self._dirty_lbl = ttk.Label(status_bar, text="",foreground=RED, font=("Segoe UI", 9, "bold"))
        self._dirty_lbl.pack(side="right")
        ttk.Separator(self, orient="horizontal").pack(fill="x")
        self._nb = ttk.Notebook(self)
        self._nb.pack(fill="both", expand=True, padx=6, pady=6)
        self._placeholder = ttk.Frame(self._nb)
        self._nb.add(self._placeholder, text="  MANA.DAT  ")
        ttk.Label(self._placeholder,text="MANA.DAT will be loaded automatically when a supported EXE is opened.",foreground=MUTED, font=("Segoe UI", 11, "italic")).pack(expand=True)

    def load_file(self, path: str) -> bool:
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
            parsed = parse_mana(raw)
        except Exception as exc:
            self._show_placeholder(str(exc))
            return False
        self._filepath = path
        self._original = raw
        self._parsed = parsed
        self._dirty = False
        self._rebuild_tabs()
        self._reset_history()
        abspath = os.path.abspath(path)
        self._file_lbl.config(text=f"{abspath}  ({len(raw):,} bytes)")
        self._dirty_lbl.config(text="")
        return True

    def show_placeholder(self, message: str = ""):
        self._show_placeholder(message)

    def set_game(self, name: str):
        ok = _reparse_with_game(self, name)
        if hasattr(self, "_game_var"):
            self._game_var.set(get_char_game() or "(cp437)")
        return ok

    def save_if_dirty(self) -> bool:
        if not self._dirty:
            return True
        if not self._filepath or not self._original:
            return True
        return self._do_save(self._filepath)

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    @property
    def filepath(self) -> str:
        return self._filepath

    def _cmd_save_as(self):
        if not self._original:
            messagebox.showwarning("No file", "No MANA.DAT loaded.", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save MANA.DAT as…",
            defaultextension=".DAT",
            filetypes=[("MANA data", "*.DAT *.dat"), ("All files", "*.*")],
            initialfile=os.path.basename(self._filepath) if self._filepath else "",
            initialdir=os.path.dirname(self._filepath) if self._filepath else "",)
        if path:
            self._do_save(path)

    def _show_placeholder(self, message: str = ""):
        for tab in self._nb.tabs():
            self._nb.forget(tab)
        self._league_tab = None
        self._uefa_tab = None
        ph = ttk.Frame(self._nb)
        self._nb.add(ph, text="  MANA.DAT  ")
        display = message if message else ("MANA.DAT will be loaded automatically when a supported EXE is opened.")
        ttk.Label(ph, text=display,foreground=MUTED if not message else RED,font=("Segoe UI", 11, "italic")).pack(expand=True)
        self._file_lbl.config(text="No MANA.DAT loaded")
        self._dirty_lbl.config(text="")
        self._filepath = ""
        self._original = b""
        self._parsed = {}
        self._dirty = False
        self._init_history()

    def _rebuild_tabs(self):
        lt, ut = [None], [None]
        _rebuild_notebook_tabs(
            self._nb, self._parsed, self._filepath, self._mark_dirty, lt, ut,
            on_undo=self._undo, on_redo=self._redo, history_state=self._history_state)
        self._league_tab, self._uefa_tab = lt[0], ut[0]
        self._update_history_buttons()

    def _do_save(self, path: str) -> bool:
        try:
            new_bytes = serialize_mana(self._original, self._parsed)
            with open(path, "wb") as fh:
                fh.write(new_bytes)
            self._filepath = path
            self._original = new_bytes
            self._mark_saved()
            abspath = os.path.abspath(path)
            self._file_lbl.config(text=f"{abspath}  ({len(new_bytes):,} bytes)")
            messagebox.showinfo("MANA.DAT Saved",f"File saved successfully:\n{abspath}",parent=self,)
            return True
        except Exception as exc:
            messagebox.showerror("MANA.DAT Save error", str(exc), parent=self)
            return False


if __name__ == "__main__":
    import sys
    root = tk.Tk()
    root.withdraw()
    fp = sys.argv[1] if len(sys.argv) > 1 else ""
    win = ManaEditorWindow(root, filepath=fp)
    win.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()