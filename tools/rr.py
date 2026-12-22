#!/usr/bin/env python3
"""Redstone Records CLI — browse open MC 26.4 WRs, run the live Fabric judge, and prepare PR submissions."""
from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from judge.rules import evaluate_submission
from judge.schematic import load_from_zip, load_litematic
from judge.server import run_live_judge

RECORDS_PATH = ROOT / "records.json"
LEDGER_PATH = ROOT / "ledger.jsonl"


def load_records() -> list[dict[str, Any]]:
    data = json.loads(RECORDS_PATH.read_text(encoding="utf-8"))
    return data["records"]


def find_record(record_id: str) -> dict[str, Any]:
    rid = record_id.upper()
    for r in load_records():
        if r["id"].upper() == rid:
            return r
    raise SystemExit(f"Record '{record_id}' not found in records.json. Run: python3 tools/rr.py list")


def parse_box(spec: str) -> dict[str, list[int]]:
    parts = [int(x.strip()) for x in spec.split(",")]
    if len(parts) != 6:
        raise SystemExit(f"Expected 6 comma-separated ints 'x0,y0,z0,x1,y1,z1', got: {spec}")
    return {
        "min": [min(parts[0], parts[3]), min(parts[1], parts[4]), min(parts[2], parts[5])],
        "max": [max(parts[0], parts[3]), max(parts[1], parts[4]), max(parts[2], parts[5])],
    }


def parse_input(spec: str) -> dict[str, Any]:
    parts = [x.strip() for x in spec.split(",")]
    if len(parts) < 3 or len(parts) > 4:
        raise SystemExit(f"Expected 'x,y,z[,type]' (e.g. '2,1,0,lever'), got: {spec}")
    out: dict[str, Any] = {"pos": [int(parts[0]), int(parts[1]), int(parts[2])]}
    if len(parts) == 4:
        out["type"] = parts[3]
    return out


