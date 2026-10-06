# Troubleshooting

Symptom → cause → fix. Everything here actually happened; nothing is hypothetical.

## First things to check

```
python manual_mode.py state        # manual mode, arm state, error code, flange pose
python check_setup.py              # arm, all cameras, frame rates, disk, ffmpeg. Read-only
python check_marker.py             # is the marker visible, and how big
python push_random.py --dry-run    # geometry, allowed blocks, flange reach. No connection
```

`manual_mode.py state` answers most "why won't it move" questions in one call. A healthy arm
reads `state: [0.0, 2.0]` and `error info: [0.0, 0.0, 0.0]`.

---

## Arm and motion

### `all IK solutions failed constraints ... self-collision constraint: violation between arm:link2 and gripper:case-gripper geometries: 100.00%`

**Cause.** The target put the arm's **flange** too near its own base, so it had to fold onto
itself. The arm reports and accepts flange positions, and the flange always sits
`pencil_tip_offset_mm` nearer the base than the pencil tip. A waypoint that looks perfectly
reasonable as a tip position can therefore be impossible.

The real instance: `standby_distance_mm: 250` with the tower face 386 mm out and a 120 mm
pencil put the flange at x ≈ 16, essentially over the base.

**Fix.** Keep flange reach above roughly 150 mm. `push_random.py --dry-run` now prints flange
reach for every waypoint and warns below that. Current values are standby 30 mm back / 250 mm
up and clear 50 mm back, which hold reach between 216 and 297 mm. Nothing moved during this
failure — IK refused outright — so the arm is never at risk from it.

### `GRPCError: (<Status.CANCELLED: 1>, 'context canceled')` during a move

**Cause.** Not root-caused. Something else took the arm part way through the move. Immediately
afterwards the arm was healthy (manual mode off, state idle, no errors, not moving) and no
stale Viam client existed. The most likely candidate is the arm's **TEST / CONTROL panel left
open in the Viam app**, which polls the arm and can issue commands.

**Fix.** Close the app's arm panel before running scripts. `go()` now retries once
automatically and prints `(the move was cancelled by something else touching the arm -
retrying once)`. If it fails twice in a row, pull the machine logs and find who else is
commanding the arm.

### The arm refuses all motion commands

**Symptom.** `get_state` second element is `4`; `get_error` shows a non-zero code.

**Cause.** A collision or other fault. `collision_sensitivity` is now 3, so contact that used
to be forced straight through will protective-stop instead. That is the safety net working as
intended, not a regression.

**Fix.** Remove whatever the arm is pressing against *first*, then clear deliberately:

```python
await arm.do_command({"clear_error": True})
```

**Never clear this automatically in code.** Tell the operator, who checks the tower and the
pencil first. If protective stops happen constantly on genuinely stuck blocks, drop
`collision_sensitivity` to 2 — never back to 0.

### `Not starting.` with a `PROBLEM:` line

The preflight in `push_random.py` refused. It checks two things: manual mode must be off, and
the arm must not be in an error state. The message says which. Run
`python manual_mode.py off`, or clear the error as above.

### The arm feels loose, or motion commands get cancelled instantly

Manual mode is still on. `python manual_mode.py off`. Note that manual mode is zero-gravity
mode with servos engaged and gravity compensation active — the arm holds its own weight, so
"loose" means hand-movable, not sagging.

### Gripper hits the platform on a low push

At layer 1 the pencil axis is only 6.8 mm above the platform top, so the gripper body sits
*below* platform level. At full push depth the gripper's front face is about 15 mm in front of
the tower. If the platform board extends forward of the tower's front face, the gripper will
hit it.

**Fix.** The board's front edge must be flush with the tower face or behind it. Check this
before the first layer-1 or layer-3 push; the aim test will reveal it before any real contact.

---

## Calibration

### Face width or layer height is plausible but wrong

**Cause.** The wrist was rotated between the three touch points. The pencil offset is applied
along whatever direction the tool points, so twisting between touches swings the computed tip
position by up to the pencil length. **12° of twist is 25 mm of error at a 120 mm pencil** —
which is exactly the size of the discrepancy in the first real calibration.

