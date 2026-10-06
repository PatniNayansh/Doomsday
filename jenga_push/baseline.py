"""Record what the arm's own weight feels like, pushing through empty air.

The arm reports a load number per joint, but a load number on its own means nothing: most
of what it reads is the arm holding up its own weight and the pencil, which changes with
every joint angle. So before pushing real blocks we run the SAME push motion in clear air
beside the tower, touching nothing at all, and write down the load at every step. Later,
subtracting this baseline from a real attempt leaves (roughly) just the force the block
resisted with, which is the number that is actually about Jenga.

Nothing in here moves the arm by itself. The caller hands in a `go` coroutine and every
move goes through it, so whoever owns the connection also owns the motion.

Used by push_random.py; the block at the bottom runs the whole thing offline against a
made-up tower so the geometry can be checked without the robot anywhere near it.
"""
import asyncio
import datetime
import json
import os
import time

# Both of these are import-safe on any laptop: tower.py has no Viam imports at all, and
# push_random.py only pulls in the standard library at module level (its Viam imports live
# inside main()). So reusing plan() here costs nothing and cannot start a connection.
from push_random import plan
from tower import pushable, tip_point

BASELINE_DIRNAME = "baselines"
POINTER_NAME = "latest.json"

# How much clear air to leave beside the tower by default. 50 mm is about two block widths:
# wide enough that a calibration that is a few mm off, or a tower nudged by a hand, still
# cannot be touched, and narrow enough that the arm is in much the same posture as a real
# push, which is the whole point of the baseline.
DEFAULT_SIDE_CLEARANCE_MM = 50.0

# Below this much air we refuse to move at all. One block width of margin is the least that
# could survive a sloppy calibration.
MIN_SIDE_CLEARANCE_MM = 25.0

# A point this far in FRONT of the tower's face is safe whatever its sideways position -
# that is where the arm parks and approaches from on every normal attempt.
FRONT_MARGIN_MM = 20.0


def tower_half_width_mm(g):
    """How far the tower sticks out sideways from the middle of its front face.

    Three blocks lie side by side across the face, so the face is 3 * block_w wide and its
    half-width is 1.5 * block_w. For a standard Jenga block that is 37.5 mm, which happens
    to equal half of block_len - block_len is the tower's DEPTH, not its width, so the two
    numbers only look interchangeable. Rather than bet on which one is right for whatever
    blocks are on the table, take the widest thing we know about the tower (three blocks,
    the face width the calibration actually measured, or block_len) and stay clear of that.
    """
    widths = [3.0 * float(g["block_w"]), float(g["block_len"]),
              float(g.get("face_width_measured") or 0.0)]
    return max(widths) / 2.0


def tower_coords(g, tip):
    """Where a tip point sits in the tower's own frame: (sideways, depth) in mm.

    sideways runs along the front face, 0 in the middle of it. depth runs along the push
    direction, 0 at the front face and positive inside the tower. This is the view that
    makes "is it going to hit the tower?" an easy question to answer.
    """
    dx = tip[0] - g["front_mid"][0]
    dy = tip[1] - g["front_mid"][1]
    return (dx * g["f"][0] + dy * g["f"][1], dx * g["n"][0] + dy * g["n"][1])


def is_clear_of_tower(g, tip, min_side_mm=MIN_SIDE_CLEARANCE_MM,
                      front_margin_mm=FRONT_MARGIN_MM):
    """True if this tip point is safely away from the tower.

    Height is deliberately ignored: the baseline runs at the height of a real block, so
    being clear is entirely a matter of being out to the side (or still in front). The
    pencil points along the push direction, so the whole tool shares the tip's sideways
    position and one check covers all of it.
    """
    side, depth = tower_coords(g, tip)
    if abs(side) - tower_half_width_mm(g) >= min_side_mm:
        return True
    return depth <= -front_margin_mm


