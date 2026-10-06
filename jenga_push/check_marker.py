"""Live ArUco marker check, for positioning the overview camera.

Grabs an overview frame about once a second and prints whether the marker is
found and how wide it is in pixels. Move the camera while this runs.

Target: 25+ px wide. Below that the corner positions get noisy and the stop
rule starts firing on nothing.

  python check_marker.py
  python check_marker.py --camera right-cam --interval 0.5
  python check_marker.py --save          # also write the last frame to disk
"""
import argparse
import asyncio
import os
import time

import cv2
import numpy as np

from common import (MarkerWatch, close_machines, connect_machines, get_cameras,
                    grab, load_env_file)
from tower import HERE, load_json


def marker_width_px(corners):
    """Longest side of the marker quad, in pixels."""
    return max(float(np.linalg.norm(corners[i] - corners[(i + 1) % 4])) for i in range(4))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", default=None, help="defaults to overview_camera in config.json")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--save", action="store_true", help="write each frame to data/marker_check.jpg")
    args = ap.parse_args()

    load_env_file()
    cfg = load_json("config.json")
    name = args.camera or cfg["overview_camera"]
    watch = MarkerWatch(cfg["marker_id"])

    print(f"camera    : {name}")
    print(f"marker id : {cfg['marker_id']} (4x4_50)")
    print("target    : 25+ px wide, found every frame")
    print("Ctrl+C to stop.\n")

    robots = await connect_machines(cfg, [name])
    cams = get_cameras(robots, cfg, [name])
    cam = cams[name]
    found = miss = 0
    try:
        while True:
            t0 = time.perf_counter()
            try:
                bgr, raw, _ = await grab(cam)
            except Exception as e:
                print(f"  camera error: {str(e)[:90]}")
                await asyncio.sleep(args.interval)
                continue
            dt = (time.perf_counter() - t0) * 1000
            h, w = bgr.shape[:2]
            corners = watch.corners(bgr)
            if corners is None:
                miss += 1
                print(f"  {w}x{h} {dt:5.0f}ms   NOT FOUND              "
                      f"(found {found}, missed {miss})")
            else:
                found += 1
                px = marker_width_px(corners)
                cx, cy = corners.mean(axis=0)
                edge = min(cx, cy, w - cx, h - cy)
                flag = "  <-- too small, move closer" if px < 25 else "  ok"
                if edge < 60:
                    flag += "; near frame edge, re-centre"
                print(f"  {w}x{h} {dt:5.0f}ms   {px:5.1f} px wide   "
                      f"centre ({cx:4.0f},{cy:4.0f}){flag}")
            if args.save:
                out = os.path.join(HERE, cfg["data_dir"], "marker_check.jpg")
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if corners is not None:
                    cv2.polylines(bgr, [corners.astype(np.int32)], True, (0, 255, 0), 2)
                cv2.imwrite(out, bgr)
            await asyncio.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\nstopped. found {found}, missed {miss}")
    finally:
        await close_machines(robots)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
