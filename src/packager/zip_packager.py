"""Bedrock Resource Pack (.mcpack) Builder & Packager."""

from dataclasses import dataclass, field, replace
import hashlib
import json
from pathlib import Path
import re
import shutil
import time
import tempfile
from typing import Any, Dict, List, Optional, Tuple, Union
import uuid
import zipfile

from PIL import Image

from ..converter.armor_builder import (
    STANDARD_PLAYER_ARMOR_GEO_DOC,
    build_bedrock_armor_attachable,
    detect_armor_slot,
    process_bedrock_armor_texture,
    resolve_armor_wear_texture,
)
from ..converter.attachable_builder import (
    build_bedrock_attachable,
    build_bedrock_shield_attachable,
    build_j2b_shield_render_controller,
    build_bedrock_bow_attachable,
    build_bow_wield_animations,
    build_bedrock_crossbow_attachable,
    build_j2b_bow_render_controller,
    build_j2b_crossbow_render_controller,
)
from ..converter.block_builder import (
    build_bedrock_block_geometry,
    build_bedrock_blocks_json,
    build_geyser_block_mappings_v1,
)
from ..converter.font_builder import convert_java_bitmap_fonts
from ..converter.furniture_builder import (
    build_bedrock_furniture_entity,
    build_bedrock_furniture_geometry,
    build_furniture_registry,
    build_furniture_render_controller,
)
from ..converter.geometry_builder import build_bedrock_geometry
from ..converter.player_animation_builder import build_player_item_controller, build_player_shield_block_animation
from ..converter.math_utils import build_display_animation, generated_headwear_depth_offset
from ..converter.mob_builder import (
    build_bedrock_mob_animation_controller,
    build_bedrock_mob_animations,
    build_bedrock_mob_entity,
    build_bedrock_mob_geometry,
    build_mob_registry,
)
from ..converter.sound_converter import convert_java_pack_sounds
from ..converter.texture_processor import (
    build_model_texture_atlas,
    build_generated_item_elements,
    compose_2d_layered_texture,
    render_model_isometric,
)
from ..mappings.geyser_mappings import (
    build_geyser_item_mappings_v1,
    build_geyser_item_mappings_v2,
    is_model_headwear,
)
from ..parser.bbmodel_parser import parse_java_pack_bbmodels
from ..parser.block_parser import (
    parse_java_pack_blocks,
    parse_java_pack_furniture,
)
from ..parser.item_parser import (
    ParsedJavaModel,
    parse_java_pack_items,
    resolve_texture_path,
)
from ..parser.pack_meta import PackMetadata, parse_pack_meta
from ..report import AssetStatus, ConversionReport
from ..converter.flipbook_builder import build_flipbook_entry, parse_mcmeta_animation


NAMESPACE_J2B = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


@dataclass
class ConversionResult:
    """Summary of a completed Java-to-Bedrock conversion run."""

    pack_meta: PackMetadata
    bedrock_pack_dir: Path
    mcpack_path: Path
    mappings_v2_path: Path
    mappings_v1_path: Path
    total_items: int
    items_3d: int
    items_2d: int
    total_blocks: int = 0
    total_furniture: int = 0
    total_mobs: int = 0
    total_font_glyphs: int = 0
    total_sounds: int = 0
    block_mappings_path: Optional[Path] = None
    furniture_registry_path: Optional[Path] = None
    mob_registry_path: Optional[Path] = None
    warnings: List[str] = field(default_factory=list)
    report: Optional[ConversionReport] = None


