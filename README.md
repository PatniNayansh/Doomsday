# Doomsday — Jenga push-and-record

A UFactory xArm 6 holding a pencil pushes one random allowed Jenga block out of the tower's
front face, in 2 mm steps, up to 50 mm. It stops early if the tower moves. Every attempt is
photographed from all four cameras and labelled by the operator with one keypress. A person
pulls the pushed block out the back and stacks it on top. Repeat for hundreds of attempts.

The point is the dataset. It later trains a model that predicts which blocks will slide.
So: **data quality over speed.** A slow, clean, correctly labelled attempt is worth more
than ten fast ones.

Two hard rules:

- **Robot control goes only through Viam.** No UFactory SDK, no direct arm socket. This is a
  hackathon rule, and it is also why joint torque is read with
  `arm.do_command({"load": ""})` rather than from the vendor API.
- **Never delete or overwrite anything in the data directory.** Failed attempts are data too.

## Hardware, in one paragraph

One Viam machine, `armfarm10`, on a Linux x86-64 host. An xArm 6 at 192.168.1.210 with the
standard UFactory gripper holding a pencil. Four Intel RealSense D435/D435i cameras, all
640x480 colour only, depth off: a raised overview camera (`left-cam`) that watches an ArUco
marker on the top block and drives the stop rule, a side view (`right-cam`), a camera behind
the tower (`back-cam`), and the wrist camera (`cam`). Tower is 10 layers on a raised
platform, ~15 mm per layer, pushed from the front face only.

Full detail — machine IDs, camera serials, the fragment structure, what was changed and what
it bought — is in **[docs/HARDWARE.md](docs/HARDWARE.md)**.

## Repo map

### `jenga_push/` — the code that runs the rig

| File | What it is for |
|---|---|
| `README.md` | **The operator run procedure. This is the authoritative one — follow it on site.** |
| `config.json` | Part names and every number: offsets, step size, thresholds, camera-to-machine map. |
| `config.json.orig` | The original config before the rig was measured. Kept for reference. |
| `tower.py` | Tower geometry from three touched points, the Jenga legality rules, game state in `<data_dir>/state.json`. No Viam imports, so it runs anywhere. |
| `common.py` | Viam connection and credentials, multi-machine plumbing, flange/tip pose maths, `grab()` for colour frames, the ArUco `MarkerWatch`. |
| `calibrate.py` | You jog the arm; it reads where the pencil tip is at three touched points and writes `calibration.json`. Run once per tower position. |
| `push_random.py` | The push loop, plus `--dry-run`, `--aim-test N`, `--block L,S`, `--count`, `--seed`. |
| `check_setup.py` | Read-only smoke test. Arm pose, joints, torque reply, per-camera size/MIME/latency, combined frame rate, free disk, `ffmpeg`. **Never moves the arm.** |
| `check_marker.py` | Live ArUco check for aiming the overview camera. Prints found/not and marker width in px about once a second. |
| `patch_arm_config.py` | The only working way to edit the arm's and wrist camera's Viam attributes. See HARDWARE.md for why. |
| `requirements.txt` | `viam-sdk`, `opencv-python>=4.8,<5`, `numpy`. |
| `viam.env.example` | Template for credentials. Copy to `viam.env` and fill in. |
| `armfarm10-config-backup.json` | The machine's part config as it was before `patch_arm_config.py` ran. |

Gitignored, created at runtime: `viam.env`, `calibration.json`, `data/`.

### Where the data goes

`config.json`'s `data_dir` is currently the absolute path `D:\jenga-data` (293 GB free,
nearly empty), chosen because the planned per-attempt video will be large. `os.path.join` in
`tower.py` passes an absolute `data_dir` through unchanged, so this needs no code change. A
relative value such as `data` resolves next to `jenga_push/`, and `jenga_push/data/` and
`data/` are both gitignored. An absolute path outside the repo cannot be committed by
accident at all.

Per attempt you get: `before`, one `step_<depth>` set and `after` photos from all four
cameras, plus `meta.json` with joints, flange pose, torque and marker displacement at every
step. Per run: `<data_dir>/attempts.csv`, one row per attempt. Plus `<data_dir>/state.json`
tracking which blocks are gone — do not delete it mid-tower. Every 5th tower is marked `test`
automatically.

### Root — notes, audits and raw Viam config

| File | What it is for |
|---|---|
| `context.md` | **The authoritative current state.** Machine IDs, camera serials, what is verified working, what is not built, open questions. Read this first. |
| `claude-code-prompt.md` | The original brief: goals, decisions already made, researched facts about the xArm and RealSense modules, the safety rules. |
| `viam-changes.md` | The live config audit from 2026-10-06 and the exact fragment mods to apply. |
| `NEXT-STEPS.md` | Operator checklist for creating the API keys and getting `viam` on PATH. |
| `PASTE-INTO-VIAM.md` | The JSON that was pasted into the Viam app to add the three fixed cameras. |
| `viam-config.json`, `viam-config.baseline.json` | Raw part-config pulls from the Viam CLI. |
| `fragments/*.json` | The three fragments the machine is built from, pulled raw. |
| `camera-check/*.jpg` | One frame from each of the four cameras. Use these to confirm which Viam name is which physical camera. |
| `camview/index.html` | Browser page that shows the laptop's local USB cameras. Left over from when the cameras were on Windows; useful for identifying a camera over USB. |
| `docs/HARDWARE.md` | Physical and Viam setup. |
| `docs/TROUBLESHOOTING.md` | Symptom / cause / fix list. Check here before debugging anything. |

