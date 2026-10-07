# Jenga push-and-record

A UFactory xArm 6 holding a pencil pushes one random allowed Jenga block out of a tower in
2 mm steps, stops early if the tower moves, and saves everything about the attempt. A person
pulls the block out the back and places it on top. Repeat for hundreds of attempts.

The point is the dataset: it later trains a model that predicts which blocks will slide.
**Data quality matters more than speed.**

Two hard rules:

- **All robot control goes through Viam.** No vendor SDK talking to the arm directly.
- **Nothing in the data directory is ever deleted or overwritten**, including failed
  attempts. They are data too.

## Status

Everything is verified except **scripted arm motion, which has not yet succeeded**. Cameras,
torque, marker detection, calibration and all the code work. Two attempts failed before the
arm moved; both causes are understood and one is fixed.

**Next action:**

```
python push_random.py --aim-test 3
```

Close the arm's TEST panel in the Viam app first. This is also the only thing that validates
the pencil length, so it must pass before any real push.

`context.md` is the full handoff document: machine IDs, camera serials, what is verified,
open issues, and the traps that have already cost time. Read it before touching anything.

## The rig

One Viam machine, `armfarm10`, on a Linux host. An xArm 6 with a UFactory gripper holding a
pencil, four Intel RealSense D435 cameras, and a 10-layer tower on a raised platform.

The blocks are **not** standard Jenga — they are **48.9 × 16.3 × 13.6 mm** against the
standard 75 × 25 × 15. This matters: `block_width_mm` is what aims the left and right slots.

| Camera | Role |
|---|---|
| `left-cam` | raised overview on the clamp arm, looking down at the top block. Drives the stop rule |
| `right-cam` | side view, lens level with mid-tower, square to the tower's side |
| `back-cam` | behind the tower, slightly off-centre |
| `cam` | gripper / wrist camera |

See `docs/HARDWARE.md` for serials, IDs, placement targets and the Viam config.

## Repo map

| Path | What it is |
|---|---|
| `CLAUDE.md` | entry point for an AI agent working in this repo |
| `context.md` | **the handoff document.** Authoritative current state |
| `docs/HARDWARE.md` | the rig, the Viam config, and how to change it |
| `docs/TROUBLESHOOTING.md` | symptom → cause → fix |
| `docs/VIAM-FEEDBACK.md` | platform pain points and wins found building this |
| `claude-code-prompt.md` | the original brief |
| `viam-changes.md` | the config changes and why, as first written up |
| `viam-config.json`, `fragments/` | raw pulls of the machine config |
| `camera-check/` | one frame from each camera, for confirming which is which |

In `jenga_push/`:

| File | What it does |
|---|---|
| `config.json` | every number. Its `_notes` field summarises `context.md` |
| `tower.py` | tower geometry, Jenga rules, game state. No Viam imports, testable anywhere |
| `common.py` | credentials, connections, camera routing, pose helpers, ArUco tracker |
| `calibrate.py` | three touch points → `calibration.json` |
| `save_calibration.py` | one-off, rebuilt a calibration from an earlier run's touch points |
| `push_random.py` | the push loop and all its modes |
| `check_setup.py` | read-only smoke test. Never moves the arm |
| `check_marker.py` | live marker check, for aiming the overview camera |
| `manual_mode.py` | `state` / `on` / `off`, with a countdown before the arm goes free |
| `patch_arm_config.py` | the only way to edit fragment-provided Viam attributes |
| `recorder.py` | per-attempt video plus a 20 Hz arm log |
| `storage.py` | disk guard |
| `baseline.py` | free-air torque reference beside the tower |
| `jenga_push/README.md` | the operator runbook: install, calibrate, test, run |

## Where the data goes

`D:\jenga-data`, set by `data_dir` in `config.json`. Not in this repo, and gitignored.

```
D:\jenga-data\
  attempts.csv       one row per attempt: block, depth reached, stop reason, your label
  state.json         which blocks are gone. Do not delete mid-tower
  aim_test.csv
  baselines\
  tower_001\attempt_0001_L05_middle\
      before_<cam>.jpg, step_+002.0_<cam>.jpg, after_<cam>.jpg
      meta.json      joints, flange pose, torque and marker movement at every step
      video_<cam>.mp4, video_<cam>_timestamps.csv
      arm_log.csv    ~20 Hz arm state
```

The frame rate is not steady, so `video_<cam>_timestamps.csv` is the only truth about frame
timing. Never assume constant fps.

## Quickstart

```
cd jenga_push
pip install -r requirements.txt
copy viam.env.example viam.env      # then paste your keys in
python check_setup.py
```

`check_setup.py` is read-only and never moves the arm. It prints the arm's pose and joints,
the torque reply, each camera's size, MIME type and latency, free disk, whether ffmpeg is
present, and then the real per-camera frame rate with all cameras running together.

**Credentials live in `jenga_push/viam.env`, which is gitignored and must never be
committed.** `Keys.txt` and `install-viam-agent.bat` also hold keys and are gitignored too.

## Order of operations

Calibration comes **first**. `push_random.py --dry-run` loads `calibration.json` and exits
without it, so the usual "dry run first" instinct does not apply here.

| | Command | Moves the arm? |
|---|---|---|
| 1 | `python check_marker.py` | no |
| 2 | `python manual_mode.py on` | no, but the arm becomes hand-guidable |
| 3 | `python calibrate.py` | no — you guide it, the script only reads |
| 4 | `python manual_mode.py off` | no |
| 5 | `python push_random.py --dry-run` | no, and no connection at all |
| 6 | `python push_random.py --aim-test 3` | **yes** |
| 7 | `python push_random.py --block 5,1` | **yes** — one push |
| 8 | `python push_random.py` | **yes** — the main loop |

Other modes: `--baseline` records a free-air torque reference beside the tower, `--no-video`
skips the per-attempt recording, `--count N` stops after N attempts.

During calibration, keep the pencil **horizontal and pointing the same way for all three
touches**. The arm reports its flange, not the pencil tip, so twisting the wrist between
touches swings the computed tip by up to the pencil length — 12° is 25 mm of error. That is
what spoiled the first calibration.

## Safety

1. **Never move the arm without the operator confirming in chat, each session.**
2. Slow speed first. The arm is configured for 20 °/s.
3. Nobody's hands in the workspace while it moves. The scripts wait for Enter first.
4. **If the arm protective-stops on a collision, do not auto-clear the error in code.** Tell
   the operator, who checks the tower and the pencil first. `collision_sensitivity` is 3, so
   contact that used to be forced through now stops the arm. That is intended.
5. Never delete or overwrite anything in `D:\jenga-data`.
6. Test anything new with `--dry-run` before the real arm.
7. The platform must not stick out in front of the tower face — on layer 1 the gripper body
   sits below platform level and will hit a protruding board.

## Not built yet

- Automatic slide detection from the side camera.
- The robot pulling or placing blocks. A person still does that.
- Any model training, or conversion to LeRobot format.
- `--baseline` and the video recorder have never run against hardware. Both are wired and
  pass offline tests only.

The data is saved so all of these remain possible later.
