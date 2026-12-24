"""Cases traced from the first Bedrock acceptance run."""

import json
from pathlib import Path

from PIL import Image

from src.converter.armor_builder import process_bedrock_armor_texture
from src.converter.texture_processor import render_model_isometric
from src.packager.zip_packager import convert_java_pack
from src.parser.item_parser import ParsedJavaModel, parse_java_pack_items
from src.converter.math_utils import build_display_animation
from src.converter.player_animation_builder import build_player_item_controller
from src.converter.geometry_builder import build_bedrock_geometry
from src.converter.math_utils import generated_headwear_depth_offset
from src.converter.player_animation_builder import build_player_shield_block_animation
from tests.test_3d_rendering import model_3d, write_pack


def test_itemsadder_shader_atlas_selects_column_instead_of_overlay(tmp_path: Path) -> None:
    atlas = Image.new("RGBA", (128, 32), "white")
    atlas.paste((160, 101, 64, 255), (64, 0, 128, 32))
    atlas.putpixel((0, 1), (255, 255, 255, 255))
    atlas.putpixel((7, 7), (0, 0, 0, 0))
    source, output = tmp_path / "atlas.png", tmp_path / "ruby.png"
    atlas.save(source)
    model = model_3d()
    model.short_name = "ruby_helmet"
    model.tints = [{"type": "dye", "default": 0xFF0000}]
    process_bedrock_armor_texture(source, output, model)
    with Image.open(output) as result:
        assert result.size == (64, 32)
        assert result.getpixel((10, 10)) == (255, 0, 0, 255)


def test_gui_missing_rotation_is_identity_when_gui_is_declared(tmp_path: Path) -> None:
    write_pack(tmp_path)
    model = model_3d()
    model.display["gui"] = {"scale": [0.5, 0.5, 0.5]}
    implicit = render_model_isometric(tmp_path, model)
    model.display["gui"]["rotation"] = [0, 0, 0]
    explicit = render_model_isometric(tmp_path, model)
    assert implicit.tobytes() == explicit.tobytes()


def test_generated_headwear_has_geometry_attachable_and_head_slot(tmp_path: Path) -> None:
    source = tmp_path / "source"
    write_pack(source)
    definition = source / "assets/minecraft/models/item/feather.json"
    definition.write_text(json.dumps({"overrides": [{"predicate": {"custom_model_data": 5},
                        "model": "demo:item/pickaxe_hat"}]}))
    model = source / "assets/demo/models/item/pickaxe_hat.json"
    model.write_text(json.dumps({"parent": "item/generated", "textures": {"layer0": "demo:item/probe"},
                                "display": {"head": {"translation": [-14, 3.75, 0], "scale": [1.5]*3}}}))
    result = convert_java_pack(source, tmp_path / "out", pack_name="Headwear")
    mappings = json.loads(result.mappings_v2_path.read_text())
    entry = mappings["items"]["minecraft:feather"][0]
    assert entry["components"]["minecraft:equippable"]["slot"] == "head"
    attachables = list((result.bedrock_pack_dir / "attachables/j2b").glob("*pickaxe_hat*.json"))
    assert len(attachables) == 1
    desc = json.loads(attachables[0].read_text())["minecraft:attachable"]["description"]
    assert "head" in desc["animations"]


def test_modern_context_flip_is_kept_for_hands_and_not_gui(tmp_path: Path) -> None:
    write_pack(tmp_path)
    item = tmp_path / "assets/minecraft/items/iron_spear.json"
    item.parent.mkdir(parents=True)
    leaf = {"type": "model", "model": "demo:item/probe"}
    item.write_text(json.dumps({"model": {"type": "range_dispatch", "property": "custom_model_data",
        "entries": [{"threshold": 1, "model": {"type": "select", "property": "display_context",
            "cases": [{"when": ["gui", "ground", "fixed"], "model": leaf}],
            "fallback": {**leaf, "transformation": {"scale": [1, -1, -1]}}}}]}}))
    model = next(m for m in parse_java_pack_items(tmp_path) if m.java_base_item == "minecraft:iron_spear")
    assert model.context_scales["firstperson_righthand"] == [1, -1, -1]
    assert model.context_scales["gui"] == [1, 1, 1]
    doc, mapping = build_display_animation(model.short_name, model.display, context_scales=model.context_scales)
    assert doc["animations"][mapping["first_person"]]["bones"]["root_item_local"]["scale"] == [1, -1, -1]