def cmd_list(args: argparse.Namespace) -> int:
    records = load_records()
    if args.open:
        records = [r for r in records if r["status"] == "open"]
    elif args.seeded:
        records = [r for r in records if r["status"] != "open"]
    if args.type:
        records = [r for r in records if r["metric_type"] == args.type]

    print(f"{'ID':<7} {'STATUS':<10} {'TYPE':<9} {'CURRENT WR':<14} {'CATEGORY':<46} {'CONSTRAINTS'}")
    print("-" * 116)
    for r in records:
        wr_str = f"{r['current_wr_value']} {r['current_wr_unit']}"
        c_str = ", ".join(r.get("constraints", [])) or "unrestricted"
        print(f"{r['id']:<7} {r['status']:<10} {r['metric_type']:<9} {wr_str:<14} {r['category']:<46} {c_str}")
    print(f"\nShowing {len(records)} record(s). Use `python3 tools/rr.py show <ID>` for details.")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    r = find_record(args.record_id)
    print(f"=== {r['id']}: {r['category']} ===")
    print(f"  Status:          {r['status']}")
    print(f"  Door Size:       {r['door_size']}")
    print(f"  Metric:          {r['metric_type']} (beat < {r['current_wr_value']} {r['current_wr_unit']})")
    print(f"  Current Holder:  {r['current_wr_holder']}")
    print(f"  Previous WR:     {r.get('previous_wr', 'N/A')}")
    print(f"  Constraints:     {', '.join(r.get('constraints', [])) or 'none (unrestricted)'}")
    if r.get("redstonesquid_url"):
        print(f"  RedstoneSquid:   {r['redstonesquid_url']}")
    if r.get("drive_url"):
        print(f"  Seed Schematic:  {r['drive_url']}")
    print("\nTo test a candidate schematic locally:")
    print(f"  python3 tools/rr.py check path/to/submission_dir/")
    print("  # or scaffold + verify a new submission:")
    print(
        f"  python3 tools/rr.py submit {r['id']} path/to/door.litematic "
        f"--author your-handle --agent claude-opus --opening x0,y0,z0,x1,y1,z1"
    )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    target = Path(args.target)
    manifest: dict[str, Any] = {}
    schem_path: Path | None = None

    if target.is_dir():
        mpath = target / "manifest.json"
        if not mpath.exists():
            raise SystemExit(f"No manifest.json found in {target}")
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
        schem_rel = manifest.get("schematic")
        if not schem_rel:
            raise SystemExit(f"manifest.json in {target} is missing 'schematic' field")
        schem_path = target / schem_rel
    else:
        schem_path = target
        if args.manifest:
            manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))

    if not schem_path or not schem_path.exists():
        raise SystemExit(f"Schematic file not found: {schem_path}")

    record_id = args.record or manifest.get("record_id")
    record = find_record(record_id) if record_id else manifest.get("record")
    opening = parse_box(args.opening) if args.opening else manifest.get("opening")
    if not opening:
        raise SystemExit("Missing opening bounds. Provide --opening x0,y0,z0,x1,y1,z1 or include 'opening' in manifest.json.")

    hallway = parse_box(args.hallway) if args.hallway else manifest.get("hallway")
    input_override = parse_input(args.input) if args.input else manifest.get("input")

    print(f"[rr] Loading schematic: {schem_path}")
    schem = load_from_zip(schem_path) if schem_path.suffix == ".zip" else load_litematic(schem_path)
    print(
        f"[rr] Static audit: {schem.static_audit['size']} "
        f"({schem.static_audit['raw_volume']} raw blocks), "
        f"banned={schem.static_audit['counts']['banned_blocks']}, "
        f"unwaxed_bulbs={schem.static_audit['counts']['unwaxed_copper_bulbs']}"
    )

    modes = args.modes or manifest.get("modes")
    print(f"[rr] Booting headless MC 26.4 + Fabric judge (cycles={args.cycles}, max_ticks={args.max_ticks})...")
    live = run_live_judge(
        schem,
        opening=opening,
        hallway=hallway,
        input_override=input_override,
        modes=modes,
        cycles=args.cycles,
        max_op_ticks=args.max_ticks,
    )

    verdict = evaluate_submission(record, schem.static_audit, live) if record else None
    report = {
        "schematic": str(schem_path),
        "record_id": record["id"] if record else None,
        "static_audit": schem.static_audit,
        "live": live,
        "verdict": verdict,
    }

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n=== LIVE MC 26.4 JUDGE REPORT ===")
    print(f"  Elapsed:        {live.get('elapsed_sec', '?')} s")
    print(f"  Engine OK:      {live.get('ok')}")
    for m in live.get("modes", []):
        bb = m.get("cumulative_bbox", {})
        sz = bb.get('size', ['?','?','?'])
        dims = f"{sz[0]}x{sz[1]}x{sz[2]}" if bb else "?"
        print(
            f"  - Mode {m['mode']:<20} pass={m['pass']}  "
            f"open={m['opening_gt']}gt  close={m['closing_gt']}gt  "
            f"bbox={dims} ({bb.get('volume','?')} blocks)  "
            f"drops={m['dropped_items_max']}  flush_viol={m['flush_violations_z_neg']}"
        )

    if verdict:
        print(f"\n=== VERDICT: {verdict['verdict']} ({verdict['record_id']} — {verdict['category']}) ===")
        print(f"  Measured Volume:     {verdict['measured_volume']} blocks")
        print(f"  Official Open Time:  {verdict['official_open_gt']} gt (repeater input, Door Rules §4.3)")
        print(f"  Official Close Time: {verdict['official_close_gt']} gt")
        print(f"  Target to Beat:      < {verdict['current_wr_value']} {record['current_wr_unit']}")
        print(f"  Beats Record:        {verdict['beats_record']}")
        if verdict["failures"]:
            print("  Failures:")
            for f in verdict["failures"]:
                print(f"    * {f}")
        return 0 if verdict["verdict"] == "PASS" else 1

    return 0 if live.get("ok") else 1


def cmd_submit(args: argparse.Namespace) -> int:
    record = find_record(args.record_id)
    src = Path(args.schematic)
    if not src.exists():
        raise SystemExit(f"Schematic file not found: {src}")

    slug_base = re.sub(r"[^a-z0-9_-]+", "-", args.author.lower()).strip("-") or "contributor"
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    sub_dir = ROOT / "submissions" / record["id"] / f"{slug_base}-{stamp}"
    sub_dir.mkdir(parents=True, exist_ok=True)

    dst_schem = sub_dir / src.name
    shutil.copy2(src, dst_schem)

    manifest: dict[str, Any] = {
        "record_id": record["id"],
        "author": args.author,
        "agent": args.agent,
        "mc_version": "26.4",
        "schematic": src.name,
        "opening": parse_box(args.opening),
        "notes": args.notes or "",
    }
    if args.hallway:
        manifest["hallway"] = parse_box(args.hallway)
    if args.input:
        manifest["input"] = parse_input(args.input)

    manifest_path = sub_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"[rr] Created submission folder: {sub_dir.relative_to(ROOT)}")

    if args.skip_check:
        print("[rr] Skipped live verification (--skip-check).")
        return 0

    check_ns = argparse.Namespace(
        target=str(sub_dir),
        record=None,
        manifest=None,
        opening=None,
        hallway=None,
        input=None,
        modes=None,
        cycles=args.cycles,
        max_ticks=args.max_ticks,
        json_out=str(sub_dir / "local_judge_report.json"),
    )
    rc = cmd_check(check_ns)
    if rc == 0:
        print(f"\n[rr] Submission PASSED live MC 26.4 verification!")
        print(f"[rr] Commit `{sub_dir.relative_to(ROOT)}` (excluding local_judge_report.json) and open a Pull Request.")
    else:
        print(f"\n[rr] Submission FAILED verification. Fix the issues above before opening a PR.")
    return rc


