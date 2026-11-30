#!/usr/bin/env python3
"""Check the generated diagrams without opening them: does every text fit its box, and does any text
touch another text, a box edge, or an arrow? Uses real font metrics (needs Pillow: pip install pillow).

    .venv/bin/python scripts/check_diagrams.py        (exit code 1 if something is wrong)
"""
import sys
from pathlib import Path

from PIL import ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_diagrams as md

FONTS = {False: "/System/Library/Fonts/Supplemental/Arial.ttf", True: "/System/Library/Fonts/Supplemental/Arial Bold.ttf"}
PADDING = 14          # space to keep between text and a box edge
_cache: dict = {}


def font(size: int, bold: bool):
    key = (size, bold)
    if key not in _cache:
        _cache[key] = ImageFont.truetype(FONTS[bold], size)
    return _cache[key]


def text_box(x, y, s, size, weight, anchor):
    width = font(int(size), bool(weight)).getlength(s)
    left = x - width / 2 if anchor == "middle" else x
    return left, y - size * 0.8, left + width, y + size * 0.25     # left, top, right, bottom


def overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def segment_hits(box, p, q):
    steps = int(max(abs(q[0] - p[0]), abs(q[1] - p[1])) / 2) + 1
    for i in range(steps + 1):
        x, y = p[0] + (q[0] - p[0]) * i / steps, p[1] + (q[1] - p[1]) * i / steps
        if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
            return True
    return False


def check(name: str, d: md.Svg) -> list[str]:
    problems = []
    boxes = [(x, y, x + w, y + h) for x, y, w, h in d.boxes]
    items = [(s, text_box(x, y, s, size, weight, anchor)) for x, y, s, size, weight, anchor in d.texts]

    for s, tb in items:
        if tb[0] < 0 or tb[2] > d.w or tb[1] < 0 or tb[3] > d.h:
            problems.append(f"'{s}' runs off the canvas")
        inside = [b for b in boxes if b[0] <= (tb[0] + tb[2]) / 2 <= b[2] and b[1] <= (tb[1] + tb[3]) / 2 <= b[3]]
        if inside:
            b = min(inside, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))      # the smallest box that contains it
            if tb[0] < b[0] + PADDING or tb[2] > b[2] - PADDING:
                problems.append(f"'{s}' is too wide for its box ({tb[2] - tb[0]:.0f}px text in a {b[2] - b[0]:.0f}px box)")
            if tb[1] < b[1] or tb[3] > b[3]:
                problems.append(f"'{s}' sticks out of the top or bottom of its box")
        else:
            for b in boxes:                                                   # free-standing text must not cross a box
                if overlaps(tb, b):
                    problems.append(f"'{s}' overlaps a box")
                    break
    for i, (s1, a) in enumerate(items):
        for s2, b in items[i + 1:]:
            if overlaps(a, b):
                problems.append(f"'{s1}' overlaps '{s2}'")
    for s, tb in items:
        for p, q in d.lines:
            if segment_hits(tb, p, q):
                problems.append(f"'{s}' sits on an arrow")
                break
    return problems


def main() -> int:
    bad = 0
    for name, build in (("architecture", md.build_architecture), ("chat-flow", md.build_chat_flow)):
        d = build()
        problems = check(name, d)
        print(f"{name}: {len(d.boxes)} boxes, {len(d.texts)} texts, {len(d.lines)} arrow segments -> "
              + ("OK" if not problems else f"{len(problems)} problem(s)"))
        for p in problems:
            print("   -", p)
        bad += len(problems)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
