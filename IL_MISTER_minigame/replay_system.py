import math
import os
import struct

from game_utils import clamp
from geometry import (
    BALL_Y_MIN, FIELD_X0, MAX_Y, ORIG_FW, ORIG_SCROLL_MAX_X, ORIG_SCROLL_MAX_Y, ORIG_WIN_H, ORIG_WIN_W, w2s,
    Y_OFFSET,
)
from graphics_system import GOAL_Y0, GOAL_Y1
from i18n import tr
from sprite_data import ANIM_HZ, BALL_ROT, DIVE_SHADOW_PREV


REPLAY_MIN_FRAMES, REPLAY_MAX_FRAMES, REPLAY_FRAME_STEP = 20, 199, 10 # Replay length slider (OPTIONS) in TORE frames; 199 is the hard cap of the original player.
REPLAY_CHOICES = tuple(range(REPLAY_MIN_FRAMES, REPLAY_MAX_FRAMES, REPLAY_FRAME_STEP)) + (REPLAY_MAX_FRAMES,) # Slider positions: 20, 30 ... 190, 199.
REPLAY_DEFAULT_FRAMES = 100 # Default replay length in frames.
REPLAY_MAX_SECS = 22 # Capacity of the recording buffer: enough for 199 frames even at ~9 fps.
REPLAY_AFTER_GOAL_SECS = 1.0 # Without "include celebration" the replay ends at most this long after the goal.
TORE_SIG = b"BM-Ed1.3-WK\0" # TORE file signature; keep unchanged unless intentionally changing format compatibility.
TORE_N_REC = 27 # TORE record layout constant; change only with matching encoder and decoder updates.
TORE_FPS = int(round(ANIM_HZ)) # Replay frame rate = animation tick: each exported frame advances one phase, as in the original.
TORE_SAVE_MISS = True # With every goal replay also save the "missed goal" twin (same number, extension .V; the goal one is .T).
TORE_EV_GOAL, TORE_EV_MISSED = 0, 3 # Sound slots of the TORE header: 0 = snd.goal, 1 = snd.whistle, 2 = snd.disapproval, 3 = snd.missed (value = frame number).
MISS_MARGIN = 5 # Rows between the goal opening and the ball when the shot is moved wide of the post.
MISS_FRICTION = 0.88 # Per-frame slow-down of the ball once it has gone past the goal line outside the posts.
BALL_GRAVITY = 0.9 # Fall acceleration (px per frame squared at 20 fps) of the ball when it is settled onto the ground.
BALL_BOUNCE = 0.5 # Share of the vertical speed kept at each bounce.
BALL_REST_V = 1.0 # Below this vertical speed (px per frame) the ball stops bouncing and rests on the ground.
BALL_FROZEN_FRAMES = 4 # A ball that does not move or change height for this many frames while in the air counts as stuck.
TORE_CAM_DEAD = (4, 3) # Camera dead zone (x, y) in game pixels: the camera starts moving only when the target is farther than this.
TORE_CAM_STEP = (6, 3) # Maximum camera move per frame (x, y) in game pixels; normally it moves 1 pixel at a time.
TORE_CAM_GAIN = 0.5 # Share of the excess distance (beyond the dead zone) covered per frame; the move is never below 1 pixel.
TORE_LEAD_SECS = 1.0 # Seconds of context retained before a replay event.
TORE_MAX_FRAMES = REPLAY_MAX_FRAMES # Maximum number of frames accepted in one TORE record (original player limit).
TORE_RANK = {"S": 0, "B": 1, "P": 2, "L": 3, "R": 3} # Sprite-class ordering used to serialize overlapping replay records.
TORE_GOAL_Y = 28 # Goal-line coordinate encoded into normalized TORE frames.
DE_MAP = {"[": "\u00c4", "\\": "\u00d6", "]": "\u00dc", "{": "\u00e4", "|": "\u00f6", "}": "\u00fc"} # Character substitutions for German text in TORE files.
DE_TABLE = {ord(k): v for k, v in DE_MAP.items()} # Precomputed Unicode translation table for the German TORE mapping.
DE_INV = {v: k for k, v in DE_MAP.items()} # Reverse translation table used when writing German TORE text.


def replay_frames_to_secs(frames, fps=None): # Game seconds covered by a replay of the given number of TORE frames.
    return frames / float(max(5, int(fps or TORE_FPS)))