def test_spear_client_overlay_preserves_orientation_and_long_mesh_size(tmp_path: Path) -> None:
    """A server's newer overlay must not leak into a 1.21.11 reference build."""
    source = tmp_path / "source"
    write_pack(source)
    (source / "assets/minecraft/models/item/bow.json").unlink()
    model_path = source / "assets/demo/models/item/probe.json"
    model = json.loads(model_path.read_text())
    model["elements"][0].update({"from": [7.75, -13, 7.5], "to": [8.25, 32, 8.5]})
    model["display"] = {"firstperson_righthand": {"scale": [.75] * 3},
                        "thirdperson_righthand": {"translation": [0, 2.25, .25]}}
    model_path.write_text(json.dumps(model))
    leaf = {"type": "model", "model": "demo:item/probe"}
    item = source / "assets/minecraft/items/iron_spear.json"
    item.parent.mkdir(parents=True)
    definition = {"model": {"type": "range_dispatch", "property": "custom_model_data",
                            "entries": [{"threshold": 1001, "model": leaf}]}}
    item.write_text(json.dumps(definition))
    overlay = source / "new_axes/assets/minecraft/items/iron_spear.json"
    overlay.parent.mkdir(parents=True)
    modern = json.loads(json.dumps(definition))
    modern["model"]["entries"][0]["model"]["transformation"] = {"scale": [1, -1, -1]}
    overlay.write_text(json.dumps(modern))
    (source / "pack.mcmeta").write_text(json.dumps({"pack": {"pack_format": 88},
        "overlays": {"entries": [{"directory": "new_axes", "formats": [88, 9999]}]}}))
    for pack_format in (75, 88):
        result = convert_java_pack(source, tmp_path / str(pack_format), java_pack_format=pack_format)
        root = result.bedrock_pack_dir
        attachable = json.loads(next((root / "attachables/j2b").glob("*.json")).read_text())
        description = attachable["minecraft:attachable"]["description"]
        animation = next((root / "animations/j2b").glob("*.animation.json"))
        poses = json.loads(animation.read_text())["animations"]
        bones = poses[description["animations"]["first_person"]]["bones"]
        assert bones["root_item_x"]["scale"] == [.75] * 3
        assert ("root_item_local" in bones) == (pack_format == 88)
        geometry = next(json.loads(path.read_text())["minecraft:geometry"][0]
                        for path in (root / "models/entity/j2b").glob("*.json")
                        if json.loads(path.read_text())["minecraft:geometry"][0]["description"]["identifier"]
                        == description["geometry"]["default"])
        cubes = [cube for bone in geometry["bones"] for cube in bone.get("cubes", [])]
        assert cubes[0]["size"] == [.5, 45, 1]
    assert json.loads(item.read_text()) == definition


def test_bow_has_packaged_draw_motion_and_runtime_fallback(tmp_path: Path) -> None:
    write_pack(tmp_path / "source")
    path = tmp_path / "source/assets/demo/models/item/probe.json"
    path.write_text(json.dumps({"parent": "item/generated", "textures": {"layer0": "demo:item/probe"}}))
    result = convert_java_pack(tmp_path / "source", tmp_path / "out", pack_name="Bow")
    motion = result.bedrock_pack_dir / "animations/j2b_bow.animation.json"
    assert motion.is_file()
    animations = json.loads(motion.read_text())["animations"]
    assert "rightitem" in animations["animation.j2b.bow.draw"]["bones"]
    desc = json.loads(next((result.bedrock_pack_dir / "attachables/j2b").glob("*.json")).read_text())["minecraft:attachable"]["description"]
    assert any("query.is_using_item" in line for line in desc["scripts"]["pre_animation"])


def test_shield_tp_does_not_double_block_but_fp_keeps_source_pose(tmp_path: Path) -> None:
    source = tmp_path / "source"
    write_pack(source)
    item = source / "assets/minecraft/models/item/shield.json"
    item.write_text(json.dumps({"overrides": [
        {"predicate": {"custom_model_data": 1}, "model": "demo:item/probe"},
        {"predicate": {"custom_model_data": 1, "blocking": 1}, "model": "demo:item/probe_blocking"},
    ]}))
    (source / "assets/minecraft/models/item/bow.json").unlink()
    blocked = source / "assets/demo/models/item/probe_blocking.json"
    blocked.write_text(json.dumps({"parent": "demo:item/probe", "display": {
        "thirdperson_righthand": {"rotation": [32, 32, 6]},
        "firstperson_righthand": {"translation": [-6, -1.5, -1]},
    }}))
    result = convert_java_pack(source, tmp_path / "out", pack_name="Shield")
    animation = next((result.bedrock_pack_dir / "animations/j2b").glob("*_states.animation.json"))
    states = json.loads(animation.read_text())["animations"]
    def pose(state: int, suffix: str) -> dict:
        return next(value["bones"] for key, value in states.items() if key.endswith(f"state_{state}.{suffix}"))
    assert pose(0, "third_person") == pose(1, "third_person")
    assert pose(0, "first_person") != pose(1, "first_person")
    # Keeping the idle TP attachable pose is valid only with the player bridge:
    # vanilla name checks do not recognize custom shields.
    controller = result.bedrock_pack_dir / "animation_controllers/j2b_player.animation_controllers.json"
    assert controller.is_file()
    assert "slot.weapon.offhand" in controller.read_text()
    assert any("controller.animation.player.root" in warning for warning in result.warnings)


