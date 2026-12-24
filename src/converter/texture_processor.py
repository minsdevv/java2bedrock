"""Texture Atlas Stitcher, Multi-Layer 2D Compositor & Tintindex Processor."""

import math
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw

from ..parser.item_parser import ParsedJavaModel, resolve_texture_path
from .math_utils import face_texture_key, java_face_uv_rect, rescaled_element_bounds
from .armor_builder import KNOWN_ARMOR_HEX_COLORS, detect_armor_slot


def int_color_to_rgb(color_val: Any) -> Tuple[int, int, int]:
    """Convert an integer RGB value (e.g. 0xFF5500) or [r, g, b] list into (R, G, B) 0..255."""
    if isinstance(color_val, int):
        r = (color_val >> 16) & 0xFF
        g = (color_val >> 8) & 0xFF
        b = color_val & 0xFF
        return r, g, b
    if isinstance(color_val, (list, tuple)) and len(color_val) >= 3:
        vals = [float(x) for x in color_val[:3]]
        if all(0.0 <= x <= 1.0 for x in vals) and any(isinstance(x, float) for x in color_val[:3]):
            return int(vals[0] * 255), int(vals[1] * 255), int(vals[2] * 255)
        return int(vals[0]), int(vals[1]), int(vals[2])
    return 255, 255, 255


def apply_rgb_tint(img: Image.Image, rgb: Tuple[int, int, int]) -> Image.Image:
    """Multiply an RGBA image by an (R, G, B) tint color while preserving alpha."""
    rgba = img.convert("RGBA")
    if rgb == (255, 255, 255):
        return rgba
    tint_layer = Image.new("RGBA", rgba.size, (rgb[0], rgb[1], rgb[2], 255))
    multiplied = ImageChops.multiply(rgba, tint_layer)
    # Preserve original alpha channel exactly
    r, g, b, _ = multiplied.split()
    _, _, _, a = rgba.split()
    return Image.merge("RGBA", (r, g, b, a))


def tint_armor_icon(img: Image.Image, rgb: Tuple[int, int, int]) -> Image.Image:
    """Tint a grayscale/iron armor icon into a custom material color (e.g. ruby, bronze)."""
    rgba = img.convert("RGBA")
    r_tint, g_tint, b_tint = rgb
    out_pixels = []
    for p in rgba.getdata():
        if p[3] > 0:
            gray = int(p[0] * 0.299 + p[1] * 0.587 + p[2] * 0.114)
            nr = min(255, int((gray / 255.0) * r_tint * 1.15))
            ng = min(255, int((gray / 255.0) * g_tint * 1.15))
            nb = min(255, int((gray / 255.0) * b_tint * 1.15))
            out_pixels.append((nr, ng, nb, p[3]))
        else:
            out_pixels.append((0, 0, 0, 0))
    out = Image.new("RGBA", rgba.size)
    out.putdata(out_pixels)
    return out


def extract_tint_rgb_for_index(tints: List[Dict[str, Any]], index: int) -> Optional[Tuple[int, int, int]]:
    """Extract RGB tint from Minecraft 26.3 tint definition for a given layer/tintindex."""
    if index < 0 or index >= len(tints):
        return None
    tint_entry = tints[index]
    if not isinstance(tint_entry, dict):
        return None
    if "value" in tint_entry:
        return int_color_to_rgb(tint_entry["value"])
    if "default" in tint_entry:
        return int_color_to_rgb(tint_entry["default"])
    # Default fallback colors for grass/foliage/potion if unspecified
    t_type = str(tint_entry.get("type", ""))
    if "grass" in t_type or "foliage" in t_type:
        return (121, 192, 90)
    return None


