"""Disk-space guard for long recording runs.

No Viam imports and no hardware, so this file can be tested on any laptop.
A run writes video and photos for hundreds of attempts, which fills a disk quietly.
These helpers are meant to be called from inside the attempt loop: once before an
attempt to decide whether to start it, once after to report what it cost, and every
so often to say how many more attempts still fit.

Everything here is deliberately forgiving. A guard that crashes halfway through a
data-collection session would cost more than the disk it was protecting, so when a
number cannot be read the functions say so in their message instead of raising.

Run this file directly for a self-test:  python storage.py
"""
import os
import shutil

# Thresholds, in gigabytes of FREE space on the volume holding the data folder.
# Under WARN we keep going but shout; under REFUSE the caller must not start another
# attempt, because a half-written attempt is worse than a missing one.
WARN_FREE_GB = 15
REFUSE_FREE_GB = 5

# The operator plans against roughly this much free space, even though the laptop
# currently reports far more. It is only used to answer "how many attempts did you
# budget for" - the real free space is always measured, never assumed.
PLANNED_BUDGET_GB = 60

# 1024-based, matching the units check_setup.py already prints.
GB = 1024 ** 3


def folder_size_bytes(path):
    """Add up every file under path. Returns bytes, and 0 if nothing could be read.

    The video recorder may still be closing files while we walk, so anything that
    vanishes or is locked between being listed and being measured is skipped - the
    rest of the walk still counts. Symlinks are measured as links, not followed, so
    we never count the same bytes twice or wander off this folder.
    """
    total = 0
    try:
        for root, _dirs, files in os.walk(path, onerror=lambda e: None):
            for name in files:
                try:
                    total += os.lstat(os.path.join(root, name)).st_size
                except OSError:
                    pass                    # gone, or still open - ignore this one file
    except Exception:
        return total                        # whatever we managed to add up is still useful
    return total


def free_bytes(path):
    """Free bytes on the volume holding path, or -1 if that cannot be worked out.

    The data folder may not exist yet on the very first attempt, so we walk up to the
    nearest parent that does exist - it sits on the same volume, which is all we need.
    """
    try:
        probe = os.path.abspath(path or ".")
        while not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:             # reached the root and still nothing - give up
                break
            probe = parent
        return shutil.disk_usage(probe).free
    except Exception:
        return -1


def human(n):
    """Short byte string: '0 B', '812 kB', '1.4 GB'. Negatives keep their sign.

    Returns 'unknown' for anything that is not a number, so a bad value prints as
    words rather than blowing up a status line.
    """
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "unknown"
    sign = "-" if n < 0 else ""
    n = abs(n)
    units = ("B", "kB", "MB", "GB", "TB")
    i = 0
    while n >= 1024.0 and i < len(units) - 1:
        n /= 1024.0
        i += 1
    # 1023.97 kB would otherwise print as '1024 kB', which reads as a mistake.
    if round(n, 1) >= 1024.0 and i < len(units) - 1:
        n /= 1024.0
        i += 1
    if units[i] == "B":
        return f"{sign}{n:.0f} B"
    text = f"{n:.1f}"
    if text.endswith(".0"):                 # '812 kB' reads better than '812.0 kB'
        text = text[:-2]
    return f"{sign}{text} {units[i]}"


def check_before_attempt(data_dir):
    """Is there room for another attempt? Returns (ok, message).

    ok is False only when we KNOW free space is below REFUSE_FREE_GB. If the disk
    cannot be read at all we return True and say so in the message: a guard that
    cannot measure must not be the thing that ends a long run.
    """
    try:
        free = free_bytes(data_dir)
        if free < 0:
            return True, "disk: could not read free space - carrying on, keep an eye on it"
        gb = free / float(GB)
        if gb < REFUSE_FREE_GB:
            return False, (f"disk: only {human(free)} free, under the {REFUSE_FREE_GB} GB "
                           "floor - not starting another attempt")
        if gb < WARN_FREE_GB:
            return True, (f"disk: WARNING {human(free)} free, under {WARN_FREE_GB} GB - "
                          f"the run stops at {REFUSE_FREE_GB} GB")
        return True, f"disk: {human(free)} free"
    except Exception as e:
        return True, f"disk: check failed ({e}) - carrying on"


