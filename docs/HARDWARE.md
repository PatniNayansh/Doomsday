# Hardware and Viam setup

Everything here was verified live against the machine on 2026-10-06, not assumed. If a number
here disagrees with `context.md`, `context.md` wins — it is the state file.

## The machine

Everything is on one Viam machine. There is no second machine any more.

| | |
|---|---|
| Machine name | `armfarm10` |
| Org | `hackathons` (`6d6c7293-bc67-43e4-9c8b-31c76aac27d3`) |
| Location | `Arm Farm` (`310sld03v2`) |
| Machine id | `30ae4bc9-f99e-401c-9b5d-0b671c14361a` |
| Main part id | `1702ef6d-d280-49ae-b01f-e7997cd58e0f` |
| Address | `armfarm10-main.310sld03v2.viam.cloud` |

The host running `viam-server` is **Linux x86-64, running as root**, viam-server 1.11.0, at
192.168.1.150. The arm's own controller is at 192.168.1.210.

This is a **shared hackathon machine**. The operator is only a limited member of the
`hackathons` org: `viam machines create` there fails with `write_location` denied, and API
keys may have to come from the machine's CONNECT tab instead of `viam machines api-key create`.

Tooling on the operator laptop: Viam CLI at `C:\Users\patni\bin\viam.exe` (v1.10.0),
Python 3.14, `viam-sdk` 0.83.1, `opencv-python` pinned `<5`, `ffmpeg` installed under
`AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg.../bin/ffmpeg.exe`.

## Cameras

Four Intel RealSense cameras, all on the Linux host, all configured 640x480 colour only.

| Viam name | Physical role | librealsense serial | USB serial |
|---|---|---|---|
| `left-cam` | **Raised overview** on the clamp arm, looking down at the top block. Drives the marker stop rule. | `017322075508` | `017523022274` |
| `right-cam` | Side view on the white box, lens level with mid-tower, square to the tower's side. | `243322072782` | `251643061241` (D435**i**) |
| `back-cam` | Behind the tower, slightly off-centre. | `817512070496` | `814113020973` |
| `cam` | Gripper / wrist camera. Comes from the fragment, not from our config. | `051122071371` | `051323022274` |

