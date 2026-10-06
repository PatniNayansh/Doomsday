# Do these in order

`viam` isn't on your PATH until you log out and back in, so these use the full path.

---

## 1. Make the two API keys

Open **PowerShell** (Win+X → Terminal). Run both:

```
C:\Users\patni\bin\viam.exe machines api-key create --machine-id 841da691-7062-4054-bdac-b1024f35bfe8 --name jenga-cams
C:\Users\patni\bin\viam.exe machines api-key create --machine-id 30ae4bc9-f99e-401c-9b5d-0b671c14361a --name jenga-arm
```

Each prints a **Key ID** and a **Key**. The key is shown once — copy both before you close
the window.

If the second one is refused, you don't have key-creation rights in the shared
`hackathons` org. Get that key from `armfarm10`'s **CONNECT** tab in the Viam app instead.

## 2. Put the keys in the credentials file

```
copy C:\Users\patni\Desktop\jenga\jenga_push\viam.env.example C:\Users\patni\Desktop\jenga\jenga_push\viam.env
notepad C:\Users\patni\Desktop\jenga\jenga_push\viam.env
```

Fill in the four blank lines. The two addresses are already filled in. Save and close.

`viam.env` is gitignored. The scripts read it automatically, so you never have to set up a
shell, and the keys never go through chat.

## 3. Install viam-agent on this laptop

This is the only way to get the three cameras into Viam from Windows. It needs
**Command Prompt as administrator** — press Win, type `cmd`, then **Ctrl+Shift+Enter**.
Not PowerShell.

Paste this as one line, replacing `<KEY_ID>` and `<KEY>` with the **jenga-cams** pair from
step 1:

```bat
mkdir C:\etc 2>nul & curl -fsSL -H "key_id:<KEY_ID>" -H "key:<KEY>" "https://app.viam.com/api/json1/config?id=e508f8e1-3a71-46e4-adb0-2ebf898271c1&client=true" -o C:\etc\viam.json && curl -fsSL "https://storage.googleapis.com/packages.viam.com/apps/viam-agent/viam-agent-stable-windows-x86_64.msi" -o "%TEMP%\viam-agent.msi" && msiexec /i "%TEMP%\viam-agent.msi" /qn /norestart
```

The part ID is already in there. It installs silently; give it a minute.

Check it came up:

```
C:\Users\patni\bin\viam.exe machines status --machine 841da691-7062-4054-bdac-b1024f35bfe8
```

## 4. Install ffmpeg

Needed for the per-attempt video recording.

```
winget install Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
```

## 5. Fix the arm machine's config

In the Viam app, open `armfarm10` → **CONFIGURE** → **JSON**. Find the `fragment_mods`
entry for fragment `859f2598-60f1-43a2-8df2-13ffbee949cc` and add this `$set` block to its
`mods` list:

```json
{
  "$set": {
    "components.arm.attributes.speed_degs_per_sec": 20,
    "components.arm.attributes.collision_sensitivity": 3,
    "components.cam.attributes.sensors": ["color"],
    "components.cam.attributes.width_px": 640,
    "components.cam.attributes.height_px": 480,
    "components.cam.attributes.align_color_depth": false
  }
}
```

Why each one is in `viam-changes.md`. The short version: the arm currently has collision
detection switched **off**, it's running at 60 °/s instead of 20, and the wrist camera is
pushing 1280×720 plus a depth stream, which is why its frames arrive a full second late.

## 6. Tell me, and I take over

Once step 3 says the machine is online I can finish the software side without you:

- read the Windows camera device IDs from the new machine's logs
- configure `overview-cam`, `left-cam`, `back-cam` at 640×480
- run `check_setup.py` and tell you the real per-camera frame rates

---

# Physical setup — do this while the installs run

1. **Swap the cable on one camera.** Of your three, one D435 isn't reporting a serial
   number over USB, which normally means a cable or port that didn't negotiate properly.
   Also move it off Hub #2 — two of the three are sharing it. The laptop has four separate
   USB 3 controllers, so spread them out.
2. **Print the ArUco marker.** 4×4 dictionary, any ID 0–49, from chev.me/arucogen (pick
   "4x4 (50)"). **Leave a white border around it** — I tested the detector, and without a
   quiet zone it finds nothing at all. Stick it on top of the tower where the overview
   camera sees it.
3. **Mount the cameras** per the plan: right one raised and angled down 30–45° as the
   overview (it must see both the marker and the tower's back edge), left one square to the
   side at mid-tower height, back one ~50 cm behind. Keep all of them out of the straight
   line between the arm and the tower's front face — there's no obstacle avoidance.
4. **Pencil in the gripper, then measure.** Measure from the flange (the flat metal face
   the gripper bolts to) to the pencil tip, along the pencil, and put it in
   `jenga_push/config.json` as `pencil_tip_offset_mm`. The gripper frame is 105 mm from the
   flange, so expect something over that.
5. **Tape the tower's position** on the table so you can rebuild it in the same spot.

---

# Then the test sequence (task 7) — only with you watching

```
python push_random.py --dry-run
python calibrate.py             # you jog the arm
python push_random.py --aim-test 10
python push_random.py --block 7,1
```

Heads-up on the dry run: with `min_push_height_mm` at 50 it only offers **layer 5 and
up** — layers 1 and 3 come out as too low for the gripper. Lower that number if you want
them.

I won't move the arm until you say go in chat.

---

# Already done

- Viam CLI at `C:\Users\patni\bin\viam.exe`, logged in as you.
- `armfarm10`'s live config pulled to `viam-config.json`, its fragments to `fragments/`,
  component list verified against the running machine.
- `jenga-cams` machine created: `841da691-7062-4054-bdac-b1024f35bfe8`, part
  `e508f8e1-3a71-46e4-adb0-2ebf898271c1`, in your own org (the shared `hackathons` org
  refused machine creation).
- `jenga_push/config.json` filled in with the real part names, camera roles and a `cameras`
  map saying which machine holds each one. Original kept as `config.json.orig`.
- `common.py` connects to both machines and routes each camera to the right one;
  `push_random.py` updated to match; `calibrate.py` untouched (it only needs the arm).
- `check_setup.py` written and running — it already reports config, disk and ffmpeg
  correctly, and stops at the missing credentials.
- Dependencies installed on Python 3.14: `viam-sdk` 0.83.1, `opencv-python` 4.14. OpenCV
  pinned below 5.0 in `requirements.txt`, because pip wanted 5.0 and the ArUco code targets
  the 4.x API. ArUco 4x4_50 detection verified end to end.
- `--dry-run` exercised against a synthetic tower: geometry, Jenga rules and push steps all
  correct.
