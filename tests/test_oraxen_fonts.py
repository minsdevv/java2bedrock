"""Regression cases from the Oraxen 1.221 generated pack."""

import json
from pathlib import Path

from PIL import Image

from src.converter.font_builder import convert_java_bitmap_fonts


def test_oraxen_single_glyph_outside_private_use_area(tmp_path: Path) -> None:
    root = tmp_path / "pack"
    font = root / "assets/minecraft/font/default.json"
    font.parent.mkdir(parents=True)
    texture = root / "assets/minecraft/textures/default/chat/farmer_tag.png"
    texture.parent.mkdir(parents=True)
    Image.new("RGBA", (16, 8), (30, 180, 60, 255)).save(texture)
    font.write_text(json.dumps({"providers": [{"type": "bitmap",
        "file": "default/chat/farmer_tag.png", "chars": ["\ua410"],
        "ascent": 8, "height": 8}]}))
    target = tmp_path / "bedrock"
    assert convert_java_bitmap_fonts(root, target) == 1
    with Image.open(target / "font/glyph_A4.png") as sheet:
        assert sheet.getpixel((8, 24)) == (30, 180, 60, 255)


def test_regular_text_atlas_does_not_become_custom_font_sheet(tmp_path: Path) -> None:
    root = tmp_path / "pack"
    font = root / "assets/minecraft/font/default.json"
    font.parent.mkdir(parents=True)
    texture = root / "assets/minecraft/textures/font/native.png"
    texture.parent.mkdir(parents=True)
    Image.new("RGBA", (16, 8), "white").save(texture)
    font.write_text(json.dumps({"providers": [{"type": "bitmap",
        "file": "minecraft:font/native.png", "chars": ["éè"],
        "ascent": 8, "height": 8}]}))
    target = tmp_path / "bedrock"
    assert convert_java_bitmap_fonts(root, target) == 0
    assert not (target / "font").exists()


def test_oraxen_contradictory_multipart_branch_is_ignored():
    from src.parser.block_parser import _multipart_when_to_state_strs

    condition = {
        "AND": [
            {"instrument": "basedrum", "note": "1", "powered": "false"},
            {"OR": [{"instrument": "!basedrum"}, {"note": "!1"}, {"powered": "!false"}]},
        ]
    }
    assert _multipart_when_to_state_strs(condition) == []
