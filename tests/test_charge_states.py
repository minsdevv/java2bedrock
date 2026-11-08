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

    def test_trident_states_and_thrown_entity(self):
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
                        {"predicate": {"throwing": 1, "custom_model_data": 1001}, "model": "custom:item/phonglon_throwing"},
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
            throw_model = json.loads(json.dumps(spear_model))
            throw_model["display"]["thirdperson_righthand"] = {"rotation": [180, 0, 0], "translation": [0, -2.25, -0.25]}
            (custom_models / "phonglon_throwing.json").write_text(json.dumps(throw_model), encoding="utf-8")
            (root / "pack.mcmeta").write_text(json.dumps({"pack": {"pack_format": 48, "description": "TridentTest"}}))

            out = root / "output"
            convert_java_pack(root, out, pack_name="TestTrident")

            att_file = out / "TestTrident_bedrock" / "attachables" / "j2b" / "custom_phonglon_1001.json"
            self.assertTrue(att_file.is_file(), "Trident attachable should be generated")
            att = json.loads(att_file.read_text(encoding="utf-8"))["minecraft:attachable"]["description"]
            self.assertEqual(att["render_controllers"], ["controller.render.j2b_trident"])
            self.assertIn("third_person_throw", att["animations"])
            self.assertIn("first_person_throw", att["animations"])

            thrown_ent = out / "TestTrident_bedrock" / "entity" / "thrown_trident.entity.json"
            self.assertTrue(thrown_ent.is_file(), "Thrown trident entity should be generated")
            ent_desc = json.loads(thrown_ent.read_text(encoding="utf-8"))["minecraft:client_entity"]["description"]
            self.assertEqual(ent_desc["render_controllers"], ["controller.render.trident"])
            self.assertIn("variable.is_enchanted = query.is_enchanted;", ent_desc["scripts"]["pre_animation"])

            anim_file = out / "TestTrident_bedrock" / "animations" / "j2b" / "custom_phonglon_1001.animation.json"
            anims = json.loads(anim_file.read_text(encoding="utf-8"))["animations"]
            fp_throw = anims["animation.j2b.custom_phonglon_1001.first_person_throw"]
            self.assertEqual(fp_throw["loop"], "hold_on_last_frame")
            self.assertEqual(fp_throw["animation_length"], 0.35)
            self.assertIsInstance(fp_throw["bones"]["root_item"]["position"], dict)

            tr_reg = out / "custom_mappings" / "trident_registry.json"
            self.assertTrue(tr_reg.is_file(), "trident_registry.json should be generated")

            v2 = json.loads((out / "custom_mappings" / "items_v2.json").read_text(encoding="utf-8"))
            self.assertIn("minecraft:trident", v2["items"])
            self.assertEqual(len(v2["items"]["minecraft:trident"]), 1)
            self.assertEqual(v2["items"]["minecraft:trident"][0]["type"], "legacy")
            self.assertEqual(v2["items"]["minecraft:trident"][0]["custom_model_data"], 1001)


if __name__ == "__main__":
    unittest.main()
