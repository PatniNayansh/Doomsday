# Viam config changes to apply — machine `armfarm10`

Pulled live on 2026-10-06 with the Viam CLI.
Part ID `1702ef6d-d280-49ae-b01f-e7997cd58e0f` · org `hackathons` · location `Arm Farm`.

Raw config saved to `viam-config.json`; the three fragments to `fragments/`.

## How this machine is built (read this first)

Almost nothing is configured directly on the machine. The arm, the gripper and the
camera all come from **fragment `859f2598-60f1-43a2-8df2-13ffbee949cc`**, and the machine
only carries *overrides* to it under `fragment_mods`.

So you cannot just edit the component attributes in the JSON editor — the fragment would
overwrite them. Every change below is written as a **fragment mod**, which is the same
mechanism already used on this machine.

Resolved component list (confirmed live via `ResourceNames`):

| Name | Model | Notes |
|---|---|---|
| `arm` | `viam:ufactory:xArm6` | host `192.168.1.210`, `use_urdfs: true`, `ufactory-studio-proxy: true` |
| `gripper` | `viam:ufactory:gripper` | port 502, frame 105 mm from flange along +z |
| `cam` | `viam:camera:realsense` | serial `051122071371`, 1280×720, **color + depth**, frame parented to `arm` → **wrist mounted** |
| `calibration-charuco` | `viam:camera-calibration:charuco` | pose tracker on `cam`, DICT_5X5_100 |
| `table`, `ceiling` | `erh:vmodutils:obstacle` | workcell boxes; `wall-front` and `wall-side` are disabled |

## Blocking problems

1. **Only one camera is in this machine, and it is on the wrist.** The other three D435s
   are plugged into the Windows laptop, not into the host running `armfarm10`, so they
   need a second Viam machine. Until then there is no fixed camera, and the marker stop
   rule cannot work from a camera that moves 2 mm every push step. See "The other three
   cameras — plan" below.
2. **The wrist camera is already dropping frames.** The machine's logs are full of
   `[frame_callback] received color frame is too stale, age: ~1000ms` from
   `viam_realsense`, for both colour and depth. One second stale is unusable for us.
   Shrinking to 640×480 colour-only (below) is the first thing to try — it cuts roughly
   six times the pixel load.
3. **`collision_sensitivity` is `0`** — collision detection is switched off entirely.
   With a pencil driving into a stuck Jenga block, that means nothing stops the arm.
4. **Depth is on** (`sensors: ["color","depth"]`, plus `align_color_depth: true`) and the
   resolution is 1280×720, not 640×480. Three times the pixels and the depth stream both
   eat the USB 3 bandwidth we want for 15 fps video.
5. **Speed is 60 °/s**, not the 20 °/s we agreed for first tests.

Good news: **no data capture is configured on the camera**, so there is nothing to turn
off there — our script will be the only thing recording.

## The changes

Add these to the machine's `fragment_mods` entry for fragment
`859f2598-60f1-43a2-8df2-13ffbee949cc`. The existing `$set` blocks there stay as they
are; append these.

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

Notes on each:

- `speed_degs_per_sec: 20` — raise it once the aim test looks good.
- `collision_sensitivity: 3` — this is the safety net. Be aware of the trade-off: at 3
  the arm may protective-stop when it hits a *stuck* block, which is exactly the
  interesting case. If that happens often, drop to 2 rather than back to 0. Per the
  safety rules I will not auto-clear a collision error in code — the script will stop and
  tell you.
- `sensors: ["color"]` — depth off, as decided.
- `align_color_depth: false` — this currently sits in the machine's own mods set to
  `true`. With depth off it has nothing to align, so clear it (or delete that line from
  the existing mod block, which is tidier).
- `serial_number` — already handled. It comes from the fragment variable
  `cam-serial-number: 051122071371`, so it is already unique to this camera. When the
  other three cameras are added, each needs its own serial.

### Fake arm for dry testing — recommendation

**Don't bother with a fake arm yet; use `--dry-run` instead.** `push_random.py --dry-run`
makes no connection at all and prints every planned tip position, which is what we
actually need to check before touching the real arm.

If you do want a fake for motion-API smoke tests, be aware that `arm-model: "xArm6"` is
**not** a documented built-in name — the xArm models live in the registry module now, not
in `viam-server`. The fake arm takes either:

- `"arm-model": "<built-in name>"`, or
- `"model-path": "<path to a kinematics JSON on the viam-server machine>"`.

For true xArm 6 kinematics, copy `arm/xarm6_kinematics.json` from the
`viam-modules/viam-ufactory-xarm` repo onto the machine running `viam-server` and point
`model-path` at it:

```json
{
  "name": "fake-arm",
  "api": "rdk:component:arm",
  "model": "fake",
  "attributes": {
    "model-path": "/home/<user>/xarm6_kinematics.json"
  }
}
```