def tore_cls(sid): # Map a sprite ID to its TORE replay record class.
    if 145 <= sid <= 147:
        return "S"
    if 142 <= sid <= 144:
        return "B"
    if sid == 1000:
        return "L"
    if sid == 1024:
        return "R"
    return "P"


def tore_normalize(snap): # Normalize a game snapshot into the coordinate and record format used by TORE.
    pl, rf, bl = snap[:3]

    def px(x): # Clamp and convert a screen x-coordinate into a TORE replay coordinate.
        return int(round(clamp(x - FIELD_X0, 6, ORIG_FW - 6)))

    def py(y): # Clamp and convert a screen y-coordinate into a TORE replay coordinate.
        return int(round(clamp(y, 0, MAX_Y)))
    recs = [[px(sx), py(sy), sid] for sx, sy, sid, _vis in pl]
    recs.append([px(rf[0]), py(rf[1]), rf[2]])
    bpx, bgy, bz, bsid = bl # Keep the renderer-compatible four-value ball record.
    bx = int(round(clamp(bpx - FIELD_X0, 2, ORIG_FW - 2)))
    by = py(bgy)
    z = max(0.0, bz)
    recs.append([bx, by + 4, 145])
    recs.append([bx, int(round(by + 3 - z)), bsid])
    recs.append([bx, TORE_GOAL_Y, 1000])
    recs.append([bx, TORE_GOAL_Y, 1024])
    return recs, (bx, by, z)


def tore_order(recs): # Sort replay records in the order required by the TORE renderer.
    sh = next((r for r in recs if tore_cls(r[2]) == "S"), None)

    def key(i): # Build the sort key for one normalized TORE record.
        x, y, sid = recs[i]
        c = tore_cls(sid)
        k = y
        if c == "S":
            k = y - 4
        elif c == "B":
            k = (sh[1] - 4) if sh else y
        return (k, TORE_RANK[c], i)
    return sorted(range(len(recs)), key=key)


def tore_pack(frames, events=None, author=""): # Encode replay frames and event metadata into TORE bytes.
    n = len(frames)
    if not 1 <= n <= TORE_MAX_FRAMES:
        raise ValueError(tr("err.frames_invalid", n=n))
    ev = list(events or [None] * 4)[:4] + [None] * 4
    out = bytearray(TORE_SIG + bytes(255 if e is None else max(0, min(254, int(e))) for e in ev[:4]) + bytes([n - 1]))
    for scx, scy, recs in frames:
        if len(recs) != TORE_N_REC:
            raise ValueError(tr("err.need_records", n=TORE_N_REC))
        w = [(int(scx) & 255) | ((int(scy) & 255) << 8)]
        for x, y, sid in recs:
            ymin = BALL_Y_MIN if 142 <= sid <= 144 else 0
            w += [max(0, min(65535, int(x))), max(ymin, min(65535, int(y))) & 0xFFFF, int(sid)]
        out += struct.pack("<82H", *w)
    a = "".join(DE_INV.get(ch, ch) for ch in author).encode("cp437", "replace")[:250]
    out += bytes([len(a) + 1]) + a + b"\0"
    return bytes(out)


def tore_find_shot_frame(snaps, idx, norm, goal_frame): # Find the last actual shot contact before the ball reaches the goal line.
    shot_events = []
    release_events = []

    # If recording begins after the contact, the first available frame is already
    # the earliest possible point at which the miss correction can begin.
    if goal_frame >= 0 and idx:
        first_snap = snaps[idx[0]]
        if len(first_snap) > 5 and bool(first_snap[5]):
            shot_events.append(0)

    for k in range(1, goal_frame + 1):
        previous_snap = snaps[idx[k - 1]]
        current_snap = snaps[idx[k]]

        # try_strike() sets shot_team and resets ball.age at the actual foot-to-ball contact.
        # This is more reliable than ball coordinates: while dribbling, the ball follows
        # the player at a small offset and can appear to move before the shot.
        if len(current_snap) > 5 and bool(current_snap[5]):
            was_shot = len(previous_snap) > 5 and bool(previous_snap[5])
            age_reset = False
            if was_shot and len(previous_snap) > 6 and len(current_snap) > 6:
                try:
                    age_reset = float(current_snap[6]) + 0.01 < float(previous_snap[6])
                except (TypeError, ValueError):
                    age_reset = False
            if not was_shot or age_reset:
                shot_events.append(k)

        # Fallback for goals not tagged as shots (e.g. unusual carried/deflected goals).
        if len(previous_snap) > 4 and len(current_snap) > 4:
            if not bool(previous_snap[4]) and bool(current_snap[4]): # Owned -> free.
                release_events.append(k)

    if shot_events:
        return shot_events[-1] # Use the most recent actual shot contact toward goal.

    if release_events:
        release = release_events[-1] # Never use an earlier loose-ball episode if possession was regained.
        for k in range(release, goal_frame + 1):
            bx, by, z = norm[k][1]
            pbx, pby, pz = norm[k - 1][1] if k > 0 else (bx, by, z)
            if math.hypot(bx - pbx, by - pby) >= 0.5 or abs(z - pz) >= 0.5:
                return k
        return release

    # Last-resort fallback when this snapshot predates the shot/ownership metadata.
    for k in range(goal_frame, 0, -1):
        bx, by, z = norm[k][1]
        pbx, pby, pz = norm[k - 1][1]
        if math.hypot(bx - pbx, by - pby) >= 0.5 or abs(z - pz) >= 0.5:
            return k
    return goal_frame


