"""Tower geometry and game state.

No Viam imports here, so this file can be tested on any laptop.
All distances are in millimetres, in the arm's base frame.
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def load_json(name):
    with open(os.path.join(HERE, name)) as fh:
        return json.load(fh)


def save_json(name, data):
    with open(os.path.join(HERE, name), "w") as fh:
        json.dump(data, fh, indent=2)


def _unit2(x, y):
    d = math.hypot(x, y)
    if d < 1e-9:
        raise ValueError("Two calibration points are on top of each other.")
    return x / d, y / d


def build_geometry(left, right, top, layers_at_cal, bottom_points_at_arm,
                   block_len=75.0, block_w=25.0):
    """Work out where the tower is from three touched points.

    left, right: pencil-tip (x, y, z) at the bottom-left and bottom-right corners
                 of the tower's FRONT face (the face pointing at the arm).
                 Left/right = as seen from the arm.
    top:         pencil-tip (x, y, z) touching the top surface of the tower.
    """
    fx, fy = right[0] - left[0], right[1] - left[1]
    width = math.hypot(fx, fy)
    fx, fy = _unit2(fx, fy)                     # along the front face, left -> right
    mx, my = (left[0] + right[0]) / 2, (left[1] + right[1]) / 2
    nx, ny = fy, -fx                            # perpendicular to the face
    if nx * mx + ny * my < 0:                   # make it point AWAY from the arm base
        nx, ny = -nx, -ny
    table_z = (left[2] + right[2]) / 2
    layer_h = (top[2] - table_z) / layers_at_cal
    return {
        "front_mid": [mx, my],
        "f": [fx, fy],
        "n": [nx, ny],                          # push direction
        "table_z": table_z,
        "layer_h": layer_h,
        "face_width_measured": width,
        "center": [mx + nx * block_len / 2, my + ny * block_len / 2],
        "layers_at_cal": layers_at_cal,
        "bottom_points_at_arm": bottom_points_at_arm,
        "block_len": block_len,
        "block_w": block_w,
    }


def pushable(g, layer):
    """Only layers whose blocks point at the arm can be pushed from the front."""
    return (layer % 2 == 1) == g["bottom_points_at_arm"]


def tip_point(g, layer, slot, depth):
    """Pencil-tip position for block (layer, slot).

    layer: 1 = bottom.  slot: 0 = left, 1 = middle, 2 = right (seen from the arm).
    depth: mm past the front face. Negative = still in front of the face.
    """
    off = (slot - 1) * g["block_w"]
    x = g["front_mid"][0] + off * g["f"][0] + depth * g["n"][0]
    y = g["front_mid"][1] + off * g["f"][1] + depth * g["n"][1]
    z = g["table_z"] + (layer - 0.5) * g["layer_h"]
    return (x, y, z)


def standby_point(g, distance, height):
    """A parked spot in front of the tower, used between attempts."""
    x = g["front_mid"][0] - distance * g["n"][0]
    y = g["front_mid"][1] - distance * g["n"][1]
    return (x, y, g["table_z"] + height)


class TowerState:
    """Remembers which tower we're on and which blocks are gone. Saved to disk."""

    def __init__(self, path, start_layers=10):
        self.path = path
        self.d = {"tower_id": 1, "placed": 0, "removed": [], "attempts": 0,
                  "start_layers": start_layers}
        if os.path.exists(path):
            with open(path) as fh:
                self.d.update(json.load(fh))

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w") as fh:
            json.dump(self.d, fh, indent=2)

    @property
    def full_layers(self):
        return self.d["start_layers"] + self.d["placed"] // 3

    def removed_set(self):
        return {tuple(b) for b in self.d["removed"]}

    def mark_removed(self, layer, slot):
        self.d["removed"].append([layer, slot])
        self.d["placed"] += 1          # the removed block goes on top

    def rebuild(self, start_layers=10):
        self.d.update({"tower_id": self.d["tower_id"] + 1, "placed": 0,
                       "removed": [], "start_layers": start_layers})

    def split(self, every_nth):
        return "test" if self.d["tower_id"] % every_nth == 0 else "train"


def candidates(g, state, min_height_mm):
    """All blocks the robot is allowed to push right now."""
    gone = state.removed_set()
    out = []
    # Never the top full layer, nor anything above it (Jenga rule).
    for layer in range(1, state.full_layers):
        if not pushable(g, layer):
            continue
        if (layer - 0.5) * g["layer_h"] < min_height_mm:
            continue                   # gripper would hit the table
        gone_here = {s for (l, s) in gone if l == layer}
        for slot in range(3):
            if slot in gone_here:
                continue
            remain = {0, 1, 2} - gone_here - {slot}
            # Don't leave a layer standing on a single side block.
            if 1 in remain or {0, 2} <= remain:
                out.append((layer, slot))
    return out
