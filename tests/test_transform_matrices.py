"""Check slot-local vertices against an independent T * Rx * Ry * Rz * S oracle.

The owning player's animated hand and calibrated slot pose still require engine QA.
"""

import math
from typing import Dict, List

import pytest

from src.converter.math_utils import build_display_animation
from src.converter.geometry_builder import build_bedrock_geometry
from tests.test_3d_rendering import model_3d


def rotate_axis(point: List[float], axis: int, degrees: float) -> List[float]:
    angle = math.radians(degrees)
    sine, cosine = math.sin(angle), math.cos(angle)
    result = list(point)
    first, second = ((1, 2), (2, 0), (0, 1))[axis]
    result[first] = cosine * point[first] - sine * point[second]
    result[second] = sine * point[first] + cosine * point[second]
    return result


def evaluate_bones(point: List[float], bones: Dict[str, Dict]) -> List[float]:
    result = list(point)
    for name in ("root_item_z", "root_item_y", "root_item_x"):
        bone = bones.get(name, {})
        scaling = bone.get("scale", [1, 1, 1])
        if isinstance(scaling, (int, float)):
            scaling = [scaling] * 3
        result = [result[i] * scaling[i] for i in range(3)]
        # Bedrock Euler signs differ from a mathematical right-handed matrix.
        # In the emitted (X-reflected) coordinate basis, X/Z angles are negated.
        # Blockbench bedrock codec exports pivot X inverted, rotation X/Y inverted.
        angles = bone.get("rotation", [0, 0, 0])
        for axis, angle in enumerate([-angles[0], angles[1], -angles[2]]):
            if angle:
                result = rotate_axis(result, axis, angle)
        translation = bone.get("position", [0, 0, 0])
        result = [result[i] + translation[i] for i in range(3)]
    return result


@pytest.mark.parametrize("pose,context,left,first_person", [
    ("first_person", "firstperson_righthand", False, True),
    ("first_person_left", "firstperson_lefthand", True, True),
    ("third_person", "thirdperson_righthand", False, False),
    ("third_person_left", "thirdperson_lefthand", True, False),
])
@pytest.mark.parametrize("scaling", [[0.75, 0.75, 0.75], [2, 0.5, 1.25], [0, 1, 2]])
def test_slot_vertices_match_matrix_oracle(
    pose: str, context: str, left: bool, first_person: bool, scaling: List[float],
) -> None:
    config = {"rotation": [23, -47, 81], "translation": [1.25, -2.5, 3.75], "scale": scaling}
    doc, mapping = build_display_animation("matrix_probe", {context: config})
    bones = doc["animations"][mapping[pose]]["bones"]
    # Closed-form Rx * Ry * Rz; independent of the bone evaluator and converter.
    x, y, z = (math.radians(value) for value in (23, -47 if left else 47, 81 if left else -81))
    cx, cy, cz = math.cos(x), math.cos(y), math.cos(z)
    sx, sy, sz = math.sin(x), math.sin(y), math.sin(z)
    rotation = [
        [cy * cz, -cy * sz, sy],
        [cx * sz + sx * sy * cz, cx * cz - sx * sy * sz, -sx * cy],
        [sx * sz - cx * sy * cz, sx * cz + cx * sy * sz, cx * cy],
    ]
    translation = [1.25 if left else -1.25, -2.5, -3.75 if first_person else 3.75]
    # Coordinates relative to the shared [0,8,0] pivot: grip, tip, off-centre corner.
    for point in ([0, 0, 0], [0.25, 19, -0.5], [-5.5, -7.25, 3.125]):
        expected = [sum(rotation[row][col] * point[col] * scaling[col] for col in range(3))
                    + translation[row] for row in range(3)]
        assert evaluate_bones(point, bones) == pytest.approx(expected, abs=1e-4)


@pytest.mark.parametrize("left,java_point", [
    (False, [-3.838615417, 8.631609917, 1.551391602]),
    (True, [5.545624733, -5.199892044, -6.308363914]),
])
def test_against_mojang_26_2_item_transform(left: bool, java_point: List[float]) -> None:
    """Values produced by tests/tools/JavaRenderOracle.java using the actual client."""
    cfg = {"rotation": [23, -47, 81], "translation": [1.25, -2.5, 3.75], "scale": [2, .5, 1.25]}
    context = "thirdperson_lefthand" if left else "thirdperson_righthand"
    pose = "third_person_left" if left else "third_person"
    doc, mapping = build_display_animation("mojang_probe", {context: cfg})
    converted = evaluate_bones([-4, 19, -.5], doc["animations"][mapping[pose]]["bones"])
    assert converted == pytest.approx([-java_point[0], java_point[1], java_point[2]], abs=1e-4)


@pytest.mark.parametrize("left,java_point", [
    (False, [28.061513901, 2.119504929, 6.083128929]),
    (True, [-26.354501724, -11.711996078, -1.776626587]),
])
def test_local_transform_against_mojang_26_2(left: bool, java_point: List[float]) -> None:
    """Oracle executed with `JavaRenderOracle flip`: display * centre * local."""
    cfg = {"rotation": [23, -47, 81], "translation": [1.25, -2.5, 3.75], "scale": [2, .5, 1.25]}
    context = "thirdperson_lefthand" if left else "thirdperson_righthand"
    pose = "third_person_left" if left else "third_person"
    model = model_3d()
    model.context_scales = {context: [1, -1, -1]}
    geo = build_bedrock_geometry(model)["minecraft:geometry"][0]
    pivot = next(b["pivot"] for b in geo["bones"] if b["name"] == "root_item_local")
    doc, mapping = build_display_animation(model.short_name, {context: cfg}, context_scales=model.context_scales)
    bones = doc["animations"][mapping[pose]]["bones"]
    scale = bones["root_item_local"]["scale"]
    # Geometry-space vertex C*[12,27,7.5] with X/Z centred at eight.
    point = [-4, 27, -.5]
    point = [pivot[i] + (point[i] - pivot[i]) * scale[i] for i in range(3)]
    point[1] -= 8  # display bones rotate around [0,8,0]
    converted = evaluate_bones(point, bones)
    assert converted == pytest.approx([-java_point[0], java_point[1], java_point[2]], abs=1e-4)
