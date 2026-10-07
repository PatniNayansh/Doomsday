# Running the rig

The operator runbook. For current state and open issues see `../context.md`; for the project
overview see `../README.md`; for errors see `../docs/TROUBLESHOOTING.md`.

The robot pushes a random allowed block **30 mm** out of the tower's front face in 2 mm
steps, stopping early if the tower moves. You pull the block out the back and put it on top.
Every attempt is saved with photos from all four cameras, video, an arm log, and your label.

## Files

| File | What it does |
|---|---|
| `config.json` | every number. Its `_notes` field summarises `../context.md` |
| `viam.env` | your API keys. Copy from `viam.env.example`. **Gitignored, never commit** |
| `tower.py` | tower geometry, Jenga rules, game state. No Viam imports |
| `common.py` | credentials, connections, camera routing, pose helpers, ArUco tracker |
| `calibrate.py` | the three touch points → `calibration.json`. Run per tower position |
| `save_calibration.py` | one-off, rebuilt a calibration from an earlier run's touch points |
| `push_random.py` | the push loop and all its modes |
| `check_setup.py` | read-only smoke test. **Never moves the arm** |
| `check_marker.py` | live marker check, for aiming the overview camera |
| `manual_mode.py` | `state` / `on` / `off`, with a countdown before the arm goes free |
| `patch_arm_config.py` | the only way to edit fragment-provided Viam attributes |
| `recorder.py` | per-attempt video plus a 20 Hz arm log |
| `storage.py` | disk guard |
| `baseline.py` | free-air torque reference beside the tower |

## 1. Install

```
pip install -r requirements.txt
copy viam.env.example viam.env
notepad viam.env          # paste your Key ID and Key
```

`viam.env` is read automatically — you do **not** need to set shell variables. If you have a
leftover `export VIAM_ADDRESS=...` in your shell it will silently win over the file, so use a
fresh terminal.

Then confirm everything is reachable:

```
python check_setup.py
```

Read-only, never moves the arm. It prints the arm's pose and joints, the torque reply, each
camera's size, MIME type and latency, free disk, whether ffmpeg is present, then the real
per-camera frame rate with all four cameras running together. Healthy looks like ~12 fps per
camera and six torque values.

## 2. Before the first run

1. **Print the ArUco marker** — 4×4 dictionary, ID 0, 22 mm, from chev.me/arucogen (choose
   "4x4 (50)"). **Leave a white border around it.** Without a quiet zone the detector finds
   nothing at all. Stick it on the top block; move it onto each newly placed block as you go.
2. **Check the overview camera sees it:**
   ```
   python check_marker.py
   ```
   Want 25+ px wide, found every frame. This rig reads 83 px. Ctrl+C to stop.
3. **Pencil in the gripper.** Measure flange face to pencil tip and set
   `pencil_tip_offset_mm`. The flange is the flat metal face the gripper bolts to.
4. **Tape the tower's position** so you can rebuild it in the same place.
5. Have the e-stop in reach.

## 3. Calibrate

**Calibration comes first** — `push_random.py --dry-run` loads `calibration.json` and exits
without it.

Manual mode makes the arm hand-guidable, which is far easier and safer than driving a pencil
at a tower with sliders. It is zero-gravity mode with servos engaged, so the arm holds its own
weight; it will not sag.

```
python manual_mode.py on      # counts down 7 s first; 'on 10' for longer
python calibrate.py
```

Six prompts. **Keep the pencil horizontal and pointing the same way for all three touches —
move the arm, do not rotate it.** The arm reports its flange, not the tip, so twisting between
touches swings the computed tip by up to the pencil length. 12° is 25 mm of error, which is
enough to invalidate the whole calibration while still looking plausible.

1. Bottom-**left** corner of the front face, at the platform. Left as seen from the arm.
2. Bottom-**right** corner, same bottom edge.
3. **Top** surface, near the middle. Bring the pencil in horizontally and lower it; do not tip
   it downward.
4. How many full layers — `10`.
5. Does the bottom layer point its long side at the arm? Look at layer 1.
6. Hold a **push pose**: pencil horizontal, pointing straight at the front face, fingers how
   you want them. Distance does not matter — only the wrist roll is recorded.

