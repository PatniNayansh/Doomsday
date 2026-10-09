# Viam platform feedback from building this rig

Written 2026-10-06 after one day of an AI agent (Claude, via Claude Code) bringing this rig
up on Viam. Every claim below is from something that actually happened in that session, with
the real error text. Kept because the pain points are reproducible and the wins are worth
knowing before anyone re-plans the architecture.

## The structural finding

**Viam is excellent at reads and has gaps at writes, and that asymmetry hits agents
disproportionately.** Every read path was scriptable, fast and complete. Almost every write
path pushed us out of the CLI into the app API or a hand-rolled workaround. An agent's loop is
observe → reason → change → verify, and "change" was consistently the weak link.

Second theme: **silent wrong answers cost far more than errors.** Three of the biggest time
sinks were cases where the platform accepted something and quietly did the wrong thing rather
than failing. An agent builds on a wrong premise and keeps going.

---

## Pain points, ranked by cost

### 1. `fragment_mods` cannot be written by any CLI command

`arm`, `gripper` and `cam` came from a shared fragment. The obvious attempt:

```
$ viam resource update --resource-name cam --config ...
Error: Resource "cam" not found in part config
```

Misleading — `cam` *is* in the resolved config and in `ResourceNames`, just not in the part's
own stanza. There is no `viam machines part fragment-mod set`, so no CLI path exists at all.
We wrote `jenga_push/patch_arm_config.py` against `AppClient.update_robot_part`: fetch the
whole config, mutate `fragment_mods` in memory, push it back — on a machine other teams share.

The CLI surface *looks* complete (`resource update`, `resource enable/disable`,
`part add-resource`), so nothing signals the exception until you hit it.

**Asks:** have the error name the fragment; add a `fragment-mod` subcommand; ideally let
`resource update` write the mod itself.

### 2. `viam resource update` replaces attributes instead of merging

Documented in `--help`, but a loaded gun. For `cam` we would have had to re-send
`serial_number`, which came from a fragment **variable** (`$variable: cam-serial-number`).
Hardcoding the literal would have silently detached it, so later fragment changes would not
propagate — with no warning.

**Ask:** `--merge`, or make merge the default and `--replace` explicit.

### 3. Two serial numbers per camera, and only one works

The largest single time sink. We enumerated all four cameras off the host's USB tree, built a
clean mapping table, and it was **useless as config input**:

```
Serial Number:        051122071371     <- what serial_number wants
ASIC Serial Number:   051323022274     <- what USB, Windows PnP and sysfs report
```

Every camera differs in both. The USB serial in a config does not error — it matches nothing.
The only place both appear together is a log line emitted at component construction.

It also produced a phantom: librealsense reported **5 devices for 4 cameras** with one
duplicate serial, which sent us chasing a hardware fault that did not exist.

**Ask:** accept either serial, surface both in discovery output, or state plainly in the
module README that the USB serial is not the one.

### 4. The discovery service was unreachable from both clients

Worth filing as a bug. `viam:realsense:discovery` was configured and visible as
`rdk service discovery rs-discovery`. But:

- CLI: `Target server does not expose service "viam.service.discovery.v1.DiscoveryService"`
- Python SDK: `ResourceNotFoundError('discovery', 'rs-discovery')`

Meanwhile the machine logs show it **ran**, at exactly the call timestamps:

```
[discover_resources] query_devices returned 5 devices
[discover_resources] Successfully created 4 configs
```

The request reached the module, it did the work, the response never reached either client.
Since discovery is the documented way to get camera serials, this forced a genuinely silly
workaround: add four throwaway RealSense components with no `serial_number`, let each grab the
next unclaimed device, and scrape the product serials out of the logs.

### 5. No plan-only IK check

After this:

```
all IK solutions failed constraints. Failures: { self-collision constraint:
violation between arm:link2 and gripper:case-gripper geometries: 100.00% }
```

we wanted to validate candidate waypoints without moving. `MotionClient` has `move`,
`get_plan`, `get_pose` — nothing answering "would this pose solve?" The only options were to
move the arm and find out, or compute geometry by hand. We did the latter: derived that the
flange sits `pencil_tip_offset_mm` nearer the base than the tool tip, computed flange reach per
waypoint, and picked 150 mm as a cutoff by reasoning rather than measurement.

**Strongest feature request.** For an agent driving real hardware a dry-run reachability
endpoint is the difference between reasoning and gambling. The error text itself is good —
naming `arm:link2` and `gripper:case-gripper` helped — but "the flange would be 16 mm from the
base" would have been instant.

### 6. `viam-server` runs on Windows; the camera modules do not

An expensive dead end where every individual step succeeds:

- `viam-server` has a stable Windows build ✓
- the built-in `webcam` model exists and `pion/mediadevices` has a Windows driver ✓
- the component **built successfully** ✓
- then: `no frames available to read`, permanently

