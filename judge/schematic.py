"""Litematica (.litematic) parser and static Door Rules auditor."""
from __future__ import annotations

import math
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .nbt import read_nbt_bytes, read_nbt_file, to_snbt, unwrap

BANNED_BLOCKS = {
    "minecraft:command_block",
    "minecraft:chain_command_block",
    "minecraft:repeating_command_block",
    "minecraft:structure_block",
    "minecraft:jigsaw",
    "minecraft:barrier",
    "minecraft:light",
    "minecraft:debug_stick",
    "minecraft:bedrock",
}

UNWAXED_COPPER_BULBS = {
    "minecraft:copper_bulb",
    "minecraft:exposed_copper_bulb",
    "minecraft:weathered_copper_bulb",
    "minecraft:oxidized_copper_bulb",
}

GRAVITY_BLOCKS = {
    "minecraft:sand",
    "minecraft:red_sand",
    "minecraft:gravel",
    "minecraft:anvil",
    "minecraft:chipped_anvil",
    "minecraft:damaged_anvil",
    "minecraft:dragon_egg",
    "minecraft:pointed_dripstone",
    "minecraft:suspicious_sand",
    "minecraft:suspicious_gravel",
}

DIR_VECTORS = {
    "north": (0, 0, -1),
    "south": (0, 0, 1),
    "east": (1, 0, 0),
    "west": (-1, 0, 0),
    "up": (0, 1, 0),
    "down": (0, -1, 0),
}
OPPOSITE_DIR = {
    "north": "south",
    "south": "north",
    "east": "west",
    "west": "east",
    "up": "down",
    "down": "up",
}


@dataclass
class BlockEntry:
    x: int
    y: int
    z: int
    name: str
    props: dict[str, str]
    nbt_snbt: str | None = None

    @property
    def state_str(self) -> str:
        if not self.props:
            return self.name
        items = ",".join(f"{k}={v}" for k, v in sorted(self.props.items()))
        return f"{self.name}[{items}]"


@dataclass
class ParsedSchematic:
    source: str
    data_version: int
    size: tuple[int, int, int]  # (W, H, D)
    blocks: list[BlockEntry]
    entities: list[dict[str, Any]]
    tile_entity_count: int
    static_audit: dict[str, Any] = field(default_factory=dict)


def _decode_litematic_states(
    longs: list[int], total: int, palette_len: int
) -> list[int]:
    if palette_len <= 1:
        return [0] * total
    bits = max(2, math.ceil(math.log2(palette_len)))
    mask = (1 << bits) - 1
    # Convert signed 64-bit longs to unsigned
    ulongs = [v & ((1 << 64) - 1) for v in longs]
    out = [0] * total
    for idx in range(total):
        bit_pos = idx * bits
        long_idx = bit_pos >> 6
        bit_off = bit_pos & 63
        if long_idx >= len(ulongs):
            break
        val = (ulongs[long_idx] >> bit_off) & mask
        if bit_off + bits > 64 and (long_idx + 1) < len(ulongs):
            spill = (bit_off + bits) - 64
            low_bits = bits - spill
            val |= (ulongs[long_idx + 1] & ((1 << spill) - 1)) << low_bits
        out[idx] = val
    return out


