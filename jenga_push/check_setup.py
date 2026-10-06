"""Connection smoke test. Reads only - never moves the arm.

Prints the arm's pose and joints, the torque DoCommand result, per-camera image
size / MIME type / latency, free disk space, then measures the frame rate of all
cameras running together.

  python check_setup.py            # full check
  python check_setup.py --frames 30
  python check_setup.py --skip-fps
"""
import argparse
import asyncio
import os
import shutil
import time

import cv2
import numpy as np
from viam.components.arm import Arm
from viam.components.gripper import Gripper

from common import (MACHINE_ENV, camera_machine, close_machines, connect_machines,
                    load_env_file, machines_needed)
from tower import HERE, load_json


def human(n):
    for unit in ("B", "kB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


async def check_arm(robots, cfg):
    print("\n--- arm ---")
    arm = Arm.from_robot(robots["arm"], cfg["arm_name"])

    try:
        p = await arm.get_end_position()
        print(f"flange pose   x={p.x:8.1f} y={p.y:8.1f} z={p.z:8.1f} mm   "
              f"o=({p.o_x:+.3f}, {p.o_y:+.3f}, {p.o_z:+.3f}) theta={p.theta:.1f} deg")
    except Exception as e:
        print(f"flange pose   FAILED: {e}")

    try:
        j = list((await arm.get_joint_positions()).values)
        print("joints (deg)  " + "  ".join(f"{v:7.2f}" for v in j))
    except Exception as e:
        print(f"joints        FAILED: {e}")

    cmd = cfg.get("torque_command")
    if not cmd:
        print('torque        torque_command is not set in config.json')
    else:
        try:
            raw = await arm.do_command(cmd)
            print(f"torque {cmd} -> {dict(raw)}")
            load = dict(raw).get("load")
            if isinstance(load, (list, tuple)):
                print(f"              {len(load)} values: "
                      + "  ".join(f"{float(v):8.3f}" for v in load))
            else:
                print(f"              WARNING: no 'load' list in the reply; got {type(load).__name__}")
        except Exception as e:
            print(f"torque {cmd} -> FAILED: {e}")

    if cfg.get("gripper_name"):
        try:
            gr = Gripper.from_robot(robots["arm"], cfg["gripper_name"])
            print(f"gripper       '{cfg['gripper_name']}' found, "
                  f"is_moving={await gr.is_moving()}")
        except Exception as e:
            print(f"gripper       FAILED: {e}")


async def one_grab(cam):
    """Return (seconds, [(source, mime, bytes, 'WxH'), ...])."""
    t0 = time.perf_counter()
    images, _ = await cam.get_images()
    dt = time.perf_counter() - t0
    rows = []
    for im in images:
        mt = str(getattr(im, "mime_type", "") or "?")
        raw = bytes(im.data or b"")
        wh = "?"
        if "dep" not in mt:
            bgr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if bgr is not None:
                wh = f"{bgr.shape[1]}x{bgr.shape[0]}"
        rows.append((str(getattr(im, "source_name", "") or "-"), mt, len(raw), wh))
    return dt, rows


async def check_cameras(cams, cfg):
    print("\n--- cameras (one get_images each) ---")
    ok = {}
    for name, cam in cams.items():
        where = camera_machine(cfg, name)
        try:
            dt, rows = await one_grab(cam)
        except Exception as e:
            print(f"{name:14s} [{where:4s}] FAILED: {e}")
            continue
        ok[name] = cam
        head = f"{name:14s} [{where:4s}] {dt*1000:6.0f} ms"
        for i, (src, mt, nbytes, wh) in enumerate(rows):
            print(f"{head if i == 0 else ' ' * len(head)}  "
                  f"source={src:8s} mime={mt:22s} {wh:10s} {human(nbytes)}")
        if len(rows) > 1:
            print(f"{' ' * len(head)}  NOTE: {len(rows)} sources came back. "
                  "Depth is probably still on - we want colour only.")
    return ok


async def measure_fps(cams, cfg, n_frames):
    """Hammer every camera at once and report what each actually achieved."""
    print(f"\n--- all cameras together, {n_frames} frames each ---")
    results = {}

    async def pump(name, cam):
        got, failed, t0 = 0, 0, time.perf_counter()
        slowest = 0.0
        for _ in range(n_frames):
            t1 = time.perf_counter()
            try:
                await cam.get_images(filter_source_names=["color"])
                got += 1
            except TypeError:
                # Older SDK without filter_source_names.
                try:
                    await cam.get_images()
                    got += 1
                except Exception:
                    failed += 1
            except Exception:
                failed += 1
            slowest = max(slowest, time.perf_counter() - t1)
        results[name] = (got, failed, time.perf_counter() - t0, slowest)

    await asyncio.gather(*(pump(n, c) for n, c in cams.items()))

    print(f"{'camera':14s} {'machine':8s} {'ok':>4s} {'fail':>5s} {'fps':>7s} {'worst':>9s}")
    for name in cams:
        got, failed, elapsed, slowest = results[name]
        fps = got / elapsed if elapsed > 0 else 0.0
        flag = ""
        if fps < 10:
            flag = "   <-- too slow for 15 fps video"
        if failed:
            flag += f"   <-- {failed} failed"
        print(f"{name:14s} {camera_machine(cfg, name):8s} {got:4d} {failed:5d} "
              f"{fps:7.1f} {slowest*1000:7.0f} ms{flag}")


def check_disk(cfg):
    print("\n--- disk and tools ---")
    data_dir = os.path.join(HERE, cfg["data_dir"])
    probe = data_dir if os.path.exists(data_dir) else HERE
    total, used, free = shutil.disk_usage(probe)
    print(f"data dir      {data_dir}")
    print(f"free space    {free / 2**30:.1f} GB of {total / 2**30:.1f} GB")
    if free / 2**30 < 15:
        print("              WARNING: under 15 GB free.")
    ff = shutil.which("ffmpeg")
    print(f"ffmpeg        {ff if ff else 'NOT FOUND - needed for per-attempt video'}")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=30)
    ap.add_argument("--skip-fps", action="store_true")
    args = ap.parse_args()

    cfg = load_json("config.json")
    names = list(dict.fromkeys(cfg["record_cameras"]))
    loaded = load_env_file()
    if loaded:
        print(f"(loaded {loaded} credentials from viam.env)")

    print("--- config ---")
    print(f"arm           {cfg['arm_name']}   gripper {cfg.get('gripper_name')}")
    print(f"overview cam  {cfg['overview_camera']}")
    for n in names:
        print(f"  {n:14s} on machine '{camera_machine(cfg, n)}'")
    wanted = machines_needed(cfg, names)
    print(f"machines      {', '.join(wanted)}")
    for which in wanted:
        addr_k, key_k, key_id_k = MACHINE_ENV[which]
        have = all(os.environ.get(k) for k in (addr_k, key_k, key_id_k))
        print(f"  {which:5s} creds {'set' if have else 'MISSING (' + addr_k + ' etc.)'}"
              f"   {os.environ.get(addr_k, '')}")

    check_disk(cfg)

    robots = await connect_machines(cfg, names)
    try:
        from common import get_cameras
        await check_arm(robots, cfg)
        cams = get_cameras(robots, cfg, names)
        live = await check_cameras(cams, cfg)
        if live and not args.skip_fps:
            await measure_fps(live, cfg, args.frames)
        if len(live) != len(cams):
            print(f"\n{len(cams) - len(live)} camera(s) failed outright - fix those first.")
    finally:
        await close_machines(robots)
    print("\nDone. The arm was not moved.")


if __name__ == "__main__":
    asyncio.run(main())
