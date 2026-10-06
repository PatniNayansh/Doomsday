# Prompt for Claude Code: Jenga robot, push-and-record setup

Paste everything below the line into Claude Code, started from the folder that contains `jenga_push/`.

---

You're helping me get a Jenga-playing robot collecting real data today at Viam's office. Read this whole message before doing anything. If a `CLAUDE.md` or Obsidian vault (`jenga-vault/`) is in this folder, read `CLAUDE.md` and `00 Home.md` first for project context.

## Goal for today

The robot pushes a random allowed Jenga block out of the tower, stops early if the tower moves, and saves everything about the attempt. A person then pulls the block out the back and places it on top. Repeat hundreds of times. This data later trains a model that predicts which blocks will slide. Data quality matters more than speed.

## Hardware (all real, all here)

- **Arm:** UFactory xArm 6 with the standard UFactory gripper. Controlled ONLY through Viam (hackathon rule: robot control must go through Viam's software).
- **Cameras:** 4 Intel RealSense D435s: one on the arm's wrist, one behind the tower, one on the left, one on the right.
- **Viam machine:** https://app.viam.com/machine/30ae4bc9-f99e-401c-9b5d-0b671c14361a/control?org=6d6c7293-bc67-43e4-9c8b-31c76aac27d3
- **Tower:** official Jenga, 54 blocks, 18 layers of 3, blocks ~15 × 25 × 75 mm, layers alternate 90°.
- **Pusher:** a pencil held in the gripper.

## Existing code: `jenga_push/` (read all of it first)

- `tower.py`: tower geometry from 3 touched points, Jenga rules (never the top full layer or above; never leave a layer on one side block), state saved in `data/state.json`.
- `common.py`: Viam connection (env vars `VIAM_ADDRESS`, `VIAM_API_KEY`, `VIAM_API_KEY_ID`), `grab()` reads the colour image from `camera.get_images()`, pose helpers, ArUco marker tracker (DICT_4X4_50).
- `calibrate.py`: I jog the arm in the Viam app; the pencil tip touches the front face's bottom-left and bottom-right corners and the tower top. Saves `calibration.json`.
- `push_random.py`: `--dry-run`, `--aim-test N`, `--block L,S`, or the main loop. Pushes in 2 mm steps to 50 mm past the front face, holds 0.3 s, photographs every camera, stops when the top-block marker moves more than the threshold, backs out, asks me to confirm the label (slid / stuck / tower moved / fell / bad attempt), writes `data/attempts.csv` and a `meta.json` per attempt. Every 5th tower is marked "test".
- It was tested against a mocked Viam (fake arm and camera), NOT the real one. Expect small fixes.

Important facts the code relies on:
- `arm.get_end_position()` and `arm.move_to_position()` refer to the arm's **wrist flange**, not the gripper or pencil. `pencil_tip_offset_mm` = flange face to pencil tip along the tool axis. Per Viam's arm API, `move_to_position` moves in a straight line, with no obstacle avoidance.
- Orientation is Viam's orientation vector (o_x, o_y, o_z = where the tool points; theta = roll in degrees).

## Verified facts from research (use these, don't guess)

**xArm module (`viam-modules/viam-ufactory-xarm`, model for the arm `viam:ufactory:xArm6`, gripper `viam:ufactory:gripper`):**
- Arm attributes: `host` (arm IP, required), `speed_degs_per_sec` (default 60, range 3–180), `acceleration_degs_per_sec_per_sec`, `collision_sensitivity` (0 off to 5 highest, default 3).
- DoCommand `{"load": ""}` returns `{"load": [per-joint torque values]}`. **This is how we read joint torques through Viam. No UFactory SDK needed.** Units and whether it's estimated from motor current aren't documented; treat it as a relative signal.
- Other DoCommands: `{"get_state": true}`, `{"get_error": true}`, `{"clear_error": true}` (clears a collision stop), `{"set_speed": <deg/s>}`, `{"enter_manual_mode": true}` / `{"exit_manual_mode": true}`.

**RealSense module (`viam-modules/viam-camera-realsense`, model `viam:camera:realsense`):**
- Attributes: `sensors` (default `["color","depth"]`), `width_px`, `height_px`, `serial_number` (needed to tell 4 cameras apart).
- `get_images()` returns the colour image as JPEG; depth comes back as raw bytes under source `depth`. `filter_source_names=["color"]` limits it to colour.
- If a camera can't produce the requested resolution, the component fails to build.
- Needs USB 3. The module logs a warning if a camera falls back to USB 2.

**D435 (RealSense product page):** colour 69° × 42° field of view, rolling shutter, 30 fps max colour; depth minimum ~28 cm; USB-C 3.1 Gen 1.

**Video for robot datasets (Hugging Face LeRobot):** LeRobot stores camera streams as MP4 video, not image files. Their tests found video-encoded datasets averaged ~14% of the original size, and policies trained on them (Diffusion Policy on PushT, ACT on ALOHA) showed no loss in performance. Their settings: AV1 (`libsvtav1`), CRF 30, keyframe every 2 frames, `yuv420p`. Note: frequent keyframes are for fast random access in training; they cost size.

**Viam data capture:** captures to `~/.viam/capture`, syncs to Viam's cloud, and deletes local copies after upload. Camera method `GetImages`, arm `GetJointPositions` / `GetEndPosition`, rate set by `capture_frequency_hz`. Viam's `video-store` module is deprecated; don't use it.

## Decisions already made (don't change them without asking me)

- Push from the tower's FRONT face only (the face pointing at the arm). Only every other layer is pushable; we rotate the tower 90° on alternate rebuilds and recalibrate.
- Scripted pushes, not hand-driven. Random block choice among allowed blocks.
- The label is per attempt (one word), confirmed by me with one keypress. Never per frame.
- Depth OFF on all cameras (`"sensors": ["color"]`). We measure movement from colour images and the marker, not depth. This also frees USB bandwidth.
- Everything gets recorded; the model will later use only the wrist camera plus one external camera.
- Never delete failed attempts.

## Camera roles (we have no camera directly above the tower)

- **Right camera → raised "overview":** move it up and angle it down at ~30–45° so it sees the ArUco marker on top of the tower AND the tower's back edge. This is the camera the stop rule uses.
- **Left camera → side view at mid-tower height,** square to the tower's side, about 40 cm away if mounted portrait (tall side vertical), about 65 cm if landscape. It must see the tower's back edge so a block sliding out the back is visible.
- **Back camera:** ~50 cm behind the tower, beyond where pushed blocks come out.
- **Wrist camera:** angled so the pencil tip and the block face are both visible.
- Cameras must stay out of the arm's straight-line path in front of the tower.

## Your tasks, in order. Stop and show me the result after each one.

### 1. Get the real part names and settings
Ask me to open the machine in the Viam app, go to CONFIGURE, switch to JSON mode, and paste the config into `viam-config.json` in this folder (or paste it in chat). From it, fill `jenga_push/config.json`: arm name, gripper name, the 4 camera names. Set `overview_camera` to the right camera. Report anything that looks wrong or missing, e.g. cameras without `serial_number`, depth still on, resolution not set, data capture switched on for cameras.

### 2. Tell me exactly what to change in the Viam config
Write the exact JSON attribute changes for me to apply (don't apply them yourself unless I say so):
- Each camera: `"sensors": ["color"]`, `"width_px": 640`, `"height_px": 480`, its own `serial_number`.
- Arm: `"speed_degs_per_sec": 20` for first tests (raise later), `"collision_sensitivity": 3`.
- Recommend whether to add a **fake arm** for dry testing; check Viam's fake-arm docs for how to make it an xArm 6 model.
- Viam data capture for the cameras: OFF during our runs (our script records everything itself, and Viam's capture would double the storage).

### 3. Connection smoke test
Write `jenga_push/check_setup.py` that connects and prints: the arm's flange pose and joint angles; the result of `{"load": ""}` (or the error); for each camera, image size, MIME type and how long one `get_images` call takes; free disk space. Then it grabs 30 frames from all 4 cameras together and reports the achieved frames per second per camera. Run it and show me the output. If any camera is slow or failing, help me fix USB first (cameras on different USB 3 ports and controllers).

### 4. Add torque logging
Set `torque_command` in config to `{"load": ""}`. Make `read_torque()` return the list, not the whole dict. Also add a free-air baseline: on the first run per session (or with `--baseline`), do the same push motion in mid-air in front of the tower with no block (e.g. 5 cm left of the tower), and save the per-step torques to `data/baselines/`. Save the step torques in every attempt's `meta.json` as now.

### 5. Add continuous recording (video) per attempt
Add a recorder that runs in the background from just before the arm leaves standby until it's back at standby:
- For each camera, loop `get_images(filter_source_names=["color"])` as fast as it allows, up to 15 fps, and pipe frames into `ffmpeg` (H.264, `libx264`, CRF 23, preset `veryfast`, `yuv420p`, keyframe every ~30 frames) to `video_<camera>.mp4` in the attempt folder. Check `ffmpeg` is installed; tell me if not.
- The frame rate won't be steady, so also write `video_<camera>_timestamps.csv` (frame index, wall-clock time). Never assume constant fps.
- In parallel, log arm state at ~20 Hz to `arm_log.csv`: time, joint angles, flange pose, and the `load` values.
- Keep the step-and-hold still photos as they are. They're the clean, labelled moments; the video is the full record.
- The recorder must never block or slow the push. If a camera falls behind, drop frames and log it.
- Add `--no-video` to turn it off.

### 6. Storage guard
After each attempt, print the attempt folder's size and the free disk space. Warn below 15 GB free, refuse to start a new attempt below 5 GB. After the first 10 real attempts, report the average size per attempt and how many more attempts fit.

### 7. Dry run → aim test → one push
With me watching, and only after I say go:
1. `python push_random.py --dry-run`
2. `python calibrate.py` (I do the jogging)
3. `python push_random.py --aim-test 10`. Target: pencil within ~3 mm of each block's centre. If worse, help me fix `pencil_tip_offset_mm` or the calibration before any pushing.
4. `python push_random.py --block <a mid-tower pushable layer>,1`, one push.
5. Check the attempt folder together: stills, videos, timestamps, arm log, torques, meta.json, CSV row.

### 8. Then the main loop
`python push_random.py`. Watch the first 10 attempts with me. If the marker stop fires falsely (lighting flicker, the arm's shadow) or too late, tune `marker_move_px` with me.

## Safety rules (always)

- Never move the real arm without me confirming in chat first, each session.
- Slow speed first. Test anything new on the fake arm, or with `--dry-run`, before the real arm.
- Nobody's hands in the workspace while the arm moves; the script already waits for Enter before moving.
- If the arm stops on a collision, don't auto-clear the error in code. Tell me, and I'll check the tower and arm first.
- Don't change the Viam machine config yourself; give me the JSON to apply.
- Don't delete or overwrite anything in `data/`.

## Not today (don't build these yet)

Automatic slide detection from the side camera, pulling or placing with the robot, simulation, training any model, converting to LeRobot format. Save the data so all of these are possible later.

## Style

Explain things to me in plain language, no jargon. Keep messages short. When something fails, tell me what you think is wrong and the one thing to try next.
