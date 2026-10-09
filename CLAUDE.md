# Working in this repo

A UFactory xArm 6 pushes Jenga blocks out of a tower and records every attempt, to build a
dataset for predicting which blocks slide. Real hardware, controlled only through Viam.

**Read `context.md` first.** It is the authoritative current state: machine IDs, camera
serials, what is verified, what is not built, and the open issues. Everything else derives
from it. When you learn something new about the rig, update `context.md` — do not scatter
state across new files.

| Need | Read |
|---|---|
| current state, next action, open issues | `context.md` |
| project overview, repo map, order of operations | `README.md` |
| machine IDs, camera serials, Viam config | `docs/HARDWARE.md` |
| a specific error message | `docs/TROUBLESHOOTING.md` |
| how to run the rig, step by step | `jenga_push/README.md` |
| the original brief | `claude-code-prompt.md` |

## Safety rules — these are not negotiable

1. **Never command the real arm without the operator confirming in chat, in this session.**
   `--dry-run` and `check_setup.py` are safe; anything calling `move_to_position` is not.
2. **Never auto-clear an arm error in code.** If the arm protective-stops, tell the operator
   and stop. They check the tower and the pencil first. `collision_sensitivity` is 3, so
   contact that used to be forced through now stops the arm — that is intended.
3. **Never delete or overwrite anything under `D:\jenga-data`**, including failed attempts.
   They are data.
4. Nobody's hands in the workspace while the arm moves. The scripts wait for Enter; do not
   remove those prompts.
5. Slow speed first. The arm is configured for 20 °/s. Raise it only when asked.

## Secrets

`jenga_push/viam.env`, `Keys.txt` and `install-viam-agent.bat` hold live Viam API keys with
full write access to the machines. All three are gitignored.

**Scan staged content before every push:**

```bash
git diff --cached | grep -iE '<key-fragment>' && echo "ABORT"
```

Never print a key into the transcript, a commit message, or a file that is not gitignored.
If one ever lands in a commit, the key must be rotated — deleting the file is not enough.

## Changing the Viam config

`arm`, `gripper` and `cam` come from a **shared fragment** in an org other people use.
`viam resource update` refuses them (`Resource "cam" not found in part config`) and no CLI
command writes `fragment_mods`. Use `jenga_push/patch_arm_config.py`, which goes through the
app API, backs up first, and dry-runs by default.

Components we added ourselves (`left-cam`, `right-cam`, `back-cam`) are part-level, so the
CLI works on those.

`armfarm10` is shared. Prefer reads. Announce writes.

## How to verify a change

```bash
cd jenga_push
python -m py_compile *.py           # all 12 must compile
python storage.py                   # self-test, no hardware
python recorder.py                  # self-test, no hardware
python baseline.py                  # self-test, fully offline
python push_random.py --dry-run     # geometry and waypoints, no connection
python check_setup.py               # real machine, read-only, never moves the arm
```

`tower.py` has no Viam imports, so geometry logic can be tested anywhere. To exercise
`--dry-run` without the real rig, build a synthetic calibration with `tower.build_geometry`
in a scratch directory — do not write a fake `calibration.json` into `jenga_push/`, it would
be mistaken for a real one.

## Environment traps that have already caused bugs

- **Bash heredocs here eat backslash escapes.** `\v`, `\g`, `\e` and `\n` inside a heredoc'd
  Python string were mangled four times in one session, once silently corrupting a `.bat`
  file and twice producing unterminated f-strings. **Use the Write/Edit tools for any content
  containing backslashes**, or build them with `chr(92)`. Always read generated Windows paths
  back before trusting them.
- **The Viam Python SDK only resolves resource types imported *before* the client connects.**
  Importing `Arm` after `connect()` gives `ResourceNotFoundError('arm','arm')` even though
  `arm` is in `resource_names`. Import resource types at module level.
- **OpenCV is pinned `<5`** in `requirements.txt`; the ArUco calls target the 4.x API.
- **Config changes cause a brief reconfigure** during which components look missing. Re-run
  before concluding anything is broken.
- **`viam machines part logs` rejects `--start` with `--count`** unless `--end` is given, and
  the error goes to stderr — piping to `grep` makes a rejection look like an empty result.
  Check raw output before concluding "nothing in the logs".

## Before redesigning the data pipeline

Read `context.md` §7a first. Viam has a `sequences` API — a tagged time window on a part,
scoped to `(resource_name, method_name)` pairs — that overlaps a lot of what `recorder.py`,
the attempt-folder convention and `attempts.csv` do. It is undiscoverable (absent from the
docs, `llms.txt` and the CLI), which is why it was missed first time round. The verdict is
**hybrid, not migration**, and the reasoning is in §7a. Do not act on it before the first
push succeeds.

Two related traps: sequences live on `DataClient`, not `AppClient` — checking the wrong
client makes the whole feature look absent. And a sequence stores no bytes, so it is useless
unless Viam data capture is on for those resources.

## The one thing that is easiest to get wrong

**The arm reports its flange, not the pencil tip.** The flange is always
`pencil_tip_offset_mm` nearer the base. Two separate failures came from forgetting this: a
waypoint that looked fine as a tip position put the flange over the arm's own base and IK
refused it, and twisting the wrist between calibration touches swung the computed tip by
25 mm. `--dry-run` prints flange reach per waypoint; keep it above ~150 mm.

## Conventions

Plain-language comments that explain **why**, not what. 4-space indent, lines under ~95
columns. Match the surrounding style. The operator wants fast, concrete, step-by-step
instructions and no side quests — verify before asserting something is broken.
