"""Offline Oraxen migration for J2B four-bone head-slot attachables."""

from __future__ import annotations

import copy
import itertools
import json
import math
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import yaml


def _transform(point: list[float], bone: dict, pose: dict) -> list[float]:
    pivot = bone.get("pivot", [0, 0, 0])
    scale = pose.get("scale", 1)
    if isinstance(scale, (float, int)):
        scale = [scale] * 3
    p = [(point[i] - pivot[i]) * scale[i] for i in range(3)]
    for i, degrees in enumerate(pose.get("rotation", bone.get("rotation", []))):
        angle = math.radians(degrees if i == 2 else -degrees)
        a, b = (i + 1) % 3, (i + 2) % 3
        c, s = math.cos(angle), math.sin(angle)
        p[a], p[b] = p[a] * c - p[b] * s, p[a] * s + p[b] * c
    offset = pose.get("position", [0, 0, 0])
    return [p[i] + pivot[i] + offset[i] for i in range(3)]


def bounds(bones: list[dict], pose: dict) -> list[tuple[float, ...]]:
    """Rotated cube AABBs in blocks relative to the placed item's floor."""
    index = {b["name"]: b for b in bones}
    if not {"root_item", "root_item_x", "root_item_y", "root_item_z"} <= index.keys():
        raise ValueError("Expected J2B four-bone geometry")
    boxes = []
    for bone in bones:
        chain = []
        node = bone
        while node:
            if len(chain) >= len(index):
                raise ValueError("Cyclic bone parent")
            chain.append(node)
            node = index[node["parent"]] if "parent" in node else None
        for cube in bone.get("cubes", []):
            points = []
            inflate = cube.get("inflate", 0)
            for corner in itertools.product((0, 1), repeat=3):
                p = [
                    cube["origin"][i]
                    - inflate
                    + corner[i] * (cube["size"][i] + 2 * inflate)
                    for i in range(3)
                ]
                p = _transform(p, cube, {})
                for link in chain:
                    p = _transform(p, link, pose.get(link["name"], {}))
                p[1] += 8 - 23
                points.append(p)
            boxes.append(
                tuple(fn(axis) / 16 for fn in (min, max) for axis in zip(*points))
            )
    if not boxes:
        raise ValueError("No cubes found")
    return boxes


def _model_head(pack: ZipFile, model: str) -> dict:
    seen = set()
    while model and not model.startswith("builtin/"):
        if model in seen:
            raise ValueError("Cyclic Java model parent")
        seen.add(model)
        ns, path = model.split(":", 1) if ":" in model else ("minecraft", model)
        doc = json.loads(pack.read(f"assets/{ns}/models/{path}.json"))
        if "head" in doc.get("display", {}):
            return doc["display"]["head"]
        model = doc.get("parent")
    return {}


def _switch(old: object, new: object) -> object:
    if isinstance(old, list) or isinstance(new, list):
        left = old if isinstance(old, list) else [old] * 3
        right = new if isinstance(new, list) else [new] * 3
        return [_switch(a, b) for a, b in zip(left, right, strict=True)]
    if isinstance(old, str):
        match = re.fullmatch(r"query\.is_baby\s*\?\s*([\d.]+)\s*:\s*[\d.]+", old)
        if not match:
            raise ValueError("Unsupported legacy head expression")
        old = float(match[1])
    return new if old == new else f"query.is_baby ? {old} : {new}"


def _preserve_small(axes: dict, previous: dict) -> None:
    for name in sorted(previous.keys() | axes.keys()):
        old = previous.get(name, {})
        new = axes.setdefault(name, {})
        for key in sorted(old.keys() | new.keys()):
            default = 1 if key == "scale" else [0, 0, 0]
            new[key] = _switch(old.get(key, default), new.get(key, default))