It then prints checks. For this block set expect face width ≈ **48.9 mm**, layer height ≈
**13.6 mm**, orientation spread under **5°**, push pose under 10° off the push direction.
**Fix anything marked `PROBLEM` before saving.**

```
python manual_mode.py off     # required before anything scripted moves the arm
```

Re-run calibration every time the tower moves.

## 4. Test, in this order

```
python push_random.py --dry-run          # no connection, no motion
python push_random.py --aim-test 3       # first scripted motion
python push_random.py --block 5,1        # one push, layer 5 middle
```

The **dry run** lists every allowed block with its height, and prints **flange reach** per
waypoint. Keep that above ~150 mm or IK will refuse the pose with a self-collision.

The **aim test** stops the tip 3 mm short of each block's centre so you can judge the aim.
Type the error you see, e.g. `2 high 1 left`, or Enter if it looks right. **Aim to be within
about 3 mm** — layers are only 13.6 mm, so much worse than that and the pencil catches the
block above or below. Fix `pencil_tip_offset_mm` or recalibrate before pushing anything.

Optionally record a torque reference first, in clear air beside the tower:

```
python push_random.py --baseline
```

It prints the whole planned path and refuses to move unless every waypoint clears the tower.

## 5. Run

```
python push_random.py
```

For each attempt:

1. It shows the chosen block. **Enter** = go, `k` = skip, `r` = you rebuilt the tower,
   `q` = quit.
2. It photographs every camera, moves in, pushes in 2 mm steps (pausing 0.3 s and
   photographing after each), then backs out to standby. Video and a 20 Hz arm log run in the
   background throughout.
3. It suggests a label. Enter to accept, or a letter to correct it: `s` slid, `t` stuck,
   `m` tower moved, `f` fell, `x` bad attempt (missed or hit the wrong block).
4. If it slid: pull it out the back, put it on top, then press Enter **after your hands are
   clear**.
5. It prints the attempt's size and free disk. It warns under 15 GB and refuses to start a
   new attempt under 5 GB.

`--no-video` skips the recording. `--count N` stops after N attempts.

Ctrl+C during a push stops the arm where it is. Then jog it clear in the Viam app.

## What gets saved

Everything goes to `D:\jenga-data` (set by `data_dir`), never into this repo.

```
attempts.csv    one row per attempt: tower, train/test, block, depth reached, stop reason, label
state.json      which blocks are gone. Do not delete mid-tower
aim_test.csv    your aim notes
baselines/      free-air torque references
tower_NNN/attempt_NNNN_LXX_slot/
    before_<cam>.jpg, step_+002.0_<cam>.jpg, after_<cam>.jpg
    meta.json   arm joints, flange pose, torques and marker movement at every step
    video_<cam>.mp4, video_<cam>_timestamps.csv
    arm_log.csv ~20 Hz arm state
```

Every 5th tower is marked `test` automatically.

**The frame rate is not steady.** `video_<cam>_timestamps.csv` is the only truth about frame
timing — the mp4's nominal rate is container metadata. Never assume constant fps downstream.

## Limits worth knowing

- **The stop rule only watches the marker.** It catches "the tower moved", which is what
  pushing a stuck block does. It does not yet measure the block sliding out the back — which
  is why you confirm each label. The back-camera photos are saved at every step, so a slide
  detector can be added later and checked against your labels.
- **The arm can pass between the overview camera and the marker** mid-push, which would read
  as a false "tower moved". The code tolerates one lost frame and stops after two.
- **Front face only.** Only every other layer points at the arm — layers 1, 3, 5, 7, 9 on a
  10-layer tower, so 15 blocks. To use the others, rotate the tower 90° on alternate rebuilds
  and re-run `calibrate.py` (the bottom-layer question flips).
- **No obstacle avoidance.** Every move is a straight line. Cameras must not sit in the space
  in front of the tower.
- **The platform must not stick out in front of the tower face.** On layer 1 the gripper body
  sits below platform level and will hit a protruding board.
- **Torque units are undocumented** and may be estimated from motor current. Treat the numbers
  as a relative signal — that is what `--baseline` is for.
- `--baseline` and the video recorder have passed offline tests only, never hardware.