def compose_2d_layered_texture(
    pack_root: Path,
    model: ParsedJavaModel,
) -> Optional[Image.Image]:
    """Composite layer0, layer1, layer2... for 2D models with optional 26.3 tinting and armor coloring."""
    armor_slot = detect_armor_slot(model)
    armor_tint_rgb = None
    if armor_slot:
        for name, rgb in KNOWN_ARMOR_HEX_COLORS.items():
            if name in model.short_name:
                armor_tint_rgb = rgb
                break

    layer_keys = sorted(
        [k for k in model.textures.keys() if k.startswith("layer") and k[5:].isdigit()],
        key=lambda x: int(x[5:]),
    )
    if not layer_keys:
        # Fallback to any available texture
        for val in model.textures.values():
            if "empty" in val:
                continue
            p = resolve_texture_path(pack_root, val, allow_vanilla_fallback=True)
            if p and p.is_file():
                with Image.open(p) as im:
                    base = im.convert("RGBA")
                if armor_tint_rgb:
                    base = tint_armor_icon(base, armor_tint_rgb)
                else:
                    tint_rgb = extract_tint_rgb_for_index(model.tints, 0)
                    if tint_rgb:
                        base = apply_rgb_tint(base, tint_rgb)
                return base
        return None

    composite: Optional[Image.Image] = None
    for lk in layer_keys:
        idx = int(lk[5:])
        tex_ref = model.textures[lk]
        if tex_ref.endswith("/empty") or tex_ref.endswith(":empty") or "empty.png" in tex_ref:
            continue
        p = resolve_texture_path(pack_root, tex_ref, allow_vanilla_fallback=True)
        if not p or not p.is_file():
            continue
        with Image.open(p) as im:
            layer_img = im.convert("RGBA")

        # Skip layers that are 100% transparent
        if layer_img.split()[3].getextrema()[1] == 0:
            continue

        if armor_tint_rgb and any(part in tex_ref for part in ("iron_helmet", "iron_chestplate", "iron_leggings", "iron_boots", "leather_")):
            layer_img = tint_armor_icon(layer_img, armor_tint_rgb)
        else:
            tint_rgb = extract_tint_rgb_for_index(model.tints, idx)
            if tint_rgb:
                layer_img = apply_rgb_tint(layer_img, tint_rgb)

        if composite is None:
            composite = layer_img
        else:
            if layer_img.size != composite.size:
                layer_img = layer_img.resize(composite.size, Image.Resampling.NEAREST)
            composite = Image.alpha_composite(composite, layer_img)

    if composite is None:
        for val in model.textures.values():
            if "empty" in val:
                continue
            p = resolve_texture_path(pack_root, val, allow_vanilla_fallback=True)
            if p and p.is_file():
                with Image.open(p) as im:
                    base = im.convert("RGBA")
                if armor_tint_rgb:
                    base = tint_armor_icon(base, armor_tint_rgb)
                else:
                    tint_rgb = extract_tint_rgb_for_index(model.tints, 0)
                    if tint_rgb:
                        base = apply_rgb_tint(base, tint_rgb)
                return base

    return composite


def build_generated_item_elements(image: Image.Image) -> List[Dict[str, Any]]:
    """Extrude opaque horizontal pixel runs into Java-generated-item thickness."""
    width, height = image.size
    alpha = image.convert("RGBA").getchannel("A")
    elements: List[Dict[str, Any]] = []
    for row in range(height):
        start: Optional[int] = None
        for col in range(width + 1):
            opaque = col < width and alpha.getpixel((col, row)) > 0
            if opaque and start is None:
                start = col
            elif not opaque and start is not None:
                left, right = 16 * start / width, 16 * col / width
                top, bottom = 16 * row / height, 16 * (row + 1) / height
                elements.append({
                    "from": [left, 16 - bottom, 7.5], "to": [right, 16 - top, 8.5],
                    "faces": {face: {"texture": "#layer0", "uv": [left, top, right, bottom]}
                              for face in ("north", "south", "up", "down", "east", "west")},
                })
                start = None
    return elements