We even dug the DirectShow moniker out of the Windows registry to get `video_path` right
(`##?#USB#VID_8086…` → `@device:pnp:\\?\usb#…\global`). It bound to the device and still
produced nothing — almost certainly because viam-server installs as a SYSTEM service and
Windows blocks camera access for session-0 services.

`viam-camera-realsense`'s `meta.json` says `linux/amd64, linux/arm64`; `find-webcams` says
`darwin/arm64, linux/amd64, linux/arm64`. Both discoverable, neither obvious before you have
committed to an architecture.

**Asks:** warn in the Windows installer that camera components will not work under a service
install; offer a user-session mode; surface module platform support where an agent looks while
*planning*.

### 7. Cancellation is anonymous

```
GRPCError: (<Status.CANCELLED: 1>, 'context canceled')
```

0.38 s into a move. Immediately after: manual mode off, state idle, errors zero, not moving, no
stale client. Never root-caused; we shipped a single retry and a note guessing at the app's TEST
panel. `cancelled by session <id>` or `superseded by a newer request on resource arm` would have
been actionable in one call.

### 8. An error that looked like an empty result

```
specifying both a start time and a count without an end time is not supported
```

A fair restriction, but we piped `viam machines part logs` into `grep`, the error went to
stderr, and we concluded **"no camera events in the logs"** — then reasoned from that. It
happened three times. Predictable agent failure mode: we pipe everything, and a rejection that
looks like empty output is indistinguishable from a real negative.

**Ask:** warn and still return results, rather than hard-failing.

### 9. SDK resource registration is order-dependent, with a misleading error

```python
ResourceNotFoundError('arm', 'arm')
```

…while `arm` sat in `robot.resource_names`. Cause: the Python SDK only registers a subtype
imported **before** the client connects. `common.py` imported `Camera` at module level so
cameras always worked; importing `Arm` inside a function produced an apparent contradiction —
the resource list says it is there, the typed lookup says it is not.

**Ask:** register lazily on lookup, or say "resource type `arm` is not registered — import
`viam.components.arm` before connecting". The current message points at the wrong thing.

### 10. The data `sequences` API is undiscoverable, and we rebuilt it by hand

Found only because a Viam engineer pasted an app URL
(`app.viam.com/data/sequences`) the day after the work was done.

A `Sequence` is a tagged time window on a machine part, scoped to specific
`(resource_name, method_name)` pairs, groupable into datasets and exportable:

```
Sequence { id, part_id, sequence_tags[], created_at, updated_at,
           start_time, end_time, resources[], dataset_ids[] }
```

`DataClient` exposes 11 methods for it: create / get / list / update / delete,
`get_sequence_binary_data`, `add_sequences_to_dataset`,
`remove_sequences_from_dataset`, `sequences_by_dataset_id`,
`start_sequence_dataset_export`, `get_sequence_dataset_export`.

**One Jenga push attempt is exactly a sequence**, one-to-one: the attempt's time
window, the part, the four cameras plus the arm's joint/pose methods as
`resources`, the operator's label as a `sequence_tag`, the train/test split as
dataset membership, and the training export as a sequence dataset export
(Parquet zip). We wrote `recorder.py`, the attempt-folder convention,
`attempts.csv` and the disk guard instead.

Where "sequence" appears:

| Where an agent would look | hits |
|---|---|
| docs sitetree | 0 |
| `llms.txt` | 0 |
| `viam data` subcommands | 0 (`export`, `query`, `delete`, `database`, `tag`, `index`) |
| Python SDK `DataClient` | 11 methods, one-line docstrings |
| anywhere discoverable | one clause in `viam dataset export --help` |

So the platform survey concluded there was no episode primitive and we built one.
**This is the clearest measurable cost of the discoverability gap in this whole
document: roughly a day of duplicated engineering that one line in `llms.txt`
would have prevented.**

A secondary trap: `AppClient` was checked first and has nothing. Sequences are on
`DataClient`. The `AppClient` / `DataClient` / `BillingClient` /
`MLTrainingClient` split is not obvious from outside, and "sequences" could
plausibly have been fleet rather than data.

**The fit is partial, and the reason is worth knowing.** Sequences reference
captured data, and the capture docs advise **0.5 Hz for cameras**, warning that
**above 1 Hz "generates large amounts of data"**. We run cameras at ~12 fps, two
orders of magnitude higher. So sequences cannot replace a continuous recorder;
they fit the step-level record, not video. Nothing in the sequences API surface
hints at that ceiling — it is only findable in a different docs page.

One correction against our own first reading: `DoCommand` **is** capturable
("every component also supports `GetWorldPose` and `DoCommand`"), so torque could
in principle ride along. But the capture page documents no way to specify a
DoCommand payload, so whether `{"load": ""}` in particular can be captured is
unverified. That gap matters for any module exposing a feature through
DoCommand — which, per the praise section below, is the recommended escape hatch.

