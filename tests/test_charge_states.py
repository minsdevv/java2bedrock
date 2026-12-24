"""Unit tests for bow pulling and crossbow charged state overrides."""

import json
from pathlib import Path
import tempfile
import unittest

from src.mappings.geyser_mappings import build_geyser_item_mappings_v2
from src.parser.item_parser import parse_java_pack_items


class TestChargeStates(unittest.TestCase):
    def test_bow_pulling_states_parsed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            item_models = root / "assets" / "minecraft" / "models" / "item"
            custom_models = root / "assets" / "custom" / "models" / "item"
            textures_dir = root / "assets" / "custom" / "textures" / "item"
            item_models.mkdir(parents=True, exist_ok=True)
            custom_models.mkdir(parents=True, exist_ok=True)
            textures_dir.mkdir(parents=True, exist_ok=True)

            # Dummy texture
            (textures_dir / "bow.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")

            # Vanilla bow item override
            (item_models / "bow.json").write_text(
                json.dumps({
                    "parent": "item/generated",
                    "overrides": [
                        {"predicate": {"custom_model_data": 501}, "model": "custom:item/dragon_bow"},
                        {"predicate": {"custom_model_data": 501, "pulling": 1}, "model": "custom:item/dragon_bow_pull_0"},
                        {"predicate": {"custom_model_data": 501, "pulling": 1, "pull": 0.65}, "model": "custom:item/dragon_bow_pull_1"},
                        {"predicate": {"custom_model_data": 501, "pulling": 1, "pull": 0.9}, "model": "custom:item/dragon_bow_pull_2"},
                    ],
                }),
                encoding="utf-8",
            )

            for name in ["dragon_bow", "dragon_bow_pull_0", "dragon_bow_pull_1", "dragon_bow_pull_2"]:
                (custom_models / f"{name}.json").write_text(
                    json.dumps({
                        "parent": "item/handheld",
                        "textures": {"layer0": "custom:item/bow"},
                    }),
                    encoding="utf-8",
                )

            models = parse_java_pack_items(root, bedrock_ns="j2b")
            bow_models = [m for m in models if m.custom_model_data_int == 501]
            # Should have all 4 states: idle + pulling 0, 1, 2
            self.assertEqual(len(bow_models), 4)

            # Geyser v2 rejects unsupported condition props (pulling/blocking/...).
            # Only the idle CMD entry is emitted as type=legacy; pull frames are skipped.
            v2 = build_geyser_item_mappings_v2(bow_models)
            defs = v2["items"]["minecraft:bow"]
            self.assertEqual(len(defs), 1)
            idle = defs[0]
            self.assertEqual(idle["type"], "legacy")
            self.assertEqual(idle["custom_model_data"], 501)
            self.assertIn("dragon_bow", idle["bedrock_identifier"])
            self.assertNotIn("pull", idle["bedrock_identifier"])

    def test_bow_attachable_generation(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            item_models = root / "assets" / "minecraft" / "models" / "item"
            custom_models = root / "assets" / "custom" / "models" / "item"
            textures_dir = root / "assets" / "custom" / "textures" / "item"
            item_models.mkdir(parents=True, exist_ok=True)
            custom_models.mkdir(parents=True, exist_ok=True)
            textures_dir.mkdir(parents=True, exist_ok=True)

            Image.new("RGBA", (16, 16), (255, 0, 0, 255)).save(textures_dir / "bow.png")

            (item_models / "bow.json").write_text(
                json.dumps({
                    "parent": "item/generated",
                    "overrides": [
                        {"predicate": {"custom_model_data": 777}, "model": "custom:item/magic_bow"},
                        {"predicate": {"custom_model_data": 777, "pulling": 1}, "model": "custom:item/magic_bow_pull_0"},
                        {"predicate": {"custom_model_data": 777, "pulling": 1, "pull": 0.65}, "model": "custom:item/magic_bow_pull_1"},
                        {"predicate": {"custom_model_data": 777, "pulling": 1, "pull": 0.9}, "model": "custom:item/magic_bow_pull_2"},
                    ],
                }),
                encoding="utf-8",
            )
            for name in ["magic_bow", "magic_bow_pull_0", "magic_bow_pull_1", "magic_bow_pull_2"]:
                (custom_models / f"{name}.json").write_text(
                    json.dumps({
                        "parent": "item/handheld",
                        "textures": {"layer0": "custom:item/bow"},
                    }),
                    encoding="utf-8",
                )

            (root / "pack.mcmeta").write_text(json.dumps({"pack": {"pack_format": 15, "description": "Test"}}))

            from src.packager.zip_packager import convert_java_pack
            out = root / "output"
            convert_java_pack(root, out, pack_name="TestBow")

            att_file = out / "TestBow_bedrock" / "attachables" / "j2b" / "custom_magic_bow_777.json"
            self.assertTrue(att_file.is_file(), "Bow attachable should be generated")
            att = json.loads(att_file.read_text(encoding="utf-8"))["minecraft:attachable"]["description"]
            self.assertEqual(att["render_controllers"], ["controller.render.j2b_bow"])
            self.assertTrue(any("bow_tex_idx" in s for s in att["scripts"]["pre_animation"]))
            self.assertIn("bow_pulling_0", att["textures"])
            self.assertIn("bow_pulling_1", att["textures"])
            self.assertIn("bow_pulling_2", att["textures"])
            self.assertEqual(att["geometry"]["default"], "geometry.bow_standby")
            self.assertEqual(att["geometry"]["bow_pulling_2"], "geometry.bow_pulling_2")
            self.assertIn("wield", att["animations"])
            self.assertIn("wield_first_person_pull", att["animations"])
            rc_path = out / "TestBow_bedrock" / "render_controllers" / "j2b_bow.render_controllers.json"
            self.assertTrue(rc_path.is_file(), "j2b_bow render controller should be packaged")
            rc = json.loads(rc_path.read_text(encoding="utf-8"))
            self.assertIn("controller.render.j2b_bow", rc["render_controllers"])

    def test_trident_is_skipped_and_spear_is_converted_handheld(self):
        from PIL import Image
        from src.packager.zip_packager import convert_java_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            item_models = root / "assets" / "minecraft" / "models" / "item"
            custom_models = root / "assets" / "custom" / "models" / "item"
            textures_dir = root / "assets" / "custom" / "textures" / "item"
            item_models.mkdir(parents=True, exist_ok=True)
            custom_models.mkdir(parents=True, exist_ok=True)
            textures_dir.mkdir(parents=True, exist_ok=True)

            Image.new("RGBA", (16, 16), (0, 200, 255, 255)).save(textures_dir / "phonglon.png")

            (item_models / "trident.json").write_text(
                json.dumps({
                    "parent": "item/handheld",
                    "overrides": [
                        {"predicate": {"custom_model_data": 1001}, "model": "custom:item/phonglon"},
                    ],
                }),
                encoding="utf-8",
            )
            (item_models / "iron_spear.json").write_text(
                json.dumps({
                    "parent": "item/handheld",
                    "overrides": [
                        {"predicate": {"custom_model_data": 1001}, "model": "custom:item/phonglon"},
                    ],
                }),
                encoding="utf-8",
            )
            spear_model = {
                "textures": {"0": "custom:item/phonglon"},
                "elements": [
                    {
                        "from": [7.5, -10.0, 7.5],
                        "to": [8.5, 28.0, 8.5],
                        "faces": {
                            "north": {"uv": [0, 0, 2, 16], "texture": "#0"},
                            "south": {"uv": [0, 0, 2, 16], "texture": "#0"},
                            "east": {"uv": [0, 0, 2, 16], "texture": "#0"},
                            "west": {"uv": [0, 0, 2, 16], "texture": "#0"},
                        },
                    }
                ],
                "display": {
                    "thirdperson_righthand": {"translation": [0, 2.25, 0.25]},
                    "firstperson_righthand": {"translation": [2.25, -1.5, 0], "scale": [0.75, 0.75, 0.75]},
                },
            }
            (custom_models / "phonglon.json").write_text(json.dumps(spear_model), encoding="utf-8")
            (root / "pack.mcmeta").write_text(json.dumps({"pack": {"pack_format": 48, "description": "SpearTest"}}))

            out = root / "output"
            result = convert_java_pack(root, out, pack_name="TestSpear")

            # Custom tridents are skipped to preserve vanilla Bedrock trident & projectiles.
            self.assertFalse((out / "TestSpear_bedrock" / "entity" / "thrown_trident.entity.json").exists())
            self.assertFalse((out / "TestSpear_bedrock" / "render_controllers" / "j2b_trident.render_controllers.json").exists())
            self.assertFalse((out / "TestSpear_bedrock" / "render_controllers" / "j2b_thrown_trident.render_controllers.json").exists())
            self.assertFalse((out / "custom_mappings" / "trident_registry.json").exists())

            v2 = json.loads((out / "custom_mappings" / "items_v2.json").read_text(encoding="utf-8"))
            self.assertNotIn("minecraft:trident", v2["items"])
            self.assertIn("minecraft:iron_spear", v2["items"])
            spear_entry = v2["items"]["minecraft:iron_spear"][0]
            self.assertEqual(spear_entry["custom_model_data"], 1001)
            self.assertTrue(spear_entry["bedrock_options"]["display_handheld"])

            spear_short = spear_entry["bedrock_identifier"].split(":", 1)[1]
            att_file = out / "TestSpear_bedrock" / "attachables" / "j2b" / f"{spear_short}.json"
            self.assertTrue(att_file.is_file(), "Spear 3D attachable should be generated")
            att = json.loads(att_file.read_text(encoding="utf-8"))["minecraft:attachable"]["description"]
            self.assertEqual(att["render_controllers"], ["controller.render.item_default"])
            self.assertEqual(result.report.to_dict()["summary_by_status"]["skipped"], 1)

    def test_modern_custom_namespace_spear_infers_base_item_and_deduplicates(self):
        from PIL import Image
        from src.packager.zip_packager import convert_java_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            item_def = root / "assets" / "dropbox_pack" / "items" / "ia_auto" / "phong_lon.json"
            model_file = root / "assets" / "dropbox_pack" / "models" / "item" / "diamond_spear" / "phonglon.json"
            tex_file = root / "assets" / "dropbox_pack" / "textures" / "item" / "phonglon.png"
            for p in (item_def, model_file, tex_file):
                p.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (16, 16), (0, 200, 255, 255)).save(tex_file)
            item_def.write_text(
                json.dumps({
                    "model": {
                        "type": "minecraft:select",
                        "property": "minecraft:display_context",
                        "cases": [{
                            "when": ["gui", "ground", "fixed", "on_shelf"],
                            "model": {"type": "minecraft:model", "model": "dropbox_pack:item/diamond_spear/phonglon"},
                        }],
                        "fallback": {"type": "minecraft:model", "model": "dropbox_pack:item/diamond_spear/phonglon"},
                    }
                }),
                encoding="utf-8",
            )
            model_file.write_text(
                json.dumps({
                    "textures": {"0": "dropbox_pack:item/phonglon"},
                    "elements": [{"from": [7.5, -10, 7.5], "to": [8.5, 28, 8.5],
                                  "faces": {"north": {"uv": [0, 0, 2, 16], "texture": "#0"}}}],
                }),
                encoding="utf-8",
            )
            (root / "pack.mcmeta").write_text(json.dumps({"pack": {"pack_format": 84, "description": "ModernSpear"}}))

            out = root / "output"
            convert_java_pack(root, out, pack_name="ModernSpear")
            v2 = json.loads((out / "custom_mappings" / "items_v2.json").read_text(encoding="utf-8"))
            self.assertIn("minecraft:diamond_spear", v2["items"])
            entries = v2["items"]["minecraft:diamond_spear"]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["type"], "definition")
            self.assertEqual(entries[0]["model"], "dropbox_pack:ia_auto/phong_lon")
            self.assertTrue(entries[0]["bedrock_options"]["display_handheld"])



if __name__ == "__main__":
    unittest.main()