def _encode(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


def _convert(
    key: str,
    f: dict,
    opt: dict,
    name: str,
    java: ZipFile,
    bedrock: ZipFile,
    overlay: ZipFile,
    changes: dict[str, bytes],
) -> dict:
    if not re.fullmatch(r"[a-z0-9_.-]+", key):
        raise ValueError("Invalid item ID")
    desc = json.loads(bedrock.read(f"attachables/j2b/{name}.json"))[
        "minecraft:attachable"
    ]["description"]
    head = desc["animations"]["head"]
    path = (
        "animations/j2b/"
        + head.removeprefix("animation.j2b.").removesuffix(".head")
        + ".animation.json"
    )
    if path in changes:
        raise ValueError("Shared placed animation requires a dedicated variant")
    animation = json.loads(bedrock.read(path))
    previous = animation["animations"][head]["bones"]
    geo = desc["geometry"]["default"].removeprefix("geometry.j2b.")
    bones = json.loads(bedrock.read(f"models/entity/j2b/{geo}.geo.json"))[
        "minecraft:geometry"
    ][0]["bones"]
    parent = f["appearance"]["model"]
    cfg = _model_head(java, parent)
    small = f.pop("small", True)
    factor = 0.46875 if small else 0.625
    props = f.get("properties", {})
    raw_scale = cfg.get("scale", [1] * 3)
    if "scale" in props:
        raw_scale = [float(x) for x in str(props["scale"]).split(",")]
    scale = [round(s * factor, 7) for s in raw_scale]
    rx, ry, rz = cfg.get("rotation", [0, 0, 0])
    if (
        rx
        or rz
        or len(scale) != 3
        or not all(0 < s <= 4 for s in scale)
        or f.get("rotation")
    ):
        raise ValueError("Requires positive scale and yaw-only head transform")
    axes = {
        "root_item": {"position": [0, 15, 0], "scale": 1},
        "root_item_y": {"rotation": [0, -ry, 0]},
        "root_item_z": {"scale": scale},
    }
    parts = bounds(bones, axes)
    dy = -min(b[1] for b in parts)
    size = [max(b[i + 3] for b in parts) - min(b[i] for b in parts) for i in range(3)]
    tx, _, tz = cfg.get("translation", [0, 0, 0])
    x, z = tx * factor / 16, tz * factor / 16
    if f.get("seats"):
        if len(f["seats"]) != 1 or len(str(f["seats"][0]).split(",")) != 3:
            raise ValueError("Only one XYZ seat is supported")
        parts.sort(key=lambda b: -(b[3] - b[0]) * (b[5] - b[2]))
        seat = parts[opt.get("seat_index", 0)]
        z = -(seat[2] + seat[5]) / 2
        height = seat[4] + dy - opt.get("mount_height", 1.975 * 0.75)
        f["seats"] = [f"0,{height:.6f},0"]
    z = opt.get("z", z)
    if "barriers" in opt:
        f["barriers"] = opt["barriers"]
    f["type"] = "DISPLAY_ENTITY"
    f["properties"] = {
        **props,
        "display_transform": "GROUND",
        "translation": f"{x:.6f},{dy:.6f},{z:.6f}",
    }
    for field in ("offset", "scale"):
        f["properties"].pop(field, None)
    width = min(1.5, max(0.35, min(size[0], size[2])))
    f.setdefault("hitboxes", [f"0,0,0 {width:.6f},{max(0.25, min(size[1], 3)):.6f}"])
    ground = {"rotation": [rx, ry, rz], "translation": [0, 0, 0], "scale": scale}
    overlay.writestr(
        f"assets/j2bdisplay/models/item/{key}.json",
        _encode({"parent": parent, "display": {"ground": ground}}),
    )
    f["appearance"]["model"] = "j2bdisplay:item/" + key
    if small:
        _preserve_small(axes, previous)
    animation["animations"][head]["bones"] = axes
    changes[path] = _encode(animation)
    return {"translation": f["properties"]["translation"], "seats": f.get("seats", [])}


def migrate(
    furniture: Path,
    java_pack: Path,
    bedrock_pack: Path,
    mappings: Path,
    output: Path,
    overrides: Path | None = None,
) -> dict:
    """Write an isolated bundle. Stop on missing mappings rather than emit mixed packs."""
    if output.exists():
        raise ValueError("Choose a new output directory")
    config = yaml.safe_load(furniture.read_text(encoding="utf-8"))
    options = json.loads(overrides.read_bytes()) if overrides else {}
    files = sorted(mappings.glob("*.json")) if mappings.is_dir() else [mappings]
    models = {}
    for file in files:
        items = json.loads(file.read_bytes()).get("items", {})
        if not isinstance(items, dict):
            continue
        for entries in items.values():
            for entry in entries:
                if (
                    isinstance(entry, dict)
                    and "model" in entry
                    and "bedrock_identifier" in entry
                ):
                    models[entry["model"]] = entry["bedrock_identifier"].split(":")[-1]
    changes, report = {}, {}
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(dir=output.parent) as work,
        ZipFile(java_pack) as java,
        ZipFile(bedrock_pack) as old,
    ):
        stage = Path(work) / "bundle"
        stage.mkdir()
        with ZipFile(stage / "display-models.zip", "w", ZIP_DEFLATED) as overlay:
            for key, item in config.items():
                if not isinstance(item, dict):
                    continue
                f = item.get("mechanics", {}).get("furniture", {})
                if not isinstance(f, dict) or f.get("type") != "ARMOR_STAND":
                    continue
                try:
                    name = models["oraxen:furniture/" + key]
                    if any(
                        v == name and k != "oraxen:furniture/" + key
                        for k, v in models.items()
                    ):
                        raise ValueError("Shared inventory/placed mapping")
                    report[key] = _convert(
                        key, f, options.get(key, {}), name, java, old, overlay, changes
                    )
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise ValueError(f"{key}: {exc}") from exc
        if not report:
            raise ValueError("No ARMOR_STAND furniture found")
        manifest = json.loads(old.read("manifest.json"))
        for part in [manifest["header"], *manifest["modules"]]:
            part["version"][2] += 1
        changes["manifest.json"] = _encode(manifest)
        with ZipFile(stage / "display.mcpack", "w") as out:
            for info in old.infolist():
                data = (
                    changes[info.filename]
                    if info.filename in changes
                    else old.read(info)
                )
                out.writestr(copy.copy(info), data)
        (stage / "furniture.yml").write_text(
            yaml.safe_dump(config, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        (stage / "report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        stage.rename(output)
    return report
