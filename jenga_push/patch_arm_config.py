"""Add the arm/wrist-camera fragment mod to armfarm10.

The CLI cannot write fragment_mods and `viam resource update` refuses
fragment-provided resources, so this goes through the app API instead.

  python patch_arm_config.py           # dry run: show the diff only
  python patch_arm_config.py --apply   # write it
"""
import asyncio
import copy
import json
import os
import sys

from google.protobuf.json_format import MessageToDict
from viam.app.viam_client import ViamClient
from viam.rpc.dial import DialOptions

from common import load_env_file

PART_ID = "1702ef6d-d280-49ae-b01f-e7997cd58e0f"
FRAGMENT_ID = "859f2598-60f1-43a2-8df2-13ffbee949cc"
WANTED = {
    "components.arm.attributes.speed_degs_per_sec": 20,
    "components.arm.attributes.collision_sensitivity": 3,
    "components.cam.attributes.sensors": ["color"],
    "components.cam.attributes.width_px": 640,
    "components.cam.attributes.height_px": 480,
    "components.cam.attributes.align_color_depth": False,
}


def patch(cfg):
    """Append our $set to the right fragment's mods. Idempotent."""
    cfg = copy.deepcopy(cfg)
    mods_entry = None
    for fm in cfg.setdefault("fragment_mods", []):
        if fm.get("fragment_id") == FRAGMENT_ID:
            mods_entry = fm
            break
    if mods_entry is None:
        mods_entry = {"fragment_id": FRAGMENT_ID, "mods": []}
        cfg["fragment_mods"].append(mods_entry)
    mods = mods_entry.setdefault("mods", [])

    # Drop any keys we're about to set from existing blocks, so there's one
    # source of truth and re-running can't leave a stale value behind.
    for block in mods:
        s = block.get("$set")
        if isinstance(s, dict):
            for k in WANTED:
                s.pop(k, None)
    mods[:] = [b for b in mods if b.get("$set") or not set(b) == {"$set"}]
    mods.append({"$set": dict(WANTED)})
    return cfg


async def main():
    apply = "--apply" in sys.argv
    load_env_file()
    client = await ViamClient.create_from_dial_options(DialOptions.with_api_key(
        api_key=os.environ["VIAM_API_KEY"], api_key_id=os.environ["VIAM_API_KEY_ID"]))
    try:
        part = await client.app_client.get_robot_part(PART_ID)
        before = MessageToDict(part.proto.robot_config)
        name = part.proto.name

        with open("armfarm10-config-backup.json", "w") as fh:
            json.dump(before, fh, indent=2)
        print("backed up current config -> armfarm10-config-backup.json")

        after = patch(before)
        print("\n--- fragment_mods, before ---")
        print(json.dumps(before.get("fragment_mods"), indent=2)[:900])
        print("\n--- fragment_mods, after ---")
        print(json.dumps(after.get("fragment_mods"), indent=2)[:1400])

        other = {k: v for k, v in before.items() if k != "fragment_mods"}
        other_after = {k: v for k, v in after.items() if k != "fragment_mods"}
        print("\neverything outside fragment_mods unchanged:", other == other_after)

        if not apply:
            print("\nDry run. Re-run with --apply to write it.")
            return
        await client.app_client.update_robot_part(PART_ID, name, robot_config=after)
        print("\nAPPLIED.")
    finally:
        client.close()


if __name__ == "__main__":
    asyncio.run(main())
