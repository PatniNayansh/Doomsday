# Jenga push: random blocks

The robot pushes a random allowed block 50 mm out of the tower's front face, in 2 mm steps, and stops early if the tower moves. You pull the block out the back and put it on top. Every attempt is saved with its photos and a label.

## Files
- `calibrate.py` — finds the tower using the arm. Run once per tower position.
- `push_random.py` — the push loop.
- `tower.py` — tower geometry, Jenga rules, game state.
- `common.py` — Viam connection, cameras, marker tracking.
- `config.json` — names and numbers you set on site.

## 1. Install (on the machine that talks to Viam)
```
pip install -r requirements.txt
export VIAM_ADDRESS="your-machine.xxxx.viam.cloud"
export VIAM_API_KEY="..."
export VIAM_API_KEY_ID="..."
```
The address and key are in the Viam app under the machine's CONNECT tab (Python sample code).

## 2. Edit config.json
- `arm_name`, `gripper_name`, camera names: must match the names in your Viam config exactly. Set `gripper_name` to `null` to skip the gripper step.
- `overview_camera`: the camera that sees the marker on the top block. It's used for the stop rule.
- `pencil_tip_offset_mm`: **measure this with a ruler**: the distance from the arm's wrist flange (the flat metal face the gripper bolts to) to the pencil tip, along the pencil. The arm reports the flange position, not the gripper, so this must include the gripper's length. If you set a tool offset for the pencil in Viam's frame config, leave this at 0.
- `min_push_height_mm`: layers lower than this are skipped, because the gripper body would hit the table. Set it from the reach test.
- Everything else can stay as it is to start.

## 3. Before the first run
1. Stick an ArUco marker (4×4 dictionary, any ID 0–49) on the top of the tower where the overview camera sees it clearly. Generate one at chev.me/arucogen (choose "4x4 (50)").
2. Set the arm speed low in its Viam config.
3. Have the e-stop in reach. Nobody's hands in the workspace while the arm moves.

## 4. Calibrate
```
python calibrate.py
```
With the pencil in the gripper, you jog the arm in the Viam app and touch the pencil tip to: the bottom-left and bottom-right corners of the front face, then the top of the tower. Then you hold the arm in a horizontal "push" pose. It prints checks (face width ~75 mm, layer height ~15 mm, push pose pointing at the face). Fix anything marked PROBLEM before saving.

Rerun it every time the tower moves.

## 5. Test, in this order
```
python push_random.py --dry-run          # prints planned positions; no connection, no motion
python push_random.py --aim-test 10      # stops 3 mm short of 10 blocks so you can check aim
python push_random.py --block 7,1        # one push on layer 7, middle block
```
Do the aim test first and type how far off each one is. **Aim to be within about 3 mm.** If it's worse, fix `pencil_tip_offset_mm` or recalibrate before pushing anything.

## 6. Run
```
python push_random.py
```
For each attempt:
1. It shows the chosen block. Enter = go, k = skip, r = you rebuilt the tower, q = quit.
2. It photographs every camera, moves in, pushes in 2 mm steps (pausing 0.3 s and photographing after each), then backs out to the standby spot.
3. It suggests a label. Press Enter to accept or type a letter to correct it: s slid, t stuck, m tower moved, f fell, x bad attempt (missed or hit the wrong block).
4. If it slid: pull it out the back, put it on top, then press Enter **after your hands are clear**.

Ctrl+C during a push stops the arm where it is. Then jog it clear in the Viam app.

## What gets saved
`data/attempts.csv`: one row per attempt (tower, train/test, block, how deep it got, why it stopped, label).
`data/tower_NNN/attempt_NNNN_LXX_slot/`: before, every step, and after photos from all cameras, plus `meta.json` with arm joints and pose at every step and the marker movement.
`data/state.json`: which blocks are gone. Don't delete it mid-tower.
Every 5th tower is marked `test` automatically.

## Limits you should know
- **The stop rule only watches the marker.** It catches "the tower moved," which is what pushing a stuck block does. It does not yet measure the block sliding out the back. That's why you confirm each label. The back-camera photos are saved at every step, so a slide detector can be added later and checked against your labels.
- **Front face only.** Only every other layer points at the arm. To use the other layers, rotate the tower 90° on alternate rebuilds and rerun calibrate.py (the bottom-layer question will flip).
- **No obstacle avoidance.** All moves are straight lines in front of the tower: standby → 12 cm in front of the block → push. Cameras must not sit in that space. Watch the first runs closely.
- **Joint torques are not read yet.** If you find the xArm module's command for torques, put it in `torque_command` (e.g. `{"get_torques": true}`) and it'll be logged every step.
- I tested the logic against a fake arm and fake camera, not real Viam. Expect small fixes on site, like a camera name or an image format.
