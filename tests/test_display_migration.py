import json
from pathlib import Path
from zipfile import ZipFile
import pytest
import yaml
from src.converter.display_migration import migrate, bounds


def bones() -> list[dict]:
    result = []
    for suffix in ["", "_x", "_y", "_z"]:
        node = {"name": "root_item" + suffix, "pivot": [0, 8, 0]}
        if result:
            node["parent"] = result[-1]["name"]
        result.append(node)
    result[-1]["cubes"] = [{"origin": [-4, 0, -4], "size": [8, 8, 8]}]
    return result


def test_rotation() -> None:
    model = bones()
    model[-1]["cubes"][0].update(rotation=[0, 0, 90], pivot=[0, 0, 0])
    box = bounds(model, {"root_item": {"position": [0, 15, 0]}})[0]
    assert box[1] == pytest.approx(-0.25)
    assert box[4] == pytest.approx(0.25)


def fixture(tmp_path: Path) -> dict:
    java = tmp_path / "java.zip"
    pack = tmp_path / "test.mcpack"
    with ZipFile(java, "w") as z:
        z.writestr("assets/demo/models/seat.json", '{"parent":"demo:base"}')
        z.writestr(
            "assets/demo/models/base.json", '{"display":{"head":{"scale":[2,2,2]}}}'
        )
    with ZipFile(pack, "w") as z:
        z.writestr(
            "manifest.json",
            '{"header":{"version":[1,0,3]},"modules":[{"version":[1,0,3]}]}',
        )
        z.writestr(
            "attachables/j2b/seat.json",
            json.dumps(
                {
                    "minecraft:attachable": {
                        "description": {
                            "animations": {"head": "animation.j2b.seat.head"},
                            "geometry": {"default": "geometry.j2b.seat"},
                        }
                    }
                }
            ),
        )
        z.writestr(
            "animations/j2b/seat.animation.json",
            json.dumps(
                {
                    "animations": {
                        "animation.j2b.seat.head": {
                            "bones": {"root_item": {"scale": [1, 2, 1]}}
                        }
                    }
                }
            ),
        )
        z.writestr(
            "models/entity/j2b/seat.geo.json",
            json.dumps({"minecraft:geometry": [{"bones": bones()}]}),
        )
        z.writestr("font/data", "unchanged")
    mappings = tmp_path / "mappings.json"
    mappings.write_text(
        '{"items":{"minecraft:paper":[{"model":"oraxen:furniture/stool","bedrock_identifier":"j2b:seat"}]}}'
    )
    furniture = tmp_path / "f.yml"
    furniture.write_text(
        yaml.safe_dump(
            {
                "other": {"material": "PAPER"},
                "stool": {
                    "mechanics": {
                        "furniture": {
                            "type": "ARMOR_STAND",
                            "small": True,
                            "appearance": {"model": "demo:seat"},
                            "seats": ["0,0.45,0"],
                        }
                    }
                },
            }
        )
    )
    return dict(
        furniture=furniture,
        bedrock_pack=pack,
        java_pack=java,
        mappings=mappings,
        output=tmp_path / "result",
    )


def test_roundtrip(tmp_path: Path) -> None:
    args = fixture(tmp_path)
    result = migrate(**args)
    out = args["output"]
    assert float(result["stool"]["seats"][0].split(",")[1]) == pytest.approx(
        0.46875 - 1.48125
    )
    doc = yaml.safe_load((out / "furniture.yml").read_text())
    assert doc["other"] == {"material": "PAPER"}
    assert doc["stool"]["mechanics"]["furniture"]["type"] == "DISPLAY_ENTITY"
    with ZipFile(out / "display.mcpack") as z:
        assert z.read("font/data") == b"unchanged"
        assert json.loads(z.read("manifest.json"))["header"]["version"] == [1, 0, 4]
        assert b"? [" not in z.read("animations/j2b/seat.animation.json")
    with ZipFile(out / "display-models.zip") as z:
        assert (
            json.loads(z.read("assets/j2bdisplay/models/item/stool.json"))["display"][
                "ground"
            ]["scale"]
            == [0.9375] * 3
        )
    with pytest.raises(ValueError, match="new output"):
        migrate(**args)


def test_missing_mapping_keeps_inputs(tmp_path: Path) -> None:
    args = fixture(tmp_path)
    args["mappings"].write_text('{"items":{}}')
    original = args["furniture"].read_bytes()
    with pytest.raises(ValueError, match="stool"):
        migrate(**args)
    assert not args["output"].exists()
    assert args["furniture"].read_bytes() == original
