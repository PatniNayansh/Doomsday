# Jenga push-and-record — state of play

**Last updated: 2026-10-09** (rig work was 2026-10-06; §7a added 10-08 and evaluated
10-09). Read this first, then:

| For | Read |
|---|---|
| working in this repo as an AI agent | `CLAUDE.md` |
| the project, repo map, order of operations | `README.md` |
| running the rig, step by step | `jenga_push/README.md` |
| machine IDs, camera serials, Viam config | `docs/HARDWARE.md` |
| a specific error message | `docs/TROUBLESHOOTING.md` |
| Viam platform pain points found building this | `docs/VIAM-FEEDBACK.md` |
| the original brief | `claude-code-prompt.md` |

**Where we got to:** the whole stack works end to end except the arm has not yet
successfully completed a scripted move. Cameras, torque, marker, calibration and all the
code are done and verified. The next thing to do is the aim test. Nothing has pushed a
block yet.

---

## 1. Do this next

```
python push_random.py --aim-test 3
```

Close the arm's **TEST / CONTROL panel in the Viam app first** — see the open issue in §7.

It parks the pencil tip 3 mm short of three block centres and waits. **Write down the aim
error for each, especially vertical.** Layers are only 13.6 mm, so more than ~3 mm off and
the pencil catches the block above or below instead of the target. That test is the only
unverified link in the chain, because it is what proves `pencil_tip_offset_mm = 120` is
right. Do not run a real push until it passes.

After that: `python push_random.py --block 5,1` for one push, then check the attempt
folder together.

---

## 2. The rig

**Machine `armfarm10`** — org `hackathons`, location `Arm Farm` (`310sld03v2`).
Machine `30ae4bc9-f99e-401c-9b5d-0b671c14361a`, main part
`1702ef6d-d280-49ae-b01f-e7997cd58e0f`, address
`armfarm10-main.310sld03v2.viam.cloud`. Host is **Linux x86-64 running as root**,
viam-server 1.11.0, at 192.168.1.150. Arm at 192.168.1.210. Everything is on this one
machine.

| Viam name | Role | librealsense serial | USB serial |
|---|---|---|---|
| `left-cam` | **raised overview** on the clamp arm, looking down at the top block — drives the marker stop rule | `017322075508` | 017523022274 |
| `right-cam` | side view on the white box, lens level with mid-tower, square to the side | `243322072782` | 251643061241 (D435i) |
| `back-cam` | behind the tower, slightly off-centre | `817512070496` | 814113020973 |
| `cam` | gripper / wrist camera (from the fragment, not ours) | `051122071371` | 051323022274 |
| `arm` | `viam:ufactory:xArm6` | — | — |
| `gripper` | `viam:ufactory:gripper`, frame 105 mm from the flange along +z | — | — |

**The librealsense serial is not the USB serial.** librealsense reports the *product*
serial; the USB descriptor reports the *ASIC* serial. `serial_number` in the module config
wants the product serial. Both are printed together when a camera component is built. The
left/back pair was mislabelled once and corrected — the table above is the corrected
version, confirmed by the operator looking at live images.

### Tower and blocks

- **Smaller than standard Jenga: 48.9 × 16.3 × 13.6 mm** (standard is 75 × 25 × 15).
  Measured from the calibration touches: the face spans 48.9 mm between the two touched
  bottom corners, which is 3 × 16.3; the height came from 122.4 mm of tower over 9 layers.
- **10 layers**, standing on a raised platform (board taped to a basket).
- `table_z` in the code means the **platform top**, which `calibrate.py` derives from the
  two touched bottom corners, so no code change was needed for the platform.
- `min_push_height_mm` is **0**: the platform lets the gripper body hang below platform
  level in free air, so every layer including layer 1 is reachable. Height is no longer the
  limiting constraint — see §7 for the horizontal one that replaced it.
- A fresh tower offers **15 pushable blocks**: layers 1, 3, 5, 7, 9 × 3 slots. Layer 10 is
  the top full layer, which Jenga rules exclude.

### Config applied to the machine

In the `859f2598-60f1-43a2-8df2-13ffbee949cc` fragment mods:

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

Before, collision detection was **off** (`collision_sensitivity: 0`), the arm ran at
60 °/s, and the wrist camera took **2811 ms** per `get_images` at 1280×720 plus a 1.8 MB
depth frame.

| | before | after |
|---|---|---|
| wrist cam, one grab | 2811 ms | **57 ms** |
| all four cameras together | 6.8–7.8 fps | **10.9–13.0 fps** |
| worst-case grab latency | 704–896 ms | 136–207 ms |

