# Paste these into armfarm10 → CONFIGURE → JSON

Two edits in the same JSON editor, then Save once.

## Edit 1 — add the three cameras

Find the top-level `"components": [ ... ]` array. It currently has one entry
(`calibration-charuco`). Add these three **inside** that array, after it.

Fill in the three `serial_number` values from the discovery service's TEST panel. Use the
serial it calls **Serial Number**, not ASIC Serial Number.

```json
{
  "name": "overview-cam",
  "api": "rdk:component:camera",
  "model": "viam:camera:realsense",
  "attributes": {
    "serial_number": "FILL_ME_RIGHT_RAISED_CAM",
    "sensors": ["color"],
    "width_px": 640,
    "height_px": 480
  }
},
{
  "name": "left-cam",
  "api": "rdk:component:camera",
  "model": "viam:camera:realsense",
  "attributes": {
    "serial_number": "FILL_ME_LEFT_SIDE_CAM",
    "sensors": ["color"],
    "width_px": 640,
    "height_px": 480
  }
},
{
  "name": "back-cam",
  "api": "rdk:component:camera",
  "model": "viam:camera:realsense",
  "attributes": {
    "serial_number": "FILL_ME_BEHIND_TOWER_CAM",
    "sensors": ["color"],
    "width_px": 640,
    "height_px": 480
  }
}
```

Which physical camera gets which name:

- `overview-cam` — the one raised and angled down ~30-45° that sees the marker on top of the
  tower **and** the tower's back edge. This one drives the stop rule, so get it right.
- `left-cam` — square to the tower's side, at mid-tower height.
- `back-cam` — about 50 cm behind the tower.

## Edit 2 — fix the arm and the wrist camera

Find `"fragment_mods"`, then the entry whose `fragment_id` is
`859f2598-60f1-43a2-8df2-13ffbee949cc`. Add this block to its `"mods"` array:

```json
{
  "$set": {
    "components.arm.attributes.speed_degs_per_sec": 20,
    "components.arm.attributes.collision_sensitivity": 3,
    "components.cam.attributes.sensors": ["color"],
    "components.cam.attributes.width_px": 640,
    "components.cam.attributes.height_px": 480,
    "components.cam.attributes.align_color_depth": false
  }
}
```

Why: the arm has collision detection switched **off** and runs at 60 °/s. And the wrist
camera currently takes **2.5 seconds** to return one frame, because it's pushing 1280x720
colour plus a 1.8 MB depth frame. This drops it to 640x480 colour only.

Then click **Save**.
