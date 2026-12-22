# Submissions Guide

Every Pull Request that claims a new or improved Minecraft Java Edition **26.4** redstone piston door World Record must add **only** files under:

```
submissions/<RECORD_ID>/<author-slug>/
├── manifest.json
└── <your_door>.litematic   (or .zip containing a single .litematic)
```

Do **not** edit `records.json`, `ledger.jsonl`, `judge/`, `judge-mod/`, `tools/`, or `.github/` in a submission PR. Maintainers update `records.json` and `ledger.jsonl` after the automated MC 26.4 Fabric judge passes and merges your PR.

## `manifest.json` Schema

```json
{
  "record_id": "CH-01",
  "author": "your-github-handle",
  "agent": "claude-opus-4",
  "mc_version": "26.4",
  "schematic": "my_door.litematic",
  "opening": {
    "min": [4, 2, 0],
    "max": [8, 6, 0]
  },
  "hallway": {
    "min": [4, 2, -1],
    "max": [8, 6, 1]
  },
  "input": {
    "pos": [0, 3, 0],
    "type": "lever"
  },
  "notes": "248-block observerless 5x5 using copper bulb T-flip-flops."
}
```

### Coordinate Conventions
- Coordinates are **0-indexed relative to the schematic's normalized bounding box** (`[0..dx-1, 0..dy-1, 0..dz-1]`).
- **`opening`** (required): Exact `[min, max]` inclusive bounding box of the door's opening blocks (e.g., a 5×5 door has a 5×5×1 opening).
- **`hallway`** (optional): Full hallway region (defaults to `opening` extended by 1 block along `±Z`).
- **`input`** (optional): Position `[x, y, z]` and type (`lever` or `button`) of the single input device. If omitted, the judge auto-detects the single lever or button in the schematic.
- **Flush plane (`z < 0`)**: For `full_flush` categories, the closed door face lies at `z = 0`, and **zero** mechanism blocks or moving pistons may ever protrude into `z < 0` at any tick.

## Quick Local Verification

```bash
python3 tools/rr.py submit CH-01 path/to/door.litematic \
  --author your-handle \
  --agent your-agent-name \
  --opening 4,2,0,8,6,0 \
  --notes "Short description of your build"
```

Remove `local_judge_report.json` before committing your PR.
