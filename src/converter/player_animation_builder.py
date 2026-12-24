"""Enable native third-person arm poses for custom Geyser item identifiers."""

import json
from pathlib import Path
from typing import Any, Dict, List

from ..parser.item_parser import ParsedJavaModel


_ACTIVE_VARIANT_PROPS = frozenset({
    "pulling", "pull", "charged", "firework", "throwing",
    "using_item", "blocking", "use_duration", "charge_type",
})


def _is_standby_model(model: ParsedJavaModel) -> bool:
    return not any(p.property_name in _ACTIVE_VARIANT_PROPS for p in model.predicates)


def build_player_item_controller(models: List[ParsedJavaModel]) -> Dict[str, Any]:
    """Extend vanilla predicates, keeping its existing locomotion and FP states."""
    document = json.loads((Path(__file__).parent / "references/player_root.json").read_text())
    animations = document["animation_controllers"]["controller.animation.player.root"]["states"]["third_person"]["animations"]

    def equipped(base: str, slot: str) -> str:
        identifiers = sorted({
            m.bedrock_identifier
            for m in models
            if m.java_base_item == base and _is_standby_model(m)
        })
        names = ", ".join(f"'{identifier}'" for identifier in [base, *identifiers])
        return f"query.is_item_name_any('slot.weapon.{slot}', {names})"

    bow = equipped("minecraft:bow", "mainhand")
    main_shield = equipped("minecraft:shield", "mainhand")
    off_shield = equipped("minecraft:shield", "offhand")
    for entry in animations:
        if not isinstance(entry, dict):
            continue
        if "third_person_bow_equipped" in entry:
            entry["third_person_bow_equipped"] = f"{bow} && query.is_using_item && !query.blocking"
        elif "shield_block_main_hand" in entry:
            entry["shield_block_main_hand"] = f"query.blocking && {main_shield} && !{off_shield}"
        elif "shield_block_off_hand" in entry:
            entry["shield_block_off_hand"] = f"query.blocking && {off_shield}"
        elif "use_item_progress" in entry:
            entry["use_item_progress"] = f"({entry['use_item_progress']}) && !{bow}"
    return document


def build_player_shield_block_animation(models: List[ParsedJavaModel]) -> Dict[str, Any]:
    """Extend the native FP arm-height test to recognize custom offhand shields."""
    names = sorted({"minecraft:shield", *(m.bedrock_identifier for m in models
                                         if m.java_base_item == "minecraft:shield" and _is_standby_model(m))})
    offhand = "query.is_item_name_any('slot.weapon.offhand', " + ", ".join(f"'{n}'" for n in names) + ")"
    return {"format_version": "1.8.0", "animations": {
        "animation.player.first_person.shield_block": {"loop": True, "bones": {
            "leftarm": {"position": [0, "-10.0 * (1.0 - context.player_offhand_arm_height)", 0]},
            "rightarm": {"position": [0, f"!{offhand} ? -10.0 * (1.0 - variable.player_arm_height) : 0.0", 0]},
        }}
    }}
