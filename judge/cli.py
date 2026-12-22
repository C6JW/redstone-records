"""CLI for running the MC 26.4 Redstone World Records Judge directly."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .rules import evaluate_submission
from .schematic import load_from_zip, load_litematic
from .server import run_live_judge


def main() -> int:
    ap = argparse.ArgumentParser(description="MC 26.4 Redstone World Records Judge")
    ap.add_argument("schematic", help="Path to .litematic or .zip")
    ap.add_argument("--manifest", help="Optional manifest.json describing opening/hallway/input")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--max-ticks", type=int, default=6000)
    ap.add_argument("--modes", nargs="+", default=None)
    ap.add_argument("--json-out", help="Optional path to write JSON report")
    args = ap.parse_args()

    p = Path(args.schematic)
    schem = load_from_zip(p) if p.suffix == ".zip" else load_litematic(p)

    manifest = json.loads(Path(args.manifest).read_text()) if args.manifest else {}
    opening = manifest.get("opening")
    if not opening:
        raise SystemExit("Provide --manifest with opening bounds {'min':[x,y,z],'max':[x,y,z]}")

    live = run_live_judge(
        schem,
        opening=opening,
        hallway=manifest.get("hallway"),
        input_override=manifest.get("input"),
        modes=args.modes or manifest.get("modes"),
        cycles=args.cycles,
        max_op_ticks=args.max_ticks,
    )
    report = {"static_audit": schem.static_audit, "live": live}
    if "record" in manifest:
        report["verdict"] = evaluate_submission(manifest["record"], schem.static_audit, live)

    txt = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(txt, encoding="utf-8")
    print(txt)
    return 0 if live.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