This goes directly in the machine's `components` list (not a fragment mod), since it is a
new component. Say the word and I can find the module's install path on the machine with
`viam machines part shell`.

## The other three cameras — plan

The three remaining D435s are plugged into **this Windows laptop**, not into the host that
runs `armfarm10`. Confirmed over USB:

| Serial | Model | USB location |
|---|---|---|
| `251643061241` | D435**i** | Port_#0005.Hub_#0002 |
| `017523022274` | D435 | Port_#0002.Hub_#0004 |
| *(no serial reported)* | D435 | Port_#0001.Hub_#0002 |

The laptop has four USB 3.10 controllers and 326 GB free, so capacity is not the problem.
Two notes: the third camera is **not reporting a serial number**, which usually means a
cable or port that did not negotiate properly — try a different cable and a different port
before anything else. And cameras 1 and 3 share Hub_#0002, so they share bandwidth; spread
them across controllers.

### Why not `viam:camera:realsense` here

The RealSense module only builds for `linux/amd64` and `linux/arm64` (confirmed in its
`meta.json`). It cannot run on Windows. `viam-server` itself *does* have a stable Windows
build, so the laptop can host a machine — just not with that module.

### Recommended: a second Viam machine on this laptop, using `webcam`

`viam-server` on Windows + three `rdk:builtin:webcam` components. The webcam model uses
`pion/mediadevices`, which has a Windows camera driver, and a RealSense enumerates on
Windows as an ordinary UVC camera for its RGB stream. Its defaults are **640×480 colour
only** — exactly what we decided, and there is no depth stream to switch off.

```json
{
  "components": [
    {
      "name": "overview-cam",
      "api": "rdk:component:camera",
      "model": "webcam",
      "attributes": { "video_path": "<id>", "width_px": 640, "height_px": 480, "frame_rate": 30 }
    },
    {
      "name": "left-cam",
      "api": "rdk:component:camera",
      "model": "webcam",
      "attributes": { "video_path": "<id>", "width_px": 640, "height_px": 480, "frame_rate": 30 }
    },
    {
      "name": "back-cam",
      "api": "rdk:component:camera",
      "model": "webcam",
      "attributes": { "video_path": "<id>", "width_px": 640, "height_px": 480, "frame_rate": 30 }
    }
  ]
}
```

`video_path` values come from the dropdown in the Viam app's camera config once
`viam-server` is running on the laptop — they cannot be known in advance. Pick the **RGB**
entry for each camera, not the Depth one.

Trade-off to accept: `webcam` has no `serial_number` attribute, so cameras are identified
by `video_path`. Note down which physical camera each path is after mounting, and re-check
after any replug.

With this, the camera roles from the plan all work and the marker stop rule is sound again,
because `overview-cam` is fixed to the bench instead of riding on the wrist:

| Role | Component | Machine |
|---|---|---|
| raised overview (stop rule) | `overview-cam` | laptop |
| side view, mid-tower height | `left-cam` | laptop |
| behind the tower, ~50 cm | `back-cam` | laptop |
| wrist | `cam` | `armfarm10` |

### Joining the two machines

Two ways; I lean to the second.

1. Add the laptop machine as a **remote** of `armfarm10`. One connection in Python, names
   arrive prefixed (`jenga-cams:back-cam`). But it means editing a shared hackathon
   machine's config.
2. **Connect to both machines from the script.** Two `RobotClient`s, cameras taken from
   whichever one owns them. About fifteen lines in `common.py`, and it touches nothing that
   other people share. Robot control still goes entirely through Viam either way.

### Still worth doing regardless: torque as a second stop signal

`DoCommand({"load": ""})` on the arm returns per-joint load. A stuck block shows up as
rising load before the tower visibly shifts, so it is a useful *independent* signal to
record even when the marker drives the stop. `torque_command` is already set to
`{"load": ""}` in `jenga_push/config.json`. Task 4's free-air baseline is what makes it
readable.

## Also noted, not blocking

- `jenga_push/config.json` now has `arm_name: "arm"`, `gripper_name: "gripper"`,
  `overview_camera: "cam"`, `record_cameras: ["cam"]`. The `overview_camera` value is a
  placeholder so the script can run at all — it is wrong for the stop rule until a fixed
  camera exists.
- `pencil_tip_offset_mm` is still `0`. The gripper frame sits **105 mm** from the flange
  along +z, so start from 105 mm plus however far the pencil tip sticks out past the
  fingers, then confirm it with the aim test.
- The existing `calibration-charuco` pose tracker uses **DICT_5X5_100**. Our code uses
  **DICT_4X4_50**. No conflict, but don't reuse that charuco board as the top-block
  marker — print a 4×4 one.
- **`ffmpeg` is not installed on this laptop.** Task 5 (continuous video per attempt)
  needs it. Install it before we get there.
- A `ViamShellDanger` shell service is enabled on the machine (fragment
  `b511adfa-...`). Handy for finding the module path above; worth knowing it is on.