Pre-change config backed up to `jenga_push/armfarm10-config-backup.json`. Raw pulls in
`viam-config.json`, `viam-config.baseline.json`, `fragments/*.json`.

---

## 3. Verified working

- Arm pose and joint angles read fine.
- **Torque: `DoCommand({"load": ""})` returns six per-joint values**, e.g.
  `[-5.611, -1.719, -2.383, -0.071, -3.696, 0.006]`. This was an open question in the
  brief. It works, and `read_torque()` returns the plain list.
- Gripper found and responding.
- All four cameras at 640×480 colour-only JPEG, ~12 fps together.
- **Marker: ID 0 seen by `left-cam` at 83 px wide**, centre stable to ±1 px. Target was
  25 px, so there is plenty of margin, and ±1 px of noise means `marker_move_px: 3.0` is a
  sound threshold.
- Calibration saved and sane: 48.90 mm face, 13.60 mm layers, 10 layers,
  `push_theta` −0.73°, pencil 120 mm.
- `--dry-run` produces correct geometry, the right 15 blocks, and sane flange reach.
- Manual mode reads and toggles.

**Not yet verified: any scripted arm motion.** Both attempts failed before moving (§7).

---

## 4. The code

Everything lives in `jenga_push/`.

| File | What it does |
|---|---|
| `config.json` | all the numbers. `_notes` inside it is a summary of this file |
| `tower.py` | tower geometry, Jenga rules, game state. No Viam imports, testable anywhere |
| `common.py` | credentials from `viam.env`, connect, camera routing, pose helpers, ArUco tracker |
| `calibrate.py` | the three touch points → `calibration.json` |
| `save_calibration.py` | one-off: rebuilt the calibration from an earlier run's touch points |
| `push_random.py` | the push loop, plus `--dry-run`, `--aim-test`, `--block`, `--baseline`, `--no-video` |
| `check_setup.py` | read-only smoke test. Never moves the arm |
| `check_marker.py` | live marker check, for aiming the overview camera |
| `manual_mode.py` | `state` / `on` / `off`, with a 7 s countdown before going free |
| `patch_arm_config.py` | the only way to edit fragment-provided attributes |
| `recorder.py` | per-attempt video + 20 Hz arm log |
| `storage.py` | disk guard |
| `baseline.py` | free-air torque reference beside the tower |

### What changed from the original code

- Credentials come from `jenga_push/viam.env` (gitignored) via `common.load_env_file()`,
  not shell exports.
- `common.py` grew multi-machine support (`connect(which)`, `connect_machines()`,
  `get_cameras(robots, cfg, names)`). Everything is on one machine now, but the plumbing
  costs nothing and the split could return.
- `read_torque()` returns the plain list, not the whole dict.
- `calibrate.py` defaults the layer count from `config.default_layers`, saves
  `pencil_tip_offset_mm`, derives its sanity checks from the configured block size instead
  of hardcoded 75/15, warns when the tool orientation drifted across the three touches,
  and saves the raw flange poses for later diagnosis.
- `push_random.py` refuses to run if the calibration's pencil offset disagrees with
  config's; `--dry-run` lists every allowed block with its height and prints **flange
  reach** per waypoint; a preflight refuses to start in manual mode or an error state;
  `go()` retries once on a transient `context canceled`; the recorder, disk guard and
  baseline are all wired in.
- `tower.py` layer defaults are 10.

### Data

`data_dir` is **`D:\jenga-data`** (293 GB free, nearly empty). An absolute path works
because `os.path.join` discards the first argument when the second is absolute.

```
D:\jenga-data\
  attempts.csv      one row per attempt
  state.json        which blocks are gone - do not delete mid-tower
  aim_test.csv
  baselines\
  tower_001\attempt_0001_L05_middle\
      before_<cam>.jpg, step_+002.0_<cam>.jpg, after_<cam>.jpg
      meta.json      joints, pose, torque, marker movement per step
      video_<cam>.mp4, video_<cam>_timestamps.csv, arm_log.csv
```

---

## 5. Credentials

`jenga_push/viam.env`, gitignored, read automatically. Keys exist for `armfarm10` and for
the now-unused `jenga-cams`. `Keys.txt` and `install-viam-agent.bat` also hold keys and are
gitignored too. **Nothing with a key in it is committed** — verified against staged content
before the first push.

---

## 5a. Tooling on this laptop

Reconstructed 2026-10-10 — this was dropped in an earlier restructure and no other document
carried it.