def tore_make_miss(norm, c, shot_i): # Turn a goal into a miss, starting the lateral correction only after the ball is struck.
    n = len(norm)
    bx_c, by_c, _z = norm[c][1]
    y_t = clamp((GOAL_Y0 - MISS_MARGIN) if by_c < (GOAL_Y0 + GOAL_Y1) / 2.0 else (GOAL_Y1 + MISS_MARGIN), 0, MAX_Y)
    shot_i = max(0, min(c, int(shot_i)))
    pos = [[float(bx), float(by)] for _recs, (bx, by, _z) in norm]

    if shot_i < c:
        correction = y_t - by_c
        duration = float(c - shot_i)
        for k in range(shot_i + 1, c + 1): # Spread the miss over exactly the frames available after contact.
            bx, by, _z = norm[k][1]
            pos[k] = [float(bx), by + correction * ((k - shot_i) / duration)]
    else:
        pos[c][1] = float(y_t) # No flight frames remain: keep every earlier frame untouched.

    out = 1.0 if bx_c >= ORIG_FW / 2.0 else -1.0 # Towards the goal line the ball was heading to.
    px, py = pos[c]
    vx, vy = (px - pos[c - 1][0], py - pos[c - 1][1]) if c > 0 else (0.0, 0.0)
    vx = out * max(abs(vx) if vx * out > 0 else 0.0, 1.5)
    for k in range(c + 1, n):
        px, py = px + vx, py + vy
        vx, vy = vx * MISS_FRICTION, vy * MISS_FRICTION
        pos[k] = [clamp(px, 2, ORIG_FW - 2), clamp(py, 0, MAX_Y)]

    for k, (recs, (_bx, _by, z)) in enumerate(norm):
        bx, by = int(round(pos[k][0])), int(round(pos[k][1]))
        recs[-4][0], recs[-4][1] = bx, by + 4 # Ball shadow.
        recs[-3][0], recs[-3][1] = bx, int(round(by + 3 - z)) # Ball.
        recs[-2][0] = recs[-1][0] = bx # Goal records follow the ball x, as in the editor.
        norm[k] = (recs, (bx, by, z))
    return norm


def tore_settle_ball(norm, fps): # Ball frozen in the air (clipped at the replay edge, or held still above the ground): let it fall, bounce and stop.
    n = len(norm)
    g = BALL_GRAVITY * (20.0 / fps) ** 2

    def at_edge(bx, by):
        return bx <= 2 or bx >= ORIG_FW - 2 or by <= 0 or by >= MAX_Y

    def frozen(i):
        bx, by, z = norm[i][1]
        pbx, pby, pz = norm[i - 1][1]
        return z > 0.5 and math.hypot(bx - pbx, by - pby) < 0.5 and (abs(z - pz) < 0.3 or at_edge(bx, by))
    i = 1
    while i < n:
        if not frozen(i):
            i += 1
            continue
        j = i
        while j + 1 < n and frozen(j + 1):
            j += 1
        if j - i + 1 >= BALL_FROZEN_FRAMES and (j == n - 1 or at_edge(*norm[i][1][:2])): # Only runs that end the replay or sit on the clipped edge: a ball briefly held in the air mid-play is left alone.
            z, vz = norm[i][1][2], min(0.0, norm[i][1][2] - norm[i - 1][1][2])
            for k in range(i, j + 1):
                vz -= g
                z += vz
                if z <= 0.0:
                    z, vz = 0.0, -vz * BALL_BOUNCE
                    if vz < BALL_REST_V:
                        vz = 0.0
                recs, (bx, by, _z) = norm[k]
                recs[-3][1] = int(round(by + 3 - z)) # The ball sprite follows z; the shadow stays on the ground.
                norm[k] = (recs, (bx, by, z))
        i = j + 1
    return norm