def choose_baseline_layer(g, cfg):
    """A layer from the middle of the range real pushes use, or None if there is none.

    The load reading is mostly the arm carrying itself, and that depends on how the arm is
    folded, which depends mostly on how high the tip is. A baseline taken at one height is
    therefore only honest near that height, so take the middle of the allowed range: it is
    the closest single height to every push we will actually make, and the arm is in a
    comfortable mid-reach posture there rather than stretched low or high.

    The allowed range is worked out the same way tower.candidates() does - only layers whose
    blocks point at the arm, never the top full layer, and nothing so low the gripper would
    be near the platform.
    """
    ok = [layer for layer in range(1, int(g["layers_at_cal"]))
          if pushable(g, layer) and (layer - 0.5) * g["layer_h"] >= cfg["min_push_height_mm"]]
    return ok[len(ok) // 2] if ok else None


def _side_tip(g, lateral_mm, layer, depth):
    """Tip point beside the tower: tower.tip_point's maths with a free sideways offset.

    tip_point turns a slot number into a sideways offset with off = (slot - 1) * block_w,
    so handing it slot = 1 + lateral / block_w puts the tip exactly `lateral` mm sideways of
    the middle of the face. Going through tip_point rather than rewriting the formula means
    the baseline can never drift from the real pushes in how depth and height become arm
    coordinates - if one is wrong they are both wrong, which is the failure we can spot.
    """
    return tip_point(g, layer, 1.0 + float(lateral_mm) / g["block_w"], depth)


def _pose_fields(p):
    """Flange pose as a plain dict, the same seven fields common.pose_dict uses.

    The field names are copied rather than importing common.pose_dict because common.py
    pulls in OpenCV and the Viam SDK. Keeping this file importable without either is what
    lets the offline self-test at the bottom run on any laptop.
    """
    if p is None:
        return None
    return {k: getattr(p, k, None) for k in ("x", "y", "z", "o_x", "o_y", "o_z", "theta")}


def _as_load_list(load):
    """The per-joint numbers as a list of floats, or None if this step has nothing usable.

    read_torque() hands back three different shapes: the plain list we want, None when no
    torque command is configured, and a dict when the DoCommand itself failed. Only the
    list can be averaged or subtracted, so the other two are dropped.
    """
    if not isinstance(load, (list, tuple)):
        return None
    try:
        vals = [float(v) for v in load]
    except (TypeError, ValueError):
        return None
    return vals or None


async def _read_joints(arm):
    """Joint angles as a plain list, or an error note instead of an exception.

    One failed read should not throw away a baseline that is otherwise fine, and the arm is
    already in mid-air so there is nothing to protect by stopping.
    """
    try:
        return list((await arm.get_joint_positions()).values)
    except Exception as e:
        return {"error": str(e)}


async def _read_flange(arm):
    """Flange pose as a plain dict, or an error note. Same reasoning as _read_joints."""
    try:
        return _pose_fields(await arm.get_end_position())
    except Exception as e:
        return {"error": str(e)}


def _fmt(p):
    return f"({p[0]:.1f}, {p[1]:.1f}, {p[2]:.1f})"


def _save_baseline(data_dir, stamp, baseline):
    """Write the baseline plus a pointer at the newest one. Returns the file path."""
    folder = os.path.join(data_dir, BASELINE_DIRNAME)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"baseline_{stamp}.json")
    with open(path, "w") as fh:
        json.dump(baseline, fh, indent=2, default=str)
    # latest.json is a POINTER, not a copy. A copy would be a second set of numbers that
    # could quietly disagree with the file it was copied from; a pointer cannot. It also
    # saves later code from globbing and guessing which filename is newest.
    with open(os.path.join(folder, POINTER_NAME), "w") as fh:
        json.dump({"file": os.path.basename(path), "time": baseline.get("time"),
                   "stop_reason": baseline.get("stop_reason"),
                   "steps": len(baseline.get("steps") or [])}, fh, indent=2, default=str)
    return path