def test_explicit_left_hand_rotations_are_mirrored_once() -> None:
    cfg = {"rotation": [10, 20, 30], "translation": [1, 2, 3]}
    for left in (None, cfg, {}):
        display = {"thirdperson_righthand": cfg}
        if left is not None:
            display["thirdperson_lefthand"] = left
        doc, mapping = build_display_animation("left_probe", display)
        bones = doc["animations"][mapping["third_person_left"]]["bones"]
        if left == {}:
            assert bones["root_item_y"]["rotation"] == [0, 0, 0]
        else:
            assert bones["root_item_y"]["rotation"] == [0, 20, 0]
            assert bones["root_item_z"]["rotation"] == [0, 0, -30]
            assert bones["root_item_x"]["position"] == [1, 2, 3]


def test_small_armorstand_head_compensation_does_not_enlarge_held_item() -> None:
    doc, mapping = build_display_animation("mini_fridge", {"head": {"scale": [2.4]*3}})
    head = doc["animations"][mapping["head"]]["bones"]
    assert head["root_item"]["scale"] == "query.is_baby ? 1.0727 : 1.0"
    assert head["root_item_x"]["scale"] == [1.5]*3
    assert doc["animations"][mapping["third_person"]]["bones"]["root_item"].get("scale", 1) == 1


def test_nonuniform_head_scale_is_not_multiplied_by_default_twice() -> None:
    doc, mapping = build_display_animation("mini_fridge", {"head": {"scale": [2.4, 2.4, 2.45]}})
    bones = doc["animations"][mapping["head"]]["bones"]
    assert bones["root_item_z"]["scale"] == [1.5, 1.5, 1.5312]
    assert "scale" not in bones.get("root_item_x", {})


def test_player_controller_enables_custom_tp_bow_and_both_shield_hands() -> None:
    bow, shield = model_3d(), model_3d()
    bow.bedrock_identifier = "demo:bow"
    shield.java_base_item, shield.bedrock_identifier = "minecraft:shield", "demo:shield"
    doc = build_player_item_controller([bow, shield])
    root = doc["animation_controllers"]["controller.animation.player.root"]
    animations = {k: v for a in root["states"]["third_person"]["animations"]
                  if isinstance(a, dict) for k, v in a.items()}
    assert "'demo:bow'" in animations["third_person_bow_equipped"]
    assert "query.is_using_item" in animations["third_person_bow_equipped"]
    for pose in ("shield_block_main_hand", "shield_block_off_hand"):
        assert "'demo:shield'" in animations[pose]
        assert "query.blocking" in animations[pose]
    reference = Path(__file__).parents[1] / "src/converter/references/player_root.json"
    original = json.loads(reference.read_text())["animation_controllers"]["controller.animation.player.root"]
    for name, state in original["states"].items():
        if name != "third_person":
            assert root["states"][name] == state


def test_gui_keeps_model_origin_without_autofitting(tmp_path: Path) -> None:
    write_pack(tmp_path)
    model = model_3d()
    model.display = {}
    model.elements = [{"from": [2, 6, 7], "to": [6, 10, 9],
                       "faces": {"south": {"texture": "#a"}}}]
    before = render_model_isometric(tmp_path, model, size=128).getbbox()
    model.elements[0]["from"][0] += 4
    model.elements[0]["to"][0] += 4
    after = render_model_isometric(tmp_path, model, size=128).getbbox()
    assert before and after
    assert after[0] - before[0] == 32
    assert after[2] - before[2] == 32