def tore_build(snaps, author="", fps_src=60, fps=None, goal_i=None, miss=False): # Build TORE replay frames from captured snapshots; goal_i = index of the goal moment in snaps, miss = missed-goal variant.
    fps = max(5, int(fps or TORE_FPS))
    step = fps_src / float(fps)
    n = len(snaps)
    idx = sorted(set(int(round((n - 1) - k * step)) for k in range(int((n - 1) / step) + 1)))
    idx = [i for i in idx if 0 <= i < n]
    norm = [tore_normalize(snaps[i]) for i in idx]
    balls = [b for _recs, b in norm]
    first = 0
    for k in range(1, len(balls)):
        if math.hypot(balls[k][0] - balls[k - 1][0], balls[k][1] - balls[k - 1][1]) >= 1.5 or abs(balls[k][2] - balls[k - 1][2]) >= 1.0:
            first = k
            break
    start = max(0, first - int(round(TORE_LEAD_SECS * fps)))
    start = max(start, len(idx) - TORE_MAX_FRAMES)
    events = [None] * 4
    if goal_i is not None and norm:
        gp = next((p for p, i in enumerate(idx) if i >= goal_i), len(idx) - 1)
        shot = tore_find_shot_frame(snaps, idx, norm, gp) if miss else None
        c = max(0, min(len(norm) - 1, gp - start))
        events[TORE_EV_MISSED if miss else TORE_EV_GOAL] = c # Sound tag on the frame where the ball reaches the goal line.
        norm = norm[start:]
        if miss:
            shot_i = max(0, min(c, shot - start))
            norm = tore_make_miss(norm, c, shot_i)
    else:
        norm = norm[start:]
    norm = tore_settle_ball(norm, fps)
    frames, cam, spin = [], None, 0
    prev_ball = None
    for k, (recs, (bx, by, z)) in enumerate(norm):
        moving = prev_ball is not None and (math.hypot(bx - prev_ball[0], by - prev_ball[1]) >= 0.5 or z > 0.5)
        prev_ball = (bx, by)
        if moving:
            spin += 1
        recs[-3][2] = BALL_ROT[spin % len(BALL_ROT)] if moving or spin else recs[-3][2]
        ty = by + Y_OFFSET + 4 - z * 0.4
        tgt = (clamp(bx - ORIG_WIN_W / 2.0, 0, ORIG_SCROLL_MAX_X), clamp(ty - ORIG_WIN_H / 2.0, 0, ORIG_SCROLL_MAX_Y))
        if cam is None:
            cam = [int(round(tgt[0])), int(round(tgt[1]))]
        else:
            scroll_max = (ORIG_SCROLL_MAX_X, ORIG_SCROLL_MAX_Y)
            for a in (0, 1):
                d = tgt[a] - cam[a]
                at_scroll_edge = tgt[a] <= TORE_CAM_DEAD[a] or tgt[a] >= scroll_max[a] - TORE_CAM_DEAD[a]
                dead = 0 if at_scroll_edge else TORE_CAM_DEAD[a]
                if abs(d) > dead:
                    excess = abs(d) if at_scroll_edge else abs(d) - dead
                    mv = max(1, min(TORE_CAM_STEP[a], int(round(excess * TORE_CAM_GAIN)))) # Near a scroll limit, remove the dead zone so the camera can reach the exact target.
                    cam[a] += mv if d > 0 else -mv
                    cam[a] = int(clamp(cam[a], 0, scroll_max[a]))
        frames.append((cam[0], cam[1], [recs[j] for j in tore_order(recs)]))
    return tore_pack(frames, events, author)


def tore_next_path(folder, ext="V"): # Choose the next available filename for a replay file.
    os.makedirs(folder, exist_ok=True)
    used = set()
    for fn in os.listdir(folder):
        stem, e = os.path.splitext(fn)
        if e[1:].upper() == ext and stem.isdigit():
            used.add(int(stem))
    n = 1
    while n in used:
        n += 1
    return os.path.join(folder, "%d.%s" % (n, ext))


