"""Validate generated custom resource references before installing a Bedrock pack."""

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List


def validate_pack(root: Path) -> Dict[str, Any]:
    """Check JSON and custom geometry/animation/controller/texture links."""
    documents: Dict[Path, Dict[str, Any]] = {}
    errors: List[str] = []
    geometries: set[str] = set()
    animations: set[str] = set()
    controllers: set[str] = set()
    for path in root.rglob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError) as exc:
            errors.append(f"{path.relative_to(root)}: {exc}")
            continue
        if not isinstance(data, dict):
            continue
        documents[path] = data
        for geometry in data.get("minecraft:geometry", []):
            identifier = geometry["description"]["identifier"]
            if identifier in geometries:
                errors.append(f"Duplicate geometry: {identifier}")
            geometries.add(identifier)
        animations.update(data.get("animations", {}))
        controllers.update(data.get("render_controllers", {}))
        controllers.update(data.get("animation_controllers", {}))

    attachables = 0
    for path, data in documents.items():
        for key in ("minecraft:attachable", "minecraft:client_entity"):
            if key not in data:
                continue
            desc = data[key].get("description", {})
            attachables += key == "minecraft:attachable"
            label = str(path.relative_to(root))
            for name, value in desc.get("geometry", {}).items():
                if value.startswith("geometry.j2b.") and value not in geometries:
                    errors.append(f"{label}: missing geometry {name}={value}")
            for name, value in desc.get("animations", {}).items():
                if value.startswith("animation.j2b.") and value not in animations:
                    errors.append(f"{label}: missing animation {name}={value}")
            for entry in desc.get("render_controllers", []):
                names = entry if isinstance(entry, dict) else [entry]
                for name in names:
                    if name.startswith("controller.render.j2b") and name not in controllers:
                        errors.append(f"{label}: missing render controller {name}")
            for name, texture in desc.get("textures", {}).items():
                if texture.startswith(("textures/items/", "textures/models/")):
                    if not (root / f"{texture}.png").is_file():
                        errors.append(f"{label}: missing texture {name}={texture}")
    return {"json_documents": len(documents), "geometries": len(geometries),
            "animations": len(animations), "attachables": attachables, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    args = parser.parse_args()
    if not args.pack.is_dir():
        parser.error("pack must be an unpacked Bedrock resource-pack directory")
    result = validate_pack(args.pack)
    print(json.dumps(result, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
