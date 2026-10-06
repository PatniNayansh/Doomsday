"""Turn the arm's manual (hand-guide) mode on or off, and read its state.

Manual mode makes the arm backdrivable so you can push it around by hand. That
is far easier and safer than jogging a pencil toward a Jenga tower with sliders,
so it is the intended way to do the calibrate.py touch points.

  python manual_mode.py state
  python manual_mode.py on          # counts down 7 s, then goes soft
  python manual_mode.py on 10       # give yourself 10 s instead
  python manual_mode.py off

The arm goes compliant the moment manual mode turns on, so it can sag or drift a
little under its own weight. Always turn it on with the pencil WELL CLEAR of the
tower, never hovering over it.
"""
import asyncio
import sys

from viam.components.arm import Arm

from common import ask, close_machines, connect_machines, load_env_file
from tower import load_json


async def main():
    what = (sys.argv[1] if len(sys.argv) > 1 else "state").lower()
    if what not in ("on", "off", "state"):
        raise SystemExit(__doc__)
    # The arm goes compliant the instant manual mode engages and can sag enough to
    # trip its own collision stop, so there is a countdown to get a hand under it.
    try:
        delay_s = float(sys.argv[2]) if len(sys.argv) > 2 else 7.0
    except ValueError:
        raise SystemExit("The second argument is the countdown in seconds, e.g. 'on 10'.")

    load_env_file()
    cfg = load_json("config.json")
    robots = await connect_machines(cfg, [])
    try:
        arm = Arm.from_robot(robots["arm"], cfg["arm_name"])

        async def show(label):
            for cmd in ({"get_state": True}, {"get_error": True}):
                try:
                    print(f"  {label} {cmd} -> {dict(await arm.do_command(cmd))}")
                except Exception as e:
                    print(f"  {label} {cmd} -> failed: {str(e)[:90]}")
            try:
                p = await arm.get_end_position()
                print(f"  {label} flange x={p.x:.1f} y={p.y:.1f} z={p.z:.1f}")
            except Exception as e:
                print(f"  {label} pose failed: {str(e)[:90]}")

        await show("now:")
        if what == "state":
            return

        if what == "on":
            print("\nManual mode makes the arm go limp enough to push by hand.")
            print("It can sag slightly, so the pencil must NOT be over the tower right now.")
            a = await ask("Is the arm clear of the tower? (yes/no): ")
            if not a.lower().startswith("y"):
                print("Cancelled. Nothing changed.")
                return
            print()
            print(f"GET YOUR HAND UNDER THE ARM NOW - going soft in {delay_s:.0f} s.")
            left = delay_s
            while left > 0:
                step = min(1.0, left)
                print(f"  {left:.0f}...", flush=True)
                await asyncio.sleep(step)
                left -= step
            print("  going soft now - support it!")
            cmd = {"enter_manual_mode": True}
        else:
            cmd = {"exit_manual_mode": True}

        try:
            print(f"\nsending {cmd}")
            print("  ->", dict(await arm.do_command(cmd)))
        except Exception as e:
            raise SystemExit(f"\nThat failed: {e}\n"
                             "Nothing was changed. Check the arm's state in the Viam app.")
        await show("after:")
        if what == "on":
            print("\nManual mode ON. Guide the pencil by hand. Run 'python manual_mode.py off'\n"
                  "before anything scripted moves the arm.")
        else:
            print("\nManual mode OFF. The arm is holding position again.")
    finally:
        await close_machines(robots)


if __name__ == "__main__":
    asyncio.run(main())