def tore_next_pair(folder): # Next free number shared by the goal (.T) and missed-goal (.V) files.
    os.makedirs(folder, exist_ok=True)
    used = set()
    for fn in os.listdir(folder):
        stem, e = os.path.splitext(fn)
        if e[1:].upper() in ("T", "V") and stem.isdigit():
            used.add(int(stem))
    n = 1
    while n in used:
        n += 1
    return os.path.join(folder, "%d.T" % n), os.path.join(folder, "%d.V" % n)


class ReplayMixin: # TORE replay capture, serialization, playback, and saving.

    def start_replay(self, end_tick=None, secs=None, goal_tick=None): # Start replay capture for the specified number of seconds.
        frames = list(self.rec)
        if end_tick is not None:
            frames = [f for f in frames if f[0] <= end_tick]
        fps = max(5, int(getattr(self.args, "tore_fps", None) or TORE_FPS))
        n = int(min(secs or replay_frames_to_secs(self.replay_frames, fps), REPLAY_MAX_FRAMES / float(fps)) * 60) # Never longer than the 199-frame original maximum.
        frames = frames[-n:]
        if len(frames) < 30:
            self.say(tr("msg.replay_short"), (255, 200, 120), 2.5)
            return False
        self.replay = dict(frames=frames, i=0)
        self.cam[0], self.cam[1] = frames[0][2]
        if self.replay_auto:
            self.save_tore(frames, goal_tick)
        return True

    def save_tore(self, frames, goal_tick=None): # Save the replay: goal -> N.T (+ N.V, the missed-goal twin cut 1 s after the goal); no goal -> N.V.
        try:
            fps = getattr(self.args, "tore_fps", None)
            snaps = [f[1] for f in frames]
            goal_i = next((i for i, f in enumerate(frames) if f[0] >= goal_tick), None) if goal_tick is not None else None
            if goal_i is None:
                paths = [tore_next_path(self.tore_dir)]
                datas = [tore_build(snaps, self.last_scorer, fps=fps)]
            else:
                p_t, p_v = tore_next_pair(self.tore_dir)
                paths, datas = [p_t], [tore_build(snaps, self.last_scorer, fps=fps, goal_i=goal_i)]
                if TORE_SAVE_MISS:
                    cut = goal_tick + int(round(REPLAY_AFTER_GOAL_SECS * 60)) # The missed version never carries the celebration.
                    miss = [f[1] for f in frames if f[0] <= cut]
                    if len(miss) > goal_i:
                        paths.append(p_v)
                        datas.append(tore_build(miss, self.last_scorer, fps=fps, goal_i=goal_i, miss=True))
            for path, data in zip(paths, datas):
                with open(path, "wb") as fh:
                    fh.write(data)
            self.say(tr("msg.replay_saved", path=" + ".join(paths)), (150, 230, 160), 4)
            return paths[0]
        except (OSError, ValueError) as ex:
            self.say(tr("msg.save_failed", reason=ex), (255, 150, 120), 4)
            return None

    def replay_step(self): # Advance replay capture or playback by one simulation step.
        r = self.replay
        r["i"] += 1
        if r["i"] >= len(r["frames"]):
            self.stop_replay()
        else:
            self.cam[0], self.cam[1] = r["frames"][r["i"]][2]

    def stop_replay(self): # Stop replay activity and finalize any pending recording.
        self.replay = None
        self.update_cam(0.0, True)

    def snapshot(self): # Capture a replay snapshot of players, referee, ball, and camera.
        b = self.ball
        bpx, bgy = w2s(b.wx, b.wv)
        if b.owner is not None and b.owner.role != "GK":
            bgy += 1.0
        r = self.ref
        return (tuple((p.sx, p.sy - p.lift, p.sid, p.state != "out") for p in self.players),
                (r.sx, r.sy, r.sid, r.card),
                (bpx, bgy, b.z, BALL_ROT[int(b.spin / 3.0) % len(BALL_ROT)]),
                tuple(f.screen() for f in self.flags),
                b.owner is None, b.shot_team is not None, b.age, # Keep shot/ownership metadata outside the renderer's four-value ball record.
                tuple((i, p.sy, p is b.owner) for i, p in enumerate(self.players) if p.state != "out" and p.sid in DIVE_SHADOW_PREV)) # [7] Render-only: (player index, ground sy, holds the ball) of airborne/fallen sprites that need the shadow; ignored by the TORE writer.