def report_after_attempt(folder, data_dir=None):
    """Print what this attempt cost and what is left. Returns the numbers as a dict.

    folder:   the attempt's own folder, e.g. data/tower_001/attempt_0007_L05_mid.
    data_dir: the data root, used to pick the volume. Defaults to folder's volume,
              which is the same one in every normal layout.

    Keys: folder, folder_bytes, free_bytes (-1 if unreadable), warn (bool),
    folder_human, free_human. Callers can drop these straight into a CSV row.
    """
    out = {"folder": folder, "folder_bytes": 0, "free_bytes": -1, "warn": False,
           "folder_human": "unknown", "free_human": "unknown"}
    try:
        size = folder_size_bytes(folder)
        free = free_bytes(data_dir if data_dir else folder)
        out["folder_bytes"] = size
        out["free_bytes"] = free
        out["folder_human"] = human(size)
        if size == 0:
            # Either the recorder wrote nothing or we could not read the folder; both
            # are worth seeing on screen rather than reporting a confident '0 B'.
            print(f"attempt size  0 B - nothing measured in {folder}")
        else:
            print(f"attempt size  {human(size)}   ({folder})")
        if free < 0:
            print("free space    could not be read")
            return out
        out["free_human"] = human(free)
        print(f"free space    {human(free)}")
        if free / float(GB) < WARN_FREE_GB:
            out["warn"] = True
            print(f"              WARNING: under {WARN_FREE_GB} GB free. "
                  f"The run refuses to start an attempt below {REFUSE_FREE_GB} GB.")
        return out
    except Exception as e:
        print(f"attempt size  report failed: {e}")
        return out


