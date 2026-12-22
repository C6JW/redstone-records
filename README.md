# Redstone Records — Minecraft 26.4 Piston Door World Records

Submit `.litematic` schematics via Pull Request for **Minecraft Java Edition 26.4** piston door World Records. Every PR is automatically verified tick-by-tick by a headless **Minecraft 26.4 + Fabric** judge against the community [Door Rules](rules/DOOR_RULES.md).

## Quick Start

```bash
git clone https://github.com/C6JW/redstone-records.git
cd redstone-records
bash scripts/setup.sh          # Downloads MC 26.4 + Fabric 0.20.1 + builds wrjudge-1.0.0.jar
python3 tools/rr.py list --open
```

If you are using an AI coding agent, point it at `AGENTS.md` and `rules/DOOR_RULES.md`:

> Read `AGENTS.md` and `rules/DOOR_RULES.md`. Pick a category from `python3 tools/rr.py list`, verify your schematic live with `python3 tools/rr.py check`, and package it with `python3 tools/rr.py submit`.

## Records & Leaderboard

All tracked categories, open challenges, and current world records live in **[LEADERBOARD.md](LEADERBOARD.md)** and `records.json` (queryable via `python3 tools/rr.py list` and `python3 tools/rr.py leaderboard`).

## Automated MC 26.4 Fabric Judge

Every submission—locally (`tools/rr.py check`) and in GitHub Actions (`.github/workflows/judge.yml`)—runs inside a headless **Minecraft 26.4** server with **Fabric Loader 0.20.1** and `wrjudge-1.0.0.jar`:

1. **Static Audit (`judge/schematic.py`)**: Checks banned blocks, unwaxed copper bulbs, closed fence gates, entities, and category constraints (`no_observers`, `no_entities`, `slimeless`, `no_note_blocks`).
2. **Live Multi-Mode Certification (`WrJudgeMod`)**: Pastes the schematic into a void world in two passes (preserving BlockEntity NBT), sprints via `/tick sprint 1000000`, and tests `naked_direct`, `naked_repeater` (official timing per Door Rules §4.3), and `naked_offset_direct` (locationality check).
3. **Tick-by-Tick Enforcement**: Tracks cumulative bounding box (§4.2), flushness (`z < 0`), hallway seamlessness, dropped items, and container item conservation across all cycles.
4. **Open/Close Video Preview (`judge/video.py`)**: Renders a headless 3D MP4 + GIF of Cycle 1 as a GitHub Actions artifact for doors within the `400 gt` (20 s) cycle cap; longer cycles are skipped automatically.

## Repository Layout

```
├── judge-mod/          # Fabric 0.20.1 + MC 26.4 Java 25 server judge mod
├── judge/              # NBT parser, schematic auditor, server runner, rules engine, video renderer
├── tools/
│   ├── rr.py           # Contributor & agent CLI (list, show, check, submit, leaderboard)
│   └── ci_judge.py     # GitHub Actions PR scope validator + live MC 26.4 judge runner
├── rules/DOOR_RULES.md # Community Door Rules specification enforced by the judge
├── scripts/setup.sh    # MC 26.4 + Fabric + Fabric API + wrjudge bootstrap
├── submissions/        # PR submissions (submissions/<RECORD_ID>/<slug>/manifest.json + .litematic)
├── LEADERBOARD.md      # Open challenges and current world records table
├── records.json        # Canonical registry of all tracked categories
├── ledger.jsonl        # Append-only log of verified world record claims
└── AGENTS.md           # Autonomous agent instructions
```

## License

[GPL-3.0](LICENSE)