def _load_static_frame(path: Path) -> Image.Image:
    """Use the first declared animation frame; leave static rectangular images intact."""
    with Image.open(path) as source:
        image = source.convert("RGBA")
    metadata = path.with_name(path.name + ".mcmeta")
    if not metadata.is_file():
        return image
    try:
        animation = json.loads(metadata.read_text(encoding="utf-8-sig")).get("animation")
        if not isinstance(animation, dict):
            return image
        width = int(animation.get("width", image.width if "height" in animation else min(image.size)))
        height = int(animation.get("height", image.height if "width" in animation else width))
        frames = animation.get("frames") or [0]
        first = frames[0]
        index = int(first.get("index", 0) if isinstance(first, dict) else first)
        if width <= 0 or height <= 0 or width > image.width or height > image.height:
            return image
        cols = image.width // width
        x, y = (index % cols) * width, (index // cols) * height
        if x + width <= image.width and y + height <= image.height:
            return image.crop((x, y, x + width, y + height))
    except (ValueError, TypeError, OSError, IndexError):
        pass
    return image


def build_model_texture_atlas(
    pack_root: Path,
    model: ParsedJavaModel,
) -> Tuple[Optional[Image.Image], int, int, Dict[str, Tuple[int, int, int, int]]]:
    """Stitch texture/tint pairs, preserving a UV region for each face variant."""
    requests: Dict[str, Tuple[str, Optional[Tuple[int, int, int]]]] = {}
    for element in model.elements:
        for face in element.get("faces", {}).values():
            if not isinstance(face, dict):
                continue
            raw = str(face.get("texture", ""))
            key = raw.lstrip("#")
            ref = model.textures.get(key, "") if raw.startswith("#") else raw
            tint = extract_tint_rgb_for_index(model.tints, int(face.get("tintindex", -1)))
            requests[face_texture_key(face)] = (ref, tint)
    for key, ref in model.textures.items():
        if key != "particle":
            requests.setdefault(key, (ref, None))

    images: Dict[Tuple[Path, Optional[Tuple[int, int, int]]], Image.Image] = {}
    regions: Dict[str, Tuple[Path, Optional[Tuple[int, int, int]]]] = {}
    for key, (ref, tint) in requests.items():
        if not ref or ref.startswith("#"):
            continue
        path = resolve_texture_path(pack_root, ref, allow_vanilla_fallback=True)
        if path and path.is_file():
            identity = (path, tint)
            if identity not in images:
                image = _load_static_frame(path)
                images[identity] = apply_rgb_tint(image, tint) if tint else image
            regions[key] = identity
    if not images:
        return None, 16, 16, {}

    total_width = sum(image.width for image in images.values())
    height = max(image.height for image in images.values())
    atlas = Image.new("RGBA", (total_width, height), (0, 0, 0, 0))
    offsets: Dict[Tuple[Path, Optional[Tuple[int, int, int]]], Tuple[int, int, int, int]] = {}
    cursor = 0
    for identity, image in images.items():
        atlas.paste(image, (cursor, 0))
        offsets[identity] = (cursor, 0, image.width, image.height)
        cursor += image.width
    return atlas, total_width, height, {key: offsets[identity] for key, identity in regions.items()}


def _solve_affine(
    src_tri: List[Tuple[float, float]], dst_tri: List[Tuple[float, float]]
) -> Optional[Tuple[float, ...]]:
    """Solve 2D affine transform matrix mapping src_tri to dst_tri."""
    (x0, y0), (x1, y1), (x2, y2) = dst_tri
    (u0, v0), (u1, v1), (u2, v2) = src_tri
    det = (x0 - x2) * (y1 - y2) - (x1 - x2) * (y0 - y2)
    if abs(det) < 1e-6:
        return None
    a = ((u0 - u2) * (y1 - y2) - (u1 - u2) * (y0 - y2)) / det
    b = ((x0 - x2) * (u1 - u2) - (x1 - x2) * (u0 - u2)) / det
    c = u0 - a * x0 - b * y0
    d = ((v0 - v2) * (y1 - y2) - (v1 - v2) * (y0 - y2)) / det
    e = ((x0 - x2) * (v1 - v2) - (x1 - x2) * (v0 - v2)) / det
    f = v0 - d * x0 - e * y0
    return (a, b, c, d, e, f)


def render_model_isometric(
    pack_root: Path,
    model: ParsedJavaModel,
    size: int = 32,
    fit_oversized: bool = True,
) -> Image.Image:
    """Render a 3D Java item/block model into an isometric 2D icon for Bedrock GUI/inventory."""
    elements = model.elements
    if not elements:
        comp = compose_2d_layered_texture(pack_root, model)
        if comp:
            return comp.resize((size, size), Image.Resampling.NEAREST)
        return Image.new("RGBA", (size, size), (255, 0, 255, 255))

    # Preload textures used by model
    loaded_textures: Dict[str, Image.Image] = {}
    texture_refs = dict(model.textures)
    for element in elements:
        for face in element.get("faces", {}).values():
            if isinstance(face, dict):
                ref = str(face.get("texture", ""))
                if ref and not ref.startswith("#"):
                    texture_refs[ref] = ref
    for k, v in texture_refs.items():
        if not v or v.startswith("#"):
            continue
        p = resolve_texture_path(pack_root, v, allow_vanilla_fallback=True)
        if p and p.is_file():
            try:
                loaded_textures[k] = _load_static_frame(p)
            except Exception:
                pass

    # Java's GUI camera keeps the model origin and a fixed 16-unit viewport.
    # Auto-fitting the bounds changes the artist's framing and item size.
    cx = cy = cz = 8.0
    gui_disp = model.display.get("gui", {})
    gui_rot = gui_disp.get("rotation", [0, 0, 0])
    gui_scale = gui_disp.get("scale", [1, 1, 1])
    gui_translation = gui_disp.get("translation", [0, 0, 0])
    rx_deg, ry_deg, rz_deg = [float(value) for value in gui_rot]

    rad_x = math.radians(rx_deg)
    rad_y = math.radians(ry_deg)
    rad_z = math.radians(rz_deg)

    def _rot_x(x: float, y: float, z: float) -> Tuple[float, float, float]:
        return x, y * math.cos(rad_x) - z * math.sin(rad_x), y * math.sin(rad_x) + z * math.cos(rad_x)

    def _rot_y(x: float, y: float, z: float) -> Tuple[float, float, float]:
        return x * math.cos(rad_y) + z * math.sin(rad_y), y, -x * math.sin(rad_y) + z * math.cos(rad_y)

    def _rot_z(x: float, y: float, z: float) -> Tuple[float, float, float]:
        return x * math.cos(rad_z) - y * math.sin(rad_z), x * math.sin(rad_z) + y * math.cos(rad_z), z

    def _rotate(x: float, y: float, z: float) -> Tuple[float, float, float]:
        """Apply the GUI rotation.

        Java builds it as Quaternionf.rotationXYZ(rx, ry, rz) = Rx * Ry * Rz, so a vertex is
        rotated about Z first, then Y, then X, including vanilla block GUI presets.
        """
        return _rot_x(*_rot_y(*_rot_z(x, y, z)))

    def project_point(pt: Tuple[float, float, float]) -> Tuple[float, float, float]:
        point = _rotate((pt[0] - cx) * gui_scale[0], (pt[1] - cy) * gui_scale[1],
                        (pt[2] - cz) * gui_scale[2])
        return tuple(point[i] + gui_translation[i] for i in range(3))

    def rotate_normal(norm: Tuple[float, float, float]) -> float:
        return _rotate(norm[0], norm[1], norm[2])[2]

    render_scale = 2
    render_size = size * render_scale
    half = render_size / 2.0

    scale = render_size / 16.0

    # Face definitions with 3D normal vector & vertex winding order matching UV [top-left, top-right, bottom-right, bottom-left]
    face_defs = {
        "up":    ([3, 2, 6, 7], (0.0, 1.0, 0.0), 1.0),
        "down":  ([4, 5, 1, 0], (0.0, -1.0, 0.0), 0.5),
        "south": ([7, 6, 5, 4], (0.0, 0.0, 1.0), 0.8),
        "east":  ([6, 2, 1, 5], (1.0, 0.0, 0.0), 0.75),
        "north": ([2, 3, 0, 1], (0.0, 0.0, -1.0), 0.7),
        "west":  ([3, 7, 4, 0], (-1.0, 0.0, 0.0), 0.6),
    }

    quads = []
    for el in elements:
        start, end = rescaled_element_bounds(el)
        x1, y1, z1 = start
        x2, y2, z2 = end
        v = [
            (x1, y1, z1), (x2, y1, z1), (x2, y2, z1), (x1, y2, z1),
            (x1, y1, z2), (x2, y1, z2), (x2, y2, z2), (x1, y2, z2),
        ]

        # Apply Blockbench / Minecraft element rotation around origin
        rot_cfg = el.get("rotation")
        if rot_cfg and float(rot_cfg.get("angle", 0.0)) != 0.0:
            angle_deg = float(rot_cfg["angle"])
            axis = str(rot_cfg.get("axis", "y")).lower()
            orig = [float(c) for c in rot_cfg.get("origin", [8.0, 8.0, 8.0])]
            rad = math.radians(angle_deg)
            cos_a = math.cos(rad)
            sin_a = math.sin(rad)

            def _rot_elem_pt(pt: Tuple[float, float, float], ox: float, oy: float, oz: float) -> Tuple[float, float, float]:
                px, py, pz = pt[0] - ox, pt[1] - oy, pt[2] - oz
                if axis == "x":
                    return ox + px, oy + py * cos_a - pz * sin_a, oz + py * sin_a + pz * cos_a
                elif axis == "y":
                    return ox + px * cos_a + pz * sin_a, oy + py, oz - px * sin_a + pz * cos_a
                elif axis == "z":
                    return ox + px * cos_a - py * sin_a, oy + px * sin_a + py * cos_a, oz + pz
                return pt

            v = [_rot_elem_pt(pt, orig[0], orig[1], orig[2]) for pt in v]

            def _rot_elem_vec(vec: Tuple[float, float, float]) -> Tuple[float, float, float]:
                return _rot_elem_pt(vec, 0.0, 0.0, 0.0)
        else:
            def _rot_elem_vec(vec: Tuple[float, float, float]) -> Tuple[float, float, float]:
                return vec

        faces = el.get("faces", {})
        for f_name, f_data in faces.items():
            if f_name not in face_defs or not isinstance(f_data, dict):
                continue
            idx_list, normal_vec, shade = face_defs[f_name]

            # 3D Normal Back-face Culling: only faces pointing toward the camera are visible
            rotated_norm = _rot_elem_vec(normal_vec)
            if rotate_normal(rotated_norm) <= 0.05:
                continue

            pts_proj = [project_point(v[i]) for i in idx_list]

            avg_z = sum(p[2] for p in pts_proj) / 4.0
            t_key = str(f_data.get("texture", "")).lstrip("#")
            tex_img = loaded_textures.get(t_key)
            if not tex_img and loaded_textures:
                tex_img = next(iter(loaded_textures.values()))

            tintindex = f_data.get("tintindex")
            quads.append({
                "pts_proj": pts_proj,
                "avg_z": avg_z,
                "shade": shade if el.get("shade", True) else 1.0,
                "tex_img": tex_img,
                "uv": java_face_uv_rect(f_name, f_data, el.get("from", [0, 0, 0]),
                                         el.get("to", [16, 16, 16])),
                "uv_rotation": int(f_data.get("rotation", 0)),
                "tintindex": tintindex,
            })

    # Keep ordinary GUI framing unchanged. Only overflow needs a uniform outer
    # projection scale because Bedrock inventory sprites cannot extend over slots.
    fitted_gui = False
    if fit_oversized and quads:
        extent = max(abs(p[axis]) for q in quads for p in q["pts_proj"] for axis in (0, 1))
        if extent > 8.0:
            scale = render_size * 0.46 / extent  # leave room for the Lanczos filter footprint
            fitted_gui = True
    quads.sort(key=lambda q: q["avg_z"])

    canvas = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    for q in quads:
        pts_2d = [(half + p[0] * scale, half - p[1] * scale) for p in q["pts_proj"]]
        tex = q["tex_img"]
        shade = q["shade"]
        fill_color = None
        painted = False

        if tex:
            uv = q["uv"]
            tw, th = tex.size
            u1 = int((uv[0] / 16.0) * tw)
            v1 = int((uv[1] / 16.0) * th)
            u2 = int((uv[2] / 16.0) * tw)
            v2 = int((uv[3] / 16.0) * th)
            box = (max(0, min(u1, u2)), max(0, min(v1, v2)), min(tw, max(u1, u2)), min(th, max(v1, v2)))
            if box[2] > box[0] and box[3] > box[1]:
                sub = tex.crop(box)
                # Handle UV horizontal/vertical flips
                if u1 > u2:
                    sub = sub.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                if v1 > v2:
                    sub = sub.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            else:
                sub = tex

            if q.get("tintindex") is not None and model.tints:
                t_rgb = extract_tint_rgb_for_index(model.tints, q["tintindex"])
                if t_rgb:
                    sub = apply_rgb_tint(sub, t_rgb)

            if q["uv_rotation"]:
                sub = sub.rotate(-q["uv_rotation"], expand=True)

            # Try textured quad mapping with affine transform
            if sub.width > 0 and sub.height > 0:
                sw, sh = sub.size
                if shade != 1.0:
                    sr, sg, sb, sa = sub.split()
                    sr = sr.point(lambda p: int(p * shade))
                    sg = sg.point(lambda p: int(p * shade))
                    sb = sb.point(lambda p: int(p * shade))
                    sub_shaded = Image.merge("RGBA", (sr, sg, sb, sa))
                else:
                    sub_shaded = sub

                params = _solve_affine([(0, 0), (sw, 0), (0, sh)], [pts_2d[0], pts_2d[1], pts_2d[3]])
                if params:
                    try:
                        warped = sub_shaded.transform(canvas.size, Image.Transform.AFFINE, params, resample=Image.Resampling.BILINEAR)
                        mask = Image.new("L", canvas.size, 0)
                        ImageDraw.Draw(mask).polygon(pts_2d, fill=255)
                        clipped = Image.new("RGBA", canvas.size)
                        clipped.paste(warped, (0, 0), mask)
                        canvas.alpha_composite(clipped)
                        painted = True
                    except Exception:
                        painted = False

            if not painted:
                avg_c = sub.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
                if avg_c[3] > 0:
                    r = int(avg_c[0] * shade)
                    g = int(avg_c[1] * shade)
                    b = int(avg_c[2] * shade)
                    fill_color = (r, g, b, avg_c[3])

        if not painted:
            if not fill_color:
                c = int(180 * shade)
                fill_color = (c, c, c, 255)

            outline_color = (
                int(fill_color[0] * 0.8),
                int(fill_color[1] * 0.8),
                int(fill_color[2] * 0.8),
                fill_color[3],
            )
            draw.polygon(pts_2d, fill=fill_color, outline=outline_color)

    if render_scale > 1:
        canvas = canvas.resize((size, size), Image.Resampling.LANCZOS)

    # Check if anything was rendered
    if canvas.split()[3].getextrema()[1] == 0:
        if "scale" in gui_disp or "translation" in gui_disp:
            return canvas
        if loaded_textures:
            first_tex = next(iter(loaded_textures.values()))
            return first_tex.resize((size, size), Image.Resampling.NEAREST)
        return Image.new("RGBA", (size, size), (255, 0, 255, 255))

    canvas.info["j2b_gui_fitted"] = fitted_gui
    return canvas