def report_running_average(data_dir, attempt_sizes):
    """Mean size per finished attempt, and how many more attempts still fit.

    attempt_sizes: folder sizes in bytes of the attempts already done. The brief asks
    for this after the first 10 real attempts, but it works at any count - the caller
    decides when to call it.

    Keys: attempts, mean_bytes, free_bytes, attempts_left (None if unknown),
    attempts_in_budget (how many the operator's PLANNED_BUDGET_GB would hold).
    """
    out = {"attempts": 0, "mean_bytes": 0, "free_bytes": -1,
           "attempts_left": None, "attempts_in_budget": None}
    try:
        # Drop anything that is not a usable size - a failed measurement earlier in the
        # run must not turn into a negative size or crash the maths here. A genuine 0 is
        # kept, because three attempts that measured 0 B is a real thing worth printing.
        sizes = []
        for s in attempt_sizes or []:
            try:
                v = int(s)
            except (TypeError, ValueError):
                continue
            if v >= 0:
                sizes.append(v)
        out["attempts"] = len(sizes)
        if not sizes:
            print("size so far   no measured attempts yet - nothing to average")
            return out

        mean = sum(sizes) / float(len(sizes))
        out["mean_bytes"] = int(mean)
        plural = "" if len(sizes) == 1 else "s"
        print(f"size so far   {len(sizes)} attempt{plural}, {human(sum(sizes))} total, "
              f"{human(mean)} each on average")

        free = free_bytes(data_dir)
        out["free_bytes"] = free
        if mean < 1:
            # Every attempt measured 0 B, so dividing by the mean would blow up. Say it
            # plainly: either the recorder is not writing or the sizes were never filled in.
            print("              mean is 0 B - cannot estimate how many more fit")
            return out

        out["attempts_in_budget"] = int((PLANNED_BUDGET_GB * GB) // mean)
        print(f"              {out['attempts_in_budget']} attempts fit in the planned "
              f"{PLANNED_BUDGET_GB} GB budget")
        if free < 0:
            print("              free space could not be read - no estimate for this disk")
            return out
        out["attempts_left"] = int(free // mean)
        print(f"              {out['attempts_left']} more fit in the {human(free)} "
              "actually free now")
        return out
    except Exception as e:
        print(f"size so far   report failed: {e}")
        return out


if __name__ == "__main__":
    # Self-test. Writes only to the system temp folder and deletes it again, so it can
    # never touch anything in data/.
    import tempfile

    tmp = tempfile.mkdtemp(prefix="storage_selftest_")
    try:
        print(f"temp folder   {tmp}")

        print("\n--- human() edge cases ---")
        cases = [0, -0, 1, -1, 512, -512, 1023, 1024, 1536, -1536,
                 831488, 1024 ** 2, 1536 * 1024, 1024 ** 3,
                 int(1.4 * 1024 ** 3), -(1024 ** 3), 1024 ** 4, 5 * 1024 ** 4,
                 1023.97 * 1024, None, "nonsense"]
        for c in cases:
            print(f"  {str(c):>18s} -> {human(c)}")

        print("\n--- folder_size_bytes() ---")
        deep = os.path.join(tmp, "tower_001", "attempt_0001_L05_mid")
        os.makedirs(deep, exist_ok=True)
        written = 0
        for name, nbytes in (("video_left-cam.mp4", 100_000),
                             ("before_left-cam.jpg", 25_000),
                             ("arm_log.csv", 1_024),
                             ("meta.json", 311)):
            with open(os.path.join(deep, name), "wb") as fh:
                fh.write(b"x" * nbytes)
            written += nbytes
        got = folder_size_bytes(deep)
        print(f"  wrote {written} bytes, measured {got} ({human(got)}) -> "
              f"{'OK' if got == written else 'MISMATCH'}")
        root_got = folder_size_bytes(tmp)
        print(f"  whole tree {root_got} ({human(root_got)}) -> "
              f"{'OK' if root_got == written else 'MISMATCH'}")
        missing = folder_size_bytes(os.path.join(tmp, "no_such_folder"))
        print(f"  missing folder -> {missing} (expected 0, no exception)")
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty, exist_ok=True)
        print(f"  empty folder  -> {folder_size_bytes(empty)} (expected 0)")

        print("\n--- free_bytes() ---")
        f_here = free_bytes(tmp)
        print(f"  temp volume   {f_here} ({human(f_here)})")
        f_future = free_bytes(os.path.join(tmp, "does", "not", "exist", "yet"))
        print(f"  unmade path   {human(f_future)} -> "
              f"{'OK, walked up to a real parent' if f_future > 0 else 'could not read'}")

        print("\n--- check_before_attempt() ---")
        ok, msg = check_before_attempt(tmp)
        print(f"  ok={ok}  {msg}")
        ok2, msg2 = check_before_attempt(os.path.join(tmp, "not_created_yet"))
        print(f"  ok={ok2}  {msg2}")
        # Force the refuse and warn branches by moving the thresholds, then put them back.
        _warn, _refuse = WARN_FREE_GB, REFUSE_FREE_GB
        try:
            WARN_FREE_GB = 10 ** 9
            REFUSE_FREE_GB = 10 ** 9
            ok3, msg3 = check_before_attempt(tmp)
            print(f"  ok={ok3}  {msg3}   <- refuse branch")
            REFUSE_FREE_GB = 0
            ok4, msg4 = check_before_attempt(tmp)
            print(f"  ok={ok4}  {msg4}   <- warn branch")
        finally:
            WARN_FREE_GB, REFUSE_FREE_GB = _warn, _refuse

        print("\n--- report_after_attempt() ---")
        print(f"  returned {report_after_attempt(deep, tmp)}")
        print("  now with a folder that does not exist:")
        print(f"  returned {report_after_attempt(os.path.join(tmp, 'gone'), tmp)}")

        print("\n--- report_running_average() ---")
        print("  empty list:")
        print(f"  returned {report_running_average(tmp, [])}")
        print("  None instead of a list:")
        print(f"  returned {report_running_average(tmp, None)}")
        print("  all zeros (nothing measurable):")
        print(f"  returned {report_running_average(tmp, [0, 0, 0])}")
        print("  junk values mixed in:")
        print(f"  returned {report_running_average(tmp, [None, 'x', -5, 2 * 1024 ** 2])}")
        print("  ten realistic attempts of about 150 MB each:")
        tenish = [150 * 1024 ** 2 + i * 1024 ** 2 for i in range(10)]
        print(f"  returned {report_running_average(tmp, tenish)}")

        print("\nAll functions ran without raising.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"cleaned up     {tmp} exists={os.path.exists(tmp)}")