async def run_baseline(go, read_torque, arm, g, cfg, theta, data_dir, ask,
                       side_offset_mm=None):
    """Do the push motion in clear air beside the tower and save the per-step loads.

    go(tip_xyz)     async, moves the pencil tip to a point. The ONLY way this function
                    moves anything, so the caller keeps control of speed, poses and stops.
    read_torque()   async, returns the per-joint load list, or None, or a dict on error.
    arm             used for reads only (joint angles, flange pose). Never moved here.
    g, cfg, theta   the calibration geometry, config.json, and the wrist angle in use.
    data_dir        where data/ lives; the baseline lands in data_dir/baselines/.
    ask             async prompt (common.ask). Required: nothing moves until the operator
                    has seen the plan printed and pressed Enter.
    side_offset_mm  override the sideways offset. Negative = the tower's left, as seen from
                    the arm. Default: the tower's half-width plus 50 mm of air.

    Returns the baseline dict (with an extra "path" key), or None if it refused to move.
    On an abort or an error it saves what it has, says so, and re-raises - it deliberately
    does not call arm.stop(), because stopping is the caller's job just like moving is.
    """
    layer = choose_baseline_layer(g, cfg)
    if layer is None:
        print("REFUSING: no layer is both pushable and high enough, so there is no real "
              "push for this baseline to copy. Check layers_at_cal and min_push_height_mm.")
        return None

    half = tower_half_width_mm(g)
    lateral = -(half + DEFAULT_SIDE_CLEARANCE_MM) if side_offset_mm is None \
        else float(side_offset_mm)
    clearance = abs(lateral) - half
    height_z = g["table_z"] + (layer - 0.5) * g["layer_h"]
    above = height_z - g["table_z"]

    # Same depth sequence as a real attempt, taken straight from plan() so the two can
    # never disagree. plan() also gives the standby spot. Its "clear" and "start" points
    # aim at a real block, so we work out our own beside-the-tower versions below.
    p = plan(g, cfg, theta, layer, 1)
    depths = p["depths"]
    standby = p["standby"]
    clear = _side_tip(g, lateral, layer, -cfg["clear_distance_mm"])
    start = _side_tip(g, lateral, layer, -cfg["start_gap_mm"])
    sweep = [_side_tip(g, lateral, layer, d) for d in depths]

    print("Baseline: the same push motion as a real attempt, in open air beside the tower.")
    print(f"  sideways      {lateral:+.1f} mm along the face, from the middle of the face")
    print(f"  tower is      {half:.1f} mm wide either side of that middle")
    print(f"  so there is   {clearance:.1f} mm of air between the pencil and the tower")
    print(f"  height        {above:.1f} mm above the platform (the centre of layer {layer}, "
          "the middle of the pushable range)")
    print(f"  depth sweep   {depths[0]:+.1f} to {depths[-1]:+.1f} mm in "
          f"{cfg['step_mm']} mm steps, {len(depths)} steps, {cfg['hold_s']} s hold each")
    print(f"  path          standby {_fmt(standby)} -> clear {_fmt(clear)} -> "
          f"start {_fmt(start)} -> sweep to {_fmt(sweep[-1])}")
    print("  It must touch NOTHING. No block, no tower, no platform.")

    # Last line of defence before anyone is asked to press Enter: check every single point
    # we intend to visit, not just the offset we computed, in case a caller hands in an
    # override that puts the sweep inside the tower.
    bad = [(name, pt) for name, pt in
           [("standby", standby), ("clear", clear), ("start", start)]
           + [(f"depth {d:+.1f}", pt) for d, pt in zip(depths, sweep)]
           if not is_clear_of_tower(g, pt)]
    if bad:
        print(f"\nREFUSING TO MOVE: {len(bad)} of the planned points are not clear of the "
              f"tower. A baseline has to touch nothing, so this one is not worth the risk.")
        for name, pt in bad[:5]:
            side, depth = tower_coords(g, pt)
            print(f"  {name:14s} {_fmt(pt)}  sideways {side:+.1f} mm "
                  f"({abs(side) - half:+.1f} mm of air), {depth:+.1f} mm past the face")
        print(f"  The sideways offset needs at least {half + MIN_SIDE_CLEARANCE_MM:.1f} mm "
              f"of magnitude; it is {abs(lateral):.1f} mm. Pass a bigger side_offset_mm.")
        return None

    await ask("Hands clear of the whole workspace, e-stop in hand. Enter to start: ")

    stamp = datetime.datetime.now()
    baseline = {
        "kind": "mid_air_baseline",
        "time": stamp.isoformat(timespec="milliseconds"),
        "config": cfg,
        "geometry": g,
        "push_theta": theta,
        "side_offset_mm": lateral,
        "side_clearance_mm": clearance,
        "layer_copied": layer,
        "height_mm_above_platform": above,
        "tip_z_mm": height_z,
        "hold_s": cfg["hold_s"],
        "depths_mm": depths,
        "steps": [],
    }
    stop_reason = "finished"
    try:
        await go(standby)
        await go(clear)
        await go(start)
        await asyncio.sleep(cfg["hold_s"])
        for i, (depth, pt) in enumerate(zip(depths, sweep), 1):
            await go(pt)
            # Hold exactly as long as a real push does: the load reading settles while the
            # arm stops pressing on its own momentum, so a shorter hold reads differently.
            await asyncio.sleep(cfg["hold_s"])
            load = await read_torque()
            baseline["steps"].append({
                "t": time.time(),
                "time": datetime.datetime.now().isoformat(timespec="milliseconds"),
                "depth_mm": depth,
                "tip_mm": list(pt),
                "joints_deg": await _read_joints(arm),
                "flange_pose": await _read_flange(arm),
                "load": load,
            })
            vals = _as_load_list(load)
            if vals is not None:
                shown = " ".join(f"{v:+7.2f}" for v in vals)
            elif load is None:
                shown = "(no reading - is torque_command set in config.json?)"
            else:
                shown = f"(read failed: {load})"
            print(f"  [{i:2d}/{len(depths)}] {depth:+6.1f} mm, clear air   load {shown}")
        # Back out the way we came in, then park, exactly like a real attempt.
        await go(start)
        await go(clear)
        await go(standby)
    except (KeyboardInterrupt, asyncio.CancelledError):
        stop_reason = "aborted_by_user"
        print("\nStopped by you. Keeping the steps recorded so far; the arm is wherever it "
              "was, in mid-air. Jog it clear in the Viam app.")
        raise
    except Exception as e:
        stop_reason = f"error: {e}"
        print(f"\nERROR during the baseline: {e}\nKeeping the steps recorded so far. "
              "The arm was in clear air, but check it before anything else moves.")
        raise
    finally:
        baseline["stop_reason"] = stop_reason
        baseline["end_time"] = datetime.datetime.now().isoformat(timespec="milliseconds")
        path = _save_baseline(data_dir, stamp.isoformat(timespec="seconds").replace(":", "-"),
                              baseline)
        print(f"Baseline saved: {path}  ({len(baseline['steps'])} steps, {stop_reason})")
    baseline["path"] = path
    return baseline


