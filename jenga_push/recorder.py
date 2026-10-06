"""Background video + arm-state recorder for one push attempt.

Start it just before the arm leaves standby, stop it once the arm is parked again:

    from recorder import AttemptRecorder
    async with AttemptRecorder(cams, arm, folder, cfg, read_torque) as rec:
        ...the whole push...
    meta["recording"] = rec.summary

or, if the push needs its own try/finally, `await rec.start()` / `await rec.stop()`.

It writes, into `folder`:
    video_<camera>.mp4              h264, one file per camera
    video_<camera>_timestamps.csv   frame_index, wall clock - the ONLY timing truth
    arm_log.csv                     ~20 Hz joints, flange pose and per-joint load

Two rules drove every design choice in here:

1. The recording must never slow the push down or break it. Nothing in this file is
   allowed to raise into the caller, and no frame is ever queued waiting for a slow
   encoder - it is dropped and counted instead. A lost frame costs us nothing; a
   stalled push costs us an attempt, and possibly the tower.
2. The frame rate is not steady and never will be. Measured on this rig, all four
   cameras polled together manage 11-13 fps each at 640x480 with single grabs as slow
   as 200 ms. The 15 fps cap below is a ceiling we mostly do not reach, so anything
   reading this data later must use the timestamp CSV, not an assumed fps.
"""
import asyncio
import csv
import datetime
import glob
import inspect
import os
import shutil
import time

import cv2
import numpy as np


DEFAULT_FPS_CAP = 15.0      # ceiling only - see the note at the top of this file
DEFAULT_ARM_HZ = 20.0
FFMPEG_WAIT_S = 5.0         # total grace for every encoder to finish, not each
BUFFER_FRAMES = 3           # how much unwritten video we tolerate before dropping

ARM_FIELDS = (["wall_clock_unix", "wall_clock_iso"]
              + [f"j{i}" for i in range(6)]
              + ["x", "y", "z", "o_x", "o_y", "o_z", "theta"]
              + [f"load_{i}" for i in range(6)])


# ---------- finding ffmpeg ----------

# winget drops ffmpeg in a versioned folder under LOCALAPPDATA and only puts it on
# PATH for shells opened afterwards, so a perfectly working install looks missing.
WINGET_PATTERN = ("Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "**", "bin",
                  "ffmpeg.exe")

_FFMPEG = False             # False = never looked; None = looked and it isn't there


def find_ffmpeg():
    """Full path to ffmpeg, or None. Searches the disk once and remembers."""
    global _FFMPEG
    if _FFMPEG is not False:
        return _FFMPEG
    found = shutil.which("ffmpeg")
    local = os.environ.get("LOCALAPPDATA")
    if not found and local:
        hits = sorted(glob.glob(os.path.join(local, *WINGET_PATTERN), recursive=True))
        found = hits[-1] if hits else None    # names sort by version, so last = newest
    _FFMPEG = found
    return found


def ffmpeg_available():
    return find_ffmpeg() is not None


# ---------- turning whatever the arm hands back into CSV cells ----------

def _numbers(obj, n=6):
    """n numbers out of `obj`, blanks where there aren't any.

    The arm's joint reply is a protobuf wrapper with `.values`, read_torque() gives a
    plain list, but it answers None when torque isn't configured and a dict when the
    command failed. A half-written row beats losing the whole log, so nothing here
    is allowed to raise.
    """
    if obj is None or isinstance(obj, (dict, BaseException)):
        vals = []
    else:
        vals = getattr(obj, "values", obj)
        if not isinstance(vals, (list, tuple)):
            try:
                vals = list(vals)
            except Exception:
                vals = []
    out = []
    for i in range(n):
        try:
            out.append(round(float(vals[i]), 4))
        except Exception:
            out.append("")
    return out


def _pose_cells(p):
    out = []
    for k in ("x", "y", "z", "o_x", "o_y", "o_z", "theta"):
        try:
            out.append(round(float(getattr(p, k)), 4))
        except Exception:
            out.append("")
    return out


def _iso(stamp):
    return datetime.datetime.fromtimestamp(stamp).isoformat(timespec="milliseconds")


def _shut(fh):
    """Close a file we may never have opened, without ever failing."""
    try:
        if fh is not None:
            fh.flush()
            fh.close()
    except Exception:
        pass