def load_litematic_bytes(raw: bytes, source: str = "<memory>") -> ParsedSchematic:
    root = read_nbt_bytes(raw)
    data_version = int(unwrap(root.get("MinecraftDataVersion", 0)))
    regions = root.get("Regions", {})
    if not regions:
        raise ValueError(f"No Regions found in litematic {source}")

    all_blocks: dict[tuple[int, int, int], BlockEntry] = {}
    all_entities: list[dict[str, Any]] = []
    tile_count = 0

    for reg_name, reg in regions.items():
        pos = unwrap(reg["Position"])
        size = unwrap(reg["Size"])
        rx0, ry0, rz0 = int(pos["x"]), int(pos["y"]), int(pos["z"])
        sx, sy, sz = int(size["x"]), int(size["y"]), int(size["z"])

        # Litematica negative sizes extend backwards from Position
        min_x = rx0 if sx >= 0 else rx0 + sx + 1
        min_y = ry0 if sy >= 0 else ry0 + sy + 1
        min_z = rz0 if sz >= 0 else rz0 + sz + 1
        ax, ay, az = abs(sx), abs(sy), abs(sz)

        palette_raw = reg["BlockStatePalette"]
        palette: list[tuple[str, dict[str, str]]] = []
        for entry in palette_raw:
            name = str(unwrap(entry["Name"]))
            props = {str(k): str(unwrap(v)) for k, v in entry.get("Properties", {}).items()}
            palette.append((name, props))

        # Index TileEntities by region-local (x, y, z)
        te_map: dict[tuple[int, int, int], str] = {}
        for te in reg.get("TileEntities", []):
            tx = int(unwrap(te["x"]))
            ty = int(unwrap(te["y"]))
            tz = int(unwrap(te["z"]))
            # Keep raw typed NBT dict for SNBT serialization
            te_map[(tx, ty, tz)] = to_snbt(te)
            tile_count += 1

        for ent in reg.get("Entities", []):
            all_entities.append(unwrap(ent))

        state_longs = unwrap(reg["BlockStates"])
        total = ax * ay * az
        indices = _decode_litematic_states(state_longs, total, len(palette))

        # Litematica index order: x + z * ax + y * ax * az
        for y in range(ay):
            y_off = y * ax * az
            for z in range(az):
                z_off = y_off + z * ax
                for x in range(ax):
                    pidx = indices[z_off + x]
                    name, props = palette[pidx]
                    if name in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air"):
                        continue
                    gx, gy, gz = min_x + x, min_y + y, min_z + z
                    snbt = te_map.get((x, y, z))
                    all_blocks[(gx, gy, gz)] = BlockEntry(gx, gy, gz, name, props, snbt)

    if not all_blocks:
        raise ValueError(f"Schematic {source} contains zero non-air blocks")

    # Normalize coordinates to start at (0, 0, 0)
    min_x = min(p[0] for p in all_blocks)
    min_y = min(p[1] for p in all_blocks)
    min_z = min(p[2] for p in all_blocks)
    max_x = max(p[0] for p in all_blocks)
    max_y = max(p[1] for p in all_blocks)
    max_z = max(p[2] for p in all_blocks)

    norm_blocks = [
        BlockEntry(b.x - min_x, b.y - min_y, b.z - min_z, b.name, b.props, b.nbt_snbt)
        for b in all_blocks.values()
    ]
    dims = (max_x - min_x + 1, max_y - min_y + 1, max_z - min_z + 1)

    parsed = ParsedSchematic(
        source=source,
        data_version=data_version,
        size=dims,
        blocks=norm_blocks,
        entities=all_entities,
        tile_entity_count=tile_count,
    )
    parsed.static_audit = run_static_audit(parsed)
    return parsed


def load_litematic(path: str | Path) -> ParsedSchematic:
    p = Path(path)
    return load_litematic_bytes(p.read_bytes(), source=str(p))


def load_from_zip(zip_path: str | Path, prefer: str = "naked") -> ParsedSchematic:
    zp = Path(zip_path)
    with zipfile.ZipFile(zp, "r") as zf:
        litematics = [n for n in zf.namelist() if n.endswith(".litematic")]
        if not litematics:
            raise ValueError(f"No .litematic files found in {zp}")
        chosen = litematics[0]
        for name in litematics:
            if prefer.lower() in name.lower():
                chosen = name
                break
        return load_litematic_bytes(zf.read(chosen), source=f"{zp}!{chosen}")