def test_modern_local_flip_uses_java_origin_not_display_center() -> None:
    model = model_3d()
    model.context_scales = {"thirdperson_righthand": [1, -1, -1]}
    geo = build_bedrock_geometry(model)["minecraft:geometry"][0]
    local = next(bone for bone in geo["bones"] if bone["name"] == "root_item_local")
    assert local["pivot"] == [8, 0, -8]
    doc, mapping = build_display_animation(model.short_name, {}, context_scales=model.context_scales)
    scale = doc["animations"][mapping["third_person"]]["bones"]["root_item_local"]["scale"]
    # Java point [8,24,8] -> local flip [8,-24,-8] -> centred [0,-32,-16].
    # Bedrock C = diag(-1,1,1); original point maps to [0,24,0].
    point = [0, 24, 0]
    actual = [local["pivot"][i] + scale[i] * (point[i] - local["pivot"][i])
              for i in range(3)]
    assert [actual[0], actual[1] - 8, actual[2]] == [0, -32, -16]


def test_front_generated_accessories_clear_inflated_skin_without_moving_hats() -> None:
    display = {"head": {"translation": [0, -1.25, -6]}}
    offset = generated_headwear_depth_offset(display)
    assert offset == -.3125
    assert (-6 - .5) * .625 + offset == -4.375
    assert generated_headwear_depth_offset({"head": {"translation": [0, 12.75, 0]}}) == 0
    assert generated_headwear_depth_offset({"head": {"translation": [0, 0, -12]}}) == 0


def test_fp_shield_arm_height_recognizes_custom_offhand() -> None:
    shield = model_3d()
    shield.java_base_item, shield.bedrock_identifier = "minecraft:shield", "demo:shield"
    doc = build_player_shield_block_animation([shield])
    bones = doc["animations"]["animation.player.first_person.shield_block"]["bones"]
    assert "slot.weapon.offhand" in bones["rightarm"]["position"][1]
    assert "demo:shield" in bones["rightarm"]["position"][1]


def test_oversized_icon_fits_without_changing_model_coordinates(tmp_path: Path) -> None:
    write_pack(tmp_path)
    model = model_3d()
    model.display = {}
    model.elements = [{"from": [7, -40, 7], "to": [9, 56, 9],
                       "faces": {"south": {"texture": "#a"}}}]
    original = json.dumps(model.elements)
    result = render_model_isometric(tmp_path, model, size=128)
    bbox = result.getbbox()
    assert bbox and bbox[1] > 0 and bbox[3] < 128
    assert json.dumps(model.elements) == original
    assert result.info["j2b_gui_fitted"]
    clipped = render_model_isometric(tmp_path, model, size=128, fit_oversized=False)
    assert clipped.getbbox()[1] == 0


def test_long_geometry_expands_culling_bounds_without_shrinking_cubes() -> None:
    model = model_3d()
    model.elements[0]["to"][1] = 200
    geo = build_bedrock_geometry(model)["minecraft:geometry"][0]
    assert geo["description"]["visible_bounds_height"] > 12.5
    cube = next(b for b in geo["bones"] if "cubes" in b)["cubes"][0]
    assert cube["size"][1] == 198


def test_empty_explicit_gui_does_not_fall_back_to_a_different_texture(tmp_path: Path) -> None:
    write_pack(tmp_path)
    model = model_3d()
    model.display["gui"] = {"scale": [1, 1, 1]}
    model.elements[0]["faces"] = {"north": {"texture": "#a"}}
    assert render_model_isometric(tmp_path, model).getbbox() is None


def test_custom_trident_is_skipped_preserving_vanilla_assets(tmp_path: Path) -> None:
    source = tmp_path / "source"
    write_pack(source)
    (source / "assets/minecraft/models/item/bow.json").rename(source / "assets/minecraft/models/item/trident.json")
    result = convert_java_pack(source, tmp_path / "out", pack_name="SkipTrident")
    root = result.bedrock_pack_dir
    assert not (root / "entity" / "thrown_trident.entity.json").exists()
    assert not (root / "attachables" / "trident.json").exists()
    assert not (root / "textures" / "entity" / "trident.png").exists()
    assert not list((root / "attachables").rglob("*.json"))
    assert not (result.mappings_v2_path.parent / "trident_registry.json").exists()
    v2 = json.loads(result.mappings_v2_path.read_text(encoding="utf-8"))
    assert "minecraft:trident" not in v2["items"]
    assert result.report.to_dict()["summary_by_status"]["skipped"] == 1


