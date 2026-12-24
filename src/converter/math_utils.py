"""3D Voxel-to-Bedrock Bone & Display Matrix Math Utilities."""

import math
from typing import Any, Dict, List, Optional, Tuple


def rescaled_element_bounds(element: Dict[str, Any]) -> Tuple[List[float], List[float]]:
    """Apply Java element rescale perpendicular to its rotation axis, about its origin."""
    start = [float(v) for v in element.get("from", [0, 0, 0])]
    end = [float(v) for v in element.get("to", [16, 16, 16])]
    rotation = element.get("rotation") or {}
    if rotation.get("rescale") and float(rotation.get("angle", 0)) != 0:
        factor = 1.0 / math.cos(math.radians(float(rotation["angle"])))
        pivot = rotation.get("origin", [8, 8, 8])
        for index, axis in enumerate("xyz"):
            if axis != rotation.get("axis", "y"):
                start[index] = pivot[index] + (start[index] - pivot[index]) * factor
                end[index] = pivot[index] + (end[index] - pivot[index]) * factor
    return start, end


def face_texture_key(face: Dict[str, Any]) -> str:
    """Keep independently tinted faces in separate atlas regions."""
    key = str(face.get("texture", "")).lstrip("#")
    index = int(face.get("tintindex", -1))
    return f"{key}|tint={index}" if index >= 0 else key


def java_box_to_bedrock_cube(
    from_pos: List[float],
    to_pos: List[float],
) -> Tuple[List[float], List[float]]:
    """Convert Java voxel bounds [0..16] to Bedrock origin and size centered at [-8..8]."""
    fx, fy, fz = float(from_pos[0]), float(from_pos[1]), float(from_pos[2])
    tx, ty, tz = float(to_pos[0]), float(to_pos[1]), float(to_pos[2])

    size = [
        round(tx - fx, 4),
        round(ty - fy, 4),
        round(tz - fz, 4),
    ]
    origin = [
        round(-(tx - 8.0), 4),
        round(fy, 4),
        round(fz - 8.0, 4),
    ]
    return origin, size


def java_pivot_to_bedrock(origin: List[float]) -> List[float]:
    """Convert Java rotation origin [ox, oy, oz] to Bedrock bone pivot."""
    ox, oy, oz = float(origin[0]), float(origin[1]), float(origin[2])
    return [
        round(-(ox - 8.0), 4),
        round(oy, 4),
        round(oz - 8.0, 4),
    ]


def java_rotation_to_bedrock(rotation_obj: Optional[Dict[str, Any]]) -> Tuple[List[float], List[float]]:
    """Convert Java single-axis element rotation into (bedrock_pivot, bedrock_euler_xyz)."""
    if not rotation_obj:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]

    origin = rotation_obj.get("origin", [8.0, 8.0, 8.0])
    axis = str(rotation_obj.get("axis", "y")).lower()
    angle = float(rotation_obj.get("angle", 0.0))

    pivot = java_pivot_to_bedrock(origin)
    if axis == "x":
        rot = [round(-angle, 4), 0.0, 0.0]
    elif axis == "y":
        rot = [0.0, round(-angle, 4), 0.0]
    elif axis == "z":
        rot = [0.0, 0.0, round(angle, 4)]
    else:
        rot = [0.0, 0.0, 0.0]

    return pivot, rot


def java_face_uv_rect(
    face_name: str,
    face_data: Dict[str, Any],
    from_pos: List[float],
    to_pos: List[float],
) -> List[float]:
    """Resolve explicit or implicit Java face UVs in the model's 0..16 space."""
    raw_uv = face_data.get("uv")
    if not raw_uv or len(raw_uv) != 4:
        # Auto-compute default UV from element bounds like vanilla Minecraft
        fx, fy, fz = from_pos
        tx, ty, tz = to_pos
        if face_name == "north":
            raw_uv = [16.0 - tx, 16.0 - ty, 16.0 - fx, 16.0 - fy]
        elif face_name == "south":
            raw_uv = [fx, 16.0 - ty, tx, 16.0 - fy]
        elif face_name == "east":
            raw_uv = [16.0 - tz, 16.0 - ty, 16.0 - fz, 16.0 - fy]
        elif face_name == "west":
            raw_uv = [fz, 16.0 - ty, tz, 16.0 - fy]
        elif face_name == "down":
            raw_uv = [fx, 16.0 - tz, tx, 16.0 - fz]
        else:  # up, down
            raw_uv = [fx, fz, tx, tz]

    return [float(x) for x in raw_uv]


