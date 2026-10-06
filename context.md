# Jenga push-and-record — session context

Last updated 2026-10-06. Read this first in a new session, then `claude-code-prompt.md` for
the original brief and the user's later update list.

## What we're building

An xArm 6 holding a pencil pushes one random allowed Jenga block out of the tower's front
face in 2 mm steps, up to 50 mm, stopping early if the tower moves. Every attempt is
photographed from all four cameras and labelled by the user with one keypress. A person
pulls the block out the back and stacks it on top. Repeat for hundreds of attempts. The
data later trains a model that predicts which blocks will slide. **Data quality over
speed.** Robot control goes only through Viam (hackathon rule).

## Current hardware state — all verified live, not assumed

**Machine `armfarm10`** — org `hackathons`, location `Arm Farm` (`310sld03v2`).
Machine id `30ae4bc9-f99e-401c-9b5d-0b671c14361a`,
main part id `1702ef6d-d280-49ae-b01f-e7997cd58e0f`.
Address `armfarm10-main.310sld03v2.viam.cloud`.
Host is **Linux x86-64 running as root**, viam-server 1.11.0, at 192.168.1.150.
The arm itself is at 192.168.1.210.

Everything is on this one machine.

| Viam name | Role | librealsense serial | USB serial |
|---|---|---|---|
| `left-cam` | **raised overview** on the clamp arm, looking down at the top block — drives the marker stop rule | `017322075508` | 017523022274 |
| `right-cam` | side view on the white box, lens level with mid-tower, square to the tower's side | `243322072782` | 251643061241 (D435i) |
| `back-cam` | behind the tower, slightly off-centre | `817512070496` | 814113020973 |
| `cam` | gripper / wrist camera (comes from the fragment, not ours) | `051122071371` | 051323022274 |
| `arm` | `viam:ufactory:xArm6` | — | — |
| `gripper` | `viam:ufactory:gripper`, frame 105 mm from the flange along +z | — | — |

**The librealsense serial is NOT the serial the USB bus reports.** This cost real time.
librealsense reports the *product* serial; the USB descriptor reports the *ASIC* serial. The
module's `serial_number` attribute wants the product serial. Both are printed together in
the module's log when a camera component is constructed.

### How the machine is built — read before editing its config

Almost nothing is configured directly on the part. `arm`, `gripper` and `cam` all come from
**fragment `859f2598-60f1-43a2-8df2-13ffbee949cc`**; the part only carries overrides in
`fragment_mods`. Two more fragments: `01ca42e4-...` (table/wall/ceiling obstacle boxes, with
`wall-front` and `wall-side` disabled) and `b511adfa-...` (the `ViamShellDanger` shell
service, which is how we read files off the host).

Consequences, learned the hard way:

