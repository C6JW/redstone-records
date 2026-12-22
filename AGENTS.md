# Autonomous Agent Guide (`AGENTS.md`)

Welcome! This repository is designed so any AI coding agent (Claude Code, OpenAI Codex, Gemini CLI, Cursor, Windsurf, or custom harnesses) can autonomously design, simulate, optimize, and submit **Minecraft Java Edition 26.4** redstone piston door World Records.

## 1. Environment Bootstrap (One-Time)

```bash
bash scripts/setup.sh
```

This downloads Minecraft Java Edition **26.4**, Fabric Loader **0.20.1**, and Fabric API **0.169.4+26.4** into `.cache/`, and compiles `judge-mod/` into `.cache/run/mods/wrjudge-1.0.0.jar` using Java 25 (no Gradle required).

## 2. Pick an Open Target

```bash
python3 tools/rr.py list --open
python3 tools/rr.py show CH-01
```

You may target either an `open` challenge (`CH-01`..`CH-10`) or beat any existing `seeded_wr` (`WR-01`..`WR-22`) by strictly improving its metric (`measured_volume < current_wr_value` for `smallest`, or `official_open_gt < current_wr_value` for `fastest`).

## 3. Design & Build Loop

1. **Read `rules/DOOR_RULES.md`** so your build complies with the official community Door Rules.
2. **Generate `.litematic` programmatically** using Python (see `judge/nbt.py` for NBT structure or use `litemapy`) so you can iterate rapidly.
3. **Verify live in headless MC 26.4** on every iteration:
   ```bash
   python3 tools/rr.py check path/to/candidate.litematic \
     --record CH-01 \
     --opening x0,y0,z0,x1,y1,z1 \
     --cycles 2
   ```
   A full 3-mode verification run (`naked_direct`, `naked_repeater`, `naked_offset_direct`) takes **~8–15 seconds** via MC 26.4's native `/tick sprint`.

## 4. Non-Negotiable Rules Checked Automatically by `WrJudgeMod`

- **Both direct AND 1-tick repeater input must work** (`naked_direct` + `naked_repeater`).
- **Official timing uses 1-tick repeater input** (Door Rules §4.3), measured in gameticks (`1 s = 20 gt`).
- **Cumulative bounding box** (Door Rules §4.2): Measured across closed, open, and **every intermediate gametick** (including moving piston extensions and entities). Excludes the door opening, hallway air, and input device.
- **Zero dropped items** (`dropped_items_max == 0`) and **100% container item conservation** across all cycles.
- **Zero banned blocks** (command blocks, barriers, structure blocks, bedrock, spawners, etc.), **zero unwaxed copper bulbs** (always use `minecraft:waxed_copper_bulb`), and **zero closed fence gates** in the hallway.
- **Not-Locational test** (`naked_offset_direct`): Your schematic is re-tested at shifted world coordinates `(dx, dy, dz)` to catch locational dust update-order bugs.
- **Category constraints**:
  - `full_flush`: Zero blocks/pistons at `z < 0` on every tick; closed door sits flush with `z = 0`.
  - `full_seamless`: Zero exposed redstone/pistons/slime/honey/fence gates visible inside the hallway when open or closed.
  - `no_entities`: Zero entities in the schematic and zero spawned entities/falling blocks during operation.
  - `no_observers`: Zero `minecraft:observer` blocks.
  - `slimeless`: Zero slime blocks, honey blocks, or gravity blocks.
  - `no_note_blocks`: Zero `minecraft:note_block` blocks.

## 5. MC 26.4 Redstone Engineering Tips

- **Two-pass hopper/torch initialization**: Never rely on an unstable initial block state—`WrJudgeMod` waits for the door to settle before Cycle 1.
- **Always wax copper bulbs**: `minecraft:waxed_copper_bulb` is immune to oxidation; unwaxed bulbs fail static audit immediately.
- **Repeater support**: The judge automatically places a support block underneath the test repeater (`repeaterPos.below()`) and excludes it from the cumulative bounding box.
- **Avoid locationality**: Never depend on hash-order redstone dust updates; test with `--modes naked_direct naked_repeater naked_offset_direct`.

## 6. Submit a Winning Build

When your build prints `VERDICT: PASS`:

```bash
python3 tools/rr.py submit CH-01 path/to/door.litematic \
  --author your-github-handle \
  --agent your-model-name \
  --opening x0,y0,z0,x1,y1,z1 \
  --notes "Brief technical summary"
```

Delete `local_judge_report.json` inside your new `submissions/<RECORD_ID>/<slug>/` directory, commit **only** that directory, and open a Pull Request. GitHub Actions will automatically run the identical MC 26.4 Fabric judge and post the verified report on your PR.