def load_latest_baseline(data_dir):
    """The most recent baseline as a dict, or None if there isn't one yet.

    Reads the latest.json pointer first. Falls back to listing the folder if the pointer is
    missing, unreadable, or names a file someone has moved - the timestamp in the filename
    sorts chronologically, so the last name is the newest. The returned dict carries an
    extra "path" key saying which file it came from.
    """
    folder = os.path.join(data_dir, BASELINE_DIRNAME)
    name = None
    pointer = os.path.join(folder, POINTER_NAME)
    if os.path.exists(pointer):
        try:
            with open(pointer) as fh:
                name = json.load(fh).get("file")
        except (ValueError, OSError):
            name = None
    path = os.path.join(folder, name) if name else None
    if not path or not os.path.exists(path):
        try:
            names = sorted(n for n in os.listdir(folder)
                           if n.startswith("baseline_") and n.endswith(".json"))
        except OSError:
            return None
        if not names:
            return None
        path = os.path.join(folder, names[-1])
    try:
        with open(path) as fh:
            out = json.load(fh)
    except (ValueError, OSError) as e:
        print(f"  (baseline {path} could not be read: {e})")
        return None
    out["path"] = path
    return out


def mean_load_by_depth(baseline):
    """{depth_mm: [mean load per joint]} - what to subtract from a real push, step by step.

    Steps whose reading is missing (None) or an error dict are skipped, because a baseline
    with holes in it is still worth having for the depths that did read. Also accepts a real
    attempt's meta.json steps, which call the same numbers "torque", so the two can be
    lined up and subtracted without reshaping either of them first.
    """
    if not baseline:
        return {}
    rows = {}
    for s in baseline.get("steps") or []:
        depth = s.get("depth_mm")
        vals = _as_load_list(s.get("load", s.get("torque")))
        if depth is None or vals is None:
            continue
        rows.setdefault(float(depth), []).append(vals)
    out = {}
    for depth, group in rows.items():
        # Joint counts should always match, but if a reading came back short, average only
        # the joints every reading actually has rather than inventing numbers.
        n = min(len(v) for v in group)
        out[depth] = [sum(v[i] for v in group) / len(group) for i in range(n)]
    return out


# ---------------------------------------------------------------------------
# Offline self-test. No Viam, no arm, no network: a made-up tower, fake movers, and a
# temporary folder. Its real job is to prove the planned path misses the tower.
# ---------------------------------------------------------------------------

