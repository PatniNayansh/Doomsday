"""Push random Jenga blocks, one at a time, and save every attempt.

The robot pushes; a person pulls the block out the back and puts it on top.

Usage:
  python push_random.py --dry-run          # print planned poses, no arm motion
  python push_random.py --aim-test 10      # stop 3 mm short of 10 blocks, check aim
  python push_random.py --block 5,1        # push one specific block (layer 5, middle)
  python push_random.py                    # main loop: random blocks until you quit
"""
import argparse
import asyncio
import csv
import datetime
import json
import math
import os
import random
import sys
import time

CFG_KEYS_NEEDED = ("arm_name", "overview_camera")


def plan(g, cfg, theta, layer, slot):
    """All poses for one attempt (tip positions), so dry-run can print them."""
    from tower import standby_point, tip_point
    depths = []
    d = -cfg["start_gap_mm"]
    while d < cfg["push_depth_mm"] - 1e-6:
        d = min(d + cfg["step_mm"], cfg["push_depth_mm"])
        depths.append(round(d, 2))
    return {
        "standby": standby_point(g, cfg["standby_distance_mm"], cfg["standby_height_mm"]),
        "clear": tip_point(g, layer, slot, -cfg["clear_distance_mm"]),
        "start": tip_point(g, layer, slot, -cfg["start_gap_mm"]),
        "depths": depths,
    }