**Asks:** give sequences a docs page and an `llms.txt` line; add
`viam data sequences list/create`; state in the sequences surface that it depends
on capture being on and what capture rates are realistic; and document how to
capture a `DoCommand` with a payload.

### 11. Docs: great affordance, poor discoverability

First attempts at `docs.viam.com` returned JS shells with no content. Then, from a footer line
found by accident: every page serves Markdown at `.md`, and `llms.txt` exists.

**`llms.txt` is the best agent-facing docs affordance we used.** It should be advertised much
harder — `viam --help`, an HTTP header, the 404 page. We nearly resorted to regexing HTML.

Related: the CLI setup guide says *"A Linux or macOS device to run viam-agent. For Windows or
ESP32, use Set up your first machine"*, which routes an agent to a GUI wizard. The real Windows
one-liner exists but is buried in the `viam-server` reference, not the setup guide.

---

## What saved significant time

### Read-only CLI reconstruction of the whole machine

The biggest win. The brief said *"ask me to open the Viam app, switch to JSON mode, and paste
the config."* Instead:

```
viam machines part config --part <id>
viam fragment get --fragment <id>            # x3
viam machines part run --method ResourceNames
```

Five calls gave the complete architecture — three fragments, all variables, the resolved
component list verified against the *running* machine — with zero user involvement. It also
surfaced something nobody would have thought to paste: **`collision_sensitivity` was `0`** on a
shared arm, meaning collision detection was entirely off. A safety finding that came directly
from config being machine-readable.

### `viam machines part cp` reading sysfs off the host

The turning point on the camera problem. We pulled `/sys/kernel/debug/usb/devices` straight off
the Linux host: full USB tree, bus topology, and **5000 Mbps on all four cameras** confirming
none had fallen back to USB 2. No SSH, no credentials, nothing for the user to run, read-only,
on a shared machine. An underrated capability — it turns "ask the human to describe their
hardware" into "go look."

### Module logs as a debugging surface

`viam-camera-realsense` logs unusually well: serial, ASIC serial, product ID, firmware version,
USB version, `Camera is locked`, `Got 160 stream profiles, looking for matches`. That verbosity
recovered all four product serials when the discovery API failed. **When the API broke, the logs
saved the session.**

### `DoCommand` as an escape hatch

"Can we read joint torques through Viam?" was an open question in the brief. One call:

```python
await arm.do_command({"load": ""})
# -> {"load": [-5.611, -1.719, -2.383, -0.071, -3.696, 0.006]}
```

Same for `get_state`, `get_error`, `enter_manual_mode`. A generic passthrough lets module
authors expose vendor features without an API design cycle, and lets an agent *verify a
capability exists* in one call instead of reading source.

### Mesh self-collision checking caught a real mistake before the hardware did

`use_urdfs: true` meant a bad standby pose — which would have folded the arm into its own
gripper — was refused by IK with nothing moving, on a shared arm with a human nearby. Much
better than a collision stop after the fact.

### The abstraction paid off on a mid-session replan

The cameras started on a Windows laptop; we built two-machine support, then the hardware moved
to the Linux host. Collapsing back to one machine was **editing a dict in a JSON file**. Zero
code changed.

### Transparent local transport

The machine's cloud address resolved to a LAN IP and the SDK connected via `127.0.0.1`. Camera
grabs came back in 40–100 ms instead of internet round trips, with identical code and no
configuration. For a 12 fps capture loop that is the difference between viable and not.

### Measured outcome

One config change, found entirely by reading:

| | before | after |
|---|---|---|
| wrist camera, one `get_images` | 2811 ms | **57 ms** |
| all four cameras together | 6.8–7.8 fps | **10.9–13.0 fps** |
| worst-case grab latency | 704–896 ms | 136–207 ms |

---

## Top three asks

1. **Make `sequences` discoverable** — a docs page, an `llms.txt` line, and a CLI
   subcommand. This one has a measured cost: roughly a day spent rebuilding a primitive that
   already existed. Highest return of anything here, and the cheapest to fix.
2. **A plan-only IK / reachability endpoint.** Highest value of the API asks.
3. **Writable `fragment_mods` from the CLI**, plus an error that names the fragment.

Close behind: fix the discovery round-trip, and make `serial_number` forgiving about which
serial it is handed.

Honourable mention: advertise `llms.txt` aggressively. It is great and almost invisible.

---

## Not Viam's fault

Separated out so it does not muddy the signal:

- The agent's shell ate backslash escapes in heredocs, corrupting a `.bat` file and two Python
  files. Environment, not platform.
- Importing `Arm` late was our bug — though the error message made it far harder to find.
- Misreading swallowed stderr as an empty result was our mistake, even if the ergonomics
  invited it.
- `write_location` denied when creating a machine in a shared org was correct RBAC.
