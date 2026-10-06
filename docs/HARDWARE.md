# Hardware and Viam configuration

Everything here was read off the live machine, not assumed. `../context.md` is the
authoritative current state; this file is the detail behind it.

## The machine

One Viam machine holds everything.

| | |
|---|---|
| Machine | `armfarm10` |
| Organisation | `hackathons` |
| Location | `Arm Farm` (`310sld03v2`) |
| Machine ID | `30ae4bc9-f99e-401c-9b5d-0b671c14361a` |
| Main part ID | `1702ef6d-d280-49ae-b01f-e7997cd58e0f` |
| Address | `armfarm10-main.310sld03v2.viam.cloud` |
| Host | Linux x86-64, running as root, viam-server 1.11.0, at 192.168.1.150 |
| Arm | 192.168.1.210 |

The operator is only a limited member of the `hackathons` org: `viam machines create` there
fails with `write_location` denied, and some writes are restricted.

## Cameras

Four Intel RealSense D435 (one is a D435i). All on the Linux host.

| Viam name | Role | librealsense serial | USB serial |
|---|---|---|---|
| `left-cam` | raised overview on the clamp arm, looking down at the top block. **Drives the marker stop rule** | `017322075508` | 017523022274 |
| `right-cam` | side view on the white box, lens level with mid-tower, square to the side | `243322072782` | 251643061241 (D435i) |
| `back-cam` | behind the tower, slightly off-centre | `817512070496` | 814113020973 |
| `cam` | gripper / wrist camera. Comes from the shared fragment, not ours | `051122071371` | 051323022274 |

### The two serial numbers

**The serial librealsense reports is not the serial the USB bus reports.** librealsense
reports the *product* serial; the USB descriptor reports the *ASIC* serial. The module's
`serial_number` attribute wants the **product** serial — the left column above.

Putting a USB serial in the config silently fails to match any camera. Both numbers are
printed together in the machine logs whenever a RealSense component is constructed:

```
Serial Number:        051122071371     <- what the module wants
ASIC Serial Number:   051323022274     <- what USB reports
```

The left/back pair was mislabelled once and corrected by looking at live frames from each.
`camera-check/*.jpg` holds one frame per camera for exactly that purpose.

### Placement targets

- **Overview (`left-cam`)** — raised above the tower, tilted 30–45° down, 35–45 cm from the
  tower top. Must see the ArUco marker on the top block **and** the tower's back edge. The
  stop rule depends on this one.
- **Side (`right-cam`)** — lens level with the middle of the tower, square to the tower's
  side. Must see the back edge, so a block sliding out the back is visible.
- **Back (`back-cam`)** — about 50 cm behind the tower, beyond where pushed blocks emerge.
- **Wrist (`cam`)** — angled so the pencil tip and the block face are both visible.

All cameras must stay out of the straight line between the arm and the tower's front face.
`move_to_position` plans straight lines with no obstacle avoidance.

### Marker

ArUco **DICT_4X4_50, ID 0**, printed at 22 mm, on the highest block. It gets moved onto each
newly placed block, which is fine because the code takes a fresh reference before every push.

Measured: `left-cam` sees it at **83 px wide** with the centre stable to ±1 px. The target was
25 px, so there is plenty of margin, and ±1 px of noise is what makes `marker_move_px: 3.0` a
sound threshold.

**A printed marker needs a white quiet zone around it.** Without a border the detector finds
nothing at all.

## Arm and gripper

| | |
|---|---|
| Arm model | `viam:ufactory:xArm6` |
| Gripper model | `viam:ufactory:gripper`, port 502 |
| Gripper frame | 105 mm from the flange along +z |

### The flange is not the pencil tip

This is the single most important thing in this document. `get_end_position()` and
`move_to_position()` refer to the arm's **wrist flange**, not the gripper and not the pencil.
`pencil_tip_offset_mm` is the distance from the flange face to the pencil tip along the tool
axis, currently **120 mm**.

Two separate failures came from this:

**1. IK self-collision.** A waypoint that looks reasonable as a tip position can be impossible,
because the flange sits 120 mm nearer the base. With the tower face 386 mm out, the original
`standby_distance_mm: 250` put the flange at x ≈ 16 — effectively over the arm's own base —
and IK refused:

```
all IK solutions failed constraints. Failures: { self-collision constraint:
violation between arm:link2 and gripper:case-gripper geometries: 100.00% }
```

Current waypoint distances and the flange reach they produce:

| Waypoint | Tip x | Flange reach |
|---|---|---|
| standby (30 mm back, 250 mm up) | 356 | 236 mm |
| clear (50 mm back) | 336 | 216 mm |
| start (8 mm back) | 378 | 258 mm |
| deepest (+30 mm) | 416 | 297 mm |

Keep flange reach above roughly 150 mm. `push_random.py --dry-run` prints it per waypoint and
warns below that. **Re-check these if the tower moves closer to the base.**

**2. Bad calibration from a wrist twist.** The offset is applied along whatever direction the
tool points, so rotating the wrist between calibration touches swings the computed tip. A 12°
twist is 25 mm of error at a 120 mm pencil — which is exactly why the first calibration
measured the face as 48.8 mm when the two bottom corners were 75 mm apart in the operator's
first attempt. Keep the pencil horizontal and aimed the same way for all three touches;
`calibrate.py` now reports the orientation spread and warns above 5°.

### Reading torque

```python
await arm.do_command({"load": ""})
# -> {"load": [-5.611, -1.719, -2.383, -0.071, -3.696, 0.006]}
```

Six values, one per joint. This was an open question in the brief and it works. Units are
undocumented and may be estimated from motor current, so treat it as a **relative** signal —
which is why `baseline.py` records a free-air reference to subtract.

