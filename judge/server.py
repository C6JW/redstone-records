"""Headless Minecraft 26.4 + Fabric judge runner."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

from .schematic import ParsedSchematic, infer_input_config

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_ROOT / ".cache"
RUN_DIR = CACHE_DIR / "run"

MC_VERSION = "26.4"
FABRIC_LOADER = "0.20.1"
FABRIC_INSTALLER = "1.0.3"
FABRIC_API_VERSION = "0.169.4+26.4"


def find_java() -> str:
    for candidate in (
        os.environ.get("JAVA_HOME", "") + "/bin/java",
        "/usr/lib/jvm/java-25-openjdk/bin/java",
        "/usr/lib/jvm/java-21-openjdk/bin/java",
        shutil.which("java") or "",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    raise RuntimeError("Java 21+ / Java 25 not found. Install OpenJDK 25.")


def ensure_toolchain() -> Path:
    """Verify (or build) the MC 26.4 + Fabric + wrjudge.jar runtime."""
    mod_jar = RUN_DIR / "mods" / "wrjudge-1.0.0.jar"
    if not mod_jar.is_file():
        build_sh = REPO_ROOT / "judge-mod" / "build.sh"
        subprocess.run(["bash", str(build_sh)], check=True)
    if not (RUN_DIR / "fabric-server-launch.jar").is_file():
        raise RuntimeError(
            f"MC 26.4 Fabric server not initialized in {RUN_DIR}. Run `bash scripts/setup.sh` first."
        )
    return mod_jar


def _ensure_void_server_properties() -> None:
    props_path = RUN_DIR / "server.properties"
    lines = [
        "accepts-transfers=false",
        "allow-nether=false",
        "difficulty=peaceful",
        "enable-command-block=false",
        "enable-rcon=false",
        "gamemode=creative",
        "generate-structures=false",
        "generator-settings={\"layers\"\\:[],\"biome\"\\:\"minecraft\\:the_void\"}",
        "level-name=wrjudge_world",
        "level-type=minecraft\\:flat",
        "max-players=1",
        "motd=Redstone Records Judge",
        "online-mode=false",
        "pause-when-empty-seconds=0",
        "pvp=false",
        "server-port=25599",
        "simulation-distance=10",
        "spawn-monsters=false",
        "spawn-protection=0",
        "sync-chunk-writes=false",
        "view-distance=10",
    ]
    props_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (RUN_DIR / "eula.txt").write_text("eula=true\n", encoding="utf-8")


def run_live_judge(
    schem: ParsedSchematic,
    opening: dict[str, list[int]],
    hallway: dict[str, list[int]] | None = None,
    input_override: dict[str, Any] | None = None,
    modes: list[str] | None = None,
    cycles: int = 3,
    settle_ticks: int = 40,
    max_op_ticks: int = 6000,
    wall_blocks: list[dict[str, Any]] | None = None,
    timeout_sec: int = 180,
    record_video: bool = False,
    max_video_ticks: int = 400,
    video_mp4_out: str | Path | None = None,
    video_gif_out: str | Path | None = None,
    video_title: str = "Redstone Door",
) -> dict[str, Any]:
    ensure_toolchain()
    _ensure_void_server_properties()

    inp = infer_input_config(schem, input_override)
    if modes is None:
        modes = ["naked_direct", "naked_repeater"] if inp.get("repeater_pos") else ["naked_direct"]

    with tempfile.TemporaryDirectory(prefix="wrjudge_") as td:
        td_path = Path(td)
        job_path = td_path / "job.json"
        result_path = td_path / "result.json"

        job = {
            "result_path": str(result_path),
            "origin": [1000, 100, 1000],
            "dimensions": list(schem.size),
            "blocks": [
                {
                    "x": b.x,
                    "y": b.y,
                    "z": b.z,
                    "state": b.state_str,
                    "nbt": b.nbt_snbt,
                }
                for b in schem.blocks
            ],
            "opening": opening,
            "hallway": hallway or opening,
            "input": inp,
            "modes": modes,
            "cycles": cycles,
            "settle_ticks": settle_ticks,
            "max_op_ticks": max_op_ticks,
            "wall_blocks": wall_blocks or [],
            "record_video": bool(record_video or video_mp4_out is not None),
            "max_video_ticks": int(max_video_ticks),
            "video_trace_path": str(td_path / "video_trace.json") if (record_video or video_mp4_out is not None) else None,
        }
        job_path.write_text(json.dumps(job), encoding="utf-8")

        java = find_java()
        cmd = [
            java,
            "-Xmx2G",
            f"-Dwrjudge.job={job_path}",
            "-jar",
            "fabric-server-launch.jar",
            "nogui",
        ]
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            cwd=str(RUN_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_sec,
        )
        if not result_path.is_file():
            tail = "\n".join(proc.stdout.splitlines()[-40:])
            raise RuntimeError(
                f"wrjudge did not produce result.json (exit={proc.returncode}). Log tail:\n{tail}"
            )
        res = json.loads(result_path.read_text(encoding="utf-8"))
        res["elapsed_sec"] = round(time.monotonic() - t0, 2)
        if video_mp4_out is not None:
            trace_file = td_path / "video_trace.json"
            if res.get("video_trace_written") and trace_file.is_file():
                from .video import render_video_from_trace
                res["video"] = render_video_from_trace(
                    trace_file,
                    video_mp4_out,
                    gif_out=video_gif_out,
                    title=video_title,
                )
            else:
                res["video"] = {
                    "rendered": False,
                    "skipped": True,
                    "reason": res.get("video_skip_reason") or "Cycle did not complete within video tick limit",
                }
        return res