| Thing | Where / what | Gotcha |
|---|---|---|
| Viam CLI | `C:\Users\patni\bin\viam.exe`, v1.10.0, logged in as the operator | **Not on PATH in existing shells.** `~/bin` was added to the user PATH, so only new shells see `viam`. Use the full path. v1.11.2+ exists; the update warning is harmless |
| ffmpeg | `%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg-*-full_build\bin\ffmpeg.exe` | **Not on PATH.** `shutil.which("ffmpeg")` returns `None` here, which is normal. `recorder.find_ffmpeg()` globs the WinGet folder as a fallback — use that rather than assuming PATH |
| Python | 3.14 | very new; check wheels if a dependency is added |
| `viam-sdk` | 0.83.1 | sequences are on `DataClient`; resource types must be imported **before** connecting |
| `opencv-python` | 4.14, pinned `<5` in `requirements.txt` | pip wants 5.0; the ArUco calls target the 4.x API |
| `numpy` | 2.4.4 | — |
| GitHub | repo `PatniNayansh/Doomsday`, private; `gh` authenticated as PatniNayansh | pushes returned HTTP 500 for a stretch on 10-07 — a GitHub-side fault that cleared by itself |

The operator is a Viam engineer and a member of **`viam-dev`** (org
`e76d1b3b-0468-4efd-bb7f-fb1d2b352fcb`, namespace `viam`) as well as `hackathons` and their
own org. That is how the `sequences` API in §7a surfaced. Our `armfarm10`-scoped API key
cannot read `viam-dev` data — `list_sequences` there returns `PERMISSION_DENIED`.

The Claude-in-Chrome extension was **not connected** during this work, so nothing behind a
login could be read directly. Anything in the Viam app UI has to come from the operator or
from a connected extension.

---

## 6. Traps that already cost time

1. **Import resource types before connecting.** The Python SDK only registers subtypes it
   has already imported. `Arm.from_robot` threw `ResourceNotFoundError('arm','arm')` while
   the arm was plainly in `resource_names`, purely because the import ran after the client
   connected. `common.py` imports `Camera` at module level, which is why cameras never
   showed this.
2. **Bash heredocs here eat backslashes.** `\v`, `\g`, `\e`, `\n` inside a heredoc'd Python
   string were mangled four separate times, once silently corrupting a `.bat` file
   (`C:\etc\viam.json` → `C:\etc` + a vertical tab) and twice producing unterminated
   f-strings. Build backslashes with `chr(92)`, or use a file-writing tool.
3. **Printed ArUco markers need a white quiet zone.** Without a border the detector returns
   nothing at all — verified both ways.
4. **Config changes cause a brief reconfigure**, during which components look missing.
   `check_setup.py` failed twice for this reason alone. Re-run before believing it.
5. **`viam machines part logs` rejects `--start` with `--count`** unless `--end` is also
   given. Easy to swallow with a grep and mistake for "no output".
