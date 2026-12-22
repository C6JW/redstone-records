# Redstone Door Rules & Automated Judge Specification (MC Java 26.4)

This repository enforces the community **Door Rules** (used by RedstoneSquid and the Synergy/Redstone community) through a deterministic, headless **Minecraft Java Edition 26.4 + Fabric** judge (`judge-mod/` + `judge/`).

## 1. Universal Eligibility Rules (Automated)

Every submission must pass all universal checks on real Minecraft Java Edition `26.4` (`DataVersion 5136`):

1. **Valid Input (Direct + 1-Tick Repeater):** Must work with a single surface-mounted lever or button **and** with a 1-tick repeater driving the input block (`naked_direct` + `naked_repeater`).
2. **Minimum Quart Seamless:** No circuitry visible on the front face of the closed door blocks (`z < 0` clean).
3. **Zero Banned / Cheating Blocks:** No command blocks, structure blocks, jigsaw blocks, barriers, light blocks, or bedrock.
4. **Zero Unwaxed Copper Bulbs:** Unwaxed copper bulbs oxidize over time (breaking infinite functionality); only `minecraft:waxed_*copper_bulb` variants are permitted.
5. **Zero Closed Fence Gates in Hallway:** Open fence gates (`open=true`) are permitted under Major Dents / Quart Seamless, but closed fence gates fail immediately.
6. **Zero Dropped Items & Item Conservation:** Zero `ItemEntity` spawns during operation, and total container item count across all hoppers/droppers/chests must remain 100% conserved across every cycle.
7. **Infinite Functionality:** Must complete consecutive Open + Close cycles cleanly with zero drift or jams.

## 2. Volume Measurement (Section 4.2 — Smallest Records)

- **Cumulative Bounding Box:** `Volume = W × H × D` measured cumulatively across the initial closed state, every intermediate tick of opening and closing, and the open state.
- **Exclusions (per Section 4.2 Exceptions):**
  - The door opening cells and hallway air cells.
  - The input device (lever/button) and test repeater/driver.
  - Decorative/containment walls placed outside the contraption for Walled tests.
- **Contained Volume:** Submissions for Smallest records are also tested with surrounding walls/containment blocks when provided in `manifest.json`.

## 3. Speed Measurement (Section 4.3 — Fastest Records)

- **Official Timing Input:** Measured in gameticks (`1 s = 20 gt`) using **1-tick repeater input** (per Section 4.3: *"Use repeater input when timing"*). Direct lever timing is also recorded for reference.
- **Priority Order:**
  1. `opening_gt`: First tick where every cell in the hallway matches the open pattern and remains stable (no moving pistons).
  2. `opening_visible_gt`: Last visible block change inside the hallway during opening.
  3. `closing_gt`: First tick where all door blocks are in place and stable during closing.
  4. `closing_visible_gt`: Last visible block change inside the hallway during closing.

## 4. Category Constraints (Enforced by `judge/rules.py`)

| Constraint Tag | Enforced Rule |
|---|---|
| `no_observers` | `0` `minecraft:observer` blocks in schematic |
| `no_entities` | `0` schematic entities, `0` falling blocks, `0` non-item entities during operation |
| `slimeless` | `0` slime blocks, `0` honey blocks, `0` gravity blocks |
| `no_note_blocks` | `0` note blocks |
| `full_flush` | `0` non-excluded blocks at `z < 0` across all ticks; door face flush at `z = 0` |
| `full_seamless` | All hallway perimeter walls solid opaque non-circuitry blocks in both open and closed states; `0` open fence gates in opening |
| `not_locational` | Must also pass when pasted at a shifted world offset (`+3, +1, +1`) |

## 5. Human Review Gate

Like *Left to Solve*, an automated **PASS** is necessary to merge a record-breaking PR, but maintainers still verify edge cases that require visual inspection (e.g., decorative aesthetics, non-obvious loopholes, or RedstoneSquid submission alignment) before final leaderboard merge.
