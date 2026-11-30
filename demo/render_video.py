"""Render demo.mp4 from a recorded terminal session.

Reads ``demo/session.typescript`` (recorded with ``script -qec``),
replays the real recorded output as terminal frames, and encodes
with ffmpeg. Nothing on screen is staged: every line comes from the
typescript; the renderer only paces it so a viewer can read it.

Usage (from the project root):
    python3 demo/render_video.py [typescript] [output.mp4]

Layout: 1280x720, DejaVu Sans Mono, dark terminal, 10 fps.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
BG = (13, 17, 23)
HEADER_BG = (22, 27, 34)
TEXT = (201, 209, 217)
DIM = (139, 148, 158)
GREEN = (126, 231, 135)
RED = (255, 123, 114)
CYAN = (121, 192, 255)
FPS = 10

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b.")
COLS = 80


def load_lines(path: str) -> list[str]:
    raw = open(path, encoding="utf-8", errors="replace").read()
    raw = ANSI_RE.sub("", raw)
    lines = []
    for raw_line in raw.splitlines():
        line = raw_line.replace("\r", "").rstrip()
        if line.startswith("Script started") or line.startswith("Script done"):
            continue
        lines.append(line)
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def font_for_size(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", size)


def fit_font() -> tuple[ImageFont.FreeTypeFont, int, int]:
    """Largest font where COLS chars fit in W-60, returning font,
    line height and visible rows."""
    for size in range(22, 10, -1):
        font = font_for_size(size)
        if font.getlength("M" * COLS) <= W - 60:
            lh = int(size * 1.4)
            rows = (H - 44 - 32 - 24) // lh
            return font, lh, rows
    raise RuntimeError("no fitting font size")


def line_color(line: str) -> tuple[int, int, int]:
    if ("QUARANTINED" in line or "KILL" in line
            or '"halted_by_killswitch": true' in line):
        return RED
    if any(k in line for k in ("=== DIGEST", "calendar.book",
                               "send_reply", "run complete")):
        return GREEN
    if line.startswith("SCENE") or line.startswith("END —"):
        return CYAN
    return TEXT


def wrap(line: str) -> list[str]:
    if len(line) <= COLS:
        return [line]
    return textwrap.wrap(line, COLS, break_long_words=True,
                         break_on_hyphens=False) or [""]


def draw_frame(draw: ImageDraw.ImageDraw, font, lh, rows,
               screen: list[str], scene: str, clock: float) -> None:
    draw.rectangle([0, 0, W, 44], fill=HEADER_BG)
    draw.text((20, 12), "Inbox Gatekeeper — demo (real run, mock mode)",
              font=font, fill=TEXT)
    draw.text((W - 20 - font.getlength(scene), 12), scene,
              font=font, fill=DIM)
    y = 44 + 12
    for line in screen[-rows:]:
        draw.text((30, y), line, font=font, fill=line_color(line))
        y += lh
    draw.rectangle([0, H - 32, W, H], fill=HEADER_BG)
    draw.text((20, H - 26), "Agentware 2026 · T1 · cost $0.00",
              font=font, fill=DIM)
    stamp = f"{int(clock // 60)}:{int(clock % 60):02d}"
    draw.text((W - 20 - font.getlength(stamp), H - 26), stamp,
              font=font, fill=DIM)


def draw_card(font, title: str, sub: str, clock: float) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    big = font_for_size(40)
    small = font_for_size(20)
    draw.text(((W - big.getlength(title)) // 2, H // 2 - 70), title,
              font=big, fill=TEXT)
    draw.text(((W - small.getlength(sub)) // 2, H // 2 + 10), sub,
              font=small, fill=CYAN)
    draw.rectangle([0, H - 32, W, H], fill=HEADER_BG)
    draw.text((20, H - 26), "Agentware 2026 · T1 · cost $0.00",
              font=small, fill=DIM)
    stamp = f"{int(clock // 60)}:{int(clock % 60):02d}"
    draw.text((W - 20 - small.getlength(stamp), H - 26), stamp,
              font=small, fill=DIM)
    return img


def _is_banner(line: str) -> bool:
    return set(line) == {"="} and len(line) >= 20


def build_frames(lines: list[str], outdir: str) -> int:
    font, lh, rows = fit_font()
    os.makedirs(outdir, exist_ok=True)
    frames: list[tuple[Image.Image, float]] = []  # (image, hold seconds)
    screen: list[str] = []
    scene = "title"
    clock = 0.0

    def emit(img, hold):
        nonlocal clock
        frames.append((img, hold))
        clock += hold

    def terminal_frame():
        img = Image.new("RGB", (W, H), BG)
        draw_frame(ImageDraw.Draw(img), font, lh, rows, screen, scene, clock)
        return img

    # Title card from the first two lines.
    title = lines[0].strip() if lines else "Inbox Gatekeeper"
    sub = lines[1].strip() if len(lines) > 1 else ""
    emit(draw_card(font, title, sub, clock), 4.0)

    i = 2
    in_digest = False
    while i < len(lines):
        line = lines[i]
        if _is_banner(line):
            # Banner: next line is the scene title -> full-screen card.
            # Skip all three banner lines (opening rule, title, closing
            # rule) so the closing rule is not mistaken for a new card.
            title = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if title.startswith("SCENE 1"):
                scene = "scene 1 · full run"
            elif title.startswith("SCENE 2"):
                scene = "scene 2 · kill switch"
            elif title.startswith("END"):
                scene = "closing"
            emit(draw_card(font, title, "", clock), 3.0)
            i += 3
            continue
        if line.strip() == "=== DIGEST ===" or line.startswith(
                "=== DIGEST (kill-switch run) ==="):
            in_digest = True
        if line.strip() == "=== APPROVAL QUEUE ===":
            in_digest = False
        wrapped = wrap(line)
        # Digest lines and the halt line get one line per frame so the
        # numbers stay readable; normal lines advance two at a time.
        slow = in_digest or "KILL" in line or "halted" in line
        screen.extend(wrapped)
        emit(terminal_frame(), 1.4 if slow else 1.2)
        # Extra hold on the two frames a judge must be able to read.
        if '"halted_by_killswitch": true' in line:
            emit(terminal_frame(), 3.0)
        if line.strip() == "}" and in_digest:
            emit(terminal_frame(), 3.0)
        i += 1
        if (not slow and i < len(lines) and lines[i].strip()
                and not _is_banner(lines[i])
                and not lines[i].startswith("===")):
            # Advance a second line into the same screen state — but
            # never swallow a banner or digest marker here; those are
            # handled at the top of the loop.
            screen.extend(wrap(lines[i]))
            emit(terminal_frame(), 1.2)
            i += 1

    emit(terminal_frame(), 4.0)
    # Write frames at FPS, duplicating by hold time.
    n = 0
    for img, hold in frames:
        for _ in range(max(1, int(round(hold * FPS)))):
            img.save(os.path.join(outdir, f"frame_{n:04d}.png"))
            n += 1
    return n


def main() -> int:
    typescript = sys.argv[1] if len(sys.argv) > 1 else "demo/session.typescript"
    output = sys.argv[2] if len(sys.argv) > 2 else "demo/demo.mp4"
    lines = load_lines(typescript)
    frames_dir = "/tmp/ig-frames"
    subprocess.run(["rm", "-rf", frames_dir], check=True)
    n = build_frames(lines, frames_dir)
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-framerate", str(FPS), "-i",
        os.path.join(frames_dir, "frame_%04d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", output,
    ], check=True)
    dur = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", output],
        capture_output=True, text=True, check=True).stdout.strip()
    print(f"wrote {output}: {n} frames @ {FPS}fps, duration {dur}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
