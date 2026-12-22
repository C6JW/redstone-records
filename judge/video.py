"""Headless 3D axonometric open/close video renderer for MC 26.4 Redstone Records.

Reads the compact tick-diff trace exported by WrJudgeMod (`video_trace.json`)
and renders a crisp 20 fps MP4 (and optional GIF preview) using Pillow + ffmpeg,
with zero Minecraft client or GPU required.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFont = None  # type: ignore

# (R, G, B, alpha) base colors for Minecraft redstone blocks
BLOCK_COLORS: dict[str, tuple[int, int, int, int]] = {
    "smooth_stone": (168, 170, 174, 255),
    "smooth_stone_slab": (156, 158, 162, 235),
    "stone": (132, 134, 138, 255),
    "cobblestone": (122, 122, 122, 255),
    "iron_block": (222, 224, 228, 255),
    "gold_block": (245, 206, 66, 255),
    "diamond_block": (98, 224, 218, 255),
    "emerald_block": (64, 214, 108, 255),
    "obsidian": (44, 34, 62, 255),
    "crying_obsidian": (66, 38, 98, 255),
    "slime_block": (118, 206, 94, 210),
    "honey_block": (238, 168, 42, 215),
    "redstone_block": (214, 42, 34, 255),
    "piston": (152, 146, 132, 255),
    "piston_on": (168, 160, 142, 255),
    "sticky_piston": (134, 168, 110, 255),
    "sticky_piston_on": (146, 184, 118, 255),
    "piston_head": (188, 156, 102, 255),
    "moving_piston": (196, 196, 206, 190),
    "observer": (92, 94, 102, 255),
    "observer_on": (212, 86, 64, 255),
    "target": (224, 196, 184, 255),
    "target_on": (242, 112, 92, 255),
    "note_block": (124, 84, 58, 255),
    "note_block_on": (164, 106, 68, 255),
    "hopper": (88, 90, 96, 255),
    "dropper": (114, 116, 120, 255),
    "dispenser": (114, 116, 120, 255),
    "furnace": (108, 108, 112, 255),
    "barrel": (132, 98, 66, 255),
    "chest": (168, 122, 58, 255),
    "composter": (146, 104, 62, 255),
    "redstone_wire": (110, 22, 22, 220),
    "redstone_wire_on": (255, 56, 44, 255),
    "repeater": (136, 134, 138, 230),
    "repeater_on": (248, 86, 66, 255),
    "comparator": (142, 136, 142, 230),
    "comparator_on": (252, 96, 76, 255),
    "redstone_torch": (118, 38, 30, 230),
    "redstone_torch_on": (255, 92, 52, 255),
    "redstone_wall_torch": (118, 38, 30, 230),
    "redstone_wall_torch_on": (255, 92, 52, 255),
    "lever": (142, 116, 86, 240),
    "lever_on": (255, 196, 64, 255),
    "oak_fence_gate": (176, 142, 88, 180),
    "waxed_copper_bulb": (166, 102, 74, 255),
    "waxed_copper_bulb_on": (255, 188, 92, 255),
    "redstone_lamp": (104, 72, 48, 255),
    "redstone_lamp_on": (255, 226, 146, 255),
    "glass": (196, 226, 240, 110),
    "tinted_glass": (72, 66, 84, 150),
    "powered_rail": (152, 122, 76, 220),
    "powered_rail_on": (255, 96, 62, 255),
    "activator_rail": (142, 114, 96, 220),
    "activator_rail_on": (255, 86, 62, 255),
    "detector_rail": (142, 114, 96, 220),
    "detector_rail_on": (255, 86, 62, 255),
    "rail": (146, 134, 116, 210),
    "glazed_terracotta": (96, 168, 182, 255),
    "white_wool": (236, 238, 242, 255),
    "red_wool": (182, 52, 48, 255),
    "blue_wool": (58, 86, 178, 255),
    "lime_wool": (112, 192, 58, 255),
    "yellow_wool": (236, 206, 56, 255),
    "orange_wool": (232, 132, 48, 255),
    "light_blue_wool": (92, 174, 226, 255),
    "magenta_wool": (196, 78, 182, 255),
    "purple_wool": (132, 62, 184, 255),
    "cyan_wool": (48, 148, 158, 255),
    "green_wool": (82, 124, 48, 255),
    "pink_wool": (236, 146, 172, 255),
    "gray_wool": (78, 82, 88, 255),
    "light_gray_wool": (154, 156, 158, 255),
    "black_wool": (36, 38, 44, 255),
}

SMALL_BLOCKS = {
    "redstone_wire", "redstone_wire_on",
    "repeater", "repeater_on",
    "comparator", "comparator_on",
    "redstone_torch", "redstone_torch_on",
    "redstone_wall_torch", "redstone_wall_torch_on",
    "lever", "lever_on",
    "rail", "powered_rail", "powered_rail_on",
    "activator_rail", "activator_rail_on",
    "detector_rail", "detector_rail_on",
    "oak_fence_gate", "smooth_stone_slab",
}


def _color_for(name: str) -> tuple[int, int, int, int]:
    if name in BLOCK_COLORS:
        return BLOCK_COLORS[name]
    base = name[:-3] if name.endswith("_on") else name
    if base in BLOCK_COLORS:
        r, g, b, a = BLOCK_COLORS[base]
        if name.endswith("_on"):
            return (min(255, r + 40), min(255, g + 30), min(255, b + 20), a)
        return (r, g, b, a)
    if "concrete" in base or "wool" in base or "terracotta" in base:
        return (148, 158, 172, 255)
    if "glass" in base:
        return (190, 222, 238, 110)
    if "slab" in base:
        return (152, 154, 158, 235)
    if "fence_gate" in base:
        return (176, 142, 88, 180)
    if "button" in base or "lever" in base:
        return (206, 182, 92, 240)
    if "copper_bulb" in base:
        return (255, 188, 92, 255) if name.endswith("_on") else (166, 102, 74, 255)
    return (144, 148, 156, 255)


def _shade(rgb: tuple[int, int, int, int], factor: float) -> tuple[int, int, int, int]:
    r, g, b, a = rgb
    return (
        max(0, min(255, int(r * factor))),
        max(0, min(255, int(g * factor))),
        max(0, min(255, int(b * factor))),
        a,
    )


def _make_cube_sprite(
    color: tuple[int, int, int, int],
    ux: int,
    uy: int,
    uz: int,
    vz: int,
    thin: bool = False,
) -> "Image.Image":
    """Pre-render a single shaded 3/4 axonometric block sprite."""
    w = ux + uz + 2
    h = uy + vz + 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Origin (0, vz) is top-left of the front face
    y_top = vz + (uy // 2 if thin else 0)
    y_bot = vz + uy
    x0, x1 = 0, ux
    x0b, x1b = uz, ux + uz
    y_top_b = y_top - vz
    y_bot_b = y_bot - vz

    c_top = _shade(color, 1.06)
    c_front = _shade(color, 0.88)
    c_right = _shade(color, 0.66)
    c_edge = _shade(color, 0.42)

    # Top face
    draw.polygon([(x0, y_top), (x1, y_top), (x1b, y_top_b), (x0b, y_top_b)], fill=c_top, outline=c_edge)
    # Right face
    draw.polygon([(x1, y_top), (x1b, y_top_b), (x1b, y_bot_b), (x1, y_bot)], fill=c_right, outline=c_edge)
    # Front face (z-facing, directly faces viewer)
    draw.polygon([(x0, y_top), (x1, y_top), (x1, y_bot), (x0, y_bot)], fill=c_front, outline=c_edge)
    return img


def render_video_from_trace(
    trace_path: Path | str,
    mp4_out: Path | str,
    *,
    gif_out: Path | str | None = None,
    title: str = "Redstone Door",
    fps: int = 20,
    max_width: int = 960,
    max_height: int = 640,
) -> dict[str, Any]:
    """Render MP4 (and optional GIF) from a WrJudgeMod video_trace.json."""
    if Image is None:
        return {"rendered": False, "error": "Pillow (PIL) is not installed"}
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"rendered": False, "error": "ffmpeg is not installed"}

    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    palette: list[str] = trace["palette"]
    initial: list[list[int]] = trace["initial"]
    frames: list[dict[str, Any]] = trace["frames"]
    opening = trace["opening"]
    omin = opening["min"]
    omax = opening["max"]

    if not frames:
        return {"rendered": False, "error": "No frames recorded in trace"}

    # Determine tight bounding box across initial + all changes
    xs = [b[0] for b in initial] + [omin[0], omax[0]]
    ys = [b[1] for b in initial] + [omin[1], omax[1]]
    zs = [b[2] for b in initial] + [omin[2], omax[2]]
    for fr in frames:
        for c in fr.get("c", []):
            if c[3] != 0:
                xs.append(c[0])
                ys.append(c[1])
                zs.append(c[2])

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    span_x = max(1, max_x - min_x + 1)
    span_y = max(1, max_y - min_y + 1)
    span_z = max(1, max_z - min_z + 1)

    hud_h = 54
    pad = 28
    avail_w = max_width - 2 * pad
    avail_h = max_height - hud_h - 2 * pad

    # 3/4 axonometric projection: ux=s, uy=s, uz=0.45*s, vz=0.35*s
    # Total projected width  = (span_x + 0.45 * span_z) * s
    # Total projected height = (span_y + 0.35 * span_z) * s
    s_w = avail_w / (span_x + 0.45 * span_z)
    s_h = avail_h / (span_y + 0.35 * span_z)
    s = max(4, min(28, int(math.floor(min(s_w, s_h)))))
    ux = s
    uy = s
    uz = max(2, int(round(s * 0.45)))
    vz = max(2, int(round(s * 0.35)))

    proj_w = span_x * ux + span_z * uz
    proj_h = span_y * uy + span_z * vz
    # H.264 requires even dimensions
    canvas_w = max(480, int(proj_w + 2 * pad))
    canvas_h = max(320, int(proj_h + hud_h + 2 * pad))
    canvas_w += canvas_w % 2
    canvas_h += canvas_h % 2

    off_x = (canvas_w - proj_w) // 2
    off_y = hud_h + (canvas_h - hud_h - proj_h) // 2 + proj_h

    def project(rx: int, ry: int, rz: int) -> tuple[int, int]:
        # Returns top-left corner for sprite at (rx, ry, rz)
        px = off_x + (rx - min_x) * ux + (rz - min_z) * uz
        py = off_y - (ry - min_y + 1) * uy - (rz - min_z + 1) * vz
        return px, py

    # Pre-render sprites for every palette entry
    sprites: dict[int, Image.Image] = {}
    opaque_ids: set[int] = set()
    for idx, name in enumerate(palette):
        if idx == 0:
            continue
        col = _color_for(name)
        thin = name in SMALL_BLOCKS
        sprites[idx] = _make_cube_sprite(col, ux, uy, uz, vz, thin=thin)
        if col[3] >= 250 and not thin:
            opaque_ids.add(idx)

    # Build initial world dict
    blocks: dict[tuple[int, int, int], int] = {}
    for x, y, z, pid in initial:
        if pid != 0:
            blocks[(x, y, z)] = pid

    bg_color = (18, 22, 30)
    hud_bg = (26, 32, 44)
    try:
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16)
        font_meta = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 14)
    except Exception:
        font_title = ImageFont.load_default()
        font_meta = ImageFont.load_default()

    # Pre-compute doorway aperture screen rectangle on z = omin[2]
    ap_x0, ap_y0 = project(omin[0], omax[1], omin[2])
    ap_x1, ap_y1 = project(omax[0], omin[1], omin[2])
    ap_rect = (ap_x0, ap_y0 + vz, ap_x1 + ux, ap_y1 + vz + uy)

    mp4_path = Path(mp4_out)
    mp4_path.parent.mkdir(parents=True, exist_ok=True)

    # Prepend 8 hold frames of initial state so video opens cleanly
    render_seq: list[tuple[str, int, bool, list[list[int]]]] = []
    init_phase = "open" if trace.get("initial_state") == "open" else "closed"
    for _ in range(8):
        render_seq.append((init_phase, 0, True, []))
    for fr in frames:
        render_seq.append((fr["op"], int(fr["op_gt"]), bool(fr.get("settled", False)), fr.get("c", [])))
    # Add 6 trailing hold frames
    if frames:
        last = frames[-1]
        for _ in range(6):
            render_seq.append((last["op"], int(last["op_gt"]), True, []))

    total_frames = len(render_seq)

    ff_cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{canvas_w}x{canvas_h}",
        "-r", str(fps),
        "-i", "-",
        "-an",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", "fast",
        "-crf", "23",
        "-movflags", "+faststart",
        str(mp4_path),
    ]
    proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for fi, (phase, op_gt, settled, changes) in enumerate(render_seq):
            for x, y, z, pid in changes:
                if pid == 0:
                    blocks.pop((x, y, z), None)
                else:
                    blocks[(x, y, z)] = pid

            canvas = Image.new("RGB", (canvas_w, canvas_h), bg_color)
            draw = ImageDraw.Draw(canvas)

            # Subtle doorway floor/frame reference behind blocks
            draw.rectangle(ap_rect, outline=(56, 189, 248), width=2)

            # Occlusion-culled back-to-front painter's order: z desc, y asc, x asc
            visible: list[tuple[int, int, int, int]] = []
            for (x, y, z), pid in blocks.items():
                if (
                    blocks.get((x, y, z - 1), 0) in opaque_ids
                    and blocks.get((x, y + 1, z), 0) in opaque_ids
                    and blocks.get((x + 1, y, z), 0) in opaque_ids
                ):
                    continue
                visible.append((x, y, z, pid))
            visible.sort(key=lambda t: (-t[2], t[1], t[0]))

            for x, y, z, pid in visible:
                sp = sprites.get(pid)
                if sp is not None:
                    px, py = project(x, y, z)
                    canvas.paste(sp, (px, py), sp)

            # Re-draw crisp front doorway aperture outline on top
            draw.rectangle(ap_rect, outline=(56, 189, 248), width=2)

            # HUD header bar
            draw.rectangle((0, 0, canvas_w, hud_h), fill=hud_bg)
            draw.line((0, hud_h - 1, canvas_w, hud_h - 1), fill=(52, 64, 84), width=1)
            draw.text((14, 10), title[:64], fill=(238, 242, 248), font=font_title)

            if phase == "open":
                badge_txt = "OPEN" if settled else "OPENING"
                badge_col = (34, 197, 94) if settled else (56, 189, 248)
            else:
                badge_txt = "CLOSED" if settled else "CLOSING"
                badge_col = (148, 163, 184) if settled else (251, 146, 60)

            timer_txt = f"{badge_txt:<7s}  {op_gt:3d} gt ({op_gt / 20.0:4.2f}s)"
            draw.text((14, 31), timer_txt, fill=badge_col, font=font_meta)

            # Progress bar along bottom of HUD
            prog_w = int(canvas_w * (fi + 1) / max(1, total_frames))
            draw.rectangle((0, hud_h - 3, prog_w, hud_h - 1), fill=badge_col)

            proc.stdin.write(canvas.tobytes())
    finally:
        proc.stdin.close()
        rc = proc.wait()

    if rc != 0 or not mp4_path.is_file():
        return {"rendered": False, "error": f"ffmpeg failed with exit code {rc}"}

    result: dict[str, Any] = {
        "rendered": True,
        "mp4": str(mp4_path),
        "mp4_bytes": mp4_path.stat().st_size,
        "frames": total_frames,
        "active_ticks": trace.get("active_ticks", len(frames)),
        "duration_sec": round(total_frames / fps, 2),
        "resolution": [canvas_w, canvas_h],
    }

    if gif_out is not None:
        gif_path = Path(gif_out)
        gif_path.parent.mkdir(parents=True, exist_ok=True)
        gif_w = min(560, canvas_w)
        vf = f"fps=10,scale={gif_w}:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=96[p];[s1][p]paletteuse=dither=bayer"
        gif_rc = subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", str(mp4_path), "-vf", vf, str(gif_path)],
            check=False,
        ).returncode
        if gif_rc == 0 and gif_path.is_file():
            result["gif"] = str(gif_path)
            result["gif_bytes"] = gif_path.stat().st_size

    return result