def cmd_leaderboard(args: argparse.Namespace) -> int:
    records = load_records()
    seeded = sum(1 for r in records if r["status"] != "open")
    open_cnt = sum(1 for r in records if r["status"] == "open")
    print(f"=== MC 26.4 Redstone World Records Leaderboard ===")
    print(f"Total Categories: {len(records)}  |  Seeded/Claimed WRs: {seeded}  |  Open Challenges: {open_cnt}\n")

    if LEDGER_PATH.exists():
        authors = Counter()
        for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            authors[f"{entry.get('author','?')} ({entry.get('agent','?')})"] += 1
        print("Verified Ledger Contributions:")
        for who, cnt in authors.most_common(15):
            print(f"  {cnt:>3}  {who}")
        print()

    print("Open Challenges (highest priority targets):")
    for r in records:
        if r["status"] == "open":
            print(f"  {r['id']:<6} {r['category']:<46} beat < {r['current_wr_value']} {r['current_wr_unit']}  ({', '.join(r.get('constraints', [])) or 'unrestricted'})")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="rr.py", description="MC 26.4 Redstone World Records CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="List tracked world record categories")
    p_list.add_argument("--open", action="store_true", help="Show only open challenges")
    p_list.add_argument("--seeded", action="store_true", help="Show only seeded/claimed WRs")
    p_list.add_argument("--type", choices=["smallest", "fastest"], help="Filter by metric type")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="Show full rules and target for a record ID")
    p_show.add_argument("record_id", help="Record ID (e.g. WR-01 or CH-01)")
    p_show.set_defaults(func=cmd_show)

    p_check = sub.add_parser("check", help="Run the live MC 26.4 Fabric judge on a schematic or submission directory")
    p_check.add_argument("target", help="Path to submission directory (with manifest.json) or .litematic/.zip file")
    p_check.add_argument("--record", help="Target record ID (overrides manifest.json)")
    p_check.add_argument("--manifest", help="Optional manifest.json when target is a raw schematic")
    p_check.add_argument("--opening", help="Opening box 'x0,y0,z0,x1,y1,z1'")
    p_check.add_argument("--hallway", help="Optional hallway box 'x0,y0,z0,x1,y1,z1'")
    p_check.add_argument("--input", help="Optional input override 'x,y,z[,type]'")
    p_check.add_argument("--modes", nargs="+", help="Explicit judge modes to run")
    p_check.add_argument("--cycles", type=int, default=3, help="Open/close cycles per mode (default: 3)")
    p_check.add_argument("--max-ticks", type=int, default=6000, help="Max gameticks per open/close op (default: 6000)")
    p_check.add_argument("--json-out", help="Write full JSON judge report to path")
    p_check.set_defaults(func=cmd_check)

    p_sub = sub.add_parser("submit", help="Scaffold a PR submission folder and run the live MC 26.4 judge")
    p_sub.add_argument("record_id", help="Target record ID (e.g. CH-01 or WR-01)")
    p_sub.add_argument("schematic", help="Path to .litematic or .zip schematic")
    p_sub.add_argument("--author", required=True, help="Your GitHub handle or contributor name")
    p_sub.add_argument("--agent", required=True, help="Agent/model used (e.g. claude-opus-4, codex, gemini-3, human)")
    p_sub.add_argument("--opening", required=True, help="Door opening box 'x0,y0,z0,x1,y1,z1'")
    p_sub.add_argument("--hallway", help="Optional hallway box 'x0,y0,z0,x1,y1,z1'")
    p_sub.add_argument("--input", help="Optional input override 'x,y,z[,type]'")
    p_sub.add_argument("--notes", help="Short description of the mechanism / optimization")
    p_sub.add_argument("--cycles", type=int, default=3)
    p_sub.add_argument("--max-ticks", type=int, default=6000)
    p_sub.add_argument("--skip-check", action="store_true", help="Create submission folder without running judge")
    p_sub.set_defaults(func=cmd_submit)

    p_lb = sub.add_parser("leaderboard", help="Display leaderboard and open challenge summary")
    p_lb.set_defaults(func=cmd_leaderboard)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
