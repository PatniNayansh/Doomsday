# Troubleshooting

Things that have actually gone wrong on this rig, with the real cause rather than the obvious
one. Check here before debugging. Most of these look like a different problem than they are.

## Viam SDK and connecting

### `ResourceNotFoundError('arm', 'arm')` while the arm is plainly in `resource_names`

**Symptom.** `Arm.from_robot(robot, "arm")` raises `ResourceNotFoundError('arm','arm')`. You
print `robot.resource_names` and the arm is right there. Nothing about the machine is wrong.

**Cause.** The Python SDK's resource manager only registers subtypes it has **already
imported**. The import `from viam.components.arm import Arm` ran *after* the client connected,
so the arm's subtype was not registered when the client built its resource map.

**Fix.** Import every resource type you need at module level, before `RobotClient.at_address`.
`common.py` imports `Camera` at module level, which is exactly why cameras never showed this
symptom and the arm did.

### A component "goes missing" right after a config change

**Symptom.** `check_setup.py` reports the arm as missing. It failed this way twice. The arm is
fine; re-running a minute later works.

**Cause.** Saving a config change makes `viam-server` **reconfigure**. During the rebuild the
affected components genuinely are not there. The script connected mid-rebuild.

**Fix.** Wait and re-run before believing it. Do not start changing things based on one failed
run that followed a config save.

### `Machine 'cams': set VIAM_CAMS_ADDRESS, ... first`

**Symptom.** A script exits asking for `VIAM_CAMS_*` credentials.

**Cause.** `config.json` → `cameras` maps some camera to the machine `cams`. That was the old
`jenga-cams` machine on the Windows laptop. Everything now lives on `armfarm10`, which the code
calls `arm`.

**Fix.** All four entries in the `cameras` map should be `"arm"`. `viam.env.example` still
carries the `VIAM_CAMS_*` block; it is harmless, just unused. The `jenga-cams` machine
(`841da691-7062-4054-bdac-b1024f35bfe8`) is leftover and can be deleted.

### A stale environment variable silently beats `viam.env`

**Symptom.** You edit `viam.env` with a new key and the script still authenticates with the old
one, or still connects to the wrong machine.

**Cause.** `common.load_env_file()` only sets a variable **if it is not already in
`os.environ`**. That is deliberate — real environment variables are meant to override the file
— but it means an old `export VIAM_ADDRESS=...` left over in the shell wins over the file
every time, with no warning. (`jenga_push/README.md`'s install step still uses `export`, which
is how one gets set.)

**Fix.** Unset the variables, or use a fresh shell. `check_setup.py` prints the address it
actually resolved for each machine — read that line before assuming the file was used.

### `viam machines create` fails with `write_location` denied

**Symptom.** Creating a machine in the `hackathons` org is refused.

**Cause.** The operator is only a limited member of that org.

**Fix.** Do not create machines there. Get API keys from the machine's CONNECT tab in the Viam
app instead of `viam machines api-key create`.

## Cameras

### The RealSense module will not run on Windows

**Symptom.** You try to add a `viam:camera:realsense` component on a Windows host and the
module never builds. `find-webcams` is also missing.

**Cause.** The module is built for **linux/amd64 and linux/arm64 only** — confirmed in its
`meta.json`. There is no Windows binary. `find-webcams` is likewise not built for Windows.

**Fix.** Run the cameras from a Linux host. This is the reason all four cameras moved to the
`armfarm10` host.

### `no frames available to read` from a `webcam` component on Windows

**Symptom.** The Windows fallback: `viam-server` on Windows does have a stable build, and
`rdk:builtin:webcam` components **build fine** against the RealSense RGB streams. Then every
`get_images` returns `no frames available to read`. Nothing in the logs explains it.

**Cause.** Almost certainly Windows blocking camera access for background services.
`viam-server` was installed as a **SYSTEM service**, and SYSTEM services do not get camera
permission.

**Fix.** There isn't one worth chasing. This was a dead end — do not spend time on it again.
Use a Linux host. (If you must try, running `viam-server` interactively as the logged-in user
rather than as a SYSTEM service is the only thing that could plausibly change the outcome.)