**Fix.** Pick one orientation — pencil horizontal, pointing straight at the front face — and
hold it through all three touches. **Move the arm, do not rotate it.** For the top surface,
bring the pencil in horizontally and lower it until the tip touches; do not tip the pencil
downward. `calibrate.py` now prints:

```
Tool orientation varied by X deg across the three touches (want < 5).
```

and estimates the resulting error in mm when it exceeds 5°. It also saves the raw flange poses
as `touched_flange` so a bad calibration can be diagnosed after the fact.

### `PROBLEM: face width ... does not match 3 x block_width_mm`

**Cause.** Either a mis-touched corner, or the block size in `config.json` is wrong. The checks
used to hardcode standard Jenga (75 mm face, 15 mm layers) and so failed on every
correctly-measured smaller set.

**Fix.** The checks now derive from `block_width_mm` and `block_height_mm`, and the message
reports the width your tower actually implies. This set is 48.9 × 16.3 × 13.6 mm. Set the
block size in config, not the checks. Also confirm the layer count — answering 10 when 9 are
standing produces a layer height that is 10% low and looks like a bad touch.

### `PROBLEM: block_height_mm is not set in config.json`

The layer-height check needs it. Add it; for this set it is 13.6.

### `Pencil length disagrees: calibration.json says X mm, config.json says Y mm`

**Cause.** The pencil length is baked into every target position, so a calibration taken with a
different pencil aims the tip somewhere else entirely. The guard refuses rather than letting
you push based on stale geometry.

**Fix.** Re-run `python calibrate.py`. Whichever number is right, the calibration no longer
matches the tool.

### `calibration.json has no pencil_tip_offset_mm`

It predates the guard. Re-run `calibrate.py`.

### `No calibration.json. Run: python calibrate.py`

Calibration has to come **first**, including before `--dry-run`, which loads it. The usual
"dry run first" order does not apply here.

---

## Cameras

### A camera builds but returns no usable frames, or `serial_number` matches nothing

**Cause.** You used the USB serial. **librealsense reports the *product* serial; the USB
descriptor reports the *ASIC* serial, and they differ for every camera.** The module's
`serial_number` wants the product serial.

**Fix.** Read the right one from the machine logs when a RealSense component is constructed —
both are printed together:

```
Serial Number:        051122071371     <- use this
ASIC Serial Number:   051323022274     <- not this
```

The correct mapping for this rig is in `HARDWARE.md`.

### The marker is never detected

**Cause.** No white quiet zone around the printed marker. Without a border the ArUco detector
returns nothing at all — confirmed both ways in a round-trip test.

**Fix.** Reprint with a white margin. Then `python check_marker.py` should report 25+ px wide,
found every frame. This rig reads 83 px.

### Cameras are slow, or everything is stale by a second

**Cause.** Resolution and depth. The wrist camera at 1280×720 with a depth stream took 2811 ms
per `get_images` and dragged all four cameras down to under 8 fps.

**Fix.** `"sensors": ["color"]`, `width_px: 640`, `height_px: 480` on every camera. That took
the wrist camera to 57 ms and all four together to 11–13 fps. For `cam` this must go through
`patch_arm_config.py` — see below.

### `[frame_callback] received color frame is too stale, age: ~1000ms` in the logs

Same cause as above. It is a symptom of bandwidth, not a broken camera.

### `no frames available to read` from a `webcam` component on Windows

**Cause.** viam-server installed as a Windows SYSTEM service cannot open cameras — Windows
blocks camera access for background services. The component builds fine and then yields
nothing, which makes it look like a configuration problem.

**Fix.** There isn't a good one. The RealSense module is **linux/amd64 and linux/arm64 only**
(so is `find-webcams`), which is why every camera on this rig moved to the Linux host. Do not
spend time on the Windows path.

### librealsense reports 5 devices for 4 cameras, one failing

```
Failed to access device at index 2: set_xu(...). xioctl(UVCIOC_CTRL_QUERY) failed
on control 1 Last Error: Connection timed out
```

Not diagnosed. Discovery still produced 4 usable configs and all four named cameras work. Noise
in the logs; ignore unless a named camera actually fails.

---

## Viam config and CLI

### `Error: Resource "cam" not found in part config` from `viam resource update`