def java_face_uv_to_bedrock(
    face_name: str,
    face_data: Dict[str, Any],
    from_pos: List[float],
    to_pos: List[float],
    tex_width: int = 16,
    tex_height: int = 16,
) -> Dict[str, Any]:
    """Convert a Java face UV rectangle to pixel coordinates on a Bedrock texture."""
    u1, v1, u2, v2 = java_face_uv_rect(face_name, face_data, from_pos, to_pos)
    scale_u = tex_width / 16.0
    scale_v = tex_height / 16.0

    uv = [round(u1 * scale_u, 4), round(v1 * scale_v, 4)]
    uv_size = [round((u2 - u1) * scale_u, 4), round((v2 - v1) * scale_v, 4)]

    result: Dict[str, Any] = {
        "uv": uv,
        "uv_size": uv_size,
    }
    if "rotation" in face_data:
        result["uv_rotation"] = int(face_data["rotation"])
    return result


def _axis_bones(
    root_bone: str,
    cfg: Optional[Dict[str, List[float]]],
    *,
    pos_sign: Tuple[float, float, float],
    pos_scale: float = 1.0,
    default_scale: Optional[float] = None,
    default_rot: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Split a Java display transform (translation/rotation/scale) over the x/y/z bones.

    The matrix is translation * rotation * scale (vertices are scaled first). Bedrock
    bone rotation is split per axis (x outermost) with the Java Y/X signs flipped for the
    handedness change, mirroring the proven Geyser/Java2Bedrock layout.
    """
    bones: Dict[str, Any] = {}
    x_bone: Dict[str, Any] = {}
    if cfg:
        rot = cfg.get("rotation")
        trans = cfg.get("translation")
        scale = cfg.get("scale")
        if rot:
            x_bone["rotation"] = [round(-float(rot[0]), 4), 0, 0]
            bones[f"{root_bone}_y"] = {"rotation": [0, round(-float(rot[1]), 4), 0]}
            bones[f"{root_bone}_z"] = {"rotation": [0, 0, round(float(rot[2]), 4)]}
        elif default_rot is not None:
            x_bone["rotation"] = default_rot
        if trans:
            x_bone["position"] = [
                round(pos_sign[0] * float(trans[0]) * pos_scale, 4),
                round(pos_sign[1] * float(trans[1]) * pos_scale, 4),
                round(pos_sign[2] * float(trans[2]) * pos_scale, 4),
            ]
        if scale:
            converted_scale = [round(float(v) * pos_scale, 4) for v in scale]
            if len(set(converted_scale)) > 1:
                # Nonuniform scaling must precede every rotation; applying it on x
                # instead would stretch the already rotated y/z axes.
                bones.setdefault(f"{root_bone}_z", {})["scale"] = converted_scale
            else:
                x_bone["scale"] = converted_scale
    elif default_rot is not None:
        x_bone["rotation"] = default_rot
    if "scale" not in x_bone and default_scale is not None and not (cfg and cfg.get("scale")):
        x_bone["scale"] = default_scale
    if x_bone:
        bones[f"{root_bone}_x"] = x_bone
    return bones


def apply_context_scales(
    doc: Dict[str, Any], animation_map: Dict[str, str],
    context_scales: Optional[Dict[str, List[float]]], root_bone: str = "root_item",
) -> None:
    """Preserve supported modern per-context axis flips without flipping GUI icons."""
    poses = {"first_person": "firstperson_righthand", "first_person_left": "firstperson_lefthand",
             "third_person": "thirdperson_righthand", "third_person_left": "thirdperson_lefthand",
             "head": "head"}
    for pose, context in poses.items():
        scale = (context_scales or {}).get(context, [1, 1, 1])
        if scale == [1, 1, 1] or pose not in animation_map:
            continue
        bones = doc["animations"][animation_map[pose]]["bones"]
        # Java applies localTransform to raw model coordinates, not about its
        # display pivot at [8,8,8]. The geometry's local bone uses Java [0,0,0].
        bone = bones.setdefault(f"{root_bone}_local", {})
        existing = bone.get("scale", [1, 1, 1])
        if isinstance(existing, (float, int)):
            existing = [existing] * 3
        bone["scale"] = [existing[i] * scale[i] for i in range(3)]


def _left_hand_config(
    left: Optional[Dict[str, Any]], right: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Match Java ItemTransforms fallback and ItemTransform.apply(leftHand=true)."""
    source = left if left is not None else right
    if source is None:
        return None
    result = dict(source)
    rotation = source.get("rotation", [0, 0, 0])
    result["rotation"] = [rotation[0], -rotation[1], -rotation[2]]
    # Translation X is mirrored by the caller's pos_sign; do not mirror twice.
    return result


def generated_headwear_depth_offset(display: Dict[str, Any]) -> float:
    """Keep a front-facing generated accessory outside Bedrock's inflated head layer.

    Generated item front Z is -.5 model units; the head-slot multiplier is .625.
    Bedrock's outer skin surface is 4.25 units from the centre. Keep an additional
    eighth of a unit clear, without moving hats or side-mounted head accessories.
    """
    cfg = display.get("head", {})
    rotation = cfg.get("rotation", [0, 0, 0])
    translation = cfg.get("translation", [0, 0, 0])
    scaling = cfg.get("scale", [1, 1, 1])
    if any(rotation) or translation[2] > -4 or abs(translation[0]) > 4 or scaling[2] <= 0:
        return 0.0
    front = (translation[2] - .5 * scaling[2]) * .625
    return round(min(0.0, -4.375 - front), 4)


def build_display_animation(
    short_name: str,
    display_settings: Dict[str, Dict[str, List[float]]],
    root_bone: str = "root_item",
    context_scales: Optional[Dict[str, List[float]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """Build Bedrock attachable animations (3rd/1st person main+off hand, head, disable).

    The root bone carries the fixed per-slot base pose of Bedrock's hand bones (the item
    geometry is bound to rightitem/leftitem whose axes differ from Java's), while the
    x/y/z child bones carry the model's own Java display transform.
    """
    pre = f"animation.j2b.{short_name}"
    animations: Dict[str, Any] = {}
    anim_map: Dict[str, str] = {}

    def add(key: str, root_pose: Dict[str, Any], axis: Dict[str, Any]) -> None:
        bones: Dict[str, Any] = {root_bone: root_pose}
        bones.update(axis)
        animations[f"{pre}.{key}"] = {"loop": True, "bones": bones}
        anim_map[key] = f"{pre}.{key}"

    hand3 = {"rotation": [90, 0, 0], "position": [0, 13, -3]}

    # Furniture FP scale: wall-mount head pose (ty<=-20 & tz<=-6) or name keywords.
    # Do NOT use ty<=-10 alone — weapons like battle axe (head ty=-14.5) were misclassified
    # as furniture and shrunk to 0.25 in first person.
    head_raw = display_settings.get("head", {})
    head_trans = head_raw.get("translation", [0.0, 0.0, 0.0]) if isinstance(head_raw, dict) else [0.0, 0.0, 0.0]
    is_wall_mounted = (
        isinstance(head_trans, list)
        and len(head_trans) >= 3
        and float(head_trans[1]) <= -20.0
        and float(head_trans[2]) <= -6.0
    )
    is_furniture_item = is_wall_mounted or any(
        k in short_name.lower()
        for k in ("furniture", "chair", "table", "fridge", "desk", "painting", "deco_")
    )

    # First-person hand scale: keep Kas-tle's standard 1.5 base scale on root_item so models
    # that already define firstperson_righthand.scale (e.g. mini_fridge 0.5 -> net 0.75,
    # wall_painting 0.2 -> net 0.30) are not double-shrunk to microscopic size (0.25 * 0.5 = 0.125).
    # For furniture items that omit firstperson_righthand.scale altogether, apply vanilla block
    # default_scale [0.4, 0.4, 0.4] on root_item_x (net 1.5 * 0.4 = 0.60).
    fp_scale = 1.5
    fp_default_scale: Optional[Any] = [0.4, 0.4, 0.4] if is_furniture_item else None

    hand1 = {"rotation": [90, 60, -40], "position": [4, 10, 4], "scale": fp_scale}
    hand1_left = {"rotation": [90, -60, 40], "position": [-4, 10, 4], "scale": fp_scale}

    tpr_cfg = display_settings.get("thirdperson_righthand")
    tpl_cfg = _left_hand_config(display_settings.get("thirdperson_lefthand"), tpr_cfg)

    fpr_cfg = display_settings.get("firstperson_righthand")
    fpl_cfg = _left_hand_config(display_settings.get("firstperson_lefthand"), fpr_cfg)

    add("third_person", dict(hand3),
        _axis_bones(root_bone, tpr_cfg, pos_sign=(-1, 1, 1)))
    add("third_person_left", dict(hand3),
        _axis_bones(root_bone, tpl_cfg, pos_sign=(1, 1, 1)))
    add("first_person", dict(hand1),
        _axis_bones(root_bone, fpr_cfg,
                    pos_sign=(-1, 1, -1), default_scale=fp_default_scale, default_rot=[0.1, 0.1, 0.1]))
    add("first_person_left", dict(hand1_left),
        _axis_bones(root_bone, fpl_cfg,
                    pos_sign=(1, 1, -1), default_scale=fp_default_scale, default_rot=[0.1, 0.1, 0.1]))

    # Head slot:
    # Wall paintings (ItemsAdder ty<=-20, tz<=-6, typically tz=-12):
    # ArmorStand head +Z faces into the room. Java tz=-12 pulls the panel toward the wall.
    # Y: hardcoded 16 sat ~1 block too high vs Java head placement; use 0 (≈ Kas-tle net Y).
    # Z: java_tz+5 (−12+5=−7); z=+1.5/+0 left a room-side gap.
    head_cfg = display_settings.get("head")
    if is_wall_mounted and head_cfg:
        h_trans = head_cfg.get("translation", [0.0, 0.0, 0.0])
        h_rot = head_cfg.get("rotation", [0.0, 0.0, 0.0])
        h_scale = head_cfg.get("scale", [1.0, 1.0, 1.0])
        z_pos = round(float(h_trans[2]) + 5.0, 4)
        animations[f"{pre}.head"] = {
            "loop": True,
            "bones": {
                root_bone: {
                    "rotation": [
                        round(-float(h_rot[0]), 4),
                        round(-float(h_rot[1]), 4),
                        round(float(h_rot[2]), 4),
                    ],
                    "position": [round(-float(h_trans[0]) * 0.625, 4), 0.0, z_pos],
                    "scale": [round(float(s) * 0.625, 4) for s in h_scale],
                }
            },
        }
        anim_map["head"] = f"{pre}.head"
    else:
        # Standard head slot: Java renders head items at 0.625 before the display transform.
        head_axis = _axis_bones(
            root_bone, head_cfg, pos_sign=(-1, 1, 1),
            pos_scale=0.625, default_scale=0.625,
        )
        # Java small armor stands use a 0.75 head (BabyModelTransform: 1.5 / 2.0).
        # Geyser sets entity SCALE=0.5 + BABY flag, and GeyserIntegratedPack's
        # armor_stand.entity.json already scales the head bone by v.head_scale=1.3984
        # when q.is_baby is true (0.5 * 1.3984 = 0.6992). Multiply only by the
        # remaining 0.75 / 0.6992 = 1.0727 so we don't double-scale to 1.0488 (~+40%).
        add("head", {"position": [0, 19.9, 0], "scale": "query.is_baby ? 1.0727 : 1.0"}, head_axis)

    animations["animation.j2b.disable"] = {
        "loop": True,
        "override_previous_animation": True,
        "bones": {root_bone: {"scale": 0}},
    }
    anim_map["disable"] = "animation.j2b.disable"

    doc = {"format_version": "1.8.0", "animations": animations}
    apply_context_scales(doc, anim_map, context_scales, root_bone)
    return doc, anim_map
