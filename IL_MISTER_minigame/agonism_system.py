"""Agonism (aggressiveness) level of each team, 0..100 %, adjustable live with a vertical bar next to the scoreboard.

    0 %   -> conservative: deep lines, fast recoveries, fewer sliding tackles, only standard challenges, few fouls and injuries.
    50 %  -> the game's original behaviour (every multiplier below is exactly 1.0).
    100 % -> maximum aggression: high lines, more pressing, many tackles and slides, more fouls and injuries.

All multipliers are piece-wise linear through (0 %, lo), (50 %, 1.0), (100 %, hi), so the effect is proportional.

Pace and fatigue (per player, fatigue 0 = fresh .. 1 = exhausted):
    pace    -> immediately, in proportion to the bar: above 50 % the team runs a bit faster, below 50 % a bit slower.
    bar > 50 % -> players get tired from the very first minute, in proportion to the bar AND to how much each one runs
                  (Fitness / Form resist it). Speed and kick power drop gradually; an exhausted player can only walk slowly.
    bar < 50 % -> players rest and recover, in proportion to how far the bar is below 50 % (up arrow).
    bar = 50 % -> original behaviour: fatigue neither grows nor shrinks.
Fatigue is stored per roster slot (team, p.sq), so a substitute starts fresh and a benched player keeps recovering.
"""

import math
import random

import pygame

from game_utils import clamp
from geometry import Y_OFFSET
from graphics_system import BOARD_H, BOARD_W
from stats_system import lerp, norm
from match_config import (AGON_AI_RATE, AGON_AI_SWING, AGON_CHASE_BONUS, AGON_DEFAULT, AGON_INJURY_RANGE,
                          AGON_INTERCEPT_RANGE, AGON_PACE_RANGE, AGON_RECOVERY_BONUS, AGON_STEP, FAT_BENCH_K,
                          FAT_DEAD, FAT_EXHAUST_FROM, FAT_FITNESS_RANGE, FAT_FORM_RANGE, FAT_GK_WORK, FAT_HALF_RECOVER,
                          FAT_INJURY_K, FAT_OFF_STATES, FAT_ACT_NEUTRAL, FAT_RATE_DOWN, FAT_RATE_UP, FAT_SHOW, FAT_SPEED_MAX,
                          FAT_SWEAT_OFF, FAT_SWEAT_ON, FAT_WALK_K, FAT_WORK_REF, AGON_PRESS_BONUS, FAT_ACT_POW, FAT_DEBUG,
                          FAT_RUN_FROM, FAT_RUN_POW, FAT_STREAK_DECAY, FAT_STREAK_GAIN, FAT_STREAK_SPEED, FAT_STREAK_T,
                          FAT_WALK_COST)


FAT_SKIP = 6 # Fast championship simulation only: engine steps per fatigue update.
FAST_FAT_RATE = 0.40 # Fast championship simulation only: fatigue (0..1) an average player (Fitness / Form resistance 1.0) piles up over 90 minutes of play, whatever the agonism bars say.
FAST_FAT_VAR = (0.6, 1.5) # Fast championship simulation only: each player draws his own multiplier at the start of the match (some are tired at the end, most are not).
SWEAT_HEAD_H = 1.0 # Field pixels from the feet row up to the top of the head.
SWEAT_SPREAD = 2.0 # Sideways reach of the spray, in field pixels.
SWEAT_COL = (150, 215, 255)

BAND_COLORS = ( # (highest percentage of the band, fill colour)
    (20, (52, 190, 84)), # 0-20 green
    (40, (238, 214, 52)), # 21-40 yellow
    (60, (246, 148, 34)), # 41-60 orange
    (80, (222, 42, 42)), # 61-80 red
    (100, (122, 18, 52)), # 81-100 bordeaux
)


def _mul(g, lo, hi): # 1.0 at g = 0.5, lo at 0, hi at 1.
    return lo + (1.0 - lo) * g / 0.5 if g < 0.5 else 1.0 + (hi - 1.0) * (g - 0.5) / 0.5