## Quickstart

```
cd jenga_push
pip install -r requirements.txt
cp viam.env.example viam.env     # then paste the real key id and key into viam.env
python check_setup.py
```

`check_setup.py` reads only and never moves the arm. It should print a flange pose, six
joint angles, six torque values, four cameras at 640x480 JPEG, and a combined frame rate.
Observed on this rig: 10.9–13.0 fps per camera with all four running together. Anything
under 10 fps is flagged.

Credentials come from `jenga_push/viam.env`, which `common.load_env_file()` reads
automatically. Real environment variables override the file. The address and keys are in the
Viam app under the machine's CONNECT tab.

> **`viam.env` is gitignored and must never be committed.** It holds live Viam API keys with
> write access to the machine. `Keys.txt` and `install-viam-agent.bat` are gitignored for the
> same reason. If a key ever lands in a commit, rotate the key — deleting the file is not
> enough.

## Order of operations

Run these in this order. The operator README in `jenga_push/README.md` is the detailed
version; this is the sequence.

| # | Command | What it does |
|---|---|---|
| 1 | `python check_setup.py` | Read-only. Confirms the arm, torque, four cameras, disk, `ffmpeg`. |
| 2 | `python check_marker.py` | Aim the overview camera at the top-block marker while this runs. Target 25+ px wide; this rig reached 83 px. |
| 3 | `python calibrate.py` | **First thing that moves the arm — you jog it.** Touch the front face's bottom-left and bottom-right corners and the tower top, then hold a push pose. Writes `calibration.json`. |
| 4 | `python push_random.py --dry-run` | No connection, no motion. Prints the allowed-block list with counts and heights, and every planned tip position. |
| 5 | `python push_random.py --aim-test 10` | Stops 3 mm short of 10 blocks so you can measure the aim. Target within ~3 mm. |
| 6 | `python push_random.py --block <layer>,<slot>` | One real push on a mid-tower pushable layer. |
| 7 | `python push_random.py` | The main loop. Watch the first 10 attempts. |

### Important correction to the original brief

`claude-code-prompt.md` task 7 lists `--dry-run` **before** `calibrate.py`. That order does
not work. `push_random.py` loads `calibration.json` before it looks at `--dry-run`, and exits
with `No calibration.json. Run: python calibrate.py` if it is missing. **Calibration must
come first.** Recalibrate every time the tower moves.

Two more guards that will stop you, by design:

- If `calibration.json`'s `pencil_tip_offset_mm` disagrees with `config.json`'s,
  `push_random.py` refuses to run. The pencil length is baked into every target position, so
  a mismatched calibration aims the tip somewhere else. Rerun `calibrate.py`.
- The aim test must pass before any real push. `pencil_tip_offset_mm` is currently 120 mm and
  is not fully settled (see the open questions in `context.md`). If it is too small the pencil
  drives deeper into the tower than intended.

## Safety rules

These are not optional and they are not negotiable in code.

1. **Never move the real arm without the operator confirming in chat, each session.** Not
   once per project — once per session.
2. **Slow speed first.** The arm is configured at 20 deg/s. Raise it only after the aim test
   looks good. Test anything new with `--dry-run` before the real arm.
3. **Nobody's hands in the workspace while the arm moves.** The scripts wait for Enter before
   every move for exactly this reason. Have the e-stop in reach.
4. **If the arm protective-stops on a collision, do not auto-clear the error in code.** The
   xArm module does expose `{"clear_error": true}`. It is for the operator, after they have
   looked at the tower and the arm. A script that clears it automatically will keep driving
   into whatever stopped it.
5. **Never delete or overwrite anything in the data directory** (`config.json` → `data_dir`,
   currently `D:\jenga-data`). Including failed attempts, bad attempts and aborted runs.
6. **No obstacle avoidance.** Every move is a straight line: standby → 120 mm in front of the
   block → push. Cameras and hands must stay out of that space.
7. Do not change the Viam machine config without saying so — it is a shared hackathon
   machine. `patch_arm_config.py` backs the config up and dry-runs by default.

`Ctrl+C` during a push calls `arm.stop()`, writes the partial `meta.json`, and leaves the arm
where it is. Jog it clear in the Viam app.

## What is not built yet

In rough priority order, from `context.md`:

1. **`--baseline`** — the same push motion in mid-air beside the tower with no block, per-step
   torques saved to `<data_dir>/baselines/`. Without it the torque numbers have nothing to be
   read against.
2. **Continuous video per attempt** — a background recorder, every camera up to 15 fps piped
   into `ffmpeg` (libx264, CRF 23, preset veryfast, yuv420p, keyframe about every 30 frames),
   writing `video_<cam>.mp4` plus `video_<cam>_timestamps.csv`, because the frame rate will
   not be steady. Plus `arm_log.csv` at about 20 Hz. It must never block the push — drop
   frames and log it. Plus a `--no-video` flag.
3. **Storage guard** — attempt folder size and free disk after each attempt; warn under 15 GB,
   refuse to start under 5 GB; after 10 real attempts report the mean size and how many more
   fit.
4. **Arm occlusion of the marker** — the arm can pass between `left-cam` and the marker
   mid-push, which reads as a false "tower moved". The code tolerates one lost frame and stops
   after two, but the region the arm sweeps through is not masked.

Deliberately out of scope for now: automatic slide detection from the side camera, the robot
doing the pulling or placing, simulation, training any model, converting to LeRobot format.
The data is saved so all of those stay possible.