def test_modern_custom_namespace_3d_bow_and_shields_bind_states(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir(parents=True, exist_ok=True)
    (source / "pack.mcmeta").write_text(
        json.dumps({"pack": {"pack_format": 97, "description": "Modern Oraxen Bow & Shields"}}),
        encoding="utf-8",
    )
    tex = source / "assets/demo/textures/item/tex.png"
    tex.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (16, 16), (220, 40, 40, 255)).save(tex)

    model_names = [
        "xmas_bow", "xmas_bow_pulling_0", "xmas_bow_pulling_1", "xmas_bow_pulling_2",
        "shield_a", "shield_a_blocking", "shield_b", "shield_b_blocking",
    ]
    models_dir = source / "assets/demo/models/item"
    models_dir.mkdir(parents=True, exist_ok=True)
    for idx, name in enumerate(model_names):
        (models_dir / f"{name}.json").write_text(
            json.dumps({
                "textures": {"0": "demo:item/tex"},
                "elements": [{
                    "from": [0, 0, 0],
                    "to": [4 + idx, 8, 2],
                    "faces": {"north": {"uv": [0, 0, 16, 16], "texture": "#0"}},
                }],
            }),
            encoding="utf-8",
        )

    items_dir = source / "assets/oraxen/items"
    items_dir.mkdir(parents=True, exist_ok=True)
    (items_dir / "xmas_bow.json").write_text(
        json.dumps({
            "model": {
                "type": "minecraft:condition",
                "property": "minecraft:using_item",
                "on_false": {"type": "minecraft:model", "model": "demo:item/xmas_bow"},
                "on_true": {
                    "type": "minecraft:range_dispatch",
                    "property": "minecraft:use_duration",
                    "scale": 0.05,
                    "entries": [
                        {"threshold": 0.65, "model": {"type": "minecraft:model", "model": "demo:item/xmas_bow_pulling_1"}},
                        {"threshold": 0.9, "model": {"type": "minecraft:model", "model": "demo:item/xmas_bow_pulling_2"}},
                    ],
                    "fallback": {"type": "minecraft:model", "model": "demo:item/xmas_bow_pulling_0"},
                },
            }
        }),
        encoding="utf-8",
    )
    for sh in ("shield_a", "shield_b"):
        (items_dir / f"{sh}.json").write_text(
            json.dumps({
                "model": {
                    "type": "minecraft:condition",
                    "property": "minecraft:using_item",
                    "on_false": {"type": "minecraft:model", "model": f"demo:item/{sh}"},
                    "on_true": {"type": "minecraft:model", "model": f"demo:item/{sh}_blocking"},
                }
            }),
            encoding="utf-8",
        )

    result = convert_java_pack(source, tmp_path / "out", pack_name="ModernBowShield")
    root = result.bedrock_pack_dir

    bow_att = json.loads((root / "attachables/j2b/demo_xmas_bow.json").read_text())["minecraft:attachable"]["description"]
    assert bow_att["render_controllers"] == ["controller.render.j2b_bow"]
    assert bow_att["geometry"]["default"] == "geometry.j2b.demo_xmas_bow"
    assert bow_att["geometry"]["bow_pulling_0"] == "geometry.j2b.demo_xmas_bow_pulling_0"
    assert bow_att["geometry"]["bow_pulling_1"] == "geometry.j2b.demo_xmas_bow_pulling_1"
    assert bow_att["geometry"]["bow_pulling_2"] == "geometry.j2b.demo_xmas_bow_pulling_2"

    for sh in ("shield_a", "shield_b"):
        sh_att = json.loads((root / f"attachables/j2b/demo_{sh}.json").read_text())["minecraft:attachable"]["description"]
        assert sh_att["render_controllers"] == ["controller.render.j2b_shield"]
        assert sh_att["geometry"]["default"] == f"geometry.j2b.demo_{sh}"
        assert sh_att["geometry"]["blocking"] == f"geometry.j2b.demo_{sh}_blocking"

    player_ctrl = (root / "animation_controllers/j2b_player.animation_controllers.json").read_text()
    assert "'j2b:demo_xmas_bow'" in player_ctrl
    assert "'j2b:demo_shield_a'" in player_ctrl
    assert "'j2b:demo_shield_b'" in player_ctrl
    assert "pulling_0" not in player_ctrl
    assert "_blocking" not in player_ctrl

    v2 = json.loads(result.mappings_v2_path.read_text(encoding="utf-8"))
    assert [e["model"] for e in v2["items"]["minecraft:bow"]] == ["oraxen:xmas_bow"]
    assert [e["model"] for e in v2["items"]["minecraft:shield"]] == ["oraxen:shield_a", "oraxen:shield_b"]