`left-cam`, `right-cam` and `back-cam` are in the part's **own** `components` list — we added
them. `cam` comes from a fragment. That distinction matters a lot; see
[Editing this machine's config](#editing-this-machines-config).

### The librealsense serial is not the USB serial

This cost real time, so read it twice.

- **librealsense reports the *product* serial.** That is the one the RealSense module's
  `serial_number` attribute wants.
- **The USB descriptor reports the *ASIC* serial.** That is what Windows Device Manager, and
  anything else enumerating the USB bus, will show you.

They are different strings for the same camera. Put the ASIC serial in `serial_number` and the
component either builds against the wrong camera or does not build at all.

Where to find the right one:

- The RealSense module prints **both together** in the machine's logs when a camera component
  is constructed. This is the most reliable source.
- In the Viam app's discovery-service TEST panel, use the field called **Serial Number**, not
  **ASIC Serial Number**.

### Camera placement targets

From the original brief. Note the brief's left/right naming is the opposite of the Viam
component names that ended up being used, so read by role, not by name.

| Role | Target |
|---|---|
| Raised overview (stop rule) | Up and angled down at 30–45 deg, seeing both the ArUco marker on top of the tower and the tower's back edge. |
| Side view | Mid-tower height, square to the tower's side. ~40 cm away mounted portrait, ~65 cm landscape. Must see the back edge so a block sliding out the back is visible. |
| Back | ~50 cm behind the tower, beyond where pushed blocks come out. |
| Wrist | Angled so the pencil tip and the block face are both visible. |
| All | Out of the arm's straight-line path in front of the tower. There is no obstacle avoidance. |

There is **no camera directly above the tower**. The raised overview is the substitute, which
is why it has to be fixed to the bench and not on the wrist — a wrist camera moves 2 mm every
push step, so the marker stop rule cannot work from it.

D435 limits, from Intel's product page: colour 69 x 42 deg field of view, rolling shutter,
30 fps max colour, depth minimum ~28 cm, USB-C 3.1 Gen 1. The RealSense module logs a warning
if a camera falls back to USB 2.

## Arm and gripper

| Component | Model | Notes |
|---|---|---|
| `arm` | `viam:ufactory:xArm6` | `host: 192.168.1.210`, `use_urdfs: true`, `ufactory-studio-proxy: true` |
| `gripper` | `viam:ufactory:gripper` | port 502, frame **105 mm from the flange along +z** |

### The 105 mm gripper frame offset

`arm.get_end_position()` and `arm.move_to_position()` refer to the arm's **wrist flange** —
the flat metal face the gripper bolts to. Not the gripper, and not the pencil tip.

`config.json` → `pencil_tip_offset_mm` is the distance from that flange face to the pencil tip
along the tool axis. Because the gripper's own frame already sits 105 mm out from the flange,
this value must be **105 mm plus however far the pencil tip sticks out past the fingers**.

It is currently **120 mm**, which implies only ~15 mm of pencil past the gripper frame. The
operator has separately described ~60 mm of pencil past the fingers, which would imply ~165 mm.
**This is unresolved.** `calibrate.py` stores the offset it used into `calibration.json` and
`push_random.py` refuses to run if the two disagree, but neither can tell you the true number.
The aim test is the only check. If the offset is too small the pencil drives deeper than
intended.

Related open item: if the pencil sticks out less than `push_depth_mm + 15` (currently
50 + 15 = 65 mm), the gripper body will touch the tower. At ~60 mm of pencil there is only
~10 mm of margin, so `push_depth_mm` should probably come down to about 45.

### Arm attributes and DoCommands

From the xArm module (`viam-modules/viam-ufactory-xarm`):

| Attribute | Range / default |
|---|---|
| `host` | Arm IP. Required. |
| `speed_degs_per_sec` | 3–180, default 60. Set to **20** here. |
| `acceleration_degs_per_sec_per_sec` | — |
| `collision_sensitivity` | 0 (off) to 5 (highest), module default 3. Set to **3** here. |

DoCommands:

| Command | Effect |
|---|---|
| `{"load": ""}` | Returns `{"load": [one value per joint]}`. **This is how joint torque is read.** Verified on the real arm: six values, e.g. `[-5.611, -1.719, -2.383, -0.071, -3.696, 0.006]`. Units and whether it is estimated from motor current are undocumented — treat it as a relative signal. |
| `{"get_state": true}` | Arm state. |
| `{"get_error": true}` | Current error. |
| `{"clear_error": true}` | Clears a collision stop. **Operator only — never automatic.** |
| `{"set_speed": <deg/s>}` | Speed. |
| `{"enter_manual_mode": true}` / `{"exit_manual_mode": true}` | Manual mode. |

`move_to_position` moves in a **straight line with no obstacle avoidance**, per Viam's arm API.
Every move the scripts make is therefore a straight line in free space in front of the tower.

Orientation is Viam's orientation vector: `o_x`, `o_y`, `o_z` is where the tool points,
`theta` is roll in degrees.

## How this machine is built — fragments

Almost nothing is configured directly on the part.

| Fragment | Provides |
|---|---|
| `859f2598-60f1-43a2-8df2-13ffbee949cc` | `arm`, `gripper`, `cam` |
| `01ca42e4-78b9-425c-ae75-1101b9a7f3e8` | Workcell obstacle boxes: `table`, `ceiling`, and `wall-front` / `wall-side` which are **disabled** |
| `b511adfa-80ab-4a70-9bd5-fbb14696b17e` | The `ViamShellDanger` shell service — this is how files are read off the host |

The part itself carries only **overrides** under `fragment_mods`, plus the three cameras we
added and a `calibration-charuco` component.

`calibration-charuco` is `viam:camera-calibration:charuco`, a pose tracker on `cam` using
**DICT_5X5_100**. Our code uses **DICT_4X4_50**. No conflict, but do not reuse that charuco
board as the top-block marker — print a 4x4 one.

Raw copies of all three fragments are in `fragments/`.

### Editing this machine's config

Because `arm`, `gripper` and `cam` come from a fragment, you cannot edit their attributes the
normal way:

- Editing the component attributes in the JSON editor does not stick — the fragment overwrites
  them. Changes have to be **fragment mods**.
- `viam resource update` **refuses** fragment-provided resources, with
  `Resource not found in part config`.
- The Viam CLI has **no command at all** that writes `fragment_mods`.

So there is exactly one working path: **`jenga_push/patch_arm_config.py`**, which goes through
the app API (`AppClient.update_robot_part`). It backs the current config up to
`armfarm10-config-backup.json` first, it is idempotent (it strips the keys it is about to set
out of any existing `$set` block), and it dry-runs by default — pass `--apply` to write. It
also prints whether everything outside `fragment_mods` came through unchanged.

The three cameras we added ourselves **are** in the part's own `components`, so
`viam machines part add-resource` and `viam resource update` do work on those.

### The config that was applied

Appended to the `859f2598` fragment's mods:

```json
{"$set": {
  "components.arm.attributes.speed_degs_per_sec": 20,
  "components.arm.attributes.collision_sensitivity": 3,
  "components.cam.attributes.sensors": ["color"],
  "components.cam.attributes.width_px": 640,
  "components.cam.attributes.height_px": 480,
  "components.cam.attributes.align_color_depth": false
}}
```

What each one fixes:

- `speed_degs_per_sec: 20` — was 60. Raise it once the aim test looks good.
- `collision_sensitivity: 3` — was **0**, meaning collision detection was switched off
  entirely. With a pencil driving into a stuck block, nothing would have stopped the arm.
  The trade-off: at 3 the arm may protective-stop when it hits a stuck block, which is exactly
  the interesting case. If that happens often, drop to 2 — not back to 0.
- `sensors: ["color"]` — depth off, as decided. Movement is measured from colour images and
  the marker. It also frees USB bandwidth.
- `width_px` / `height_px` 640x480 — was 1280x720.
- `align_color_depth: false` — it was `true` in the machine's own mods. With depth off there
  is nothing to align.

`cam`'s `serial_number` needed no change: it comes from the fragment variable
`cam-serial-number: 051122071371`.

### Measured effect

| | Before | After |
|---|---|---|
| Wrist camera `get_images` | **2811 ms** at 1280x720, plus a 1.8 MB depth frame | **57 ms** |
| All four cameras together | 6.8–7.8 fps | **10.9–13.0 fps** |
| Arm speed | 60 deg/s | 20 deg/s |
| Collision detection | off (`collision_sensitivity: 0`) | on at 3 |

Before the change the machine's logs were full of
`[frame_callback] received color frame is too stale, age: ~1000ms` from `viam_realsense`, for
both colour and depth. One-second-stale frames are unusable for a 2 mm-step stop rule.

**Viam data capture is off for all four cameras** — it was never configured. Leave it off: our
script records everything itself, and Viam's capture would double the storage. (For reference,
Viam data capture writes to `~/.viam/capture`, syncs to the cloud, and deletes the local copy
after upload.)

