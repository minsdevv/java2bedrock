"""Regression cases for resource links, atlas data and model transforms."""

import copy
import json
from pathlib import Path

from PIL import Image

from src.converter.geometry_builder import build_bedrock_geometry
from src.converter.math_utils import build_display_animation
from src.converter.texture_processor import build_model_texture_atlas, render_model_isometric
from src.parser.item_parser import ParsedJavaModel, load_resolved_model_json
from src.packager.zip_packager import convert_java_pack


def model_3d() -> ParsedJavaModel:
    return ParsedJavaModel(
        model_id="demo:item/probe", java_base_item="minecraft:bow",
        bedrock_identifier="probe:demo_probe", short_name="demo_probe", is_3d=True,
        textures={"a": "demo:item/probe"},
        elements=[{"from": [1, 2, 3], "to": [13, 14, 15],
                   "faces": {face: {"texture": "#a", "uv": [0, 0, 16, 16]}
                             for face in ("north", "south", "east", "west", "up", "down")}}],
        display={"firstperson_righthand": {"rotation": [12, 34, 56], "translation": [1, 2, 3]},
                 "thirdperson_righthand": {"rotation": [20, 40, 60]}},
    )


def write_pack(root: Path) -> None:
    model = model_3d()
    docs = {
        "pack.mcmeta": {"pack": {"pack_format": 48, "description": "3D regression"}},
        "assets/minecraft/models/item/bow.json": {
            "overrides": [{"predicate": {"custom_model_data": 123}, "model": model.model_id}]},
        "assets/demo/models/item/probe.json": {
            "textures": model.textures, "elements": model.elements, "display": model.display},
    }
    for rel, doc in docs.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")
    tex = root / "assets/demo/textures/item/probe.png"
    tex.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (16, 16), "white").save(tex)


def test_bow_3d_uses_atlas_existing_geometry_and_custom_pose(tmp_path: Path) -> None:
    write_pack(tmp_path / "input")
    result = convert_java_pack(tmp_path / "input", tmp_path / "out", pack_name="Probe", bedrock_ns="probe")
    root = result.bedrock_pack_dir
    att = json.loads(next((root / "attachables/probe").glob("*.json")).read_text())["minecraft:attachable"]["description"]
    geo_ids = {geo["description"]["identifier"] for path in (root / "models").rglob("*.json")
               for geo in json.loads(path.read_text()).get("minecraft:geometry", [])}
    assert att["geometry"]["default"] in geo_ids
    assert att["textures"]["default"].startswith("textures/models/entity/")
    assert not any(value.startswith("animation.bow.") for value in att["animations"].values())
    assert any("first_person" in value for value in att["animations"].values())


def test_element_rescale_changes_bounds_around_pivot() -> None:
    model = model_3d()
    model.elements[0]["rotation"] = {"origin": [8, 8, 8], "axis": "y", "angle": 45, "rescale": True}
    geo = build_bedrock_geometry(model)["minecraft:geometry"][0]
    cube = geo["bones"][-1]["cubes"][0]
    assert abs(cube["size"][0] - 12 * 2 ** 0.5) < 0.0001
    assert cube["size"][1] == 12


def test_atlas_keeps_rectangles_and_direct_references(tmp_path: Path) -> None:
    write_pack(tmp_path)
    texture = tmp_path / "assets/demo/textures/item/probe.png"
    Image.new("RGBA", (16, 32), "red").save(texture)
    model = model_3d()
    atlas, w, h, offsets = build_model_texture_atlas(tmp_path, model)
    assert h == 32
    model.textures = {}
    for face in model.elements[0]["faces"].values():
        face["texture"] = "demo:item/probe"
    atlas, w, h, offsets = build_model_texture_atlas(tmp_path, model)
    assert atlas is not None and "demo:item/probe" in offsets


def test_atlas_separates_tints_and_preserves_untinted_faces(tmp_path: Path) -> None:
    write_pack(tmp_path)
    model = model_3d()
    model.tints = [{"type": "constant", "value": 0xFF0000}, {"type": "constant", "value": 0x00FF00}]
    model.elements[0]["faces"]["north"]["tintindex"] = 0
    model.elements[0]["faces"]["south"]["tintindex"] = 1
    atlas, w, h, offsets = build_model_texture_atlas(tmp_path, model)
    geo = build_bedrock_geometry(model, w, h, offsets)["minecraft:geometry"][0]
    uv = geo["bones"][3]["cubes"][0]["uv"]
    for face, color in (("north", (255, 0, 0, 255)), ("south", (0, 255, 0, 255)), ("up", (255, 255, 255, 255))):
        x, y = uv[face]["uv"]
        assert atlas.getpixel((int(x), int(y))) == color