Other useful DoCommands: `{"get_state": true}`, `{"get_error": true}`,
`{"clear_error": true}`, `{"set_speed": <deg/s>}`, `{"enter_manual_mode": true}`,
`{"exit_manual_mode": true}`.

`get_state` returns `[error_code, state]`. State 2 is idle; state 4 means the arm is in an
error state and will refuse motion commands. `get_error` returns `error info` as raw bytes;
all zeros is healthy.

### Manual mode

Manual mode is **zero-gravity mode with gravity compensation active and servos still
engaged**. The arm holds its own weight and just becomes free to move by hand — it does not
go limp or sag. Use it for the calibration touches; hand-guiding a pencil onto a block corner
is far easier than driving it there with sliders.

`manual_mode.py on` counts down 7 seconds first (`on 10` for longer), then engages.
`calibrate.py` only reads positions, so it works fine with manual mode on. `push_random.py`
commands the arm, so manual mode must be **off** — its preflight refuses to start otherwise.

## Tower and blocks

**The blocks are not standard Jenga.**

| | this set | standard |
|---|---|---|
| length | 48.9 mm | 75 mm |
| width | 16.3 mm | 25 mm |
| height | 13.6 mm | 15 mm |

Measured from the calibration touches: the face spans 48.9 mm between the two touched bottom
corners, which is 3 × 16.3; the height came from 122.4 mm of tower over 9 layers. The
length:width ratio is exactly 3.0, as a Jenga set should be.

This matters because `block_width_mm` positions the left and right slots —
`offset = (slot - 1) × block_width`. Leaving it at 25 mm would aim 8.7 mm outboard of where
those blocks actually are and miss them entirely.

`push_depth_mm` is **30**, scaled down from the 75 mm design's 50 mm so the same fraction of
the block is pushed out, leaving 18.9 mm still in the tower. It also keeps the gripper about
15 mm clear of the tower face at full depth, given roughly 60 mm of pencil protruding past
the fingers.

### The platform

The tower stands on a board taped to a basket. `table_z` in the code means the **platform
top**, which `calibrate.py` derives from the two touched bottom corners — no code change was
needed for the platform.

`min_push_height_mm` is **0**. The platform lets the gripper body hang below platform level in
free air, so every layer including layer 1 is reachable and height is no longer the limiting
constraint. A fresh 10-layer tower offers **15 pushable blocks** — layers 1, 3, 5, 7, 9 × 3
slots. Layer 10 is the top full layer, which Jenga rules exclude.

The constraint that replaced the vertical one is horizontal: at layer 1 the pencil axis is
only 6.8 mm above the platform, so **the platform must not extend forward of the tower face**
or the gripper will hit it.

## How the Viam config is structured

Almost nothing is configured directly on the part. `arm`, `gripper` and `cam` all come from
**fragment `859f2598-60f1-43a2-8df2-13ffbee949cc`**; the part carries only overrides under
`fragment_mods`.

Other fragments:

| ID | What it provides |
|---|---|
| `01ca42e4-78b9-425c-ae75-1101b9a7f3e8` | table / wall / ceiling obstacle boxes. `wall-front` and `wall-side` are disabled |
| `b511adfa-80ab-4a70-9bd5-fbb14696b17e` | the `ViamShellDanger` shell service, which is how files get read off the host |

### Changing a fragment-provided attribute

`viam resource update` **refuses** them:

```
Error: Resource "cam" not found in part config
```

And no CLI command writes `fragment_mods` at all. So **`jenga_push/patch_arm_config.py` is
the only working path.** It goes through the app API (`AppClient.update_robot_part`), backs
the config up first, is idempotent, and dry-runs by default:

```
python patch_arm_config.py            # show the diff
python patch_arm_config.py --apply    # write it
```

Components we add ourselves (`left-cam`, `right-cam`, `back-cam`) live in the part's own
`components`, so `viam machines part add-resource` and `viam resource update` do work on
those.

### What has been applied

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

Before this, collision detection was **off** (`collision_sensitivity: 0`), the arm ran at
60 °/s, and the wrist camera was pushing 1280×720 plus a 1.8 MB depth frame per grab.

| | before | after |
|---|---|---|
| wrist camera, one `get_images` | 2811 ms | **57 ms** |
| wrist camera output | 1280×720 + 1.8 MB depth | 640×480 colour, 35 kB |
| all four cameras together | 6.8–7.8 fps | **10.9–13.0 fps** |
| worst-case grab latency | 704–896 ms | 136–207 ms |

The three cameras we added are each `640×480`, `"sensors": ["color"]`, with their own
`serial_number`. Viam data capture is **off** for all cameras — it was never configured, and
our own scripts do the recording.

Pre-change config is backed up to `jenga_push/armfarm10-config-backup.json`. Raw pulls are in
`viam-config.json`, `viam-config.baseline.json` and `fragments/`.

## Arm attribute reference

From the module docs, for the values we care about:

| Attribute | Range | Ours |
|---|---|---|
| `host` | arm IP, required | 192.168.1.210 |
| `speed_degs_per_sec` | 3–180, default 60 | 20 |
| `collision_sensitivity` | 0 (off) to 5 (highest), default 3 | 3 |
| `use_urdfs` | builds the kinematic model from URDF with mesh collision geometries | true |

`use_urdfs: true` is why self-collision checking is strict enough to have caught the standby
problem rather than letting the arm fold into itself.

## Known hardware oddity

librealsense reports **5 devices for 4 physical cameras**, and the one at index 2 fails:

```
Failed to access device at index 2: set_xu(...). xioctl(UVCIOC_CTRL_QUERY) failed
on control 1 Last Error: Connection timed out
```

Discovery still produced 4 usable configs and all four named cameras work. Not diagnosed.
