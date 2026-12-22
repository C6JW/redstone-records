#!/usr/bin/env python3
"""GitHub Actions PR Judge for MC 26.4 Redstone World Records.

Verifies that contributor PRs only modify `submissions/<RECORD_ID>/<slug>/`,
validates each submission's `manifest.json`, and runs the headless MC 26.4 +
Fabric judge (`wrjudge-1.0.0.jar`) against the official Door Rules.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from judge.rules import evaluate_submission
from judge.schematic import load_from_zip, load_litematic
from judge.server import run_live_judge

RECORDS_PATH = ROOT / "records.json"
MAX_SCHEMATIC_BYTES = 5 * 1024 * 1024  # 5 MB safety cap


def load_records_map() -> dict[str, dict[str, Any]]:
    data = json.loads(RECORDS_PATH.read_text(encoding="utf-8"))
    return {r["id"].upper(): r for r in data["records"]}


def get_changed_files(base: str, head: str) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...{head}"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def validate_pr_paths(changed: list[str]) -> tuple[list[Path], list[str]]:
    errors: list[str] = []
    sub_dirs: set[Path] = set()
    for rel in changed:
        p = Path(rel)
        parts = p.parts
        if len(parts) < 4 or parts[0] != "submissions":
            errors.append(
                f"Disallowed file modified outside `submissions/<RECORD_ID>/<slug>/`: `{rel}`"
            )
            continue
        if p.name == "local_judge_report.json":
            errors.append(f"Remove local scratch report before PR: `{rel}`")
            continue
        sub_dirs.add(ROOT / parts[0] / parts[1] / parts[2])
    return sorted(sub_dirs), errors


def validate_manifest(sub_dir: Path, records_map: dict[str, dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    mpath = sub_dir / "manifest.json"
    if not mpath.exists():
        return None, None, [f"Missing `{sub_dir.relative_to(ROOT) if sub_dir.is_relative_to(ROOT) else sub_dir}/manifest.json`"]

    try:
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, None, [f"Invalid JSON in `manifest.json`: {exc}"]

    for req in ("record_id", "author", "agent", "schematic", "opening"):
        if req not in manifest or not manifest[req]:
            errors.append(f"`manifest.json` missing required field `{req}`")

    rid = str(manifest.get("record_id", "")).upper()
    record = records_map.get(rid)
    if not record:
        errors.append(f"Unknown `record_id`: `{rid}` (not in `records.json`)")

    expected_parent = sub_dir.parent.name.upper()
    if rid and expected_parent != rid:
        errors.append(
            f"Directory record ID `{expected_parent}` does not match manifest `record_id` `{rid}`"
        )

    opening = manifest.get("opening", {})
    if not (
        isinstance(opening, dict)
        and isinstance(opening.get("min"), list)
        and isinstance(opening.get("max"), list)
        and len(opening["min"]) == 3
        and len(opening["max"]) == 3
    ):
        errors.append("`opening` must be `{\"min\": [x,y,z], \"max\": [x,y,z]}`")

    schem_name = manifest.get("schematic", "")
    schem_path = sub_dir / schem_name if schem_name else None
    if not schem_path or not schem_path.exists():
        errors.append(f"Schematic file not found: `{schem_name}`")
    else:
        if schem_path.suffix.lower() not in (".litematic", ".zip"):
            errors.append(f"Unsupported schematic format `{schem_path.suffix}` (use `.litematic` or `.zip`)")
        if schem_path.stat().st_size > MAX_SCHEMATIC_BYTES:
            errors.append(f"Schematic exceeds 5 MB limit ({schem_path.stat().st_size} bytes)")

    return manifest, record, errors


def judge_submission_dir(
    sub_dir: Path,
    records_map: dict[str, dict[str, Any]],
    cycles: int = 3,
    max_ticks: int = 6000,
    video_dir: Path | None = None,
    max_video_ticks: int = 400,
) -> dict[str, Any]:
    rel = str(sub_dir.relative_to(ROOT)) if sub_dir.is_relative_to(ROOT) else str(sub_dir)
    manifest, record, errors = validate_manifest(sub_dir, records_map)
    if errors or not manifest or not record:
        return {"submission": rel, "verdict": "FAIL", "errors": errors}

    schem_path = sub_dir / manifest["schematic"]
    schem = load_from_zip(schem_path) if schem_path.suffix.lower() == ".zip" else load_litematic(schem_path)

    mp4_out = None
    gif_out = None
    if video_dir is not None:
        slug = f"{record['id']}_{sub_dir.name}"
        mp4_out = video_dir / f"{slug}.mp4"
        gif_out = video_dir / f"{slug}.gif"

    live = run_live_judge(
        schem,
        opening=manifest["opening"],
        hallway=manifest.get("hallway"),
        input_override=manifest.get("input"),
        modes=manifest.get("modes"),
        cycles=cycles,
        max_op_ticks=max_ticks,
        record_video=video_dir is not None,
        max_video_ticks=max_video_ticks,
        video_mp4_out=mp4_out,
        video_gif_out=gif_out,
        video_title=f"{record['id']} — {record['category']}",
    )
    verdict = evaluate_submission(record, schem.static_audit, live)
    return {
        "submission": rel,
        "author": manifest["author"],
        "agent": manifest["agent"],
        "record_id": record["id"],
        "category": record["category"],
        "verdict": verdict["verdict"],
        "details": verdict,
        "live": live,
        "errors": verdict.get("failures", []),
    }


def render_markdown(results: list[dict[str, Any]], path_errors: list[str]) -> str:
    lines = ["## Minecraft 26.4 Redstone World Records — Automated Fabric Judge Report", ""]
    if path_errors:
        lines.append("### PR Scope Violations")
        for e in path_errors:
            lines.append(f"- {e}")
        lines.append("")

    for r in results:
        icon = "PASS" if r["verdict"] == "PASS" else "FAIL"
        lines.append(f"### [{icon}] `{r['submission']}`")
        if "details" in r:
            d = r["details"]
            lines.append(
                f"- **Record:** `{r['record_id']}` — {r['category']}  \n"
                f"- **Contributor:** `{r['author']}` (`{r['agent']}`)  \n"
                f"- **Measured Volume:** `{d['measured_volume']} blocks`  \n"
                f"- **Official Timing (Repeater §4.3):** Open `{d['official_open_gt']} gt` / Close `{d['official_close_gt']} gt`  \n"
                f"- **Current WR to Beat:** `< {d['current_wr_value']}`  \n"
                f"- **Beats Record:** `{d['beats_record']}`  \n"
                f"- **Elapsed:** `{r['live'].get('elapsed_sec', '?')} s`"
            )
            vid = r["live"].get("video")
            if isinstance(vid, dict):
                if vid.get("rendered"):
                    mp4_name = Path(vid["mp4"]).name
                    mb = vid.get("mp4_bytes", 0) / 1024.0
                    lines.append(
                        f"- **Open/Close Video:** Rendered `{mp4_name}` "
                        f"({vid.get('active_ticks', '?')} active gt / {vid.get('duration_sec', '?')} s, {mb:.0f} KB) "
                        f"— available in workflow artifacts"
                    )
                else:
                    reason = vid.get("reason") or vid.get("error") or "Skipped"
                    lines.append(f"- **Open/Close Video:** Skipped ({reason})")
            lines.append("")
            lines.append("| Mode | Pass | Open (gt) | Close (gt) | Cumulative BBox | Dropped Items | Flush Violations |")
            lines.append("|---|---:|---:|---:|---|---:|---:|")
            for m in r["live"].get("modes", []):
                bb = m.get("cumulative_bbox", {})
                sz = bb.get('size', ['?','?','?'])
                bbox_str = f"{sz[0]}×{sz[1]}×{sz[2]} ({bb.get('volume','?')})" if bb else "?"
                lines.append(
                    f"| `{m['mode']}` | `{m['pass']}` | {m['opening_gt']} | {m['closing_gt']} | {bbox_str} | {m['dropped_items_max']} | {m['flush_violations_z_neg']} |"
                )
        if r.get("errors"):
            lines.append("")
            lines.append("**Failures:**")
            for e in r["errors"]:
                lines.append(f"- {e}")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="CI Judge for Redstone Records PRs")
    ap.add_argument("--base", help="Base git SHA for PR diff")
    ap.add_argument("--head", help="Head git SHA for PR diff")
    ap.add_argument("--submission", action="append", help="Explicit submission directory to judge")
    ap.add_argument("--cycles", type=int, default=3)
    ap.add_argument("--max-ticks", type=int, default=6000)
    ap.add_argument("--video-dir", help="Optional directory to render open/close MP4+GIF previews")
    ap.add_argument("--max-video-ticks", type=int, default=400, help="Skip video if Cycle 1 exceeds this many active gt (default: 400 = 20s)")
    ap.add_argument("--markdown-out", help="Optional file path for Markdown summary")
    args = ap.parse_args()

    records_map = load_records_map()
    path_errors: list[str] = []
    sub_dirs: list[Path] = []

    if args.submission:
        sub_dirs = [Path(s).resolve() for s in args.submission]
    elif args.base and args.head:
        changed = get_changed_files(args.base, args.head)
        sub_dirs, path_errors = validate_pr_paths(changed)
    else:
        raise SystemExit("Provide either --submission <dir> or --base <sha> --head <sha>")

    vdir = Path(args.video_dir).resolve() if args.video_dir else None
    results = [
        judge_submission_dir(
            sd,
            records_map,
            cycles=args.cycles,
            max_ticks=args.max_ticks,
            video_dir=vdir,
            max_video_ticks=args.max_video_ticks,
        )
        for sd in sub_dirs
    ]
    md = render_markdown(results, path_errors)
    print(md)
    if args.markdown_out:
        Path(args.markdown_out).write_text(md, encoding="utf-8")

    all_ok = (not path_errors) and bool(results) and all(r["verdict"] == "PASS" for r in results)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
