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
        left, _ = await touch(arm, L, "1) Touch the BOTTOM-LEFT corner of the tower's front face "
                              "(the face pointing at the arm; left as seen from the arm).")
        right, _ = await touch(arm, L, "2) Touch the BOTTOM-RIGHT corner of the same face.")
        top, _ = await touch(arm, L, "3) Touch the TOP surface of the tower, near the middle.")
        dflt = int(cfg.get("default_layers", 10))
        layers = int(await ask(f"4) How many FULL layers does the tower have now? [{dflt}]: ") or dflt)
        bottom = (await ask("5) Do the BOTTOM layer's blocks point their long side at the arm? "
                            "(y/n): ")).lower().startswith("y")
        await ask("6) Jog to a PUSH pose: pencil horizontal, pointing straight at the front "
                  "face, fingers how you want them.\n  Press Enter: ")
        push_pose = await arm.get_end_position()

        g = build_geometry(left, right, top, layers, bottom,
                           cfg["block_length_mm"], cfg["block_width_mm"])

        # Sanity checks.
        print("\n--- Result ---")
        print(f"Front face width measured: {g['face_width_measured']:.1f} mm (expect ~75)")
        print(f"Layer height: {g['layer_h']:.2f} mm (expect ~15)")
        dist = math.hypot(*g["center"])
        print(f"Tower centre: x={g['center'][0]:.1f} y={g['center'][1]:.1f}, "
              f"{dist:.0f} mm from arm base")
        o = (push_pose.o_x, push_pose.o_y)
        on = math.hypot(*o) or 1
        ang = math.degrees(math.acos(max(-1, min(1, (o[0] * g['n'][0] + o[1] * g['n'][1]) / on))))
        print(f"Your push pose points {ang:.1f} deg away from the push direction (expect < 10)")
        problems = []
        if not 68 <= g["face_width_measured"] <= 82:
            problems.append("face width is off: re-touch the two bottom corners")
        if not 13 <= g["layer_h"] <= 17:
            problems.append("layer height is off: re-touch the top, or check the layer count")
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
            })
            print("Saved calibration.json")
    finally:
        await robot.close()


if __name__ == "__main__":
    asyncio.run(main())
