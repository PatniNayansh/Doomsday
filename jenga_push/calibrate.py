"""Find the tower with the arm. Run once per tower position.

You jog the arm in the Viam app; this script reads where the pencil tip is.
Saves calibration.json, which push_random.py needs.
"""
import asyncio
import datetime
import math

from viam.components.arm import Arm

from common import ask, connect, load_json, pose_dict, save_json, tip_from_pose
from tower import build_geometry


async def touch(arm, tip_offset, msg):
    await ask(msg + "\n  Press Enter when the pencil tip is touching: ")
    p = await arm.get_end_position()
    tip = tip_from_pose(p, tip_offset)
    print(f"  tip at x={tip[0]:.1f} y={tip[1]:.1f} z={tip[2]:.1f} mm")
    return tip, p


async def main():
    cfg = load_json("config.json")
    L = cfg["pencil_tip_offset_mm"]
    if L <= 0:
        print("WARNING: pencil_tip_offset_mm is 0. That's only right if the arm's "
              "reported position is already the pencil tip.\n")
    robot = await connect()
    try:
        arm = Arm.from_robot(robot, cfg["arm_name"])
        print("Jog the arm in the Viam app for each step. Move slowly near the tower.\n")
        print("IMPORTANT: keep the pencil horizontal and pointing the same way for all\n"
              "three touches. The arm reports its flange, not the pencil tip, so twisting\n"
              "the wrist between touches swings the computed tip around by up to the\n"
              "pencil length. Move the arm, don't rotate it.\n")
        left, pL = await touch(arm, L, "1) Touch the BOTTOM-LEFT corner of the tower's front face "
                               "(the face pointing at the arm; left as seen from the arm).")
        right, pR = await touch(arm, L, "2) Touch the BOTTOM-RIGHT corner of the same face.")
        top, pT = await touch(arm, L, "3) Touch the TOP surface of the tower, near the middle.")

        # If the tool orientation drifted between touches, the pencil-length offset
        # gets applied in different directions and quietly distorts the geometry.
        # Worth saying out loud, because the result still looks plausible.
        def _ovec(p):
            return (p.o_x, p.o_y, p.o_z)
        spread = max(math.degrees(math.acos(max(-1, min(1, sum(
            a * b for a, b in zip(_ovec(p), _ovec(q))) / (
            (math.sqrt(sum(a * a for a in _ovec(p))) or 1) *
            (math.sqrt(sum(b * b for b in _ovec(q))) or 1))))))
            for p, q in ((pL, pR), (pL, pT), (pR, pT)))
        print(f"\nTool orientation varied by {spread:.1f} deg across the three touches "
              f"(want < 5).")
        if spread > 5:
            print(f"  At {L:.0f} mm of pencil that can move the computed tip by about "
                  f"{2 * L * math.sin(math.radians(spread / 2)):.0f} mm.")
        dflt = int(cfg.get("default_layers", 10))
        layers = int(await ask(f"4) How many FULL layers does the tower have now? [{dflt}]: ") or dflt)
        bottom = (await ask("5) Do the BOTTOM layer's blocks point their long side at the arm? "
                            "(y/n): ")).lower().startswith("y")
        await ask("6) Jog to a PUSH pose: pencil horizontal, pointing straight at the front "
                  "face, fingers how you want them.\n  Press Enter: ")
        push_pose = await arm.get_end_position()

        g = build_geometry(left, right, top, layers, bottom,
                           cfg["block_length_mm"], cfg["block_width_mm"])

        # Sanity checks. These come from the block size in config.json rather than
        # assuming a standard 25 x 75 mm set, because a smaller Jenga set will fail
        # every hardcoded check while being perfectly well measured.
        bw, bh = cfg["block_width_mm"], cfg.get("block_height_mm")
        face_expect = 3 * bw                      # three blocks side by side
        print("\n--- Result ---")
        print(f"Front face width measured: {g['face_width_measured']:.1f} mm "
              f"(expect ~{face_expect:.1f} = 3 x block_width_mm)")
        print(f"Layer height: {g['layer_h']:.2f} mm "
              + (f"(expect ~{bh:.1f} = block_height_mm)" if bh else "(no block_height_mm set)"))
        print(f"Implied block size: {g['face_width_measured'] / 3:.1f} mm wide, "
              f"{g['layer_h']:.1f} mm tall")
        dist = math.hypot(*g["center"])
        print(f"Tower centre: x={g['center'][0]:.1f} y={g['center'][1]:.1f}, "
              f"{dist:.0f} mm from arm base")
        o = (push_pose.o_x, push_pose.o_y)
        on = math.hypot(*o) or 1
        ang = math.degrees(math.acos(max(-1, min(1, (o[0] * g['n'][0] + o[1] * g['n'][1]) / on))))
        print(f"Your push pose points {ang:.1f} deg away from the push direction (expect < 10)")
        problems = []
        # 10% either way: tight enough to catch a mis-touched corner, loose enough
        # not to trip on a ruler measurement of the blocks.
        if not 0.9 * face_expect <= g["face_width_measured"] <= 1.1 * face_expect:
            problems.append(
                f"face width {g['face_width_measured']:.1f} mm does not match "
                f"3 x block_width_mm ({face_expect:.1f} mm). Either re-touch the two "
                f"bottom corners, or block_width_mm is wrong - your blocks look "
                f"{g['face_width_measured'] / 3:.1f} mm wide.")
        if bh and not 0.9 * bh <= g["layer_h"] <= 1.1 * bh:
            problems.append(
                f"layer height {g['layer_h']:.2f} mm does not match block_height_mm "
                f"({bh:.1f} mm). Re-touch the top, check the layer count, or fix "
                f"block_height_mm.")
        if not bh:
            problems.append("block_height_mm is not set in config.json, so the layer "
                            "height could not be checked.")
        if abs(3 * bw - cfg["block_length_mm"]) > 0.15 * cfg["block_length_mm"]:
            problems.append(
                f"block_length_mm ({cfg['block_length_mm']:.1f}) should be about "
                f"3 x block_width_mm ({3 * bw:.1f}) for a Jenga set. Check both.")
        if ang > 10:
            problems.append("push pose isn't pointing at the face: tower may not be square to the arm")
        if abs(push_pose.o_z) > 0.15:
            problems.append("push pose isn't horizontal")
        for pr in problems:
            print("  PROBLEM:", pr)

        if (await ask("\nSave calibration? (y/n): ")).lower().startswith("y"):
            save_json("calibration.json", {
                "time": datetime.datetime.now().isoformat(timespec="seconds"),
                # Recorded so push_random.py can refuse to run if the pencil changed.
                "pencil_tip_offset_mm": L,
                "geometry": g,
                "push_theta": push_pose.theta,
                "push_pose": pose_dict(push_pose),
                "touched": {"left": left, "right": right, "top": top},
                # Raw flange poses, so a bad calibration can be diagnosed after the
                # fact rather than re-done blind.
                "touched_flange": {"left": pose_dict(pL), "right": pose_dict(pR),
                                   "top": pose_dict(pT)},
                "tool_orientation_spread_deg": spread,
            })
            print("Saved calibration.json")
    finally:
        await robot.close()


if __name__ == "__main__":
    asyncio.run(main())