### Wrong camera, or a camera component that will not build

**Symptom.** A `realsense` component builds against the wrong physical camera, or fails to
build at all, even though the serial you typed is definitely printed on the device / shown by
Windows.

**Cause.** You used the **USB/ASIC serial**. librealsense reports the **product** serial and
that is what `serial_number` wants. See [HARDWARE.md](HARDWARE.md#the-librealsense-serial-is-not-the-usb-serial)
for the mapping for all four cameras.

**Fix.** Read both serials out of the machine's logs — the module prints them together when a
camera component is constructed. In the Viam app's discovery TEST panel, use the field labelled
**Serial Number**, not **ASIC Serial Number**.

### librealsense reports 5 devices for 4 cameras, and one times out

**Symptom.** The module log lists **5** devices. Index 2 fails with
`xioctl(UVCIOC_CTRL_QUERY) ... Connection timed out`.

**Cause.** Not diagnosed. It is a phantom or duplicate enumeration entry.

**Fix.** Nothing. It did not stop any of the four named cameras from working. It is noise in
the logs — recognise it and move on, rather than treating it as the cause of an unrelated
camera problem.

### `received color frame is too stale, age: ~1000ms`

**Symptom.** The machine's logs fill with that line from `viam_realsense`, for both colour and
depth. Frames arrive about a second old, which is useless for a 2 mm-step stop rule.

**Cause.** Too much pixel and USB load: 1280x720 with depth on and `align_color_depth: true`.

**Fix.** 640x480, `sensors: ["color"]`, `align_color_depth: false`. On this rig that took the
wrist camera's `get_images` from 2811 ms to 57 ms and all four cameras together from 6.8–7.8
fps to 10.9–13.0 fps.

### A camera component fails to build after a resolution change

**Symptom.** The component was fine, you changed `width_px`/`height_px`, now it will not build.

**Cause.** If a RealSense camera cannot produce the requested resolution, the component fails
to build rather than falling back.

**Fix.** Use a mode the camera actually supports. 640x480 colour is safe on a D435.

### A camera is slow but working

**Symptom.** `check_setup.py` flags a camera with `<-- too slow for 15 fps video`, i.e. under
10 fps, while the others are fine.

**Cause.** USB bandwidth, usually two cameras sharing one hub or controller.

**Fix.** Spread the cameras across different USB 3 ports **on different controllers**, not just
different ports on the same hub. Fix USB before touching anything in software. A camera falling
back to USB 2 is logged as a warning by the module.

### A RealSense reports no serial over USB at all

**Symptom.** The camera enumerates but no serial number is reported.

**Cause.** Usually a cable or port that did not negotiate properly.

**Fix.** Try a different cable and a different port before anything else.

### `get_images` returns more than one source

**Symptom.** `check_setup.py` prints `NOTE: 2 sources came back. Depth is probably still on`.

**Cause.** `sensors` still includes `depth`. Depth comes back as raw bytes under source
`depth`, which `cv2.imdecode` cannot read.

**Fix.** Set `sensors: ["color"]`. `common.grab()` already skips any image whose MIME type
contains `dep`, so the code survives it, but you are paying USB bandwidth for data you throw
away. `filter_source_names=["color"]` on `get_images` also limits it per-call.

## The ArUco marker

### The marker is not detected at all — zero markers, every frame

**Symptom.** `check_marker.py` prints `NOT FOUND` continuously, or `set_baseline` raises
`Top-block marker not visible in the overview camera.` The marker is in frame, in focus, well
lit, and the right dictionary.

**Cause.** **No white quiet zone.** A printed ArUco marker cropped flush to the black border
returns nothing at all from the detector. Verified both ways — add a white margin and it
detects immediately.

**Fix.** Reprint with a white border around the marker. Then re-check with `check_marker.py`.

### The marker is found but the stop rule is jumpy

**Symptom.** The stop fires at the first step, or on nothing.

**Cause.** The marker is too small in the frame, so corner positions are noisy. Below ~25 px
wide the noise alone exceeds the threshold.

**Fix.** `check_marker.py` prints the marker width in px and flags anything under 25 px with
`too small, move closer`. Target 25+ px. This rig achieved **83 px** with the centre stable to
+/-1 px, which is what makes `marker_move_px: 3.0` safe. The code also takes
`max(marker_move_px, 3 * measured_noise)` as the actual threshold, so a noisy baseline raises
the bar automatically. `check_marker.py` also warns if the marker is within 60 px of the frame
edge — re-centre it.

### `marker_lost` stop reason mid-push

**Symptom.** The attempt ends with `stop_reason: marker_lost`, or you suspect a false
"tower moved".

**Cause.** The arm can pass between `left-cam` and the marker during the push and occlude it.
A lost marker is not a moved tower, but a partly occluded one can read as moved.

**Fix.** **Not handled yet.** The code tolerates one lost frame and stops after two
consecutive. If this bites, the options are to tolerate more lost frames or to mask the region
the arm sweeps through. Until then, read `marker_lost` attempts with suspicion and label them
by eye.

## Viam CLI

### `viam machines part logs` with `--start` and `--count` produces nothing

**Symptom.** You ask for logs with both `--start` and `--count` and get no output. Piped
through a grep it looks exactly like "there are no matching logs".

**Cause.** The CLI **rejects `--start` together with `--count` unless `--end` is also given**.
It is an error, not an empty result — and the error is easy to swallow in a pipeline.

**Fix.** Supply `--end` as well, or drop one of the other two. When a CLI command "returns
nothing", run it without the grep first.

### `viam resource update` says `Resource not found in part config`

**Symptom.** You try to change `arm`, `gripper` or `cam` attributes and the CLI insists the
resource does not exist. It is visibly in the machine's config in the app.

**Cause.** Those three come from fragment `859f2598-60f1-43a2-8df2-13ffbee949cc`. The part
carries only overrides under `fragment_mods`. `viam resource update` refuses fragment-provided
resources, and **no CLI command writes `fragment_mods` at all**.

**Fix.** Use `jenga_push/patch_arm_config.py`, which goes through the app API
(`AppClient.update_robot_part`). Dry-runs by default; `--apply` to write; backs up to
`armfarm10-config-backup.json` first; idempotent. It is the only working path. See
[HARDWARE.md](HARDWARE.md#editing-this-machines-config).

The three cameras **we** added (`left-cam`, `right-cam`, `back-cam`) are in the part's own
`components`, so `viam machines part add-resource` and `viam resource update` do work on those.

### Edits in the JSON editor silently revert

**Symptom.** You edit `arm` or `cam` attributes in the app's JSON editor, save, and the old
values come back.

**Cause.** Same reason. The fragment overwrites them.

**Fix.** Same fix. Write a fragment mod via `patch_arm_config.py`.

## Running the scripts

### `python push_random.py --dry-run` exits with `No calibration.json`

**Symptom.** The dry run — which makes no connection and moves nothing — refuses to run.

**Cause.** `push_random.py` loads `calibration.json` **before** it checks `--dry-run`. There is
no tower geometry to plan against without it.

**Fix.** Run `python calibrate.py` first. The original brief lists the dry run before
calibration; that order does not work. Calibration always comes first, and must be redone every
time the tower moves.

### `Pencil length disagrees: calibration.json says X, config.json says Y`

**Symptom.** `push_random.py` refuses to start.

**Cause.** Deliberate guard. The pencil length is baked into every target position, so a
calibration taken with a different pencil aims the tip somewhere else entirely — worse than no
calibration.

**Fix.** Decide which number is right, then rerun `calibrate.py`. `calibrate.py` writes the
offset it used into `calibration.json`, so the two can only disagree if `config.json` changed
afterwards.

### The pencil misses the block, or drives in too deep

**Symptom.** The aim test is off by more than ~3 mm, or the push feels deeper than 50 mm.

**Cause.** `pencil_tip_offset_mm` is wrong, or the calibration touches were off.

**Fix.** Fix the offset or recalibrate — do not push until the aim test is within ~3 mm.
Remember the offset is flange-to-tip and the **gripper frame alone is 105 mm**. The current
value of 120 mm is not settled; see [HARDWARE.md](HARDWARE.md#the-105-mm-gripper-frame-offset).

### `calibrate.py` prints `PROBLEM:`

Fix it before saving. The checks and what they mean:

| Message | Meaning |
|---|---|
| face width is off (expect 68–82 mm) | Re-touch the two bottom corners. |
| layer height is off (expect 13–17 mm) | Re-touch the top, or you gave the wrong layer count. |
| push pose isn't pointing at the face (>10 deg) | The tower is not square to the arm. |
| push pose isn't horizontal (`abs(o_z) > 0.15`) | Re-jog the push pose. |

### `--dry-run` says there are no allowed blocks

**Cause.** Every remaining layer is either the top full layer or above it, below
`min_push_height_mm` (50 mm, which excludes layers 1 and 3 at 15 mm layers), or removing the
block would leave a layer standing on a single side block.

**Fix.** Rebuild the tower (`r` in the main loop), or reconsider `min_push_height_mm` — the
operator still owes a confirmed lowest safe push height.

### The arm protective-stops on a collision

**Symptom.** The arm halts mid-push. `collision_sensitivity` is 3.

**Cause.** It hit something. With a pencil driving into a **stuck** block this may be the
interesting case, not a fault.

**Fix.** **Stop. Tell the operator. Do not clear the error in code.** `{"clear_error": true}`
exists, but clearing it automatically will drive the arm back into whatever stopped it. If
protective stops happen too often on legitimately stuck blocks, drop `collision_sensitivity`
to 2 — never back to 0, which is how the machine was found.

### `Ctrl+C` during a push

The script calls `arm.stop()`, writes the partial `meta.json` with
`stop_reason: aborted_by_user`, saves state, and exits. The arm stays where it is. Jog it clear
in the Viam app.

### `check_setup.py` reports free space for the wrong drive

**Symptom.** The free-space line does not match the drive you expect.

**Cause.** `check_disk()` calls `shutil.disk_usage(data_dir)` **only if `data_dir` already
exists**, and otherwise falls back to the `jenga_push/` folder. `data_dir` is currently
`D:\jenga-data`, so until that folder exists the figure reported is for `C:`, not `D:`.

**Fix.** Create the data directory before trusting the number, and check the path printed on
the `data dir` line above it.

### `ffmpeg NOT FOUND` in `check_setup.py`

**Cause.** `ffmpeg` is installed under
`AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg.../bin/ffmpeg.exe`, but the PATH entry
only applies to shells started after the install.

**Fix.** Open a new shell. Better: resolve the path explicitly in code rather than relying on
PATH. (Same story for the Viam CLI at `C:\Users\patni\bin\viam.exe`.)

## Environment

### OpenCV 5 breaks the ArUco calls

**Symptom.** `cv2.aruco.getPredefinedDictionary` / `cv2.aruco.ArucoDetector` fail after a
fresh `pip install`.

**Cause.** pip now wants OpenCV 5.0. The ArUco calls in `common.py` were written against the
**4.x** API.

**Fix.** The pin in `requirements.txt` is `opencv-python>=4.8,<5`. Keep it. `MarkerWatch` also
falls back to the pre-4.7 `DetectorParameters_create` style if `ArucoDetector` is absent, so
older 4.x versions work too — but 5.x does not.

### Backslashes vanish out of heredocs

**Symptom.** A path written through a bash heredoc comes out corrupted. This happened twice:
once silently turning `C:\etc\viam.json` into `C:\etc` plus a vertical tab inside a `.bat`
file, and once producing an unterminated f-string.

**Cause.** `\v`, `\g`, `\e` and friends get interpreted by the heredoc.

**Fix.** Build backslashes with `chr(92)`, or write the file with a real file-writing tool
rather than a shell heredoc. Anything containing a Windows path is at risk.

### `ViamShellDanger` is enabled on this machine

Not a problem, but worth knowing: fragment `b511adfa-...` enables a shell service on
`armfarm10`. It is how files get read off the host (for example to find a module's install
path). It also means shell access to a shared hackathon machine is on.