def test_icon_respects_uv_rotation_and_gui_transform(tmp_path: Path) -> None:
    write_pack(tmp_path)
    image = Image.new("RGBA", (16, 16), "white")
    image.paste("red", (0, 0, 8, 8))
    image.save(tmp_path / "assets/demo/textures/item/probe.png")
    model = model_3d()
    base = render_model_isometric(tmp_path, model)
    rotated = copy.deepcopy(model)
    for face in rotated.elements[0]["faces"].values():
        face["rotation"] = 90
    assert base.tobytes() != render_model_isometric(tmp_path, rotated).tobytes()
    model.display["gui"] = {"rotation": [30, 225, 0], "scale": [0.25, 0.25, 0.25], "translation": [2, 0, 0]}
    transformed = render_model_isometric(tmp_path, model)
    assert base.tobytes() != transformed.tobytes()
    assert transformed.getbbox()[2] - transformed.getbbox()[0] < base.getbbox()[2] - base.getbbox()[0]


def test_nonuniform_scale_is_inside_the_rotation_chain() -> None:
    doc, mapping = build_display_animation("probe", {
        "firstperson_righthand": {"rotation": [20, 40, 60], "scale": [2, 1, 0.5]},
        "thirdperson_righthand": {"rotation": [20, 40, 60], "scale": [2, 1, 0.5]},
    })
    for pose in ("first_person", "third_person", "first_person_left", "third_person_left"):
        bones = doc["animations"][mapping[pose]]["bones"]
        assert "scale" not in bones["root_item_x"]
        assert bones["root_item_z"]["scale"] == [2, 1, 0.5]


def test_java_overlays_are_selected_without_mutating_source(tmp_path: Path) -> None:
    source = tmp_path / "input"
    write_pack(source)
    metadata = {"pack": {"pack_format": 48}, "overlays": {"entries": [
        {"directory": "modern", "formats": [88, 99]},
    ]}}
    (source / "pack.mcmeta").write_text(json.dumps(metadata))
    relative = Path("assets/demo/models/item/probe.json")
    base = json.loads((source / relative).read_text())
    overlay = copy.deepcopy(base)
    overlay["elements"][0]["to"] = [15, 14, 15]
    target = source / "modern" / relative
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(overlay))
    result = convert_java_pack(source, tmp_path / "out", pack_name="Overlay", java_pack_format=88)
    geo = json.loads(next((result.bedrock_pack_dir / "models/entity/j2b").glob("*.json")).read_text())
    cube = geo["minecraft:geometry"][0]["bones"][3]["cubes"][0]
    assert cube["size"][0] == 14
    assert json.loads((source / relative).read_text()) == base
    assert result.report.pack["java_overlays"] == ["modern"]


def test_builtin_cross_and_column_are_not_generic_cubes(tmp_path: Path) -> None:
    path = tmp_path / "assets/demo/models/probe.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"parent": "minecraft:block/cross", "textures": {"cross": "demo:flower"}}))
    cross = load_resolved_model_json(tmp_path, "demo:probe")
    assert len(cross["elements"]) == 2
    assert cross["elements"][0]["from"][2] == cross["elements"][0]["to"][2]
    path.write_text(json.dumps({"parent": "minecraft:block/cube_column", "textures": {"side": "demo:bark", "end": "demo:end"}}))
    column = load_resolved_model_json(tmp_path, "demo:probe")
    assert column["textures"]["up"] == "demo:end"
    assert column["textures"]["north"] == "demo:bark"


def test_3d_shield_switches_blocking_pose(tmp_path: Path) -> None:
    write_pack(tmp_path / "input")
    items = tmp_path / "input/assets/minecraft/models/item"
    (items / "bow.json").rename(items / "shield.json")
    result = convert_java_pack(tmp_path / "input", tmp_path / "out", pack_name="Shield")
    path = next((result.bedrock_pack_dir / "attachables/j2b").glob("*.json"))
    desc = json.loads(path.read_text())["minecraft:attachable"]["description"]
    assert desc["render_controllers"] == ["controller.render.j2b_shield"]
    assert any("query.blocking" in line for line in desc["scripts"]["pre_animation"])
    assert any("state_1_first_person_left" in entry for entry in desc["scripts"]["animate"])
