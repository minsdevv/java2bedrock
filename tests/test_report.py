"""Unit tests for ConversionReport and structured asset reporting."""

import tempfile
import unittest
from pathlib import Path

from src.report import AssetReport, AssetStatus, ConversionReport


class TestConversionReport(unittest.TestCase):
    def test_report_structure(self):
        rep = ConversionReport()
        rep.pack = {"name": "TestPack", "pack_format": 84}
        rep.totals = {"total_items": 2}
        rep.warnings = ["Warning 1"]

        rep.add_asset("j2b:sword", "item", AssetStatus.CONVERTED, outputs=["attachables/sword.json"])
        rep.add_asset(
            "j2b:missing",
            "item",
            AssetStatus.APPROXIMATED,
            reasons=["missing_texture"],
            outputs=["textures/missing.png"],
        )

        d = rep.to_dict()
        self.assertEqual(d["pack"]["name"], "TestPack")
        self.assertEqual(d["summary_by_status"]["converted"], 1)
        self.assertEqual(d["summary_by_status"]["approximated"], 1)
        self.assertEqual(d["summary_by_status"]["skipped"], 0)
        self.assertEqual(len(d["assets"]), 2)
        self.assertEqual(d["assets"][1]["reasons"], ["missing_texture"])

    def test_report_write_json(self):
        rep = ConversionReport()
        rep.pack = {"name": "Pack"}
        rep.add_asset("j2b:block", "block", AssetStatus.CONVERTED)

        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "sub" / "report.json"
            rep.write_json(out_file)
            self.assertTrue(out_file.is_file())

    def test_malformed_json_is_reported_as_skipped_not_silently_dropped(self):
        import json
        from src.packager.zip_packager import convert_java_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "pack"
            (root / "assets/minecraft/models/item").mkdir(parents=True)
            (root / "assets/minecraft/blockstates").mkdir(parents=True)
            (root / "pack.mcmeta").write_text(json.dumps({"pack": {"pack_format": 48, "description": "Bad"}}))
            (root / "assets/minecraft/models/item/diamond_sword.json").write_text("{broken json", encoding="utf-8")
            (root / "assets/minecraft/blockstates/note_block.json").write_text("{broken blockstate", encoding="utf-8")
            (root / "furniture.json").write_text("{broken furniture", encoding="utf-8")

            res = convert_java_pack(root, Path(td) / "out", pack_name="BrokenPack")
            summary = res.report.to_dict()["summary_by_status"]
            self.assertEqual(summary["skipped"], 3)
            self.assertGreaterEqual(len(res.warnings), 3)

    def test_stale_custom_mappings_are_removed_on_rebuild(self):
        import json
        from src.packager.zip_packager import convert_java_pack

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "pack"
            (root / "assets/minecraft").mkdir(parents=True)
            (root / "pack.mcmeta").write_text(json.dumps({"pack": {"pack_format": 48, "description": "Empty"}}))
            out_dir = Path(td) / "out"
            mappings_dir = out_dir / "custom_mappings"
            mappings_dir.mkdir(parents=True)
            for stale in ("blocks.json", "furniture_registry.json", "mob_registry.json", "trident_registry.json"):
                (mappings_dir / stale).write_text("{}", encoding="utf-8")

            convert_java_pack(root, out_dir, pack_name="EmptyPack")
            for stale in ("blocks.json", "furniture_registry.json", "mob_registry.json", "trident_registry.json"):
                self.assertFalse((mappings_dir / stale).exists(), f"Stale {stale} should be removed")

    def test_multipart_or_blockstate_expands_all_branches(self):
        import json
        from PIL import Image
        from src.parser.block_parser import parse_java_pack_blocks

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "assets/minecraft/blockstates").mkdir(parents=True)
            (root / "assets/demo/models/block").mkdir(parents=True)
            (root / "assets/demo/textures/block").mkdir(parents=True)
            Image.new("RGBA", (16, 16), (0, 255, 0, 255)).save(root / "assets/demo/textures/block/ore.png")
            (root / "assets/demo/models/block/ore.json").write_text(
                json.dumps({"parent": "block/cube_all", "textures": {"all": "demo:block/ore"}}),
                encoding="utf-8",
            )
            (root / "assets/minecraft/blockstates/note_block.json").write_text(
                json.dumps({
                    "multipart": [{
                        "when": {"OR": [{"instrument": "harp", "note": 1}, {"instrument": "harp", "note": 2}]},
                        "apply": {"model": "demo:block/ore"},
                    }]
                }),
                encoding="utf-8",
            )
            blocks = parse_java_pack_blocks(root)
            states = sorted(b.java_block_state for b in blocks)
            self.assertEqual(
                states,
                [
                    "minecraft:note_block[instrument=harp,note=1]",
                    "minecraft:note_block[instrument=harp,note=2]",
                ],
            )


if __name__ == "__main__":
    unittest.main()