## Verified working

- `arm.get_end_position()`, `arm.get_joint_positions()`.
- Torque via `do_command({"load": ""})` — six per-joint values. This was an open question in
  the brief; it works.
- `gripper` found.
- All four cameras, 640x480, colour-only JPEG.
- ArUco marker ID 0 detected by `left-cam` at **83 px wide**, centre stable to +/-1 px. The
  target was 25 px, so `marker_move_px: 3.0` is a sane threshold.
- `push_random.py --dry-run` against a synthetic tower: geometry, Jenga rules and push steps
  all correct.

## Tower and consumables

| | |
|---|---|
| Tower | 10 layers on a **raised platform**, 3 blocks per layer, layers alternate 90 deg |
| Block | ~15 x 25 x 75 mm. Measured layer height should come out 13–17 mm, face width 68–82 mm |
| `table_z` in the code | The **platform top**, not the table. `calibrate.py` derives it from the two touched bottom corners. |
| Pusher | A pencil held in the gripper |
| Marker | ArUco 4x4 dictionary (DICT_4X4_50), ID 0, on the top block. Generate at chev.me/arucogen, "4x4 (50)". **It needs a white quiet zone around it.** |

The original brief described a full 18-layer, 54-block tower on a table. The rig as built is
10 layers on a platform, and `config.json` → `default_layers` is 10.

Push is from the **front face only** — the face pointing at the arm. Only every other layer
points at the arm, so only every other layer is pushable. To use the others, rotate the tower
90 deg on an alternate rebuild and rerun `calibrate.py`.

`min_push_height_mm` is 50, measured from the platform top. At 15 mm layers that makes layer 5
the lowest offered block; layers 1 and 3 are excluded as too low. **A lowest safe push height
has not been confirmed by the operator.**
