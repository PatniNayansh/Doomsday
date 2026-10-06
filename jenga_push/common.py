"""Viam connection, camera, pose and marker helpers shared by both scripts."""
import asyncio
import json
import math
import os

import cv2
import numpy as np
from viam.components.camera import Camera
from viam.proto.common import Pose
from viam.robot.client import RobotClient

from tower import HERE, load_json, save_json  # noqa: F401 (re-exported)


async def ask(prompt):
    """input() that doesn't freeze the Viam connection while we wait."""
    return (await asyncio.to_thread(input, prompt)).strip()


# The hardware is split across two Viam machines, so there are two sets of credentials.
#   "arm"  -> armfarm10: the xArm 6, its gripper, and the wrist camera.
#   "cams" -> jenga-cams: the three D435s plugged into the Windows laptop.
# A camera's machine comes from the "cameras" map in config.json.
MACHINE_ENV = {
    "arm": ("VIAM_ADDRESS", "VIAM_API_KEY", "VIAM_API_KEY_ID"),
    "cams": ("VIAM_CAMS_ADDRESS", "VIAM_CAMS_API_KEY", "VIAM_CAMS_API_KEY_ID"),
}


ENV_FILE = os.path.join(HERE, "viam.env")


def load_env_file(path=ENV_FILE):
    """Read KEY=VALUE lines from viam.env into os.environ.

    Real environment variables win, so you can always override the file. This
    keeps the credentials in one place instead of a shell you have to set up
    again every time.
    """
    if not os.path.exists(path):
        return 0
    n = 0
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and v and not os.environ.get(k):
                os.environ[k] = v
                n += 1
    return n


async def connect(which="arm"):
    load_env_file()
    try:
        addr_k, key_k, key_id_k = MACHINE_ENV[which]
    except KeyError:
        raise SystemExit(f"Unknown machine '{which}'. Known: {', '.join(MACHINE_ENV)}")
    missing = [k for k in (addr_k, key_k, key_id_k) if not os.environ.get(k)]
    if missing:
        raise SystemExit(f"Machine '{which}': set {', '.join(missing)} first (see README).")
    opts = RobotClient.Options.with_api_key(
        api_key=os.environ[key_k], api_key_id=os.environ[key_id_k])
    return await RobotClient.at_address(os.environ[addr_k], opts)


def camera_machine(cfg, name):
    """Which machine holds this camera. Defaults to the arm's machine."""
    return (cfg.get("cameras") or {}).get(name, "arm")


def machines_needed(cfg, camera_names=None):
    """Every machine we have to connect to: the arm's, plus any holding a camera we want."""
    names = cfg["record_cameras"] if camera_names is None else camera_names
    return sorted({"arm"} | {camera_machine(cfg, n) for n in names})


async def connect_machines(cfg, camera_names=None):
    """Connect to every machine we need. Returns {machine_name: RobotClient}."""
    robots = {}
    try:
        for which in machines_needed(cfg, camera_names):
            robots[which] = await connect(which)
    except BaseException:
        for r in robots.values():
            await r.close()
        raise
    return robots


async def close_machines(robots):
    for r in robots.values():
        try:
            await r.close()
        except Exception as e:
            print(f"  (closing a connection failed: {e})")


# ---------- poses ----------
# arm.get_end_position() / move_to_position() refer to the arm's wrist flange,
# not the pencil. tip_offset = flange face -> pencil tip, along the tool axis.

def _unit3(x, y, z):
    d = math.sqrt(x * x + y * y + z * z)
    return (x / d, y / d, z / d)


def tip_from_pose(p, tip_offset):
    o = _unit3(p.o_x, p.o_y, p.o_z)
    return (p.x + tip_offset * o[0], p.y + tip_offset * o[1], p.z + tip_offset * o[2])


def pose_for_tip(tip, n_xy, theta, tip_offset):
    """Flange pose that puts the pencil tip at `tip`, pencil horizontal along n."""
    ox, oy = n_xy
    return Pose(x=tip[0] - tip_offset * ox, y=tip[1] - tip_offset * oy, z=tip[2],
                o_x=ox, o_y=oy, o_z=0.0, theta=theta)


def pose_dict(p):
    return {k: getattr(p, k) for k in ("x", "y", "z", "o_x", "o_y", "o_z", "theta")}


# ---------- cameras ----------

async def grab(cam):
    """Return (bgr_image, raw_bytes, extension) for a camera's colour image."""
    images, _ = await cam.get_images()
    for im in images:
        mt = str(getattr(im, "mime_type", "") or "")
        if "dep" in mt:                      # skip depth images
            continue
        raw = im.data
        bgr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:                      # raw format cv2 can't read
            try:
                from viam.media.utils.pil import viam_to_pil_image
                bgr = cv2.cvtColor(np.array(viam_to_pil_image(im).convert("RGB")),
                                   cv2.COLOR_RGB2BGR)
                ok, enc = cv2.imencode(".jpg", bgr)
                raw = enc.tobytes()
            except Exception:
                continue
        ext = ".png" if "png" in mt else ".jpg"
        return bgr, raw, ext
    raise RuntimeError("Camera returned no colour image.")


def get_cameras(robots, cfg, names):
    """Camera objects by name, each taken from the machine that actually holds it.

    `robots` is the dict from connect_machines(), or a single RobotClient if
    every camera happens to live on the arm's machine.
    """
    if not isinstance(robots, dict):
        robots = {"arm": robots}
    out = {}
    for n in dict.fromkeys(names):
        which = camera_machine(cfg, n)
        if which not in robots:
            raise SystemExit(f"Camera '{n}' is on machine '{which}', which isn't connected.")
        out[n] = Camera.from_robot(robots[which], n)
    return out


async def save_frames(cams, folder, tag):
    """Save one image from every camera. Returns the overview-sized dict of images."""
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name, cam in cams.items():
        try:
            bgr, raw, ext = await grab(cam)
            with open(os.path.join(folder, f"{tag}_{name}{ext}"), "wb") as fh:
                fh.write(raw)
            out[name] = bgr
        except Exception as e:
            print(f"  (camera {name} failed: {e})")
    return out


# ---------- ArUco marker on the top block ----------

class MarkerWatch:
    """Tracks how far (in pixels) the top-block marker has moved since the baseline."""

    def __init__(self, marker_id=None):
        d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        try:
            det = cv2.aruco.ArucoDetector(d, cv2.aruco.DetectorParameters())
            self._detect = det.detectMarkers
        except AttributeError:               # older OpenCV
            p = cv2.aruco.DetectorParameters_create()
            self._detect = lambda g: cv2.aruco.detectMarkers(g, d, parameters=p)
        self.marker_id = marker_id
        self.base = None
        self.noise = 0.0

    def corners(self, bgr):
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        corners, ids, _ = self._detect(gray)
        if ids is None:
            return None
        for c, i in zip(corners, ids.flatten()):
            if self.marker_id is None or int(i) == self.marker_id:
                return c.reshape(4, 2)
        return None

    def set_baseline(self, frames):
        found = [c for c in (self.corners(f) for f in frames) if c is not None]
        if not found:
            raise RuntimeError("Top-block marker not visible in the overview camera.")
        self.base = np.mean(found, axis=0)
        self.noise = max(float(np.mean(np.linalg.norm(c - self.base, axis=1))) for c in found)

    def displacement(self, bgr):
        c = self.corners(bgr)
        if c is None:
            return None
        return float(np.mean(np.linalg.norm(c - self.base, axis=1)))