def _deep_merge_dict(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge override dictionary into base dictionary."""
    for k, v in override.items():
        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
            _deep_merge_dict(base[k], v)
        else:
            base[k] = v
    return base


def merge_bedrock_overlay(overlay_path: Union[str, Path], target_dir: Path) -> List[str]:
    """Merge a user-provided Bedrock pack (folder, .mcpack, or .zip) into the target bedrock pack directory."""
    overlay_path = Path(overlay_path)
    warnings: List[str] = []
    if not overlay_path.exists():
        warnings.append(f"Bedrock overlay path does not exist: {overlay_path}")
        return warnings

    temp_dir: Optional[Path] = None
    if overlay_path.is_file() and overlay_path.suffix.lower() in (".zip", ".mcpack"):
        temp_dir = target_dir / "_tmp_overlay"
        if temp_dir.exists():
            shutil.rmtree(temp_dir)
        temp_dir.mkdir(parents=True, exist_ok=True)
        try:
            with zipfile.ZipFile(overlay_path, "r") as zf:
                zf.extractall(temp_dir)
            source_root = temp_dir
        except Exception as e:
            warnings.append(f"Failed to extract Bedrock overlay '{overlay_path}': {e}")
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
            return warnings
    else:
        source_root = overlay_path

    try:
        for src_file in source_root.rglob("*"):
            if not src_file.is_file():
                continue
            rel = src_file.relative_to(source_root)
            rel_str = rel.as_posix()

            # Skip manifest so we preserve generated UUIDs and pack metadata
            if rel_str == "manifest.json":
                continue

            dest_file = target_dir / rel
            dest_file.parent.mkdir(parents=True, exist_ok=True)

            # Known Bedrock JSON atlas/definitions that should be deep-merged rather than completely overwritten
            merge_candidates = (
                "textures/item_texture.json",
                "textures/terrain_texture.json",
                "sounds/sound_definitions.json",
                "blocks.json",
            )
            if rel_str in merge_candidates and dest_file.is_file():
                try:
                    base_json = json.loads(dest_file.read_text(encoding="utf-8"))
                    over_json = json.loads(src_file.read_text(encoding="utf-8"))
                    _deep_merge_dict(base_json, over_json)
                    dest_file.write_text(json.dumps(base_json, indent=2), encoding="utf-8")
                except Exception as e:
                    warnings.append(f"Failed to deep-merge JSON overlay '{rel_str}': {e}")
                    shutil.copy2(src_file, dest_file)
            else:
                shutil.copy2(src_file, dest_file)
    finally:
        if temp_dir and temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)

    return warnings


def build_bedrock_manifest(
    name: str,
    description: str,
    version: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Generate a Bedrock format_version 2 manifest.json with deterministic UUIDs.

    ``version`` should change whenever pack contents change so Bedrock/Geyser
    clients re-download instead of keeping a cached broken pack.
    """
    header_uuid = str(uuid.uuid5(NAMESPACE_J2B, f"header:{name}:{description}"))
    module_uuid = str(uuid.uuid5(NAMESPACE_J2B, f"module:{name}:{description}"))
    ver = version or [1, 0, 0]

    return {
        "format_version": 2,
        "header": {
            "name": name,
            "description": description,
            "uuid": header_uuid,
            "version": ver,
            "min_engine_version": [1, 21, 0],
        },
        "modules": [
            {
                "type": "resources",
                "description": f"{name} Bedrock Resources",
                "uuid": module_uuid,
                "version": list(ver),
            }
        ],
    }


def _select_primary_texture(
    pack_root: Path,
    model: ParsedJavaModel,
) -> Optional[Path]:
    """Find the primary PNG file for a model."""
    preferred_keys = ["layer0", "0", "texture", "particle", "all"]
    for key in preferred_keys:
        if key in model.textures:
            p = resolve_texture_path(pack_root, model.textures[key])
            if p:
                return p
    for val in model.textures.values():
        p = resolve_texture_path(pack_root, val)
        if p:
            return p
    return None


def _get_image_size(img_path: Path) -> Tuple[int, int]:
    try:
        with Image.open(img_path) as im:
            return im.width, im.height
    except Exception:
        return 16, 16


def _upscale_icon(path: Path, target: int) -> None:
    """Upscale a square pixel-art icon with NEAREST by an integer factor up to `target` px.

    Non-square images (animation strips) and images already >= target are left untouched.
    """
    if target <= 0 or not path.is_file():
        return
    try:
        with Image.open(path) as im:
            im.load()
            w, h = im.size
            if w != h or w >= target:
                return
            factor = target // w
            if factor < 2:
                return
            up = im.convert("RGBA").resize((w * factor, h * factor), Image.Resampling.NEAREST)
        up.save(path)
    except Exception:
        return


def _apply_3d_state_poses(
    attachable: Dict[str, Any], states: List[ParsedJavaModel],
    index_variable: str, bedrock_dir: Path, bedrock_ns: str,
) -> None:
    """Keep the model's slot transforms when a render controller switches geometry."""
    desc = attachable["minecraft:attachable"]["description"]
    animations: Dict[str, Any] = {}
    aliases: Dict[str, str] = {}
    animate: List[Dict[str, str]] = []
    slot_conditions = {
        "third_person": "v.main_hand && !c.is_first_person",
        "third_person_left": "v.off_hand && !c.is_first_person",
        "first_person": "v.main_hand && c.is_first_person",
        "first_person_left": "v.off_hand && c.is_first_person",
        "head": "v.head && !c.is_first_person",
    }
    for idx, state in enumerate(states):
        doc, mapping = build_display_animation(f"{states[0].short_name}_state_{idx}", state.display,
                                             context_scales=state.context_scales)
        if states[0].java_base_item == "minecraft:shield" and idx > 0:
            # Bedrock already moves the arm/item bones while blocking. Applying
            # Java's blocking TP pose as well double-transforms the shield.
            idle_doc, idle_map = build_display_animation("shield_idle", states[0].display,
                                                        context_scales=states[0].context_scales)
            for pose in ("third_person", "third_person_left"):
                doc["animations"][mapping[pose]]["bones"] = idle_doc["animations"][idle_map[pose]]["bones"]
        animations.update(doc["animations"])
        for pose, condition in slot_conditions.items():
            alias = f"state_{idx}_{pose}"
            aliases[alias] = mapping[pose]
            animate.append({alias: f"({condition}) && {index_variable} == {idx}.0"})
    aliases["first_person_head"] = "animation.j2b.disable"
    animate.append({"first_person_head": "v.head && c.is_first_person"})
    desc["animations"] = aliases
    desc["scripts"]["pre_animation"][:0] = [
        "v.main_hand = c.item_slot == 'main_hand';",
        "v.off_hand = c.item_slot == 'off_hand' || c.item_slot == 'offhand';",
        "v.head = c.item_slot == 'head';",
    ]
    desc["scripts"]["animate"] = animate
    path = bedrock_dir / "animations" / bedrock_ns / f"{states[0].short_name}_states.animation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"format_version": "1.8.0", "animations": animations}, indent=2), encoding="utf-8")


def _item_model_value(model: ParsedJavaModel) -> Optional[str]:
    for p in model.predicates:
        if p.property_name == "item_model" and p.match_value:
            return str(p.match_value)
    return None


def _find_bow_pull_variants(
    models: List[ParsedJavaModel], standby: ParsedJavaModel
) -> Tuple[Optional[ParsedJavaModel], Optional[ParsedJavaModel], Optional[ParsedJavaModel]]:
    standby_im = _item_model_value(standby)
    cmd = standby.custom_model_data_int

    def score(cand: ParsedJavaModel) -> int:
        s = 0
        if cmd is not None and cand.custom_model_data_int == cmd:
            s += 10
        sb_tokens = set(re.split(r"[^a-z0-9]+", standby.short_name.lower()))
        cand_tokens = set(re.split(r"[^a-z0-9]+", cand.short_name.lower()))
        s += len(sb_tokens.intersection(cand_tokens))
        return s

    if standby_im is not None:
        candidates = [
            m for m in models
            if m != standby and _item_model_value(m) == standby_im
        ]
    else:
        candidates = [
            m for m in models
            if m != standby and (m.java_base_item.endswith("bow") or m.java_base_item.endswith("crossbow"))
            and score(m) >= (11 if cmd is not None else 2)
        ]
    pull0 = next(
        (
            m for m in candidates
            if any(
                p.property_name in ("pulling", "using_item") and p.expected_bool is not False
                for p in m.predicates
            )
            and not any(p.property_name in ("pull", "use_duration") for p in m.predicates)
        ),
        None,
    )
    pull1 = next(
        (
            m for m in candidates
            if any(
                p.property_name in ("pull", "use_duration")
                and p.threshold is not None
                and 0.1 <= p.threshold < 0.8
                for p in m.predicates
            )
        ),
        None,
    )
    pull2 = next(
        (
            m for m in candidates
            if any(
                p.property_name in ("pull", "use_duration")
                and p.threshold is not None
                and p.threshold >= 0.8
                for p in m.predicates
            )
        ),
        None,
    )
    return pull0, pull1, pull2


def _find_crossbow_variants(
    models: List[ParsedJavaModel], standby: ParsedJavaModel
) -> Tuple[
    Optional[ParsedJavaModel],
    Optional[ParsedJavaModel],
    Optional[ParsedJavaModel],
    Optional[ParsedJavaModel],
    Optional[ParsedJavaModel],
]:
    standby_im = _item_model_value(standby)
    cmd = standby.custom_model_data_int

    def score(cand: ParsedJavaModel) -> int:
        s = 0
        if cmd is not None and cand.custom_model_data_int == cmd:
            s += 10
        sb_tokens = set(re.split(r"[^a-z0-9]+", standby.short_name.lower()))
        cand_tokens = set(re.split(r"[^a-z0-9]+", cand.short_name.lower()))
        s += len(sb_tokens.intersection(cand_tokens))
        return s

    if standby_im is not None:
        candidates = [
            m for m in models
            if m != standby and _item_model_value(m) == standby_im
        ]
    else:
        candidates = [
            m for m in models
            if m != standby and (m.java_base_item.endswith("crossbow") or m.java_base_item.endswith("bow"))
            and score(m) >= (11 if cmd is not None else 2)
        ]
    pull0 = next(
        (
            m for m in candidates
            if any(
                p.property_name in ("pulling", "using_item") and p.expected_bool is not False
                for p in m.predicates
            )
            and not any(p.property_name in ("pull", "use_duration") for p in m.predicates)
        ),
        None,
    )
    pull1 = next(
        (
            m for m in candidates
            if any(
                p.property_name in ("pull", "use_duration")
                and p.threshold is not None
                and 0.1 <= p.threshold < 0.8
                for p in m.predicates
            )
        ),
        None,
    )
    pull2 = next(
        (
            m for m in candidates
            if any(
                p.property_name in ("pull", "use_duration")
                and p.threshold is not None
                and p.threshold >= 0.8
                for p in m.predicates
            )
        ),
        None,
    )
    arrow = next(
        (
            m for m in candidates
            if (
                any(p.property_name == "charged" for p in m.predicates)
                and not any(p.property_name == "firework" for p in m.predicates)
            )
            or any(p.property_name == "charge_type" and str(p.match_value) == "arrow" for p in m.predicates)
        ),
        None,
    )
    rocket = next(
        (
            m for m in candidates
            if any(p.property_name == "firework" for p in m.predicates)
            or any(p.property_name == "charge_type" and str(p.match_value) == "rocket" for p in m.predicates)
        ),
        None,
    )
    return pull0, pull1, pull2, arrow, rocket


def convert_java_pack(
    input_path: Path,
    output_dir: Path,
    pack_name: Optional[str] = None,
    bedrock_ns: str = "j2b",
    bedrock_overlays: Optional[List[Union[str, Path]]] = None,
    filter_gui_font_glyphs: bool = True,
    icon_size: int = 128,
    report_path: Optional[Union[str, Path]] = None,
    java_pack_format: Optional[int] = None,
    fit_oversized_icons: bool = True,
) -> ConversionResult:
    """Convert a Java Resource Pack (directory or .zip) into a Bedrock .mcpack + Geyser mappings."""
    input_path = Path(input_path).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    temp_extract_dir: Optional[Path] = None
    if input_path.is_file() and input_path.suffix.lower() == ".zip":
        temp_extract_dir = output_dir / "_tmp_java_extract"
        if temp_extract_dir.exists():
            shutil.rmtree(temp_extract_dir)
        temp_extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(input_path, "r") as zf:
            zf.extractall(temp_extract_dir)
        # Handle single nested folder inside zip if pack.mcmeta is inside a subfolder
        if not (temp_extract_dir / "assets").is_dir():
            subdirs = [d for d in temp_extract_dir.iterdir() if d.is_dir()]
            if len(subdirs) == 1 and (subdirs[0] / "assets").is_dir():
                pack_root = subdirs[0]
            else:
                pack_root = temp_extract_dir
        else:
            pack_root = temp_extract_dir
    else:
        pack_root = input_path

    overlay_workspace: Optional[tempfile.TemporaryDirectory] = None
    try:
        meta = parse_pack_meta(pack_root, fallback_name=pack_name or input_path.stem)
        if pack_name:
            meta.name = pack_name

        # Java overlays replace assets in declaration order for the selected client format.
        selected_overlays: List[str] = []
        metadata_path = pack_root / "pack.mcmeta"
        if metadata_path.is_file():
            metadata = json.loads(metadata_path.read_text(encoding="utf-8-sig"))
            target_format = java_pack_format if java_pack_format is not None else meta.pack_format
            for entry in metadata.get("overlays", {}).get("entries", []):
                formats = entry.get("formats", target_format)
                if isinstance(formats, list):
                    low, high = formats[0], formats[-1]
                elif isinstance(formats, dict):
                    low, high = formats.get("min_inclusive", 0), formats.get("max_inclusive", target_format)
                else:
                    low = high = formats
                low = entry.get("min_format", low)
                high = entry.get("max_format", high)
                low = low[0] if isinstance(low, list) else low
                high = high[0] if isinstance(high, list) else high
                directory = str(entry.get("directory", ""))
                if directory and low <= target_format <= high:
                    source = (pack_root / directory).resolve()
                    source.relative_to(pack_root.resolve())
                    if source.is_dir():
                        selected_overlays.append(directory)
            if selected_overlays:
                overlay_workspace = tempfile.TemporaryDirectory(prefix="j2b_java_overlay_")
                effective_root = Path(overlay_workspace.name) / "pack"
                shutil.copytree(pack_root, effective_root)
                for directory in selected_overlays:
                    shutil.copytree(pack_root / directory, effective_root, dirs_exist_ok=True)
                pack_root = effective_root

        bedrock_dir = output_dir / f"{meta.name}_bedrock"
        if bedrock_dir.exists():
            shutil.rmtree(bedrock_dir)
        bedrock_dir.mkdir(parents=True, exist_ok=True)

        # Copy pack.png -> pack_icon.png if available
        pack_png = pack_root / "pack.png"
        if pack_png.is_file():
            shutil.copy2(pack_png, bedrock_dir / "pack_icon.png")

        item_parse_errors: List[Tuple[str, str]] = []
        models = parse_java_pack_items(pack_root, bedrock_ns=bedrock_ns, errors=item_parse_errors)
        warnings: List[str] = []
        report = ConversionReport(
            pack={
                "name": meta.name,
                "description": meta.description,
                "pack_format": meta.pack_format,
                "namespaces": meta.namespaces,
                "java_pack_format": java_pack_format if java_pack_format is not None else meta.pack_format,
                "java_overlays": selected_overlays,
            }
        )
        for rel_path, reason in item_parse_errors:
            warnings.append(f"Skipped malformed item JSON '{rel_path}': {reason}")
            report.add_asset(rel_path, "item", AssetStatus.SKIPPED, reasons=[reason])
        item_texture_atlas: Dict[str, Any] = {}
        flipbook_entries: List[Dict[str, Any]] = []
        count_3d = 0
        count_2d = 0

        # --- Pre-parse Custom Blocks so Phase 2 items can link block_placer ---
        block_parse_errors: List[Tuple[str, str]] = []
        custom_blocks = parse_java_pack_blocks(pack_root, bedrock_ns=bedrock_ns, errors=block_parse_errors)
        for rel_path, reason in block_parse_errors:
            warnings.append(f"Skipped malformed blockstate JSON '{rel_path}': {reason}")
            report.add_asset(rel_path, "block", AssetStatus.SKIPPED, reasons=[reason])
        block_lookup = {blk.short_name: blk for blk in custom_blocks}
        block_by_model = {blk.model_id.lstrip('_'): blk for blk in custom_blocks}

        for model in models:
            if model.java_base_item == "minecraft:trident" or model.java_base_item.endswith(":trident"):
                report.add_asset(
                    model.bedrock_identifier,
                    "item",
                    AssetStatus.SKIPPED,
                    reasons=["custom_trident_unsupported_preserved_vanilla"],
                )
                continue
            tex_rel_no_ext = f"textures/items/{bedrock_ns}/{model.short_name}"
            tex_dest = bedrock_dir / f"{tex_rel_no_ext}.png"
            tex_dest.parent.mkdir(parents=True, exist_ok=True)

            if model.is_3d:
                count_3d += 1
                approximations = list(model.unsupported_features)
                for ref in model.textures.values():
                    texture = resolve_texture_path(pack_root, ref)
                    if texture and texture.with_name(texture.name + ".mcmeta").is_file():
                        approximations.append("animated_3d_texture_static_frame")
                        break
                if approximations:
                    warnings.append(f"3D model '{model.model_id}' approximated: {', '.join(approximations)}.")
                atlas_img, tex_w, tex_h, uv_offsets = build_model_texture_atlas(pack_root, model)

                # Attachable texture path for 3D model entity rendering
                entity_tex_rel = f"textures/models/entity/{bedrock_ns}/{model.short_name}"
                entity_tex_dest = bedrock_dir / f"{entity_tex_rel}.png"
                entity_tex_dest.parent.mkdir(parents=True, exist_ok=True)

                if atlas_img is not None:
                    atlas_img.save(entity_tex_dest)
                else:
                    warnings.append(f"Missing texture for 3D model '{model.model_id}', generated placeholder.")
                    img = Image.new("RGBA", (16, 16), (255, 0, 255, 255))
                    img.save(entity_tex_dest)
                    tex_w, tex_h = 16, 16
                    uv_offsets = {}

                # Render isometric 2D icon for GUI/inventory slot
                iso_icon = render_model_isometric(pack_root, model, size=icon_size, fit_oversized=fit_oversized_icons)
                if iso_icon.info.get("j2b_gui_fitted"):
                    approximations.append("oversized_gui_fitted_to_inventory_slot")
                iso_icon.save(tex_dest)

                geo_doc = build_bedrock_geometry(
                    model, tex_width=tex_w, tex_height=tex_h, uv_offsets=uv_offsets
                )
                geo_path = bedrock_dir / "models" / "entity" / bedrock_ns / f"{model.short_name}.geo.json"
                geo_path.parent.mkdir(parents=True, exist_ok=True)
                geo_path.write_text(json.dumps(geo_doc, indent=2), encoding="utf-8")

                anim_doc, anim_map = build_display_animation(model.short_name, model.display,
                                                            context_scales=model.context_scales)
                anim_path = bedrock_dir / "animations" / bedrock_ns / f"{model.short_name}.animation.json"
                anim_path.parent.mkdir(parents=True, exist_ok=True)
                anim_path.write_text(json.dumps(anim_doc, indent=2), encoding="utf-8")

                attach_doc = build_bedrock_attachable(model, entity_tex_rel, anim_map)
                attach_path = bedrock_dir / "attachables" / bedrock_ns / f"{model.short_name}.json"
                attach_path.parent.mkdir(parents=True, exist_ok=True)
                attach_path.write_text(json.dumps(attach_doc, indent=2), encoding="utf-8")

                if atlas_img is not None:
                    report.add_asset(
                        model.bedrock_identifier,
                        "item",
                        AssetStatus.APPROXIMATED if approximations else AssetStatus.CONVERTED,
                        reasons=approximations,
                        outputs=[
                            str(attach_path.relative_to(bedrock_dir)),
                            str(geo_path.relative_to(bedrock_dir)),
                            str(anim_path.relative_to(bedrock_dir)),
                        ],
                    )
                else:
                    report.add_asset(
                        model.bedrock_identifier,
                        "item",
                        AssetStatus.APPROXIMATED,
                        reasons=["missing_texture_placeholder"],
                        outputs=[
                            str(attach_path.relative_to(bedrock_dir)),
                            str(geo_path.relative_to(bedrock_dir)),
                            str(anim_path.relative_to(bedrock_dir)),
                        ],
                    )
            else:
                count_2d += 1
                composed_img = compose_2d_layered_texture(pack_root, model)
                if composed_img is not None:
                    composed_img.save(tex_dest)
                else:
                    tex_src = _select_primary_texture(pack_root, model)
                    if tex_src and tex_src.is_file():
                        shutil.copy2(tex_src, tex_dest)
                    else:
                        warnings.append(f"Missing texture for model '{model.model_id}', generated placeholder.")
                        img = Image.new("RGBA", (16, 16), (255, 0, 255, 255))
                        img.save(tex_dest)

                if composed_img is not None or (tex_src and tex_src.is_file()):
                    report.add_asset(
                        model.bedrock_identifier,
                        "item",
                        AssetStatus.CONVERTED,
                        outputs=[str(tex_dest.relative_to(bedrock_dir))],
                    )
                else:
                    report.add_asset(
                        model.bedrock_identifier,
                        "item",
                        AssetStatus.APPROXIMATED,
                        reasons=["missing_texture_placeholder"],
                        outputs=[str(tex_dest.relative_to(bedrock_dir))],
                    )

                # Check if this 2D item is a custom armor piece / equipment
                armor_slot = detect_armor_slot(model)
                if armor_slot:
                    wear_tex_src = resolve_armor_wear_texture(pack_root, model, armor_slot)
                    if wear_tex_src and wear_tex_src.is_file():
                        armor_tex_rel = f"textures/models/armor/{bedrock_ns}_{model.short_name}"
                        armor_tex_dest = bedrock_dir / f"{armor_tex_rel}.png"
                        armor_tex_dest.parent.mkdir(parents=True, exist_ok=True)
                        process_bedrock_armor_texture(wear_tex_src, armor_tex_dest, model)

                        armor_attach_doc = build_bedrock_armor_attachable(
                            model, armor_slot, armor_tex_rel
                        )
                        attach_path = bedrock_dir / "attachables" / bedrock_ns / f"{model.short_name}.json"
                        attach_path.parent.mkdir(parents=True, exist_ok=True)
                        attach_path.write_text(
                            json.dumps(armor_attach_doc, indent=2), encoding="utf-8"
                        )
                        report.add_asset(
                            f"{model.bedrock_identifier}:{armor_slot}",
                            "armor",
                            AssetStatus.CONVERTED,
                            outputs=[str(attach_path.relative_to(bedrock_dir))],
                        )
                elif is_model_headwear(model) and "head" in model.display and composed_img is not None:
                    head_model = replace(model, is_3d=True,
                        textures={"layer0": f"{bedrock_ns}:{model.short_name}"},
                        elements=build_generated_item_elements(composed_img))
                    geometry = build_bedrock_geometry(head_model, composed_img.width, composed_img.height)
                    geo_path = bedrock_dir / "models" / "entity" / bedrock_ns / f"{model.short_name}.geo.json"
                    geo_path.parent.mkdir(parents=True, exist_ok=True)
                    geo_path.write_text(json.dumps(geometry, indent=2), encoding="utf-8")
                    animation, mapping = build_display_animation(model.short_name, model.display,
                                                                 context_scales=model.context_scales)
                    depth_offset = generated_headwear_depth_offset(model.display)
                    animation["animations"][mapping["head"]]["bones"]["root_item"]["position"][2] += depth_offset
                    if depth_offset:
                        warnings.append(f"Head accessory '{model.model_id}': Z clearance correction {depth_offset} model units for Bedrock outer skin layer.")
                    anim_path = bedrock_dir / "animations" / bedrock_ns / f"{model.short_name}.animation.json"
                    anim_path.parent.mkdir(parents=True, exist_ok=True)
                    anim_path.write_text(json.dumps(animation, indent=2), encoding="utf-8")
                    attachable = build_bedrock_attachable(head_model, tex_rel_no_ext, mapping)
                    attach_path = bedrock_dir / "attachables" / bedrock_ns / f"{model.short_name}.json"
                    attach_path.parent.mkdir(parents=True, exist_ok=True)
                    attach_path.write_text(json.dumps(attachable, indent=2), encoding="utf-8")
                    model.components.setdefault("minecraft:equippable", {"slot": "head"})

            icon_key = f"j2b_{model.short_name}"
            if not model.is_3d:
                _upscale_icon(tex_dest, icon_size)
                tex_src = _select_primary_texture(pack_root, model)
                if tex_src and tex_src.is_file():
                    mcmeta_p = tex_src.with_name(f"{tex_src.name}.mcmeta")
                    if mcmeta_p.is_file():
                        fb_params = parse_mcmeta_animation(mcmeta_p)
                        if fb_params:
                            flipbook_entries.append(
                                build_flipbook_entry(tex_rel_no_ext, icon_key, fb_params)
                            )
            item_texture_atlas[icon_key] = {
                "textures": tex_rel_no_ext,
            }

            # NOTE: Do NOT emit RP items/*.json for Geyser packs.
            # Geyser registers custom items over the network; stale RP item defs
            # (format 1.20.20) can prevent attachables from binding on modern Bedrock.
            # Icons come from textures/item_texture.json + bedrock_options.icon.

        # --- Generate Specialized Attachables for Bows, Crossbows & Shields ---
        wrote_bow_attachable = False
        wrote_crossbow_attachable = False
        for model in models:
            is_bow = model.java_base_item == "minecraft:bow" or model.java_base_item.endswith(":bow")
            is_crossbow = model.java_base_item == "minecraft:crossbow" or model.java_base_item.endswith(":crossbow")
            is_standby = not any(
                p.property_name in (
                    "pulling", "pull", "charged", "firework", "throwing",
                    "using_item", "blocking", "use_duration", "charge_type",
                )
                for p in model.predicates
            )

            if model.java_base_item == "minecraft:shield" and model.is_3d and is_standby:
                model_im = _item_model_value(model)
                blocking = next((candidate for candidate in models
                    if candidate != model
                    and candidate.java_base_item == model.java_base_item
                    and (
                        _item_model_value(candidate) == model_im
                        if model_im is not None
                        else candidate.custom_model_data_int == model.custom_model_data_int
                    )
                    and candidate.is_3d
                    and any(p.property_name in ("blocking", "using_item") and p.expected_bool is True
                            for p in candidate.predicates)), model)
                shield_doc = build_bedrock_shield_attachable(model,
                    f"textures/models/entity/{bedrock_ns}/{model.short_name}",
                    f"textures/models/entity/{bedrock_ns}/{blocking.short_name}",
                    f"geometry.j2b.{blocking.short_name}")
                _apply_3d_state_poses(shield_doc, [model, blocking], "variable.shield_idx", bedrock_dir, bedrock_ns)
                shield_path = bedrock_dir / "attachables" / bedrock_ns / f"{model.short_name}.json"
                shield_path.write_text(json.dumps(shield_doc, indent=2), encoding="utf-8")
                controller_path = bedrock_dir / "render_controllers" / "j2b_shield.render_controllers.json"
                controller_path.parent.mkdir(parents=True, exist_ok=True)
                controller_path.write_text(json.dumps(build_j2b_shield_render_controller(), indent=2), encoding="utf-8")
            elif is_bow and is_standby:
                pull0, pull1, pull2 = _find_bow_pull_variants(models, model)
                def state_texture(state: ParsedJavaModel) -> str:
                    category = "models/entity" if state.is_3d else "items"
                    return f"textures/{category}/{bedrock_ns}/{state.short_name}"

                sb_tex = state_texture(model)
                p0_tex = state_texture(pull0) if pull0 else sb_tex
                p1_tex = state_texture(pull1) if pull1 else sb_tex
                p2_tex = state_texture(pull2) if pull2 else sb_tex
                sb_geo = f"geometry.j2b.{model.short_name}" if model.is_3d else None
                p0_geo = f"geometry.j2b.{pull0.short_name}" if (pull0 and pull0.is_3d) else None
                p1_geo = f"geometry.j2b.{pull1.short_name}" if (pull1 and pull1.is_3d) else None
                p2_geo = f"geometry.j2b.{pull2.short_name}" if (pull2 and pull2.is_3d) else None

                bow_attach_doc = build_bedrock_bow_attachable(
                    model,
                    sb_tex,
                    p0_tex,
                    p1_tex,
                    p2_tex,
                    standby_geo=sb_geo,
                    pull0_geo=p0_geo,
                    pull1_geo=p1_geo,
                    pull2_geo=p2_geo,
                )
                if model.is_3d:
                    _apply_3d_state_poses(bow_attach_doc,
                        [model, pull0 or model, pull1 or model, pull2 or model],
                        "variable.bow_tex_idx", bedrock_dir, bedrock_ns)
                    desc = bow_attach_doc["minecraft:attachable"]["description"]
                    desc["animations"]["draw"] = "animation.j2b.bow.custom_draw"
                    desc["scripts"]["animate"].append({"draw": "v.main_hand && c.is_first_person && v.is_drawing"})
                bow_animation_path = bedrock_dir / "animations" / "j2b_bow.animation.json"
                bow_animation_path.parent.mkdir(parents=True, exist_ok=True)
                bow_animation_path.write_text(json.dumps(build_bow_wield_animations(), indent=2), encoding="utf-8")
                attach_path = bedrock_dir / "attachables" / bedrock_ns / f"{model.short_name}.json"
                attach_path.parent.mkdir(parents=True, exist_ok=True)
                attach_path.write_text(json.dumps(bow_attach_doc, indent=2), encoding="utf-8")
                wrote_bow_attachable = True
                report.add_asset(
                    f"{model.bedrock_identifier}:bow",
                    "attachable",
                    AssetStatus.CONVERTED,
                    outputs=[str(attach_path.relative_to(bedrock_dir))],
                )
            elif is_crossbow and is_standby:
                pull0, pull1, pull2, arrow, rocket = _find_crossbow_variants(models, model)
                if not (pull0 or pull1 or pull2 or arrow or rocket) and model.is_3d:
                    # Standalone 3D weapon without pull states (e.g. QualityArmory gun) - preserve its 3D attachable
                    continue
                sb_tex = (
                    f"textures/models/entity/{bedrock_ns}/{model.short_name}"
                    if model.is_3d
                    else f"textures/items/{bedrock_ns}/{model.short_name}"
                )
                p0_tex = (
                    (f"textures/models/entity/{bedrock_ns}/{pull0.short_name}" if pull0.is_3d else f"textures/items/{bedrock_ns}/{pull0.short_name}")
                    if pull0
                    else sb_tex
                )
                p1_tex = (
                    (f"textures/models/entity/{bedrock_ns}/{pull1.short_name}" if pull1.is_3d else f"textures/items/{bedrock_ns}/{pull1.short_name}")
                    if pull1
                    else sb_tex
                )
                p2_tex = (
                    (f"textures/models/entity/{bedrock_ns}/{pull2.short_name}" if pull2.is_3d else f"textures/items/{bedrock_ns}/{pull2.short_name}")
                    if pull2
                    else sb_tex
                )
                arr_tex = (
                    (f"textures/models/entity/{bedrock_ns}/{arrow.short_name}" if arrow.is_3d else f"textures/items/{bedrock_ns}/{arrow.short_name}")
                    if arrow
                    else sb_tex
                )
                rkt_tex = (
                    (f"textures/models/entity/{bedrock_ns}/{rocket.short_name}" if rocket.is_3d else f"textures/items/{bedrock_ns}/{rocket.short_name}")
                    if rocket
                    else sb_tex
                )
                sb_geo = f"geometry.j2b.{model.short_name}" if model.is_3d else None
                p0_geo = f"geometry.j2b.{pull0.short_name}" if (pull0 and pull0.is_3d) else sb_geo
                p1_geo = f"geometry.j2b.{pull1.short_name}" if (pull1 and pull1.is_3d) else sb_geo
                p2_geo = f"geometry.j2b.{pull2.short_name}" if (pull2 and pull2.is_3d) else sb_geo
                arr_geo = f"geometry.j2b.{arrow.short_name}" if (arrow and arrow.is_3d) else sb_geo
                rkt_geo = f"geometry.j2b.{rocket.short_name}" if (rocket and rocket.is_3d) else sb_geo

                cb_attach_doc = build_bedrock_crossbow_attachable(
                    model,
                    sb_tex,
                    p0_tex,
                    p1_tex,
                    p2_tex,
                    arrow_tex_rel=arr_tex,
                    rocket_tex_rel=rkt_tex,
                    standby_geo=sb_geo,
                    pull0_geo=p0_geo,
                    pull1_geo=p1_geo,
                    pull2_geo=p2_geo,
                    arrow_geo=arr_geo,
                    rocket_geo=rkt_geo,
                )
                if model.is_3d:
                    _apply_3d_state_poses(cb_attach_doc,
                        [model, pull0 or model, pull1 or model, pull2 or model, arrow or model, rocket or model],
                        "variable.crossbow_tex_idx", bedrock_dir, bedrock_ns)
                attach_path = bedrock_dir / "attachables" / bedrock_ns / f"{model.short_name}.json"
                attach_path.parent.mkdir(parents=True, exist_ok=True)
                attach_path.write_text(json.dumps(cb_attach_doc, indent=2), encoding="utf-8")
                wrote_crossbow_attachable = True
                report.add_asset(
                    f"{model.bedrock_identifier}:crossbow",
                    "attachable",
                    AssetStatus.CONVERTED,
                    outputs=[str(attach_path.relative_to(bedrock_dir))],
                )

        # Shared RCs that index pull frames via charge_amount (Geyser custom items
        # do not reliably advance query.get_animation_frame used by vanilla RCs).
        if wrote_bow_attachable:
            bow_rc_path = bedrock_dir / "render_controllers" / "j2b_bow.render_controllers.json"
            bow_rc_path.parent.mkdir(parents=True, exist_ok=True)
            bow_rc_path.write_text(
                json.dumps(build_j2b_bow_render_controller(), indent=2), encoding="utf-8"
            )
        if wrote_crossbow_attachable:
            cb_rc_path = bedrock_dir / "render_controllers" / "j2b_crossbow.render_controllers.json"
            cb_rc_path.parent.mkdir(parents=True, exist_ok=True)
            cb_rc_path.write_text(
                json.dumps(build_j2b_crossbow_render_controller(), indent=2), encoding="utf-8"
            )
        if wrote_bow_attachable or any(m.java_base_item == "minecraft:shield" for m in models):
            player_path = bedrock_dir / "animation_controllers" / "j2b_player.animation_controllers.json"
            player_path.parent.mkdir(parents=True, exist_ok=True)
            player_path.write_text(json.dumps(build_player_item_controller(models), indent=2), encoding="utf-8")
            shield_motion_path = bedrock_dir / "animations" / "j2b_player_shield.animation.json"
            shield_motion_path.write_text(json.dumps(build_player_shield_block_animation(models), indent=2), encoding="utf-8")
            warnings.append(
                "Custom bow/shield arm poses override controller.animation.player.root using "
                "the bundled Mojang reference. Other packs replacing this controller need merging; "
                "verify against the target Bedrock client version."
            )

        # --- Phase 3A: Custom Blocks ---
        terrain_texture_atlas: Dict[str, Any] = {}
        for blk in custom_blocks:
            blk_tex_rel = f"textures/blocks/{bedrock_ns}/{blk.short_name}"
            blk_tex_dest = bedrock_dir / f"{blk_tex_rel}.png"
            blk_tex_dest.parent.mkdir(parents=True, exist_ok=True)

            # Check if block uses an animated texture with .mcmeta
            blk_mcmeta_p: Optional[Path] = None
            primary_blk_tex: Optional[Path] = None
            if blk.is_unit_cube and blk.textures:
                first_ref = next(iter(blk.textures.values()))
                cand_p = resolve_texture_path(pack_root, first_ref, allow_vanilla_fallback=False)
                if cand_p and cand_p.is_file():
                    cand_meta = cand_p.with_name(f"{cand_p.name}.mcmeta")
                    if cand_meta.is_file():
                        blk_mcmeta_p = cand_meta
                        primary_blk_tex = cand_p

            temp_blk_model = ParsedJavaModel(
                model_id=blk.model_id,
                java_base_item=blk.base_block,
                bedrock_identifier=blk.bedrock_identifier,
                short_name=blk.short_name,
                is_3d=not blk.is_unit_cube,
                textures=blk.textures,
                elements=blk.elements,
            )
            if blk_mcmeta_p and primary_blk_tex:
                shutil.copy2(primary_blk_tex, blk_tex_dest)
                atlas_img = None
                tex_w, tex_h = 16, 16
                uv_offsets = {}
                fb_params = parse_mcmeta_animation(blk_mcmeta_p)
                if fb_params:
                    terrain_key = f"j2b_block_{blk.short_name}"
                    flipbook_entries.append(
                        build_flipbook_entry(blk_tex_rel, terrain_key, fb_params)
                    )
            else:
                atlas_img, tex_w, tex_h, uv_offsets = build_model_texture_atlas(
                    pack_root, temp_blk_model
                )
            if atlas_img is not None:
                atlas_img.save(blk_tex_dest)
            else:
                img = Image.new("RGBA", (16, 16), (255, 0, 255, 255))
                img.save(blk_tex_dest)
                tex_w, tex_h = 16, 16
                uv_offsets = {}

            terrain_key = f"j2b_block_{blk.short_name}"
            terrain_texture_atlas[terrain_key] = {
                "textures": blk_tex_rel,
            }
            report.add_asset(
                blk.bedrock_identifier,
                "block",
                AssetStatus.CONVERTED,
                outputs=[str(blk_tex_dest.relative_to(bedrock_dir))],
            )

            if not blk.is_unit_cube:
                blk_geo = build_bedrock_block_geometry(
                    blk, tex_width=tex_w, tex_height=tex_h, uv_offsets=uv_offsets
                )
                blk_geo_path = (
                    bedrock_dir
                    / "models"
                    / "blocks"
                    / bedrock_ns
                    / f"{blk.short_name}.geo.json"
                )
                blk_geo_path.parent.mkdir(parents=True, exist_ok=True)
                blk_geo_path.write_text(
                    json.dumps(blk_geo, indent=2), encoding="utf-8"
                )

        if custom_blocks:
            blocks_json_doc = build_bedrock_blocks_json(custom_blocks)
            (bedrock_dir / "blocks.json").write_text(
                json.dumps(blocks_json_doc, indent=2), encoding="utf-8"
            )
            terrain_tex_doc = {
                "resource_pack_name": meta.name,
                "texture_name": "atlas.terrain",
                "padding": 8,
                "num_mip_levels": 4,
                "texture_data": terrain_texture_atlas,
            }
            terrain_tex_path = bedrock_dir / "textures" / "terrain_texture.json"
            terrain_tex_path.parent.mkdir(parents=True, exist_ok=True)
            terrain_tex_path.write_text(
                json.dumps(terrain_tex_doc, indent=2), encoding="utf-8"
            )

        # --- Phase 3B: Display Furniture ---
        furniture_parse_errors: List[Tuple[str, str]] = []
        furniture_list = parse_java_pack_furniture(pack_root, bedrock_ns=bedrock_ns, errors=furniture_parse_errors)
        for rel_path, reason in furniture_parse_errors:
            warnings.append(f"Skipped malformed furniture JSON '{rel_path}': {reason}")
            report.add_asset(rel_path, "furniture", AssetStatus.SKIPPED, reasons=[reason])
        for furn in furniture_list:
            furn_tex_rel = f"textures/entity/furniture/{bedrock_ns}/{furn.short_name}"
            furn_tex_dest = bedrock_dir / f"{furn_tex_rel}.png"
            furn_tex_dest.parent.mkdir(parents=True, exist_ok=True)

            temp_furn_model = ParsedJavaModel(
                model_id=furn.model_id,
                java_base_item=furn.java_base_item,
                bedrock_identifier=furn.bedrock_entity_id,
                short_name=furn.short_name,
                is_3d=True,
                textures=furn.textures,
                elements=furn.elements,
            )
            atlas_img, tex_w, tex_h, uv_offsets = build_model_texture_atlas(
                pack_root, temp_furn_model
            )
            if atlas_img is not None:
                atlas_img.save(furn_tex_dest)
            else:
                img = Image.new("RGBA", (16, 16), (255, 0, 255, 255))
                img.save(furn_tex_dest)
                tex_w, tex_h = 16, 16
                uv_offsets = {}

            furn_geo = build_bedrock_furniture_geometry(
                furn, tex_width=tex_w, tex_height=tex_h, uv_offsets=uv_offsets
            )
            furn_geo_path = (
                bedrock_dir
                / "models"
                / "entity"
                / "furniture"
                / f"{furn.short_name}.geo.json"
            )
            furn_geo_path.parent.mkdir(parents=True, exist_ok=True)
            furn_geo_path.write_text(json.dumps(furn_geo, indent=2), encoding="utf-8")

            furn_entity_doc = build_bedrock_furniture_entity(furn, furn_tex_rel)
            furn_ent_path = (
                bedrock_dir
                / "entity"
                / "furniture"
                / f"{furn.short_name}.entity.json"
            )
            furn_ent_path.parent.mkdir(parents=True, exist_ok=True)
            furn_ent_path.write_text(
                json.dumps(furn_entity_doc, indent=2), encoding="utf-8"
            )
            report.add_asset(
                furn.bedrock_entity_id,
                "furniture",
                AssetStatus.CONVERTED,
                outputs=[str(furn_geo_path.relative_to(bedrock_dir))],
            )

        # --- Phase 4: Custom Mobs (.bbmodel) ---
        mob_list = parse_java_pack_bbmodels(pack_root, bedrock_ns=bedrock_ns)
        for mob in mob_list:
            mob_tex_rel = f"textures/entity/mobs/{bedrock_ns}/{mob.mob_name}"
            mob_tex_dest = bedrock_dir / f"{mob_tex_rel}.png"
            mob_tex_dest.parent.mkdir(parents=True, exist_ok=True)
            if mob.texture_image is not None:
                mob.texture_image.save(mob_tex_dest)
            else:
                img = Image.new("RGBA", (mob.tex_width, mob.tex_height), (255, 0, 255, 255))
                img.save(mob_tex_dest)

            mob_geo = build_bedrock_mob_geometry(mob)
            mob_geo_path = (
                bedrock_dir
                / "models"
                / "entity"
                / "mobs"
                / f"{mob.mob_name}.geo.json"
            )
            mob_geo_path.parent.mkdir(parents=True, exist_ok=True)
            mob_geo_path.write_text(json.dumps(mob_geo, indent=2), encoding="utf-8")
            report.add_asset(
                mob.bedrock_entity_id,
                "mob",
                AssetStatus.CONVERTED,
                outputs=[str(mob_geo_path.relative_to(bedrock_dir))],
            )

            mob_anim = build_bedrock_mob_animations(mob)
            mob_anim_path = (
                bedrock_dir
                / "animations"
                / "mobs"
                / f"{mob.mob_name}.animation.json"
            )
            mob_anim_path.parent.mkdir(parents=True, exist_ok=True)
            mob_anim_path.write_text(json.dumps(mob_anim, indent=2), encoding="utf-8")

            mob_ctrl = build_bedrock_mob_animation_controller(mob)
            mob_ctrl_path = (
                bedrock_dir
                / "animation_controllers"
                / "mobs"
                / f"{mob.mob_name}.animation_controllers.json"
            )
            mob_ctrl_path.parent.mkdir(parents=True, exist_ok=True)
            mob_ctrl_path.write_text(json.dumps(mob_ctrl, indent=2), encoding="utf-8")

            mob_ent = build_bedrock_mob_entity(mob, mob_tex_rel)
            mob_ent_path = (
                bedrock_dir
                / "entity"
                / "mobs"
                / f"{mob.mob_name}.entity.json"
            )
            mob_ent_path.parent.mkdir(parents=True, exist_ok=True)
            mob_ent_path.write_text(json.dumps(mob_ent, indent=2), encoding="utf-8")

        if furniture_list or mob_list:
            rc_path = (
                bedrock_dir
                / "render_controllers"
                / "furniture.render_controllers.json"
            )
            rc_path.parent.mkdir(parents=True, exist_ok=True)
            rc_path.write_text(
                json.dumps(build_furniture_render_controller(), indent=2),
                encoding="utf-8",
            )

        # --- Custom Sounds (sounds/sound_definitions.json) ---
        total_sounds, sound_warnings = convert_java_pack_sounds(
            pack_root, bedrock_dir, bedrock_ns=bedrock_ns
        )
        warnings.extend(sound_warnings)

        # --- Custom Font Bitmap Glyphs (font/glyph_XX.png) ---
        total_font_glyphs = convert_java_bitmap_fonts(
            pack_root, bedrock_dir, filter_gui_backgrounds=filter_gui_font_glyphs
        )

        # Write models/entity/player_armor.json to provide standard vanilla armor geometries for custom attachables
        player_armor_geo_path = bedrock_dir / "models" / "entity" / "player_armor.json"
        player_armor_geo_path.parent.mkdir(parents=True, exist_ok=True)
        player_armor_geo_path.write_text(
            json.dumps(STANDARD_PLAYER_ARMOR_GEO_DOC, indent=2), encoding="utf-8"
        )

        # Write manifest.json
        # Bump patch version from content fingerprint so Bedrock clients re-download.
        content_fp = hashlib.md5(
            f"{meta.name}|{len(models)}|{count_3d}|{int(time.time()) // 60}".encode()
        ).hexdigest()
        pack_version = [1, int(content_fp[:2], 16) % 100, int(content_fp[2:4], 16) % 100]
        manifest_doc = build_bedrock_manifest(meta.name, meta.description, version=pack_version)
        (bedrock_dir / "manifest.json").write_text(
            json.dumps(manifest_doc, indent=2), encoding="utf-8"
        )

        # Write textures/item_texture.json
        item_tex_doc = {
            "resource_pack_name": meta.name,
            "texture_name": "atlas.items",
            "texture_data": item_texture_atlas,
        }
        item_tex_path = bedrock_dir / "textures" / "item_texture.json"
        item_tex_path.parent.mkdir(parents=True, exist_ok=True)
        item_tex_path.write_text(json.dumps(item_tex_doc, indent=2), encoding="utf-8")

        # Write textures/flipbook_textures.json if animated textures exist
        if flipbook_entries:
            fb_path = bedrock_dir / "textures" / "flipbook_textures.json"
            fb_path.parent.mkdir(parents=True, exist_ok=True)
            fb_path.write_text(json.dumps(flipbook_entries, indent=2), encoding="utf-8")

        # --- Merge User Bedrock Overlays (Custom UI, Texts, Title Logo, Splash, etc.) ---
        if bedrock_overlays:
            for overlay_path in bedrock_overlays:
                overlay_warns = merge_bedrock_overlay(overlay_path, bedrock_dir)
                warnings.extend(overlay_warns)

        # Write Geyser Custom Mappings (v2, v1 backup, blocks, furniture_registry, mob_registry)
        mappings_dir = output_dir / "custom_mappings"
        mappings_dir.mkdir(parents=True, exist_ok=True)

        # Geyser loads EVERY *.json in custom_mappings. A leftover items_v1.json
        # registers the same CMD predicates under geyser_custom:* and conflicts with
        # items_v2.json (j2b:*), so Bedrock never binds our 3D attachables.
        stale_v1 = mappings_dir / "items_v1.json"
        if stale_v1.exists():
            stale_v1.unlink()

        mappings_v2 = build_geyser_item_mappings_v2(models)
        mappings_v2_path = mappings_dir / "items_v2.json"
        mappings_v2_path.write_text(json.dumps(mappings_v2, indent=2), encoding="utf-8")

        mappings_v1 = build_geyser_item_mappings_v1(models)
        mappings_v1_path = mappings_dir / "items_v1_legacy.json.bak"
        mappings_v1_path.write_text(json.dumps(mappings_v1, indent=2), encoding="utf-8")

        block_mappings_path: Optional[Path] = None
        if custom_blocks:
            block_mappings_doc = build_geyser_block_mappings_v1(custom_blocks)
            block_mappings_path = mappings_dir / "blocks.json"
            block_mappings_path.write_text(
                json.dumps(block_mappings_doc, indent=2), encoding="utf-8"
            )
        elif (mappings_dir / "blocks.json").exists():
            (mappings_dir / "blocks.json").unlink()

        furniture_registry_path: Optional[Path] = None
        if furniture_list:
            furn_reg_doc = build_furniture_registry(furniture_list)
            furniture_registry_path = mappings_dir / "furniture_registry.json"
            furniture_registry_path.write_text(
                json.dumps(furn_reg_doc, indent=2), encoding="utf-8"
            )
        elif (mappings_dir / "furniture_registry.json").exists():
            (mappings_dir / "furniture_registry.json").unlink()

        mob_registry_path: Optional[Path] = None
        if mob_list:
            mob_reg_doc = build_mob_registry(mob_list)
            mob_registry_path = mappings_dir / "mob_registry.json"
            mob_registry_path.write_text(
                json.dumps(mob_reg_doc, indent=2), encoding="utf-8"
            )
        elif (mappings_dir / "mob_registry.json").exists():
            (mappings_dir / "mob_registry.json").unlink()

        stale_trident_reg = mappings_dir / "trident_registry.json"
        if stale_trident_reg.exists():
            stale_trident_reg.unlink()

        # Package .mcpack
        mcpack_path = output_dir / f"{meta.name}.mcpack"
        with zipfile.ZipFile(mcpack_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(bedrock_dir.rglob("*")):
                if file_path.is_file():
                    arcname = file_path.relative_to(bedrock_dir).as_posix()
                    zf.write(file_path, arcname)

        report.totals = {
            "total_items": count_3d + count_2d,
            "items_3d": count_3d,
            "items_2d": count_2d,
            "total_blocks": len(custom_blocks),
            "total_furniture": len(furniture_list),
            "total_mobs": len(mob_list),
            "total_font_glyphs": total_font_glyphs,
            "total_sounds": total_sounds,
        }
        report.warnings = list(warnings)
        if report_path:
            report.write_json(Path(report_path))

        return ConversionResult(
            pack_meta=meta,
            bedrock_pack_dir=bedrock_dir,
            mcpack_path=mcpack_path,
            mappings_v2_path=mappings_v2_path,
            mappings_v1_path=mappings_v1_path,
            total_items=len(models),
            items_3d=count_3d,
            items_2d=count_2d,
            total_blocks=len(custom_blocks),
            total_furniture=len(furniture_list),
            total_mobs=len(mob_list),
            total_font_glyphs=total_font_glyphs,
            total_sounds=total_sounds,
            block_mappings_path=block_mappings_path,
            furniture_registry_path=furniture_registry_path,
            mob_registry_path=mob_registry_path,
            warnings=warnings,
            report=report,
        )
    finally:
        if overlay_workspace is not None:
            overlay_workspace.cleanup()
        if temp_extract_dir and temp_extract_dir.exists():
            shutil.rmtree(temp_extract_dir, ignore_errors=True)