SLOT_NAME = {0: "left", 1: "middle", 2: "right"}
LABEL_KEYS = {"s": "slid", "t": "stuck", "m": "tower_moved", "f": "fell", "x": "bad_attempt"}
CSV_FIELDS = ["attempt", "time", "tower_id", "split", "layer", "slot", "slot_name",
              "max_depth_mm", "stop_reason", "max_marker_px", "proposed_label", "label",
              "block_removed", "folder", "note"]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--aim-test", type=int, default=0)
    ap.add_argument("--block", type=str, default=None, help="layer,slot e.g. 5,1")
    ap.add_argument("--count", type=int, default=0, help="stop after N attempts (0 = no limit)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--baseline", action="store_true",
                    help="free-air torque reference beside the tower, then exit")
    ap.add_argument("--no-video", action="store_true", help="skip the per-attempt video")
    args = ap.parse_args()

    from tower import HERE, TowerState, candidates, load_json
    from tower import tip_point as tip_point_dry
    cfg = load_json("config.json")
    try:
        cal = load_json("calibration.json")
    except FileNotFoundError:
        sys.exit("No calibration.json. Run: python calibrate.py")
    # The pencil length is baked into every target position, so a calibration taken
    # with a different pencil is worse than useless - it aims the tip somewhere else.
    cal_offset = cal.get("pencil_tip_offset_mm")
    if cal_offset is None:
        sys.exit("calibration.json has no pencil_tip_offset_mm, so it predates the pencil "
                 "change. Rerun: python calibrate.py")
    if abs(float(cal_offset) - float(cfg["pencil_tip_offset_mm"])) > 1e-6:
        sys.exit(f"Pencil length disagrees: calibration.json says {cal_offset} mm, "
                 f"config.json says {cfg['pencil_tip_offset_mm']} mm. "
                 "Whichever is right, the calibration no longer matches the tool. "
                 "Rerun: python calibrate.py")
    g, theta = cal["geometry"], cal["push_theta"]
    data_dir = os.path.join(HERE, cfg["data_dir"])
    state = TowerState(os.path.join(data_dir, "state.json"), g["layers_at_cal"])
    seed = args.seed if args.seed is not None else int(time.time())
    rng = random.Random(seed)

    def choose():
        if args.block:
            l, s = (int(v) for v in args.block.split(","))
            return l, s
        c = candidates(g, state, cfg["min_push_height_mm"])
        return rng.choice(c) if c else None

    if args.dry_run:
        allowed = candidates(g, state, cfg["min_push_height_mm"])
        print(f"Tower {state.d['tower_id']} ({state.split(cfg['test_every_nth_tower'])}), "
              f"{state.full_layers} full layers, "
              f"pencil offset {cfg['pencil_tip_offset_mm']} mm")
        print(f"Allowed blocks right now: {len(allowed)}")
        for layer, slot in allowed:
            h = (layer - 0.5) * g["layer_h"]
            print(f"    layer {layer:2d}  {SLOT_NAME[slot]:6s}  "
                  f"{h:5.1f} mm above the platform")
        if not allowed:
            print("  (none - every layer is either too low, the top full layer, "
                  "or would leave a layer on one side block)")
        b = choose()
        if b is None:
            print("Nothing to plan. Rebuild the tower.")
            return
        print(f"Chosen: layer {b[0]}, {SLOT_NAME[b[1]]}")
        p = plan(g, cfg, theta, *b)
        # The arm reports its FLANGE, which sits pencil_tip_offset_mm nearer the base
        # than the tip. If that lands too near the base the arm has to fold onto
        # itself and IK fails with a self-collision, so show it before anything moves.
        off, nvec = cfg["pencil_tip_offset_mm"], g["n"]

        def reach(tip):
            return math.hypot(tip[0] - off * nvec[0], tip[1] - off * nvec[1])

        print(f"  tower face is {math.hypot(*g['front_mid']):.0f} mm from the arm base")
        for k in ("standby", "clear", "start"):
            print(f"  {k:8s} tip = ({p[k][0]:7.1f}, {p[k][1]:6.1f}, {p[k][2]:6.1f})  "
                  f"flange reach {reach(p[k]):6.1f} mm")
        deepest = tip_point_dry(g, b[0], b[1], cfg["push_depth_mm"])
        print(f"  {'deepest':8s} tip = ({deepest[0]:7.1f}, {deepest[1]:6.1f}, "
              f"{deepest[2]:6.1f})  flange reach {reach(deepest):6.1f} mm")
        worst = min(reach(p[k]) for k in ("standby", "clear", "start"))
        if worst < 150:
            print(f"  WARNING: smallest flange reach is {worst:.0f} mm. Under about "
                  "150 mm the arm folds onto itself and IK will fail with a "
                  "self-collision. Reduce standby_distance_mm / clear_distance_mm.")
        print(f"  push steps (mm past face): {p['depths']}")
        return

    import storage
    from viam.components.arm import Arm
    from viam.components.gripper import Gripper
    from recorder import AttemptRecorder
    from common import (MarkerWatch, ask, close_machines, connect_machines, get_cameras,
                        grab, pose_dict, pose_for_tip, save_frames)
    from tower import tip_point

    L = cfg["pencil_tip_offset_mm"]
    n = g["n"]

    def pose(tip):
        return pose_for_tip(tip, n, theta, L)

    rec_names = [cfg["overview_camera"]] + [c for c in cfg["record_cameras"]
                                            if c != cfg["overview_camera"]]
    robots = await connect_machines(cfg, rec_names)
    arm = Arm.from_robot(robots["arm"], cfg["arm_name"])
    cams = get_cameras(robots, cfg, rec_names)
    overview = cams[cfg["overview_camera"]]
    marker = MarkerWatch(cfg["marker_id"])

    async def go(tip, retries=1):
        """Straight-line move of the pencil tip, retried once on a transient cancel.

        Viam answers 'context canceled' when something else takes the arm part way
        through a move - most often the arm's TEST panel left open in the Viam app.
        Moving to an absolute pose is idempotent, so one retry is safe and beats
        losing a whole attempt to a stray click.
        """
        for attempt in range(retries + 1):
            try:
                await arm.move_to_position(pose(tip))
                return
            except Exception as e:
                if attempt < retries and "context canceled" in str(e).lower():
                    print("  (the move was cancelled by something else touching the arm "
                          "- retrying once)")
                    await asyncio.sleep(0.5)
                    continue
                raise

    async def preflight():
        """Refuse to start if the arm is in no state to be driven."""
        problems = []
        try:
            if await arm.get_manual_mode():
                problems.append("the arm is in MANUAL mode and will cancel motion "
                                "commands. Run: python manual_mode.py off")
        except Exception as e:
            print(f"  (could not read manual mode: {str(e)[:70]})")
        try:
            err = [float(v) for v in
                   dict(await arm.do_command({"get_error": True})).get("error info", [])]
            if any(err):
                problems.append(f"the arm is in an error state (code {err[0]:.0f}). Check "
                                "the tower and the pencil, then clear it deliberately - "
                                "this script will not clear it for you.")
        except Exception as e:
            print(f"  (could not read the error state: {str(e)[:70]})")
        for pr in problems:
            print("  PROBLEM:", pr)
        if problems:
            raise SystemExit("Not starting.")

    async def read_torque():
        """Per-joint load values as a plain list, or None if not configured.

        The xArm module answers {"load": [one value per joint]}; we store just the
        list so meta.json rows line up with joints_deg. Verified on the real arm:
        six values, e.g. [-5.611, -1.719, -2.383, -0.071, -3.696, 0.006].
        """
        if not cfg.get("torque_command"):
            return None
        try:
            reply = dict(await arm.do_command(cfg["torque_command"]))
        except Exception as e:
            return {"error": str(e)}
        load = reply.get("load")
        return list(load) if isinstance(load, (list, tuple)) else reply

    try:
        await preflight()
        print(f"Tower {state.d['tower_id']} ({state.split(cfg['test_every_nth_tower'])}), "
              f"seed {seed}")
        if cfg.get("gripper_name"):
            gr = Gripper.from_robot(robots["arm"], cfg["gripper_name"])
            a = await ask("Pencil: Enter = close gripper on it now, 's' = already held: ")
            if a.lower() != "s":
                await gr.open()
                await ask("  Put the pencil between the fingers, then press Enter (hands clear!): ")
                await gr.grab()

        p0 = plan(g, cfg, theta, 1, 1)
        await ask("Arm will move to the standby spot in front of the tower. "
                  "Hands out, e-stop ready. Enter: ")
        await go(p0["standby"])

        # ---------------- free-air torque baseline ----------------
        if args.baseline:
            import baseline
            await baseline.run_baseline(go, read_torque, arm, g, cfg, theta,
                                        data_dir, ask)
            await go(p0["standby"])
            return

        # ---------------- aim test ----------------
        if args.aim_test:
            path = os.path.join(data_dir, "aim_test.csv")
            os.makedirs(data_dir, exist_ok=True)
            new = not os.path.exists(path)
            with open(path, "a", newline="") as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(["time", "layer", "slot", "note"])
                for i in range(args.aim_test):
                    b = choose()
                    p = plan(g, cfg, theta, *b)
                    print(f"[{i+1}/{args.aim_test}] layer {b[0]}, {SLOT_NAME[b[1]]}")
                    await go(p["clear"])
                    await go(tip_point(g, b[0], b[1], -cfg["aim_gap_mm"]))
                    note = await ask(f"  Tip should be {cfg['aim_gap_mm']} mm in front of the "
                                     "block's centre. Type the error (e.g. '2 high 1 left') or Enter: ")
                    w.writerow([datetime.datetime.now().isoformat(timespec="seconds"),
                                b[0], b[1], note])
                    fh.flush()
                    await go(p["clear"])
                    await go(p0["standby"])
            return

        # ---------------- main loop ----------------
        csv_path = os.path.join(data_dir, "attempts.csv")
        done = 0
        attempt_sizes = []        # real attempts only, for the disk running average
        while True:
            b = choose()
            if b is None:
                print("No allowed blocks left. Rebuild the tower.")
                cmd = "r"
            else:
                cmd = (await ask(f"\nNext: layer {b[0]}, {SLOT_NAME[b[1]]}. "
                                 "Enter = go, k = skip, r = rebuilt tower, q = quit: ")).lower()
            if cmd == "q":
                break
            if cmd == "k":
                continue
            if cmd == "r":
                await ask("Rebuild the tower in the taped spot (rerun calibrate.py if it moved). "
                          "Enter when done: ")
                state.rebuild(g["layers_at_cal"])
                state.save()
                print(f"Now tower {state.d['tower_id']} "
                      f"({state.split(cfg['test_every_nth_tower'])})")
                continue

            ok, disk_msg = storage.check_before_attempt(data_dir)
            print(f"  {disk_msg}")
            if not ok:
                print("Not starting another attempt. Free some space, then press Enter.")
                await ask("Enter when there's room (or Ctrl+C to quit): ")
                continue

            layer, slot = b
            state.d["attempts"] += 1
            num = state.d["attempts"]
            folder = os.path.join(data_dir, f"tower_{state.d['tower_id']:03d}",
                                  f"attempt_{num:04d}_L{layer:02d}_{SLOT_NAME[slot]}")
            os.makedirs(folder, exist_ok=True)
            meta = {"attempt": num, "tower_id": state.d["tower_id"],
                    "split": state.split(cfg["test_every_nth_tower"]),
                    "layer": layer, "slot": slot, "slot_name": SLOT_NAME[slot],
                    "removed_before": state.d["removed"][:], "placed_before": state.d["placed"],
                    "seed": seed, "config": cfg, "calibration_time": cal["time"],
                    "start_time": datetime.datetime.now().isoformat(timespec="milliseconds"),
                    "steps": []}
            p = plan(g, cfg, theta, layer, slot)
            stop_reason, max_px = None, 0.0
            # Video runs from just before the arm leaves standby until it is back,
            # so the recording brackets the whole motion rather than just the steps.
            rec = AttemptRecorder(cams, arm, folder,
                                  {**cfg, "video": not args.no_video}, read_torque)
            try:
                # Before-photo from every camera (this is what the model will see).
                await save_frames(cams, folder, "before")
                await rec.start()
                await go(p["clear"])
                await go(p["start"])
                await asyncio.sleep(cfg["hold_s"])
                frames = [(await grab(overview))[0] for _ in range(3)]
                marker.set_baseline(frames)
                thr = max(cfg["marker_move_px"], 3 * marker.noise)
                meta["marker_threshold_px"] = thr
                lost = 0
                reached = -cfg["start_gap_mm"]
                for depth in p["depths"]:
                    await go(tip_point(g, layer, slot, depth))
                    await asyncio.sleep(cfg["hold_s"])
                    reached = depth
                    imgs = await save_frames(cams, folder, f"step_{depth:+06.1f}")
                    disp = marker.displacement(imgs[cfg["overview_camera"]]) \
                        if cfg["overview_camera"] in imgs else None
                    joints = list((await arm.get_joint_positions()).values)
                    meta["steps"].append({
                        "t": time.time(), "depth_mm": depth, "marker_px": disp,
                        "joints_deg": joints, "torque": await read_torque(),
                        "flange_pose": pose_dict(await arm.get_end_position())})
                    print(f"  {depth:+5.1f} mm  marker moved "
                          f"{'LOST' if disp is None else f'{disp:.1f}px'}")
                    if disp is None:
                        lost += 1
                        if lost >= 2:
                            stop_reason = "marker_lost"
                            break
                        continue
                    lost = 0
                    max_px = max(max_px, disp)
                    if disp > thr:
                        stop_reason = "tower_moved"
                        break
                meta["max_depth_mm"] = reached
                # Back out the way we came, then park.
                await go(p["start"])
                await go(p["clear"])
                await go(p0["standby"])
                meta["recording"] = await rec.stop()
                await save_frames(cams, folder, "after")
            except (KeyboardInterrupt, asyncio.CancelledError):
                await arm.stop()
                meta["recording"] = await rec.stop()
                meta["stop_reason"] = "aborted_by_user"
                with open(os.path.join(folder, "meta.json"), "w") as fh:
                    json.dump(meta, fh, indent=2, default=str)
                state.save()
                print("\nStopped. Arm halted where it is; jog it clear in the Viam app.")
                return
            except Exception as e:
                await arm.stop()
                meta["recording"] = await rec.stop()
                meta["stop_reason"] = f"error: {e}"
                print(f"\nERROR: {e}\nArm stopped. Check it, jog clear if needed.")
                stop_reason = "error"
                meta.setdefault("max_depth_mm", None)

            proposed = {None: "slid", "tower_moved": "stuck"}.get(stop_reason, "check")
            meta.update({"stop_reason": stop_reason or "reached_target",
                         "max_marker_px": max_px, "proposed_label": proposed})
            ans = (await ask(f"What happened? Enter = '{proposed}' | s slid, t stuck, "
                             "m tower moved, f fell, x bad attempt (missed/wrong block): ")).lower()
            label = LABEL_KEYS.get(ans[:1], proposed) if ans else proposed
            note = await ask("Note (optional): ")
            removed = False
            if label == "slid":
                a = await ask("Pull it out the back and place it on top (right orientation). "
                              "Enter when done and hands are clear, n = left it in: ")
                removed = a.lower() != "n"
            elif label == "bad_attempt":
                removed = (await ask("Was the block taken out anyway? (y/n): ")).lower() == "y"
            if removed:
                state.mark_removed(layer, slot)
            meta.update({"label": label, "block_removed": removed, "note": note,
                         "end_time": datetime.datetime.now().isoformat(timespec="milliseconds")})
            with open(os.path.join(folder, "meta.json"), "w") as fh:
                json.dump(meta, fh, indent=2, default=str)
            new = not os.path.exists(csv_path)
            with open(csv_path, "a", newline="") as fh:
                w = csv.DictWriter(fh, CSV_FIELDS)
                if new:
                    w.writeheader()
                w.writerow({"attempt": num, "time": meta["start_time"],
                            "tower_id": meta["tower_id"], "split": meta["split"],
                            "layer": layer, "slot": slot, "slot_name": SLOT_NAME[slot],
                            "max_depth_mm": meta.get("max_depth_mm"),
                            "stop_reason": meta["stop_reason"], "max_marker_px": round(max_px, 2),
                            "proposed_label": proposed, "label": label,
                            "block_removed": removed, "folder": os.path.relpath(folder, data_dir),
                            "note": note})
            state.save()
            # Measured only now, after the recorder has closed its files - an mp4 that
            # is still being flushed reads short and would drag the running mean down.
            disk = storage.report_after_attempt(folder, data_dir)
            if label != "bad_attempt":
                attempt_sizes.append(disk["folder_bytes"])
                if len(attempt_sizes) == 10:
                    storage.report_running_average(data_dir, attempt_sizes)
            if label == "fell":
                print("Tower fell. Rebuild it.")
                await ask("Enter when rebuilt in the taped spot: ")
                state.rebuild(g["layers_at_cal"])
                state.save()
            if stop_reason == "error":
                if (await ask("Continue? (y/n): ")).lower() != "y":
                    break
            done += 1
            if args.count and done >= args.count:
                break
    finally:
        state.save()
        await close_machines(robots)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nExited.")