- `viam resource update` **refuses** fragment-provided resources ("Resource not found in
  part config"), and the CLI has **no** command that writes `fragment_mods`.
- To change `arm` or `cam` attributes, use **`jenga_push/patch_arm_config.py`**, which goes
  through the app API (`AppClient.update_robot_part`). It backs the config up first, is
  idempotent, and has a dry-run by default (`--apply` to write). This is the only working
  path.
- New components we add ourselves (`left-cam`, `right-cam`, `back-cam`) *are* in the part's
  own `components`, so `viam machines part add-resource` + `viam resource update` work on
  those.

### Config already applied to armfarm10

Added to the `859f2598` fragment mods:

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

Before: collision detection was **off** (`collision_sensitivity: 0`), arm ran at 60 °/s, and
the wrist camera took **2811 ms** per `get_images` at 1280×720 plus a 1.8 MB depth frame.
After: wrist camera **57 ms**, and all four cameras together went from 6.8–7.8 fps to
**10.9–13.0 fps**. Viam data capture is off for all cameras (it was never configured).

Backup of the pre-change config: `jenga_push/armfarm10-config-backup.json`. Earlier raw
pulls: `viam-config.json`, `viam-config.baseline.json`, `fragments/*.json`.

## Verified working

- Arm: `get_end_position`, `get_joint_positions`.
- **Torque: `DoCommand({"load": ""})` returns six per-joint values.** e.g.
  `[-5.611, -1.719, -2.383, -0.071, -3.696, 0.006]`. This was an open question in the brief;
  it works.
- Gripper found.
- All four cameras at 640×480 colour-only JPEG.
- Marker: ID 0 detected by `left-cam` at **83 px wide**, centre stable to ±1 px. That's well
  past the 25 px target and means `marker_move_px: 3.0` is a sane threshold.
- `--dry-run` exercised against a synthetic tower; geometry, Jenga rules and push steps all
  correct.

## Tooling

- Viam CLI at `C:\Users\patni\bin\viam.exe` (v1.10.0; v1.11.0 exists, harmless), on PATH for
  new shells, logged in as the user.
- Credentials in **`jenga_push/viam.env`** (gitignored), read automatically by
  `common.load_env_file()`. Keys exist for both machines.
- Python 3.14, `viam-sdk` 0.83.1, `opencv-python` **pinned <5** — pip wants 5.0 but the
  ArUco calls target the 4.x API.
- `ffmpeg` installed at
  `AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg.../bin/ffmpeg.exe`. PATH needs a new
  shell, so prefer resolving it explicitly in code.

## Code state

- `config.json` — real part names; `overview_camera: left-cam`;
  `record_cameras: [left-cam, right-cam, back-cam, cam]`; a `cameras` map saying which
  machine holds each (all `arm` now); `pencil_tip_offset_mm: 120`; `marker_id: 0`;
  `default_layers: 10`; `torque_command: {"load": ""}`. Original kept as `config.json.orig`.
- `common.py` — added `load_env_file()`, multi-machine `connect(which)`,
  `connect_machines()`, `close_machines()`, `camera_machine()`, `machines_needed()`;
  `get_cameras(robots, cfg, names)` routes each camera to its machine. The multi-machine
  plumbing is kept even though everything is on one machine now — it costs nothing and the
  split could come back.
- `check_setup.py` — read-only smoke test. Arm pose/joints, torque reply, per-camera size /
  MIME / latency, free disk, ffmpeg presence, then all cameras hammered together for real
  per-camera fps. Never moves the arm.
- `check_marker.py` — live marker check for aiming the overview camera. Prints found/not and
  width in px once a second. `--camera`, `--interval`, `--save`.
- `patch_arm_config.py` — the only way to edit fragment-provided attributes.
- `tower.py` — layer defaults now 10.
- `calibrate.py` — layer prompt defaults from `config.default_layers`; **saves
  `pencil_tip_offset_mm` into calibration.json**.
- `push_random.py` — refuses to run if calibration's pencil offset disagrees with config's;
  `--dry-run` now prints the allowed-block list with a count and each block's height above
  the platform; `read_torque()` returns the plain list, not the dict.

## Gotchas that will bite again

1. **Import resource types before connecting.** The Python SDK's resource manager only
   registers subtypes it has already imported. `Arm.from_robot` threw
   `ResourceNotFoundError('arm','arm')` while the arm was plainly in `resource_names`,
   purely because `from viam.components.arm import Arm` ran after the client connected.
   `common.py` imports `Camera` at module level, which is why cameras never showed this.
2. **Bash heredocs eat backslashes here.** `\v`, `\g`, `\e` in a heredoc'd Python string got
   mangled twice, once silently corrupting a `.bat` file (`C:\etc\viam.json` →
   `C:\etc` + vertical tab) and once producing an unterminated f-string. Build backslashes
   with `chr(92)`, or use the Write tool for anything containing them.
3. **Printed ArUco markers need a white quiet zone.** Without a border the detector returns
   nothing at all — verified both ways.
4. **Config changes cause a brief reconfigure.** `check_setup.py` failed twice with the arm
   "missing" simply because it connected mid-rebuild. Re-run before believing it.
5. **`viam machines part logs` rejects `--start` together with `--count`** unless `--end` is
   also given. The error is easy to swallow with a grep and look like "no output".
6. The RealSense module is **linux/amd64 + linux/arm64 only**. It cannot run on Windows.
   `find-webcams` is also not built for Windows. `viam-server` itself does have a Windows
   build, but when installed as a SYSTEM service its `webcam` components build fine and then
   return "no frames available to read" — almost certainly Windows blocking camera access for
   background services. This is why all cameras moved to the Linux host.
7. librealsense reports **5** devices for 4 physical cameras, and one (index 2) fails with
   `xioctl(UVCIOC_CTRL_QUERY) ... Connection timed out`. It did not stop any of the four
   named cameras from working, but it's noise in the logs and worth remembering.

## Leftovers on the user's own machine

`jenga-cams` (machine `841da691-7062-4054-bdac-b1024f35bfe8`, part
`e508f8e1-3a71-46e4-adb0-2ebf898271c1`, in *Nayansh's Org*) was created when the cameras
were still on the Windows laptop, and still has a `cam-probe` webcam component. It is
unused now and can be deleted. Note the user is only a limited member of the `hackathons`
org — `viam machines create` there fails with `write_location` denied.

## Not built yet

In rough priority order:

1. **`--baseline`** — same push motion in mid-air beside the tower with no block, per-step
   torques saved to `data/baselines/`. Needed to make the torque numbers readable.
2. **Continuous video per attempt** — background recorder, every camera up to 15 fps into
   `ffmpeg` (libx264, CRF 23, preset veryfast, yuv420p, keyframe ~every 30), writing
   `video_<cam>.mp4` plus `video_<cam>_timestamps.csv` (frame index, wall-clock — fps will
   not be steady). Must never block the push; drop frames and log it. Plus `arm_log.csv` at
   ~20 Hz with time, joints, flange pose and load. Plus `--no-video`.
3. **Storage guard** — print attempt folder size and free disk after each attempt; warn
   under 15 GB, refuse to start under 5 GB; after 10 real attempts report mean size and how
   many more fit. The user says ~60 GB free is the budget to plan against (this laptop
   currently shows 325 GB, so confirm which number matters).
4. **Arm occlusion of the marker.** The arm can pass between `left-cam` and the marker
   mid-push, which would read as a false "tower moved". Not handled yet. Options: ignore a
   single lost frame (the code already tolerates one, stopping after two), or mask the region
   the arm sweeps through.

## Open questions for the user

- Confirm the three camera Viam names map to the right physical cameras. Current belief:
  `left-cam` = clamp-arm overview, `right-cam` = white-box side view, `back-cam` = behind.
  The left/back pair was already swapped once.
- `min_push_height_mm` is still 50, measured from the platform top. The user owes a lowest
  safe push height. At 50 with 15 mm layers, the lowest offered layer is 5 — layers 1 and 3
  are excluded as too low.
- How far the pencil sticks out past the gripper fingers. If that is less than
  `push_depth_mm + 15`, lower `push_depth_mm` so the gripper never touches the tower. The
  user said ~60 mm against a 50 mm push, which leaves only ~10 mm — worth reducing
  `push_depth_mm` to about 45.
- `pencil_tip_offset_mm` is 120 per the user's latest measurement, but they earlier described
  60 mm of pencil past the gripper, which with the 105 mm gripper frame implies ~165. 120 is
  in use. If it is too small the pencil drives deeper than intended, so **the aim test must
  pass before any real push.**

## Safety rules, still in force

Never move the real arm without the user confirming in chat, each session. Slow speed first.
Nobody's hands in the workspace while it moves. If the arm protective-stops on a collision,
**do not auto-clear the error in code** — tell the user. Never delete or overwrite anything
in `data/`.
