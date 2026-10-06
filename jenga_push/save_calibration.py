"""Rebuild calibration.json from the touch points of an earlier calibrate.py run.

One-off helper. The run on 2026-10-06 touched the right places, but the tower had
9 layers at the time and 10 were entered, so the layer height came out 12.24 mm
instead of 13.60 mm. A 10th layer has since been added physically, so the face,
the platform height and the push direction are all still valid - only the top
surface is one block higher than it was touched.

So: reuse the two bottom corners as measured, raise the top touch by exactly one
block height, and rebuild. The one value that cannot be recovered from the saved
console output is push_theta, the wrist roll used for every push, so that is read
off the live arm instead - hold the arm in a push pose when asked.

  python save_calibration.py
  python save_calibration.py --dry-run     # print the result, write nothing
"""
import argparse
import asyncio
import datetime
import math

from viam.components.arm import Arm

from common import ask, close_machines, connect_machines, load_env_file, pose_dict
from tower import build_geometry, load_json, save_json

# Pencil-tip positions from the calibrate.py run of 2026-10-06 15:33.
TOUCHED_LEFT = (386.5, 19.7, 212.8)
TOUCHED_RIGHT = (385.9, -29.2, 208.4)
TOUCHED_TOP_AT_9_LAYERS = (382.8, -4.8, 333.0)
LAYERS_WHEN_TOUCHED = 9
LAYERS_NOW = 10
BOTTOM_POINTS_AT_ARM = True


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    load_env_file()
    cfg = load_json("config.json")
    bw, bh = cfg["block_width_mm"], cfg["block_height_mm"]

    # The platform height comes from the two bottom corners, so it is unaffected by
    # the extra layer. Derive the block height from what was actually measured
    # rather than trusting config, then raise the top by that one block.
    table_z = (TOUCHED_LEFT[2] + TOUCHED_RIGHT[2]) / 2
    measured_h = (TOUCHED_TOP_AT_9_LAYERS[2] - table_z) / LAYERS_WHEN_TOUCHED
    top = (TOUCHED_TOP_AT_9_LAYERS[0], TOUCHED_TOP_AT_9_LAYERS[1],
           table_z + LAYERS_NOW * measured_h)

    print(f"platform top (from the two bottom corners): {table_z:.1f} mm")
    print(f"block height measured over {LAYERS_WHEN_TOUCHED} layers: {measured_h:.2f} mm")
    print(f"top surface touched at {TOUCHED_TOP_AT_9_LAYERS[2]:.1f} mm, "
          f"raised to {top[2]:.1f} mm for {LAYERS_NOW} layers")

    g = build_geometry(TOUCHED_LEFT, TOUCHED_RIGHT, top, LAYERS_NOW,
                       BOTTOM_POINTS_AT_ARM, cfg["block_length_mm"], bw)

    robots = await connect_machines(cfg, [])
    try:
        arm = Arm.from_robot(robots["arm"], cfg["arm_name"])
        print("\npush_theta is the wrist roll every push uses, and it is not in the saved\n"
              "console output, so it has to come off the arm now.")
        await ask("Hold the arm in a PUSH pose - pencil horizontal, pointing straight at\n"
                  "the front face, fingers how you want them - then press Enter: ")
        push_pose = await arm.get_end_position()
    finally:
        await close_machines(robots)

    print(f"\nread push pose: theta={push_pose.theta:.2f} deg  "
          f"o=({push_pose.o_x:+.3f}, {push_pose.o_y:+.3f}, {push_pose.o_z:+.3f})")

    # Same checks calibrate.py runs, so a bad pose cannot sneak in through this path.
    face_expect = 3 * bw
    o = (push_pose.o_x, push_pose.o_y)
    on = math.hypot(*o) or 1
    ang = math.degrees(math.acos(max(-1, min(1,
                       (o[0] * g["n"][0] + o[1] * g["n"][1]) / on))))
    print("\n--- Result ---")
    print(f"Front face width: {g['face_width_measured']:.2f} mm (expect ~{face_expect:.1f})")
    print(f"Layer height: {g['layer_h']:.2f} mm (expect ~{bh:.1f})")
    print(f"Tower centre: x={g['center'][0]:.1f} y={g['center'][1]:.1f}")
    print(f"Push pose points {ang:.1f} deg off the push direction (expect < 10)")

    problems = []
    if not 0.9 * face_expect <= g["face_width_measured"] <= 1.1 * face_expect:
        problems.append(f"face width {g['face_width_measured']:.1f} does not match "
                        f"3 x block_width_mm ({face_expect:.1f})")
    if not 0.9 * bh <= g["layer_h"] <= 1.1 * bh:
        problems.append(f"layer height {g['layer_h']:.2f} does not match "
                        f"block_height_mm ({bh:.1f})")
    if ang > 10:
        problems.append("push pose is not pointing at the front face")
    if abs(push_pose.o_z) > 0.15:
        problems.append(f"push pose is not horizontal (o_z={push_pose.o_z:+.3f})")
    for pr in problems:
        print("  PROBLEM:", pr)
    if problems:
        raise SystemExit("\nNot saving. Fix the above, or just run calibrate.py again.")

    out = {
        "time": datetime.datetime.now().isoformat(timespec="seconds"),
        "pencil_tip_offset_mm": cfg["pencil_tip_offset_mm"],
        "geometry": g,
        "push_theta": push_pose.theta,
        "push_pose": pose_dict(push_pose),
        "touched": {"left": list(TOUCHED_LEFT), "right": list(TOUCHED_RIGHT),
                    "top": list(top)},
        "rebuilt_from": {
            "note": "touches from the calibrate.py run of 2026-10-06 15:33; the top "
                    "surface was touched with 9 layers standing and has been raised by "
                    "one measured block height for the 10th layer",
            "top_as_touched": list(TOUCHED_TOP_AT_9_LAYERS),
            "layers_when_touched": LAYERS_WHEN_TOUCHED,
            "measured_block_height_mm": measured_h,
        },
    }
    if args.dry_run:
        print("\nDry run, nothing written.")
        return
    save_json("calibration.json", out)
    print("\nSaved calibration.json")


if __name__ == "__main__":
    asyncio.run(main())
