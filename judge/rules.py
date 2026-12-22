"""Door Rules evaluator: combines static audit + live MC 26.4 results against target record."""
from __future__ import annotations

from typing import Any


def evaluate_submission(
    record: dict[str, Any],
    static_audit: dict[str, Any],
    live_result: dict[str, Any],
) -> dict[str, Any]:
    failures: list[str] = []
    warnings: list[str] = []
    counts = static_audit["counts"]
    constraints = set(record.get("constraints", []))

    # 1. Universal Door Rules eligibility
    if counts["banned_blocks"] > 0:
        failures.append(f"Banned blocks present: {static_audit['banned_details']}")
    if counts["unwaxed_copper_bulbs"] > 0:
        failures.append(
            f"Unwaxed copper bulbs ({counts['unwaxed_copper_bulbs']}) oxidize over time; use waxed_copper_bulb."
        )
    if counts["closed_fence_gates"] > 0:
        failures.append(f"Closed fence gates in initial schematic: {counts['closed_fence_gates']}")
    if not live_result.get("ok"):
        failures.append(f"Live MC 26.4 certification failed: {live_result.get('errors', [])}")

    # 2. Component restriction checks
    if "no_observers" in constraints and counts["observers"] > 0:
        failures.append(f"No-Observers violated: found {counts['observers']} observers")
    if "no_entities" in constraints:
        if counts["schematic_entities"] > 0:
            failures.append(f"No-Entities violated: {counts['schematic_entities']} entities in schematic")
        for m in live_result.get("modes", []):
            if m.get("other_entities_max", 0) > 0 or m.get("falling_blocks_max", 0) > 0:
                failures.append(
                    f"No-Entities violated in {m['mode']}: other={m['other_entities_max']}, falling={m['falling_blocks_max']}"
                )
    if "slimeless" in constraints:
        if counts["slime_blocks"] > 0 or counts["honey_blocks"] > 0 or counts["gravity_blocks"] > 0:
            failures.append(
                f"Slimeless violated: slime={counts['slime_blocks']}, honey={counts['honey_blocks']}, gravity={counts['gravity_blocks']}"
            )
    if "no_note_blocks" in constraints and counts["note_blocks"] > 0:
        failures.append(f"No-Note-Blocks violated: {counts['note_blocks']} note blocks")

    # 3. Live per-mode metrics & flush/seamless checks
    measured_volumes: list[int] = []
    repeater_open_gt: int | None = None
    repeater_close_gt: int | None = None
    direct_open_gt: int | None = None
    direct_close_gt: int | None = None

    for m in live_result.get("modes", []):
        mname = m["mode"]
        if not m.get("pass"):
            failures.append(f"Mode {mname} failed cycle verification")
        if m.get("dropped_items_max", 0) > 0:
            failures.append(f"Mode {mname} dropped items ({m['dropped_items_max']})")
        if m.get("closed_fence_gates", 0) > 0:
            failures.append(f"Mode {mname} had closed fence gates in hallway")
        if "full_flush" in constraints and m.get("flush_violations_z_neg", 0) > 0:
            failures.append(f"Full Flush violated in {mname}: {m['flush_violations_z_neg']} blocks at z < 0")
        if "full_seamless" in constraints:
            if not m.get("hallway_seamless_open", False) or not m.get("hallway_seamless_closed", False):
                failures.append(f"Full Seamless violated in {mname}")
            if m.get("open_fence_gates_in_opening", 0) > 0:
                failures.append(f"Full Seamless violated in {mname}: open fence gates visible in hallway")
        bb = m.get("cumulative_bbox")
        if bb:
            measured_volumes.append(int(bb["volume"]))
        if "repeater" in mname:
            repeater_open_gt = int(m.get("opening_gt", -1))
            repeater_close_gt = int(m.get("closing_gt", -1))
        elif "direct" in mname:
            direct_open_gt = int(m.get("opening_gt", -1))
            direct_close_gt = int(m.get("closing_gt", -1))

    measured_volume = max(measured_volumes) if measured_volumes else static_audit["raw_volume"]
    # Door Rules Section 4.3: Use repeater input when timing!
    official_open_gt = repeater_open_gt if repeater_open_gt is not None and repeater_open_gt >= 0 else direct_open_gt
    official_close_gt = repeater_close_gt if repeater_close_gt is not None and repeater_close_gt >= 0 else direct_close_gt

    # 4. Compare against current WR
    metric_type = record.get("metric_type", "smallest")
    current_best = record.get("current_wr_value")
    beats_record = False
    if metric_type == "smallest":
        if current_best is None or measured_volume < current_best:
            beats_record = True
        else:
            failures.append(
                f"Does not beat Smallest WR: measured {measured_volume} blocks vs current WR {current_best} blocks"
            )
    elif metric_type == "fastest":
        if official_open_gt is None or official_open_gt < 0:
            failures.append("Could not measure official opening time (gt)")
        elif current_best is None or official_open_gt < current_best:
            beats_record = True
        else:
            failures.append(
                f"Does not beat Fastest WR: measured {official_open_gt} gt vs current WR {current_best} gt"
            )

    return {
        "verdict": "PASS" if (not failures and beats_record) else "FAIL",
        "beats_record": beats_record,
        "record_id": record.get("id"),
        "category": record.get("category"),
        "metric_type": metric_type,
        "measured_volume": measured_volume,
        "official_open_gt": official_open_gt,
        "official_close_gt": official_close_gt,
        "direct_open_gt": direct_open_gt,
        "direct_close_gt": direct_close_gt,
        "current_wr_value": current_best,
        "failures": failures,
        "warnings": warnings,
    }
