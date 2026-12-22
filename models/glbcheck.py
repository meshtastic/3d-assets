#!/usr/bin/env python3
# /// script
# requires-python = "==3.13.*"  # one Python everywhere, so every machine builds the same models
# dependencies = ["trimesh", "numpy", "scipy", "networkx", "embreex"]
# ///
"""Check a GLB for faults that are easy to miss in one render: a surface that can be seen through,
a part that floats free of the rest, and a model grown too heavy for a phone or headset.

usage: glbcheck.py <spec.toml> <file.glb>

A spec can allow what is right for its device, and has to be exact about it:

    [check]
    floating = ["Puff_c_ffffff"]  # these parts float; also size = <KB>, draws = <n>, see_through = <n>
"""

import os
import sys
import tomllib

import numpy as np
import trimesh
from scipy import ndimage

MAX_KB = 1300
MAX_DRAWS = 45
MAX_SEE_THROUGH = 100     # rays in a million that meet the inside of a surface first; edges alone give up to 70
GRID_M = 0.0005           # parts this close touch; twice as far apart, they float; between is up to the grid
SPECK_M = 0.001           # loose bits smaller than this are left to the drawing
DIRECTIONS = 96
RAYS = 25000


def placed(scene):
    """Every mesh in place with its node's name: the ones that show, and the ones hidden at scale 0,
    which an app can show, at full size."""
    shown, hidden = [], []
    for node in scene.graph.nodes_geometry:
        matrix, name = scene.graph[node]
        mesh = scene.geometry[name].copy()
        if abs(np.linalg.det(matrix)) < 1e-12:
            mesh.apply_translation(matrix[:3, 3])
            hidden.append((node, mesh))
        else:
            mesh.apply_transform(matrix)
            shown.append((node, mesh))
    return shown, hidden


def see_through(meshes):
    """Rays in a million, from all around, that hit the back of a face first, and the parts they hit."""
    counts = np.cumsum([0] + [len(m.vertices) for _, m in meshes])
    whole = trimesh.Trimesh(np.vstack([m.vertices for _, m in meshes]),
                            np.vstack([m.faces + k for (_, m), k in zip(meshes, counts)]), process=False)
    owner = np.repeat(np.arange(len(meshes)), [len(m.faces) for _, m in meshes])
    middle, size = whole.bounds.mean(axis=0), np.linalg.norm(whole.extents)
    random = np.random.default_rng(1)
    hits, bad = 0, np.zeros(len(meshes), dtype=int)
    for k in range(DIRECTIONS):
        # Even over the sphere, a golden angle apart.
        up = 1 - 2 * (k + 0.5) / DIRECTIONS
        turn = k * np.pi * (3 - 5 ** 0.5)
        flat = (1 - up * up) ** 0.5
        toward = np.array([np.cos(turn) * flat, np.sin(turn) * flat, up])
        across = np.cross(toward, [0, 0, 1])
        across /= np.linalg.norm(across)
        spread = (random.random((RAYS, 2)) - 0.5) * size
        start = middle + toward * size * 2 + spread[:, :1] * across + spread[:, 1:] * np.cross(toward, across)
        face, _ = whole.ray.intersects_id(start, np.tile(-toward, (RAYS, 1)), multiple_hits=False)
        inside = whole.face_normals[face] @ -toward > 0.02
        hits += len(face)
        bad += np.bincount(owner[face[inside]], minlength=len(meshes))
    names = [meshes[i][0] for i in np.argsort(-bad) if bad[i]][:3]
    return 1e6 * bad.sum() / max(hits, 1), names