def run_static_audit(schem: ParsedSchematic) -> dict[str, Any]:
    counts = {
        "total_non_air": len(schem.blocks),
        "observers": 0,
        "slime_blocks": 0,
        "honey_blocks": 0,
        "gravity_blocks": 0,
        "note_blocks": 0,
        "unwaxed_copper_bulbs": 0,
        "waxed_copper_bulbs": 0,
        "sculk_sensors": 0,
        "banned_blocks": 0,
        "closed_fence_gates": 0,
        "tile_entities": schem.tile_entity_count,
        "schematic_entities": len(schem.entities),
    }
    banned_list: list[str] = []
    inputs: list[dict[str, Any]] = []

    for b in schem.blocks:
        n = b.name
        if n == "minecraft:observer":
            counts["observers"] += 1
        elif n == "minecraft:slime_block":
            counts["slime_blocks"] += 1
        elif n == "minecraft:honey_block":
            counts["honey_blocks"] += 1
        elif n in GRAVITY_BLOCKS or n.endswith("_concrete_powder"):
            counts["gravity_blocks"] += 1
        elif n == "minecraft:note_block":
            counts["note_blocks"] += 1
        elif n in UNWAXED_COPPER_BULBS:
            counts["unwaxed_copper_bulbs"] += 1
        elif n.startswith("minecraft:waxed_") and n.endswith("copper_bulb"):
            counts["waxed_copper_bulbs"] += 1
        elif "sculk_sensor" in n:
            counts["sculk_sensors"] += 1
        if n in BANNED_BLOCKS:
            counts["banned_blocks"] += 1
            banned_list.append(f"{n}@({b.x},{b.y},{b.z})")
        if n.endswith("_fence_gate") and b.props.get("open", "false") != "true":
            counts["closed_fence_gates"] += 1
        if n == "minecraft:lever" or n.endswith("_button"):
            inputs.append({
                "type": "lever" if n == "minecraft:lever" else "button",
                "pos": [b.x, b.y, b.z],
                "state": b.state_str,
                "props": b.props,
            })

    return {
        "data_version": schem.data_version,
        "size": list(schem.size),
        "raw_volume": schem.size[0] * schem.size[1] * schem.size[2],
        "counts": counts,
        "banned_details": banned_list,
        "detected_inputs": inputs,
    }


def infer_input_config(schem: ParsedSchematic, override: dict[str, Any] | None = None) -> dict[str, Any]:
    if override and "device_pos" in override:
        return override

    inputs = schem.static_audit.get("detected_inputs", [])
    if not inputs:
        raise ValueError("No lever or button detected in schematic; specify input in manifest.json")
    inp = inputs[0]
    px, py, pz = inp["pos"]
    props = inp["props"]
    face = props.get("face", "wall")
    facing = props.get("facing", "north")

    # Determine support block behind lever/button
    if face == "floor":
        sup = [px, py - 1, pz]
        rep_pos = None
        rep_drive = None
        rep_state = None
    elif face == "ceiling":
        sup = [px, py + 1, pz]
        rep_pos = None
        rep_drive = None
        rep_state = None
    else:
        # Wall-mounted: facing is direction lever points OUT from support block
        dx, dy, dz = DIR_VECTORS[facing]
        sup = [px - dx, py - dy, pz - dz]
        # Repeater sits at device_pos, pointing INTO support block (opposite of lever facing)
        # Note: in MC repeater `facing` property is the direction the repeater's BACK faces (or output is opposite)
        # Wait: in MC Java, repeater[facing=south] receives from south and outputs to NORTH!
        # Since lever points in `facing` (e.g., south = +z, support is at -z),
        # repeater at device_pos outputting to support (-z) has facing=south (same as lever facing)!
        rep_pos = [px, py, pz]
        rep_drive = [px + dx, py + dy, pz + dz]
        rep_state = f"minecraft:repeater[facing={facing},delay=1,powered=false]"

    # Official Door Rules exclude the input block and any non-redstone block
    # whose sole purpose is holding a floor/ceiling input device.
    exclude_support = False
    if face in ("floor", "ceiling"):
        block_map = {(b.x, b.y, b.z): b.name for b in schem.blocks}
        sup_t = tuple(sup)
        sup_name = block_map.get(sup_t, "")
        redstone_tokens = (
            "redstone", "piston", "repeater", "comparator", "observer",
            "hopper", "dispenser", "dropper", "rail", "target", "lamp",
            "note_block", "copper_bulb", "crafter", "tnt", "bell",
            "trapdoor", "fence_gate", "door", "sculk", "daylight",
            "tripwire", "lever", "button", "pressure_plate", "lectern",
        )
        if sup_name and not any(tok in sup_name for tok in redstone_tokens):
            sx, sy, sz = sup_t
            has_redstone_nb = False
            for dx, dy, dz in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)):
                nb_pos = (sx + dx, sy + dy, sz + dz)
                if nb_pos == (px, py, pz):
                    continue
                nb_name = block_map.get(nb_pos, "")
                if nb_name and any(tok in nb_name for tok in redstone_tokens):
                    has_redstone_nb = True
                    break
            if not has_redstone_nb:
                exclude_support = True

    return {
        "type": inp["type"],
        "device_pos": [px, py, pz],
        "device_state": inp["state"],
        "support_pos": sup,
        "exclude_support_from_bbox": exclude_support,
        "repeater_pos": rep_pos,
        "repeater_state": rep_state,
        "repeater_drive_pos": rep_drive,
    }