**Cause.** `arm`, `gripper` and `cam` come from a shared fragment, not from the part's own
config. `viam resource update` only touches part-level resources, and **no CLI command writes
`fragment_mods` at all.**

**Fix.** Use `jenga_push/patch_arm_config.py`, which goes through the app API. It dry-runs by
default and backs up the config first. Components added by us (`left-cam`, `right-cam`,
`back-cam`) *are* part-level, so the CLI works on those.

Related: `viam resource update` **replaces** a resource's whole attribute block rather than
merging, so always send the complete set you want.

### A component looks missing right after a config change

**Cause.** A config change triggers a brief reconfigure, during which components are genuinely
absent from the resource list. `check_setup.py` failed twice for this reason alone and looked
like a real fault.

**Fix.** Wait a few seconds and re-run before believing it.

### `viam machines part logs` returns nothing

**Cause.** `--start` together with `--count` and no `--end` is rejected:

> specifying both a start time and a count without an end time is not supported

Piping straight into `grep` swallows the error and it looks like empty output.

**Fix.** Give either a start *and* an end, or just `--count` for recent logs. And check the raw
output before filtering.

### `viam machines create` fails with `write_location` denied

The account is only a limited member of that organisation. Create the machine in your own org,
or ask an admin.

---

## Python environment

### `ResourceNotFoundError('arm', 'arm')` while the arm is plainly in `resource_names`

**Cause.** The Viam Python SDK's resource manager only registers subtypes that have **already
been imported** when the client connects. If `from viam.components.arm import Arm` runs after
`RobotClient.at_address(...)`, the arm is skipped and the typed lookup fails even though the
name is right there in `resource_names`.

Cameras never showed this because `common.py` imports `Camera` at module level.

**Fix.** Import every resource type you need at module level, before connecting.

### A stale shell `export` beats `viam.env`

**Cause.** `common.load_env_file()` only sets a variable if it is **absent** from
`os.environ`, so real environment variables win. That is deliberate — it lets you override —
but a leftover `export VIAM_ADDRESS=...` from a previous session silently takes precedence with
no warning.

**Fix.** Open a fresh shell, or unset the stale variables.

### OpenCV 5 installed and ArUco behaves oddly

`requirements.txt` pins `opencv-python>=4.8,<5`. pip will otherwise install 5.0, and the ArUco
calls in `common.py` (`getPredefinedDictionary`, `ArucoDetector`) target the 4.x API. Keep the
pin.

### `ffmpeg` reported as not found, but it is installed

**Cause.** It is installed via WinGet and PATH has not been refreshed in the current shell.

**Fix.** Nothing to do — `recorder.py` resolves it explicitly, falling back to globbing the
WinGet packages folder. `shutil.which("ffmpeg")` returning `None` on this machine is normal.

### Backslashes vanish from generated files

**Cause.** Bash heredocs in this environment eat backslash escapes. `\v`, `\g`, `\e` and `\n`
inside a heredoc'd Python string were mangled four times in one session — once silently
corrupting a `.bat` file (`C:\etc\viam.json` became `C:\etc` plus a vertical tab) and twice
producing unterminated f-strings.

**Fix.** Build backslashes with `chr(92)`, or write the file with a file-writing tool instead
of a heredoc. Always read generated Windows paths back before trusting them.

---

## Data and disk

### `Not starting another attempt` / disk warnings

`storage.py` warns under 15 GB free and refuses to start a new attempt under 5 GB. Data goes
to `D:\jenga-data` (293 GB free when set up), so these should not fire in normal use.

### An attempt folder measures 0 bytes

Ambiguous by design — it means a missing folder, an empty folder, or a read failure. A run of
zeros means the recorder is not writing. Check that ffmpeg resolved and look at
`video_<cam>_ffmpeg.log` in the attempt folder.

### Attempt sizes look too small

Size is counted when `report_after_attempt` is called, which happens only after the recorder
has closed its files. If you move that call earlier, an mp4 still being flushed reads short.

### Video plays at the wrong speed

The frame rate is not steady and never will be. `video_<cam>_timestamps.csv` is the only truth
about frame timing — the mp4's nominal frame rate is container metadata only. Never assume
constant fps downstream.