def agon_color(level): # Band colour for a 0..1 level.
    pct = int(round(clamp(level, 0.0, 1.0) * 100.0))
    for top, col in BAND_COLORS:
        if pct <= top:
            return col
    return BAND_COLORS[-1][1]


class AgonismMixin: # Per-team agonism level: state, behaviour multipliers, slider bar (draw + input).

    # ---- state ----
    def agon(self, team): # Level of a team, 0..1.
        try:
            return self.agon_lv[team]
        except (AttributeError, IndexError, TypeError):
            return AGON_DEFAULT

    def set_agon(self, team, value):
        self.agon_lv[team] = clamp(float(value), 0.0, 1.0)

    def agon_mul(self, team, lo, hi): # Behaviour multiplier of a team's level (1.0 at 50 %).
        return _mul(self.agon(team), lo, hi)

    # ---- effects on the simulation ----
    def agon_injury_k(self, p): # Both the team that hurts and the team that is hurt raise the risk.
        g = 0.5 * (self.agon(p.team) + self.agon(1 - p.team))
        return _mul(g, AGON_INJURY_RANGE[0], AGON_INJURY_RANGE[1]) * (1.0 + FAT_INJURY_K * self.fat_get(p.team, getattr(p, "sq", -1))) # Tired players get hurt more easily.

    def agon_speed_k(self, p): # Running speed of an AI player: fast recoveries when conservative, sprint of the presser when aggressive.
        if p.role == "GK":
            return 1.0
        own = self.ball.owner
        if own is not None and own.team == p.team:
            return 1.0
        g = self.agon(p.team)
        if p.tag == "chase":
            return 1.0 + AGON_CHASE_BONUS * (2.0 * g - 1.0)
        if g < 0.5:
            return 1.0 + AGON_RECOVERY_BONUS * (1.0 - 2.0 * g)
        return 1.0 + AGON_PRESS_BONUS * (2.0 * g - 1.0) # Aggressive team without the ball: everybody closes down faster.

    # ---- fatigue ----
    def _fat_state(self): # [{sq: fatigue}, {sq: fatigue}]; re-created on every new match (reset_match builds a new agon_lv list).
        if getattr(self, "_fat_key", None) is not self.agon_lv:
            self._fat_key = self.agon_lv
            self.agon_fat = [{}, {}]
            self._fast_k = {}
            self._fat_half = False
            self._run_t = {}
        return self.agon_fat

    def fat_get(self, team, sq): # Fatigue 0..1 of a roster slot.
        return self._fat_state()[team].get(sq, 0.0)

    def fat_of(self, p): # Fatigue 0..1 of a player.
        return self.fat_get(p.team, getattr(p, "sq", -1))

    def agon_fatigue(self, p): # Fraction of speed / kick power lost by this player (read by stats_system.fatigue).
        return FAT_SPEED_MAX * self.fat_get(p.team, getattr(p, "sq", -1))

    def agon_pace_k(self, p): # Immediate running-speed effect of the bar (outfield players, during play only).
        if p.role == "GK" or self.mode != "play":
            return 1.0
        return self.agon_mul(p.team, AGON_PACE_RANGE[0], AGON_PACE_RANGE[1])

    def agon_exhaust_k(self, p): # 1.0 until FAT_EXHAUST_FROM, then smoothly down to FAT_WALK_K at full exhaustion.
        if p.role == "GK" or self.mode != "play":
            return 1.0
        t = clamp((self.fat_get(p.team, getattr(p, "sq", -1)) - FAT_EXHAUST_FROM) / (1.0 - FAT_EXHAUST_FROM), 0.0, 1.0)
        t = t * t * (3.0 - 2.0 * t)
        return 1.0 + (FAT_WALK_K - 1.0) * t

    def fatigue_sign(self, team, sq): # "down" (red arrow: tired), "up" (green blinking arrow: resting / recovering) or None.
        f = self.fat_get(team, sq)
        if f < FAT_SHOW:
            return None
        return "up" if 2.0 * self.agon(team) - 1.0 < -FAT_DEAD else "down"

    @staticmethod
    def fat_effort(s): # Effort of moving at s = speed / top speed: ~free up to FAT_RUN_FROM (standing, walking), then rising steeply to 1.0 at top speed.
        s = clamp(s, 0.0, 1.15)
        e = FAT_WALK_COST * min(s, FAT_RUN_FROM) / FAT_RUN_FROM
        if s > FAT_RUN_FROM:
            e += ((s - FAT_RUN_FROM) / (1.0 - FAT_RUN_FROM)) ** FAT_RUN_POW
        return e

    def update_fatigue(self, dt): # Tiring above 50 %, resting below it; each player in proportion to how much he runs.
        fat = self._fat_state()
        if self.mode == "intro":
            return
        if self.mode == "half": # Half-time break: everybody recovers a part of the fatigue, once.
            if not self._fat_half:
                self._fat_half = True
                self._fat_report("half")
                for d in fat:
                    for k in d:
                        d[k] *= 1.0 - random.uniform(FAT_HALF_RECOVER[0], FAT_HALF_RECOVER[1])
            return
        self._fat_half = False
        if self.mode == "full":
            if not getattr(self, "_fat_rep_full", False):
                self._fat_rep_full = True
                self._fat_report("full")
            return
        self._fat_rep_full = False
        if self.mode == "play" and getattr(self, "champ_headless", False): # Fast championship simulation: integrate every FAT_SKIP steps with the time of all of them.
            self._fat_acc = getattr(self, "_fat_acc", 0.0) + dt
            self._fat_n = getattr(self, "_fat_n", 0) + 1
            if self._fat_n % FAT_SKIP:
                return
            dt, self._fat_acc = self._fat_acc, 0.0
        mdt = dt / max(1.0, self.half_secs) * 45.0 # Match minutes elapsed (works with any half length / simulation speed).
        playing = self.mode == "play"
        if getattr(self, "champ_headless", False): # Fast championship simulation: its own fatigue model, independent of the agonism bars.
            self._fast_fatigue(fat, mdt)
            return
        for team in (0, 1):
            e = 2.0 * self.agon(team) - 1.0
            up = max(0.0, e - FAT_DEAD) / (1.0 - FAT_DEAD) # 0..1 above 50 %.
            down = max(0.0, -e - FAT_DEAD) / (1.0 - FAT_DEAD) # 0..1 below 50 %.
            d, on = fat[team], set()
            for p in self.team_p[team]:
                if p.state in FAT_OFF_STATES or p.red:
                    continue
                sq = getattr(p, "sq", -1)
                on.add(sq)
                f = d.get(sq, 0.0)
                st = self.pstats(p)
                resist = lerp(FAT_FITNESS_RANGE, norm(st[0])) * lerp(FAT_FORM_RANGE, norm(st[2])) # < 1: fit players tire slower and recover faster.
                spd = math.hypot(p.vx, p.vv) / max(1.0, p.speed) # Fraction of top speed.
                work = clamp(spd / FAT_WORK_REF, 0.0, 2.2) # Only used to slow the recovery (a player who keeps moving rests less).
                if p.role == "GK":
                    work *= FAT_GK_WORK
                if playing: # Fatigue follows the effort of running (standing / walking almost free, long runs surcharged); the agonism bar scales the price: 0 % at 0 %, FAT_ACT_NEUTRAL at 50 %, 100 % at 100 %.
                    rts = self.__dict__.setdefault("_run_t", {})
                    rt = rts.get((team, sq), 0.0)
                    rt = min(FAT_STREAK_T, rt + dt) if spd >= FAT_STREAK_SPEED else max(0.0, rt - FAT_STREAK_DECAY * dt)
                    rts[(team, sq)] = rt
                    effort = self.fat_effort(spd) * (1.0 + FAT_STREAK_GAIN * rt / FAT_STREAK_T)
                    if p.role == "GK":
                        effort *= FAT_GK_WORK
                    act = FAT_ACT_NEUTRAL * (1.0 + e) if e < 0.0 else FAT_ACT_NEUTRAL + (1.0 - FAT_ACT_NEUTRAL) * up ** FAT_ACT_POW
                    f += FAT_RATE_UP * act * effort * resist * mdt
                if down > 0.0:
                    f -= FAT_RATE_DOWN * down * (1.0 - 0.4 * min(work, 1.0)) / resist * mdt
                d[sq] = clamp(f, 0.0, 1.0)
            for sq in list(d): # Bench: always resting.
                if sq not in on:
                    d[sq] = max(0.0, d[sq] - FAT_RATE_DOWN * FAT_BENCH_K * mdt)

    def _fat_report(self, when): # FAT_DEBUG: average outfield fatigue per team (calibration aid).
        if not FAT_DEBUG:
            return
        out = []
        for team in (0, 1):
            v = [self.fat_get(team, getattr(p, "sq", -1)) for p in self.team_p[team] if p.role != "GK" and p.state not in FAT_OFF_STATES]
            out.append("%.1f %% (max %.1f %%)" % (100.0 * sum(v) / max(1, len(v)), 100.0 * max(v, default=0.0)))
        print("[fatigue %s] agon %.0f %% / %.0f %%: team0 %s, team1 %s" % (when, 100 * self.agon(0), 100 * self.agon(1), out[0], out[1]))

    def _fast_fatigue(self, fat, mdt): # Fast simulation: every player on the pitch tires at a steady, personal rate (Fitness / Form resist it); the bench recovers.
        kd = self.__dict__.setdefault("_fast_k", {})
        running = self.mode in ("play", "restart", "outball")
        for team in (0, 1):
            d, on = fat[team], set()
            for p in self.team_p[team]:
                if p.state in FAT_OFF_STATES or p.red:
                    continue
                sq = getattr(p, "sq", -1)
                on.add(sq)
                if not running:
                    continue
                k = kd.get((team, sq))
                if k is None:
                    k = kd[(team, sq)] = random.uniform(FAST_FAT_VAR[0], FAST_FAT_VAR[1])
                st = self.pstats(p)
                resist = lerp(FAT_FITNESS_RANGE, norm(st[0])) * lerp(FAT_FORM_RANGE, norm(st[2]))
                d[sq] = clamp(d.get(sq, 0.0) + FAST_FAT_RATE * k * resist * (FAT_GK_WORK if p.role == "GK" else 1.0) * mdt / 90.0, 0.0, 1.0)
            for sq in list(d): # Bench: always resting.
                if sq not in on:
                    d[sq] = max(0.0, d[sq] - FAT_RATE_DOWN * FAT_BENCH_K * mdt)

    # ---- sweat ----
    def sweat_active(self, p): # Drops start when a player is clearly tired and stay until he is rested again (hysteresis).
        on = self.__dict__.setdefault("_sweat_on", set())
        key, f = (p.team, getattr(p, "sq", -1)), self.fat_of(p)
        if key in on:
            if f < FAT_SWEAT_OFF:
                on.discard(key)
                return False
            return True
        if f >= FAT_SWEAT_ON:
            on.add(key)
            return True
        return False

    def draw_sweat(self, surf, cx, cy): # 3-4 drops sprayed above the head of every tired player; surf is the zoomed world layer, (cx, cy) its field-pixel origin.
        z, t = self.zoom, self.t_all
        w, h = surf.get_size()
        r = max(1, int(round(0.5 * z)))
        for p in self.players:
            if p.state in FAT_OFF_STATES or p.red or not self.sweat_active(p):
                continue
            hx = (p.sx - cx) * z
            hy = (p.sy + Y_OFFSET + 5 - SWEAT_HEAD_H - cy) * z
            if hx < -30 or hy < -30 or hx > w + 30 or hy > h + 30:
                continue
            n = 4 if self.fat_of(p) >= 0.5 else 3
            seed = p.sq * 0.37 + p.team * 0.19
            for i in range(n):
                ph = (t * 1.4 + i / float(n) + seed) % 1.0 # 0 = leaves the head, 1 = gone.
                side = -1.0 if i % 2 == 0 else 1.0
                reach = 0.5 + 0.5 * ((i * 0.618 + seed) % 1.0)
                x = hx + side * reach * SWEAT_SPREAD * ph * z
                y = hy + (-30.0 * ph + 45.0 * ph * ph) * z # Up, then falling.
                al = int(255 * min(1.0, (1.0 - ph) / 0.3))
                d = pygame.Surface((2 * r + 2, 3 * r + 2), pygame.SRCALPHA)
                col = SWEAT_COL + (al,)
                pygame.draw.circle(d, col, (r + 1, 2 * r + 1), r)
                pygame.draw.polygon(d, col, [(r + 1, 0), (1, 2 * r + 1), (2 * r + 1, 2 * r + 1)])
                d.set_at((r, 2 * r), (255, 255, 255, al))
                surf.blit(d, (int(x) - r - 1, int(y) - 3 * r - 1))

    # ---- bars ----
    def agon_bars(self): # [(team, side)] of the visible bars: only the user's team, or both (independent) for a spectator. side 0 = left, 1 = right.
        if self.mode in ("intro", "full") or self.replay:
            return []
        teams = (0, 1) if self.user_team is None else (self.user_team,)
        return [(t, t) for t in teams] # Each team keeps the side it had in the first half (team 0 left, team 1 right), also after the change of ends.

    def agon_ai_target(self, team): # Level an AI-run team wants: None = leave as is (first half), else from the score and the time left.
        if self.half < 2:
            return None
        diff = self.score[1 - team] - self.score[team] # > 0: trailing.
        prog = clamp(self.real_t / max(1.0, self.half_secs), 0.0, 1.0)
        urgency = 0.7 + 0.6 * prog # The closer to the end, the stronger the reaction.
        if diff == 0:
            return clamp(0.5 + 0.10 * prog, 0.0, 1.0) # Level game: push a little more as time runs out.
        return clamp(0.5 + AGON_AI_SWING * clamp(diff, -3, 3) * urgency, 0.10, 0.90)

    def update_agonism(self, dt): # Fatigue for everybody; the team the user does not control decides its own level, gradually.
        self.update_fatigue(dt)
        if self.user_team is None or self.mode in ("intro", "half", "full"):
            return
        team = 1 - self.user_team
        tgt = self.agon_ai_target(team)
        if tgt is None:
            return
        cur = self.agon(team)
        step = AGON_AI_RATE * dt
        self.set_agon(team, cur + clamp(tgt - cur, -step, step))

    def agon_rect(self, side): # Bar rectangle in screen coordinates: as tall as the scoreboard, right outside its left / right edge.
        bw = int(clamp(self.W / 42.0, 10, 20))
        ps = max(1, min(int(self.W // BOARD_W), int(self.bh // BOARD_H))) # Same scale and centring as Scoreboard.draw.
        draw_w, draw_h = BOARD_W * ps, BOARD_H * ps
        off_x, off_y = int((self.W - draw_w) // 2), int((self.bh - draw_h) // 2)
        y0, y1 = off_y + 3, max(off_y + 30, off_y + draw_h - 3)
        if off_x >= bw + 6: # Room beside the scoreboard.
            x = off_x - bw - 3 if side == 0 else off_x + draw_w + 3
        else: # Board fills the width: use the window edge.
            x = 3 if side == 0 else int(self.W) - 3 - bw
        return pygame.Rect(x, y0, bw, y1 - y0)

    def _agon_from_y(self, y): # Mouse y -> level on the dragged bar.
        team, side = self.agon_drag
        r = self.agon_rect(side)
        inner_top, inner_h = r.top + 2, r.height - 4
        self.set_agon(team, 1.0 - (y - inner_top) / float(max(1, inner_h)))

    def agon_mouse_down(self, pos, button): # True when the click was on a bar.
        if button != 1:
            return False
        for team, side in self.agon_bars():
            if self.agon_rect(side).inflate(10, 0).collidepoint(pos):
                self.agon_drag = (team, side)
                self._agon_from_y(pos[1])
                return True
        return False

    def agon_mouse_move(self, pos):
        if self.agon_drag is None:
            return False
        self._agon_from_y(pos[1])
        return True

    def agon_mouse_up(self):
        if self.agon_drag is None:
            return False
        self.agon_drag = None
        return True

    def agon_wheel(self, dy): # Wheel over a bar nudges it.
        if self.mouse_xy is None or not dy:
            return False
        for team, side in self.agon_bars():
            if self.agon_rect(side).inflate(10, 0).collidepoint(self.mouse_xy):
                self.set_agon(team, round((self.agon(team) + AGON_STEP * (1 if dy > 0 else -1)) / AGON_STEP) * AGON_STEP)
                return True
        return False

    def agon_key(self, direction, second=False): # Keyboard / pad: the user's bar; when spectating the left bar, or the right one with second=True.
        bars = self.agon_bars()
        if not bars:
            return False
        team, _side = bars[1 if (second and len(bars) > 1) else 0]
        self.set_agon(team, round((self.agon(team) + AGON_STEP * direction) / AGON_STEP) * AGON_STEP)
        return True

    # ---- drawing ----
    def draw_agonism(self, surf):
        for team, side in self.agon_bars():
            self._draw_agon_bar(surf, self.agon_rect(side), self.agon(team))

    @staticmethod
    def _rrect(surf, col, rect, radius, width=0):
        try:
            pygame.draw.rect(surf, col, rect, width, border_radius=radius)
        except TypeError: # pygame 1.x
            pygame.draw.rect(surf, col, rect, width)

    def _draw_agon_bar(self, surf, r, level): # Rounded, shaded "tube" that grows and changes colour with the level.
        rad = r.w // 2
        track = pygame.Surface(r.size, pygame.SRCALPHA)
        self._rrect(track, (12, 14, 24, 215), track.get_rect(), rad)
        iw, ih = r.w - 4, r.h - 4
        for pct in (20, 40, 60, 80): # Band limits, faint.
            y = 2 + int(round(ih * (1.0 - pct / 100.0)))
            pygame.draw.line(track, (255, 255, 255, 38), (3, y), (r.w - 4, y))
        surf.blit(track, r.topleft)
        fh = int(round(ih * clamp(level, 0.0, 1.0)))
        if fh > 0:
            fh = max(fh, iw)
            base = agon_color(level)
            fill = pygame.Surface((iw, fh), pygame.SRCALPHA)
            for x in range(iw): # Cylinder shading, light from the upper left.
                t = (x + 0.5) / iw
                k = 0.42 + 0.80 * math.sin(math.pi * (0.08 + 0.80 * t))
                col = tuple(min(255, int(c * k)) for c in base)
                pygame.draw.line(fill, col + (255,), (x, 0), (x, fh))
            gloss = pygame.Surface((max(2, iw // 4), fh), pygame.SRCALPHA)
            gloss.fill((255, 255, 255, 70))
            fill.blit(gloss, (max(1, int(iw * 0.22)), 0))
            cap = pygame.Surface((iw, max(3, iw // 2)), pygame.SRCALPHA) # Lighter dome at the top of the fill.
            pygame.draw.ellipse(cap, (255, 255, 255, 60), cap.get_rect())
            fill.blit(cap, (0, 0))
            mask = pygame.Surface((iw, fh), pygame.SRCALPHA)
            self._rrect(mask, (255, 255, 255, 255), mask.get_rect(), iw // 2)
            fill.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
            surf.blit(fill, (r.x + 2, r.y + 2 + ih - fh))
        self._rrect(surf, (176, 182, 206), r, rad, 1)