def covered(mesh, low):
    """The grid cells the surface passes through."""
    tri = mesh.triangles
    side = np.linalg.norm(np.roll(tri, -1, axis=1) - tri, axis=2)
    # Rows of points from the longest side of each triangle up to its far corner.
    turn = (side.argmax(axis=1)[:, None] + np.arange(3)) % 3
    a, b, tip = np.moveaxis(np.take_along_axis(tri, turn[:, :, None], axis=1), 1, 0)
    longest = side.max(axis=1)
    height = 2 * mesh.area_faces / np.maximum(longest, 1e-12)
    step = GRID_M * 0.7
    rows = np.ceil(height / step).astype(int) + 1
    of = np.repeat(np.arange(len(tri)), rows)
    up = (np.arange(len(of)) - np.repeat(np.cumsum(rows) - rows, rows)) / np.maximum(rows[of] - 1, 1)
    start, end = (p[of] + (tip[of] - p[of]) * up[:, None] for p in (a, b))
    count = np.ceil(longest[of] * (1 - up) / step).astype(int) + 1
    row = np.repeat(np.arange(len(of)), count)
    along = (np.arange(len(row)) - np.repeat(np.cumsum(count) - count, count)) / np.maximum(count[row] - 1, 1)
    points = start[row] + (end[row] - start[row]) * along[:, None]
    return np.unique(((points - low) / GRID_M).astype(np.int32), axis=0)


def floating(meshes):
    """The parts with a piece that touches nothing connected to the largest piece."""
    low = np.min([m.bounds[0] for _, m in meshes], axis=0) - 2 * GRID_M
    cells = [covered(mesh, low) for _, mesh in meshes]
    grid = np.zeros(np.max([c.max(axis=0) for c in cells], axis=0) + 3, dtype=bool)
    for c in cells:
        grid[tuple(c.T)] = True
    # Filled, so a part sealed inside a case counts as held by it.
    label, count = ndimage.label(ndimage.binary_fill_holes(grid), structure=np.ones((3, 3, 3)))
    size = np.array([max(s.stop - s.start for s in box) for box in ndimage.find_objects(label)])
    cells_in = np.bincount(label.ravel(), minlength=count + 1)[1:]
    loose = np.nonzero((size * GRID_M > SPECK_M) & (np.arange(count) != np.argmax(cells_in)))[0] + 1
    return sorted(node for (node, _), c in zip(meshes, cells) if np.isin(label[tuple(c.T)], loose).any())


def check(spec_path, path):
    with open(spec_path, "rb") as f:
        allowed = tomllib.load(f).get("check", {})
    shown, hidden = placed(trimesh.load(path, force="scene"))
    through, where = see_through(shown)
    for part in hidden:
        more, name = see_through([part])
        if more > through:
            through, where = more, name
    kb, draws = os.path.getsize(path) / 1024, len(shown) + len(hidden)
    problems = []
    for key, value, limit, text in (
        ("size", kb, MAX_KB, "{:.0f} KB, over {}"),
        ("draws", draws, MAX_DRAWS, "{} draw calls, over {}"),
        ("see_through", through, MAX_SEE_THROUGH, "{:.0f} rays in a million see inside a part, over {}: " + ", ".join(where)),
    ):
        if value > allowed.get(key, limit):
            problems.append(f"{key}: " + text.format(value, allowed.get(key, limit)))
        elif key in allowed and value <= limit:
            problems.append(f"{key}: the spec allows {allowed[key]}, but it is within {limit} already")
    loose, expected = set(floating(shown)), set(allowed.get("floating", []))
    if loose - expected:
        problems.append(f"floating: apart from the rest: {', '.join(sorted(loose - expected))}")
    if expected - loose:
        problems.append(f"floating: the spec allows parts that don't float: {', '.join(sorted(expected - loose))}")
    unknown = set(allowed) - {"size", "draws", "see_through", "floating"}
    if unknown:
        problems.append(f"unknown [check] keys: {', '.join(sorted(unknown))}")
    for problem in problems:
        print(f"{path}: failed: {problem}")
    if not problems:
        print(f"{path}: passed model checks ({kb:.0f} KB, {draws} draw calls, "
              f"{through:.0f} see-through rays in a million)")
    return not problems


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: glbcheck.py <spec.toml> <file.glb>")
    sys.exit(0 if check(sys.argv[1], sys.argv[2]) else 1)