6. **`viam resource update` refuses fragment-provided resources** ("Resource not found in
   part config"), and no CLI command writes `fragment_mods`. Use `patch_arm_config.py`.
7. **The flange is not the pencil tip.** The arm reports its flange, always
   `pencil_tip_offset_mm` nearer the base. Two consequences bit us: a `standby_distance_mm`
   of 250 put the flange over the arm base and IK refused it; and twisting the wrist between
   calibration touches swings the computed tip by up to the pencil length, which is what
   made the first calibration read 48.8 mm instead of 75 — a 12° twist is 25 mm of error.
8. **RealSense module is Linux-only** (`linux/amd64`, `linux/arm64`); `find-webcams` too.
   `viam-server` does have a Windows build, but installed as a SYSTEM service its `webcam`
   components build and then return "no frames available to read" — almost certainly Windows
   blocking camera access for background services. That dead end is why all cameras moved to
   the Linux host.
9. **librealsense reports 5 devices for 4 cameras**, and index 2 fails with
   `xioctl(UVCIOC_CTRL_QUERY) ... Connection timed out`. It did not stop any of the four
   named cameras working. Not diagnosed.
10. **OpenCV pinned `<5`** — pip wants 5.0, but the ArUco calls target the 4.x API.

---

## 7. Open issues

**A — no scripted move has succeeded yet.** Two failures, both before the arm moved:

1. `all IK solutions failed constraints ... self-collision between arm:link2 and
   gripper:case-gripper` — the old `standby_distance_mm: 250` put the flange at x≈16, over
   the arm's base. **Fixed**: standby is now 30 mm back / 250 mm up, clear 50 mm back,
   keeping flange reach 216–297 mm at every waypoint. `--dry-run` now prints flange reach
   and warns under 150 mm.
2. `CANCELLED: context canceled` 0.38 s after connecting. Arm was healthy immediately
   after (manual mode off, state idle, no errors, not moving) and no stale Viam client was
   running — the only Python process was an unrelated `http.server`. **Not root-caused.**
   Most likely the arm's TEST/CONTROL panel open in the Viam app, which polls and can issue
   commands. Mitigated with a single retry in `go()` plus the preflight. **If it recurs
   twice in a row, pull the machine's logs and find who else is commanding the arm.**

**B — the pencil length is unverified.** `pencil_tip_offset_mm = 120` is the operator's
flange-to-tip measurement. But they also described ~60 mm of pencil past the gripper
fingers, and with the gripper frame 105 mm from the flange that implies ~165. Both can be
true if the gripper's physical front is 60 mm from the flange rather than 105. **The aim
test settles it.** If the offset is too small the pencil drives deeper than intended, so
this must pass before a real push.

**C — the platform must not stick out in front of the tower.** Raising the tower traded a
vertical limit for a horizontal one. At layer 1 the pencil axis is only 6.8 mm above the
platform, so the gripper body sits below platform level. At full push depth the gripper's
front face is ~15 mm in front of the tower. If the board extends forward of the tower face,
the gripper will hit it on layer 1 and 3 pushes. Eyeball it before the first low push.

**D — the arm can occlude the marker.** It may pass between `left-cam` and the marker
mid-push, which would read as a false "tower moved". The code tolerates one lost frame and
stops after two. Not otherwise handled.

**E — `--baseline` and the video recorder have never run against hardware.** Both are
wired and tested offline only. The recorder's author flagged that the arm log reached
16–17 Hz rather than 20 in a synthetic test and asked for a real-hardware check; the CSV
records true wall-clock per row, so a non-uniform rate is already handled downstream.

**F — `jenga-cams` is leftover.** Machine `841da691-7062-4054-bdac-b1024f35bfe8` in the
operator's own org, created when the cameras were still on the Windows laptop, still
carrying a `cam-probe` webcam component. Unused; safe to delete. Note the operator is only
a limited member of the `hackathons` org — `viam machines create` there fails with
`write_location` denied.

---

## 7a. Viam's `sequences` API — evaluated, verdict: partial fit

Found 2026-10-08 from a Viam engineer pasting `app.viam.com/data/sequences`. Investigated
properly 2026-10-09. **Read this before redesigning the data pipeline**, and do not act on it
before the first push succeeds.

### What a Sequence is

```
Sequence { id, part_id, sequence_tags[], created_at, updated_at,
           start_time, end_time, resources[], dataset_ids[] }
SequenceResourceFilter { resource_name, method_name }
```

A tagged time window on a machine part, scoped to `(resource_name, method_name)` pairs,
groupable into datasets and exportable as a Parquet zip. **It stores no bytes** — it is a
named, tagged query over data Viam has already captured. 11 methods on
`DataClient` (not `AppClient`): `create_sequence`, `get_sequence`, `list_sequences`,
`update_sequence`, `delete_sequence`, `get_sequence_binary_data`,
`add_sequences_to_dataset`, `remove_sequences_from_dataset`, `sequences_by_dataset_id`,
`start_sequence_dataset_export`, `get_sequence_dataset_export`.

### How it maps to one push attempt

| Sequence field | Ours | Value |
|---|---|---|
| `part_id` | the machine | `1702ef6d-d280-49ae-b01f-e7997cd58e0f` |
| `start_time` / `end_time` | `meta["start_time"]` / `meta["end_time"]` | standby-out to standby-back |
| `resources[]` | four cameras + arm reads | `left/right/back/cam × GetImages`, `arm × GetJointPositions`, `arm × GetEndPosition` |
| `sequence_tags[]` | the operator's one-key label | `slid` / `stuck` / `tower_moved` / `fell` / `bad_attempt`, plus train/test, tower, layer, slot |
| `dataset_ids[]` | `test_every_nth_tower` | train vs test dataset |

We already log every timestamp a sequence needs.

### The decisive constraint: capture frequency

Viam's capture docs say **"For cameras, `0.5` Hz is a reasonable starting point"** and
**"High-frequency capture (above 1 Hz for cameras) generates large amounts of data."**

We run the cameras at ~12 fps. So capture is **two orders of magnitude** below our video
rate. That is not a cost question, it is a design-intent question: data capture is not built
to be a 12 fps multi-camera video recorder.

Consequence: **sequences cannot replace `recorder.py`.** But at ~1 Hz over a ~45 s attempt
you would get ~45 frames per camera, which is comparable to one frame per 2 mm push step
(19 steps). So capture *is* a plausible fit for the **step-level record**, just not the
continuous video.

### What capture supports (checked, not assumed)

| Component | Capturable methods |
|---|---|
| Camera | `ReadImage`, `GetImages`, `NextPointCloud`, `GetWorldPose` |
| Arm | `GetEndPosition`, `GetJointPositions`, `GetWorldPose` |
| *every* component | `GetWorldPose` and **`DoCommand`** |

**`DoCommand` is capturable.** So torque via `DoCommand({"load": ""})` can in principle be
captured and included in a sequence. An earlier note in this file claimed otherwise — that
was wrong. What is *not* documented anywhere found so far is how to specify the DoCommand
payload in a capture config (the capture page has no `additional_params` equivalent), so
whether `{"load": ""}` specifically can be captured is **unverified**.

### What sequences would not give us, regardless

1. **The depth↔image association.** A sequence returns every image in the window. It does
   not return *the image at +14.0 mm of push depth*. Our step photos are taken deliberately
   at each increment; a fixed-Hz capture knows nothing about depth. It could be rejoined by
   timestamp — `meta.json` has `t` per step — but that join is the most valuable column in
   the dataset and it would be ours to build and validate.
2. **Marker displacement per step** — computed by us from the overview frame, not captured.
3. **Game state** — `state.json`, the Jenga rules, which blocks are gone.
4. **The label as a decision** — a sequence stores it as a tag, but the human keypress and
   the proposed-vs-confirmed distinction are ours.

### A risk worth stating

The marker stop rule needs **live** frames via `get_images`. Capture does not feed the
control loop; it runs *in addition* to the live grabs. Turning capture on therefore adds
load to exactly the pipeline that was rescued from 2811 ms down to 57 ms per grab. Capture
at 0.5-1 Hz is light, but this is the reason to enable it on **one** camera first and
re-run `check_setup.py` to confirm the live frame rate held.

### Cost, computed from our measured numbers (no attempt has run yet)

Step photos are deterministic: 19 steps × 4 cameras × ~26 kB ≈ **2.0 MB**, plus before/after
≈ 0.2 MB. Video at 640×480 CRF 23 over ~45 s ≈ **9-23 MB** for four cameras. Logs
negligible. So ~**12-26 MB per attempt**; 300 attempts ≈ **6 GB** locally. D: has 293 GB, so
local storage is a non-issue. Cloud capture at 1 Hz would be a small fraction of that.

### Verdict and the experiment

**Hybrid, not migration.** Keep local recording as the source of truth — it is verified, and
it is the only thing that can hold 12 fps video, the per-step depth association and the
torque log. Add sequences *on top* so the dataset becomes queryable, shareable and
exportable instead of living on one laptop's D: drive.

After the first push succeeds, a ~30 minute experiment:

1. Enable data capture on `left-cam` (`GetImages`, 1 Hz) and `arm`
   (`GetJointPositions`, `GetEndPosition`) only.
2. Re-run `check_setup.py` and confirm the live per-camera frame rate has not dropped.
3. Run three attempts, then `create_sequence` per attempt with the label as a tag.
4. `add_sequences_to_dataset`, then `start_sequence_dataset_export` and inspect the Parquet.
5. Try capturing `DoCommand` and find out whether the `{"load": ""}` payload can be
   specified at all.

If that works, the win is cloud-side dataset management and export for ~15 lines of code —
not the removal of `recorder.py`.

### Why we missed it

Absent from the docs sitetree, from `llms.txt`, and from every `viam data` subcommand. The
data docs have a thorough "Manage data" section — capture, sync, schema, query, tag,
pipelines — with no Sequences page. The only discoverable reference anywhere is one clause in
`viam dataset export --help`. Written up as the top ask in `docs/VIAM-FEEDBACK.md` §10.

---

## 8. Not built yet

- Automatic slide detection from the side camera.
- Robot pulling or placing blocks — a person still does that.
- Any model training, or conversion to LeRobot format.
All documentation is current as of 2026-10-06 end of day: `CLAUDE.md` (agent entry point),
`README.md`, `jenga_push/README.md` (operator runbook, rewritten), `docs/HARDWARE.md`,
`docs/TROUBLESHOOTING.md` and `docs/VIAM-FEEDBACK.md`.

---

## 9. Safety rules, still in force

Never move the real arm without the operator confirming in chat, each session. Slow speed
first. Nobody's hands in the workspace while it moves. **If the arm protective-stops on a
collision, do not auto-clear the error in code** — tell the operator, who checks the tower
first. Never delete or overwrite anything in `D:\jenga-data`.