async def _selftest():
    import shutil
    import tempfile
    from tower import build_geometry

    # A tower 300 mm out in +x, its face across y, 10 layers of 15 mm on a 100 mm platform.
    g = build_geometry(left=(300.0, -37.5, 100.0), right=(300.0, 37.5, 100.0),
                       top=(300.0, 0.0, 250.0), layers_at_cal=10,
                       bottom_points_at_arm=True)
    try:
        from tower import load_json
        cfg = load_json("config.json")
    except Exception:
        cfg = {"step_mm": 2.0, "push_depth_mm": 50.0, "start_gap_mm": 8.0, "hold_s": 0.3,
               "clear_distance_mm": 120.0, "standby_distance_mm": 250.0,
               "standby_height_mm": 150.0, "min_push_height_mm": 50.0}
    cfg = dict(cfg)
    cfg["hold_s"] = 0.0          # no point waiting 9 s for sleeps nothing is settling in
    theta = 180.0

    moves, asked = [], []

    async def go(tip):
        moves.append(tuple(tip))

    class FakeArm:
        class _J:
            values = [0.0, -20.0, -30.0, 0.0, 50.0, 0.0]

        class _P:
            x, y, z = 180.0, -87.5, 197.5
            o_x, o_y, o_z, theta = 1.0, 0.0, 0.0, 180.0

        async def get_joint_positions(self):
            return self._J()

        async def get_end_position(self):
            return self._P()

    calls = {"n": 0}

    async def read_torque():
        """Pretend readings, including the two broken shapes the real one can return."""
        calls["n"] += 1
        if calls["n"] == 3:
            return None
        if calls["n"] == 4:
            return {"error": "pretend DoCommand failure"}
        base = [-5.611, -1.719, -2.383, -0.071, -3.696, 0.006]
        return [v + 0.01 * calls["n"] for v in base]

    async def ask(prompt):
        asked.append(prompt)
        return ""

    data_dir = tempfile.mkdtemp(prefix="baseline_selftest_")
    try:
        out = await run_baseline(go, read_torque, FakeArm(), g, cfg, theta, data_dir, ask)
        assert out is not None, "run_baseline refused a path that should have been fine"
        assert asked, "it moved without asking - that is the one thing it must never do"

        print("\n--- what the self-test saw ---")
        print(f"depth sequence   {out['depths_mm']}")
        print(f"side offset      {out['side_offset_mm']:+.1f} mm "
              f"({out['side_clearance_mm']:.1f} mm of air beside the tower)")
        print(f"height           {out['height_mm_above_platform']:.1f} mm above the "
              f"platform, tip z = {out['tip_z_mm']:.1f} mm (layer {out['layer_copied']})")
        print(f"saved to         {out['path']}")

        # Does the path really miss the tower? Measure every point we asked go() for.
        half = tower_half_width_mm(g)
        depth_span = float(g["block_len"])
        z_lo, z_hi = g["table_z"], g["table_z"] + 10 * g["layer_h"]
        worst, inside, in_front = None, [], 0
        for pt in moves:
            side, depth = tower_coords(g, pt)
            air = abs(side) - half
            if depth <= -FRONT_MARGIN_MM:
                # Well in front of the face, like the standby and clear spots. Being lined
                # up with the tower there is normal, so it says nothing about clearance.
                in_front += 1
            elif worst is None or air < worst[0]:
                worst = (air, pt, side, depth)
            if air < 0 and -1e-9 <= depth <= depth_span + 1e-9 and z_lo <= pt[2] <= z_hi:
                inside.append(pt)
        print(f"{len(moves)} moves commanded. {in_front} are well in front of the face "
              "(approach and park); of the rest, the closest to the tower leaves "
              f"{worst[0]:.1f} mm of air beside it "
              f"(sideways {worst[2]:+.1f} mm, {worst[3]:+.1f} mm past the face)")
        print(f"points inside the tower's footprint: {len(inside)}")
        assert not inside, f"planned path enters the tower at {inside[:3]}"
        assert worst[0] >= MIN_SIDE_CLEARANCE_MM, "not enough air beside the tower"

        # The fat part of the tool is even further off: the pencil tip leads the flange by
        # pencil_tip_offset_mm, so at the deepest step the flange is still in front of the
        # face as long as the pencil is longer than the push is deep.
        lead = float(cfg.get("pencil_tip_offset_mm") or 120.0)
        print(f"at the deepest step the flange is still "
              f"{lead - cfg['push_depth_mm']:.1f} mm in FRONT of the face plane")

        latest = load_latest_baseline(data_dir)
        assert latest and latest["time"] == out["time"], "latest.json pointer is wrong"
        means = mean_load_by_depth(out)
        skipped = len(out["steps"]) - len(means)
        print(f"latest.json points at {os.path.basename(latest['path'])}")
        print(f"mean_load_by_depth: {len(means)} depths, {skipped} step(s) skipped "
              "(the None and the error dict)")
        first = sorted(means)[0]
        print(f"  e.g. {first:+.1f} mm -> "
              + " ".join(f"{v:+.3f}" for v in means[first]))

        # And it must refuse a silly override instead of driving into the tower.
        print("\n--- refusal check: side_offset_mm = 10 (inside the tower) ---")
        before = len(moves)
        refused = await run_baseline(go, read_torque, FakeArm(), g, cfg, theta, data_dir,
                                     ask, side_offset_mm=10.0)
        assert refused is None and len(moves) == before, "it moved on a bad offset"
        print("refused, and commanded no extra moves. Good.")
        print("\nSelf-test passed, entirely offline.")
    finally:
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(_selftest())