class _CameraTrack:
    """One camera's files, encoder and counters, so stop() has a single thing to tidy."""

    def __init__(self, name, folder):
        self.name = name
        self.mp4 = os.path.join(folder, f"video_{name}.mp4")
        self.csv_path = os.path.join(folder, f"video_{name}_timestamps.csv")
        self.log_path = os.path.join(folder, f"video_{name}_ffmpeg.log")
        self.proc = None
        self.log = None        # ffmpeg's stderr goes to a file, never a pipe: a pipe
                               # nobody reads fills up and stalls the encoder.
        self.fh = None
        self.rows = None
        self.size = None       # (w, h) fixed by the first real frame
        self.limit = 0         # bytes allowed to sit unwritten in ffmpeg's stdin
        self.written = 0
        self.dropped = 0


class AttemptRecorder:
    """Records every camera plus the arm for the length of one push attempt."""

    def __init__(self, cams, arm, folder, cfg, read_torque):
        self.cams = dict(cams or {})
        self.arm = arm
        self.folder = folder
        self.cfg = dict(cfg or {})
        self.read_torque = read_torque
        self.fps_cap = float(self.cfg.get("video_fps_cap") or DEFAULT_FPS_CAP)
        self.arm_hz = float(self.cfg.get("arm_log_hz") or DEFAULT_ARM_HZ)
        self.want_video = self.cfg.get("video", True)   # the caller's --no-video switch
        self.tracks = {}
        self.summary = {}
        self.arm_rows = 0
        self.arm_failed = 0
        self.arm_path = os.path.join(folder, "arm_log.csv")
        self._arm_fh = None
        self._arm_csv = None
        self._tasks = []
        self._t0 = None
        self._stopping = False
        self._stopped = False

    # ---------- starting and stopping ----------

    async def start(self):
        if self._tasks or self._stopped:
            return self                      # start() twice is a no-op, not an error
        try:
            os.makedirs(self.folder, exist_ok=True)
        except Exception as e:
            print(f"  (recorder: cannot make {self.folder}: {e} - nothing will be recorded)")
            self._stopped = True
            return self
        self._t0 = time.perf_counter()

        if self.want_video and not ffmpeg_available():
            print("  (recorder: ffmpeg not found, so VIDEO IS OFF for this attempt. "
                  "arm_log.csv is still being written. Install ffmpeg or open a new "
                  "shell so it lands on PATH.)")
            self.want_video = False

        if self.want_video:
            for name in self.cams:
                trk = _CameraTrack(name, self.folder)
                self.tracks[name] = trk
                self._tasks.append(asyncio.create_task(self._camera_task(trk),
                                                       name=f"rec-{name}"))
        if self.arm is not None:
            self._tasks.append(asyncio.create_task(self._arm_task(), name="rec-arm"))
        return self

    async def stop(self):
        """Tidy up and report. Safe to call twice, and never raises."""
        if self._stopped:
            return self.summary
        self._stopped = True
        self._stopping = True
        elapsed = time.perf_counter() - (self._t0 or time.perf_counter())

        for t in self._tasks:
            t.cancel()
        try:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        except Exception:
            pass
        self._tasks = []

        await self._finish_video()
        _shut(self._arm_fh)

        out = {}
        for name, trk in self.tracks.items():
            fps = trk.written / elapsed if elapsed > 0 else 0.0
            out[name] = {"frames": trk.written, "dropped": trk.dropped,
                         "seconds": round(elapsed, 2), "fps": round(fps, 2),
                         "mp4": trk.mp4}
            print(f"  video {name:10s} {trk.written:5d} frames, {trk.dropped:3d} dropped, "
                  f"{elapsed:5.1f} s, {fps:5.2f} fps -> {os.path.basename(trk.mp4)}")
        hz = self.arm_rows / elapsed if elapsed > 0 else 0.0
        out["_arm_log"] = {"rows": self.arm_rows, "failed": self.arm_failed,
                           "seconds": round(elapsed, 2), "hz": round(hz, 2),
                           "path": self.arm_path}
        if self.arm is not None:
            print(f"  arm log          {self.arm_rows:5d} rows,  {self.arm_failed:3d} failed, "
                  f"{elapsed:5.1f} s, {hz:5.2f} Hz -> arm_log.csv")
        self.summary = out
        return out

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.stop()
        return False                         # never swallow the caller's exception

    # ---------- cameras ----------

    async def _camera_task(self, trk):
        """Grab, decode, pipe to ffmpeg, stamp. One bad frame must not end the task."""
        cam = self.cams[trk.name]
        period = 1.0 / self.fps_cap
        next_at = time.perf_counter()
        try:
            while not self._stopping:
                now = time.perf_counter()
                if now < next_at:
                    await asyncio.sleep(next_at - now)
                # Pushing the schedule forward from *now* rather than adding a period to
                # a deadline we already missed stops a slow patch turning into a burst.
                next_at = max(time.perf_counter(), next_at) + period
                try:
                    bgr = await self._grab(cam)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    trk.dropped += 1
                    continue
                # Stamped the moment the frame reached us. The photons were earlier by
                # however long the camera and network took, so treat this as an upper
                # bound - it is still the only honest number we have.
                stamp = time.time()
                if bgr is None:
                    trk.dropped += 1
                    continue
                if trk.proc is None:
                    # The size has to come from a real frame: the cameras are configured
                    # for 640x480 but a reconfigure could change that under us.
                    if not await self._start_ffmpeg(trk, int(bgr.shape[1]),
                                                    int(bgr.shape[0])):
                        return               # no encoder, so stop trying; arm log goes on
                try:
                    if (int(bgr.shape[1]), int(bgr.shape[0])) != trk.size:
                        # A different size would shift every byte after it in the raw
                        # stream, wrecking the rest of the file, so squeeze it back.
                        bgr = cv2.resize(bgr, trk.size)
                except Exception:
                    trk.dropped += 1
                    continue
                if self._write_frame(trk, bgr):
                    self._stamp(trk, trk.written, stamp)
                    trk.written += 1
                else:
                    trk.dropped += 1
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"  (recorder: camera {trk.name} stopped early: {e})")

    async def _grab(self, cam):
        """One decoded BGR frame, or None. Colour only - depth would double the bytes."""
        try:
            images, _ = await cam.get_images(filter_source_names=["color"])
        except TypeError:
            images, _ = await cam.get_images()   # SDK older than filter_source_names
        for im in images:
            if "dep" in str(getattr(im, "mime_type", "") or ""):
                continue
            bgr = cv2.imdecode(np.frombuffer(im.data, np.uint8), cv2.IMREAD_COLOR)
            if bgr is not None:
                return bgr
        return None

    async def _start_ffmpeg(self, trk, w, h):
        """Spawn the encoder for one camera. False means give up on video for it."""
        exe = find_ffmpeg()
        if not exe:
            return False
        args = [exe, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
                # Nominal only, so players run the file at roughly real speed. Real
                # per-frame timing lives in the timestamps CSV.
                "-framerate", f"{self.fps_cap:g}", "-i", "-", "-an",
                "-c:v", "libx264",
                "-crf", str(self.cfg.get("video_crf", 23)),
                "-preset", str(self.cfg.get("video_preset", "veryfast")),
                "-pix_fmt", "yuv420p",
                "-g", str(self.cfg.get("video_gop", 30)),
                trk.mp4]
        try:
            trk.log = open(trk.log_path, "wb")
            trk.proc = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL, stderr=trk.log)
            trk.fh = open(trk.csv_path, "w", newline="", encoding="utf-8")
            trk.rows = csv.writer(trk.fh)
            trk.rows.writerow(["frame_index", "wall_clock_unix", "wall_clock_iso"])
            trk.fh.flush()
        except Exception as e:
            print(f"  (recorder: ffmpeg would not start for {trk.name}: {e} - "
                  "no video from this camera)")
            _shut(trk.fh)
            _shut(trk.log)
            trk.proc = None
            return False
        trk.size = (w, h)
        trk.limit = BUFFER_FRAMES * w * h * 3
        return True

    def _write_frame(self, trk, bgr):
        """True if ffmpeg took the frame. Drops rather than wait, every time."""
        proc = trk.proc
        if proc is None or proc.returncode is not None or proc.stdin is None:
            return False
        try:
            tr = proc.stdin.transport
            if tr is None or tr.is_closing():
                return False
            # write() buffers instead of blocking, so the only way to stop a slow
            # encoder eating memory - and eventually the push - is to refuse frames
            # ourselves once its backlog is a few frames deep.
            if tr.get_write_buffer_size() > trk.limit:
                return False
            proc.stdin.write(bgr.tobytes())
            return True
        except Exception:
            return False

    def _stamp(self, trk, index, stamp):
        try:
            trk.rows.writerow([index, f"{stamp:.6f}", _iso(stamp)])
            if index % 15 == 0:              # cheap insurance without a write per frame
                trk.fh.flush()
        except Exception:
            pass

    # ---------- arm ----------

    async def _arm_task(self):
        try:
            self._arm_fh = open(self.arm_path, "w", newline="", encoding="utf-8")
            self._arm_csv = csv.writer(self._arm_fh)
            self._arm_csv.writerow(ARM_FIELDS)
            self._arm_fh.flush()
        except Exception as e:
            print(f"  (recorder: cannot write arm_log.csv: {e})")
            return
        period = 1.0 / self.arm_hz
        next_at = time.perf_counter()
        try:
            while not self._stopping:
                now = time.perf_counter()
                if now < next_at:
                    await asyncio.sleep(next_at - now)
                next_at = max(time.perf_counter(), next_at) + period
                stamp = time.time()
                # All three reads at once, so the row describes one moment rather than
                # smearing across three round trips while the arm is moving.
                joints, pose, load = await asyncio.gather(
                    self.arm.get_joint_positions(), self.arm.get_end_position(),
                    self._torque(), return_exceptions=True)
                if any(isinstance(v, BaseException) for v in (joints, pose, load)):
                    self.arm_failed += 1
                try:
                    self._arm_csv.writerow([f"{stamp:.6f}", _iso(stamp)]
                                           + _numbers(joints) + _pose_cells(pose)
                                           + _numbers(load))
                    self.arm_rows += 1
                    if self.arm_rows % 20 == 0:
                        self._arm_fh.flush()
                except Exception:
                    self.arm_failed += 1
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"  (recorder: arm log stopped early: {e})")

    async def _torque(self):
        """read_torque() as handed to us, whether it is a coroutine function or not."""
        if self.read_torque is None:
            return None
        out = self.read_torque()
        if inspect.isawaitable(out):
            out = await out
        return out

    # ---------- shutdown ----------

    async def _finish_video(self):
        """Close every encoder together, so stopping costs one wait and not one each."""
        waits = []
        for trk in self.tracks.values():
            _shut(trk.fh)
            if trk.proc is None:
                _shut(trk.log)
                continue
            try:
                if trk.proc.stdin is not None:
                    # close() flushes whatever is still buffered first, which is exactly
                    # the tail of the video, then sends ffmpeg its end-of-input.
                    trk.proc.stdin.close()
            except Exception:
                pass
            waits.append(trk.proc.wait())
        if waits:
            try:
                await asyncio.wait_for(asyncio.gather(*waits, return_exceptions=True),
                                       FFMPEG_WAIT_S)
            except Exception:
                pass                         # timeout included: we kill rather than hang
        for trk in self.tracks.values():
            p = trk.proc
            if p is not None and p.returncode is None:
                print(f"  (recorder: ffmpeg for {trk.name} did not finish in "
                      f"{FFMPEG_WAIT_S:.0f} s - killing it, the mp4 may be short)")
                try:
                    p.kill()
                    await asyncio.wait_for(p.wait(), 1.0)
                except Exception:
                    pass
            _shut(trk.log)


if __name__ == "__main__":
    # Deliberately hardware-free: this only proves we can find the encoder, which is
    # the one thing about this file that depends on the machine it runs on.
    import subprocess

    path = find_ffmpeg()
    print(f"find_ffmpeg()      -> {path}")
    print(f"ffmpeg_available() -> {ffmpeg_available()}")
    print(f"on PATH            -> {shutil.which('ffmpeg')}")
    if path:
        try:
            first = subprocess.run([path, "-version"], capture_output=True, text=True,
                                   timeout=15).stdout.splitlines()[0]
            print(f"version            -> {first}")
        except Exception as e:
            print(f"version            -> found it but could not run it: {e}")
    else:
        print("Video would be disabled for every attempt; arm_log.csv still gets written.")
