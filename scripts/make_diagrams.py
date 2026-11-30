#!/usr/bin/env python3
"""Draw the two README diagrams as SVG and render PNG copies (needs `rsvg-convert`, e.g. `brew install librsvg`).

    .venv/bin/python scripts/make_diagrams.py

Writes docs/diagrams/architecture.{svg,png} and docs/diagrams/chat-flow.{svg,png}.
Check the layout (text fits its box, labels do not sit on arrows): .venv/bin/python scripts/check_diagrams.py
"""
import itertools
import shutil
import subprocess
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "diagrams"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

# (fill, stroke)
BLUE, PURPLE, GREEN = ("#e7edff", "#3b5bdb"), ("#efe9ff", "#6741d9"), ("#e6f7ec", "#2b8a3e")
ORANGE, TEAL, GRAY = ("#fff1e0", "#e8590c"), ("#e3f6f5", "#0b7285"), ("#f1f3f5", "#6a7488")
INK, SUB, LABEL, MUTED, RED = "#1d2433", "#495057", "#343a40", "#6a7488", "#c92a2a"


class Svg:
    def __init__(self, width: int, height: int, title: str):
        self.w, self.h, self.parts = width, height, []
        self.boxes, self.texts, self.lines = [], [], []   # recorded for scripts/check_diagrams.py
        self.title = title
        self.text(width / 2, 44, title, size=28, weight=700, anchor="middle")

    def box(self, x, y, w, h, color, title, lines=(), dashed=False, title_size=21):
        fill, stroke = color
        self.boxes.append((x, y, w, h))
        dash = ' stroke-dasharray="8 6"' if dashed else ""
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="2.5"{dash}/>')
        block = title_size + 8 + 19 * len(lines)
        ty = y + (h - block) / 2 + title_size
        self.text(x + w / 2, ty, title, size=title_size, weight=700, anchor="middle")
        for i, line in enumerate(lines):
            self.text(x + w / 2, ty + 26 + 19 * i, line, size=15, fill=SUB, anchor="middle")

    def frame(self, x, y, w, h, label=None, color=GRAY):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="none" stroke="{color[1]}" '
                          f'stroke-width="2" stroke-dasharray="9 7"/>')
        if label:
            self.text(x + 16, y + 22, label, size=13, fill=MUTED, style="italic")

    def text(self, x, y, s, size=15, weight=None, fill=INK, anchor=None, style=None):
        self.texts.append((x, y, s, size, weight, anchor))
        attrs = f' text-anchor="{anchor}"' if anchor else ""
        attrs += f' font-weight="{weight}"' if weight else ""
        attrs += f' font-style="{style}"' if style else ""
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}"{attrs}>{escape(s)}</text>')

    def label(self, x, y, s, **kw):
        self.text(x, y, s, size=kw.pop("size", 14), fill=kw.pop("fill", LABEL), anchor=kw.pop("anchor", "middle"),
                  style=kw.pop("style", "italic"), **kw)

    def arrow(self, x1, y1, x2, y2, both=False, dashed=False):
        self.lines.append(((x1, y1), (x2, y2)))
        start = ' marker-start="url(#a)"' if both else ""
        dash = ' stroke-dasharray="7 6"' if dashed else ""
        self.parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#495057" stroke-width="2.5"{dash}'
                          f'{start} marker-end="url(#a)"/>')

    def path(self, d):
        pts = [tuple(float(v) for v in pair.split(',')) for pair in d.replace('M', ' ').replace('L', ' ').split()]
        self.lines.extend(itertools.pairwise(pts))
        self.parts.append(f'<path d="{d}" fill="none" stroke="#495057" stroke-width="2.5" marker-end="url(#a)"/>')

    def panel(self, x, y, w, h):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="#f8f9fa" stroke="#ced4da" stroke-width="2.5"/>')

    def save(self, name: str):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
               f'font-family="{FONT}">\n<title>{escape(self.title)}</title>\n<defs>\n'
               '<marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
               '<path d="M0,0 L10,5 L0,10 z" fill="#495057"/></marker>\n</defs>\n'
               f'<rect width="{self.w}" height="{self.h}" fill="#ffffff"/>\n' + "\n".join(self.parts) + "\n</svg>\n")
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{name}.svg").write_text(svg)
        if shutil.which("rsvg-convert"):
            subprocess.run(["rsvg-convert", "-z", "2", str(OUT / f"{name}.svg"), "-o", str(OUT / f"{name}.png")], check=True)
        else:
            print("rsvg-convert not found: wrote the SVG only")
        print(f"wrote docs/diagrams/{name}.svg" + (" and .png" if shutil.which("rsvg-convert") else ""))


def build_architecture() -> Svg:
    d = Svg(1680, 820, "How the Chief of Staff works (AWS architecture)")

    # the page
    d.box(300, 90, 200, 100, GREEN, "S3 bucket", ["stores the web page", "(kept private)"])
    d.box(40, 290, 190, 110, BLUE, "Web page", ["you type a message,", "see your tasks"])
    d.box(310, 290, 200, 110, PURPLE, "CloudFront", ["one web address", "(HTTPS)"])
    d.box(570, 290, 200, 110, PURPLE, "API Gateway", ["the front door", "(5 requests / second)"])
    d.arrow(410, 192, 410, 288); d.label(482, 245, "loads page")
    d.arrow(230, 345, 308, 345); d.label(269, 331, "request")
    d.arrow(510, 345, 568, 345); d.label(539, 331, "/api")
    d.arrow(770, 345, 848, 345)

    # the brain
    d.box(850, 240, 270, 210, PURPLE, "Chat Lambda",
          ["the program that handles", "one message, step by step:", "check \u2192 pick memory \u2192 fetch", "\u2192 Claude thinks \u2192 guard", "\u2192 log \u2192 reply"])
    d.box(850, 560, 270, 110, GREEN, "DynamoDB", ["4 tables: tasks, past", "outcomes, chats, audit log"])
    d.arrow(985, 452, 985, 558, both=True); d.label(1062, 512, "tasks, chats, log")

    # the right-hand side
    d.box(1210, 60, 435, 100, ORANGE, "Claude (Amazon Bedrock)", ["picks the memory, writes the", "answer, asks for tools"])
    d.arrow(1122, 278, 1208, 140, both=True)
    d.frame(1195, 205, 470, 168, "private network (VPC), no internet")
    d.box(1210, 238, 215, 115, PURPLE, "Memory Lambda", ["finds and saves", "facts by meaning"])
    d.box(1480, 238, 165, 115, GREEN, "ChromaDB", ["long-term notebook", "on a shared disk"])
    d.arrow(1122, 300, 1208, 300, both=True); d.label(1165, 288, "facts")
    d.arrow(1427, 296, 1478, 296, both=True)
    d.box(1210, 430, 435, 90, GRAY, "CloudWatch", ["dashboard + 3 alarms (by email)"])
    d.arrow(1122, 440, 1208, 440); d.label(1165, 428, "counts")

    # the follow-up job
    d.box(40, 670, 190, 110, PURPLE, "EventBridge", ["alarm clock:", "every hour"])
    d.box(310, 670, 260, 110, PURPLE, "Follow-up Lambda", ["reserves due tasks (1 a day,", "3 at most), sends one email"])
    d.arrow(230, 725, 308, 725); d.label(269, 711, "starts it")
    d.arrow(572, 692, 848, 640); d.label(706, 654, "reserve first")
    d.box(1210, 670, 215, 110, TEAL, "SES", ["sends the email"])
    d.box(1480, 670, 165, 110, TEAL, "Your inbox", ["follow-up email"])
    d.arrow(572, 746, 1208, 746); d.label(890, 736, "then one email per person")
    d.arrow(1427, 725, 1478, 725)

    # legend
    d.text(40, 492, "Two ways work starts:", size=19, weight=700)
    d.text(40, 524, "1. You send a message on the web page (served by S3 and CloudFront).", size=16, fill=LABEL)
    d.text(40, 552, "2. The hourly alarm starts the follow-up job.", size=16, fill=LABEL)
    d.text(40, 598, "Dashed box = a private network with no internet access.", size=15, fill=MUTED)
    d.text(40, 620, "No passwords in the code: each Lambda gets only the AWS permissions it needs.", size=15, fill=MUTED)
    d.text(40, 642, "Only one Memory Lambda copy runs at a time, so facts never collide.", size=15, fill=MUTED)
    return d


def build_chat_flow() -> Svg:
    d = Svg(1460, 790, "Inside the Chief of Staff: how one message is handled")
    c1, c2, c3, w, h = 40, 540, 1040, 380, 130
    r1, r2, r3 = 100, 330, 560

    d.box(c1, r1, w, h, BLUE, "1. Your message", ["user id + text,", "from the web page"], title_size=24)
    d.box(c2, r1, w, h, PURPLE, "2. Check the input", ["valid user id and message?", "if not: a friendly error"], title_size=24)
    d.box(c3, r1, w, h, ORANGE, "3. Pick the memory", ["Claude says which memory is", "needed; code checks the answer"], title_size=24)
    d.arrow(c1 + w, r1 + 65, c2 - 2, r1 + 65)
    d.arrow(c2 + w, r1 + 65, c3 - 2, r1 + 65)

    d.box(c3, r2, w, h, GREEN, "4. Fetch the memory", ["only the memory picked:", "found, empty, or unavailable"], title_size=24)
    d.arrow(c3 + 200, r1 + h + 2, c3 + 200, r2 - 2)
    d.box(c2, r2, w, h, ORANGE, "5. Claude decides", ["use a tool, or ready to answer?"], title_size=24)
    d.arrow(c3 - 2, r2 + 65, c2 + w + 2, r2 + 65)
    d.box(c1, r2, w, h, GREEN, "6. Code runs the tool", ["save a fact, make a task, look", "something up (picked memory only)"], title_size=24)
    d.arrow(c2 - 2, r2 + 65, c1 + w + 2, r2 + 65); d.label((c1 + w + c2) / 2, r2 + 49, "\u201cI need a tool\u201d")
    d.path(f"M{c1 + w / 2},{r2 - 2} L{c1 + w / 2},{r2 - 45} L{c2 + w / 2},{r2 - 45} L{c2 + w / 2},{r2 - 4}")
    d.text((c1 + w + c2) / 2 + 20, r2 - 76, "send the result back and ask again", size=15, fill=LABEL, anchor="middle")
    d.text((c1 + w + c2) / 2 + 20, r2 - 56, "repeat, at most 5 rounds", size=15, weight=700, fill=RED, anchor="middle")

    d.box(c2, r3, w, h, PURPLE, "7. Guard", ["no made-up facts: an answer with", "nothing behind it becomes", "\u201cno record yet\u201d"], title_size=24)
    d.arrow(c2 + w / 2, r2 + h + 2, c2 + w / 2, r3 - 2); d.label(c2 + w / 2 + 62, r2 + h + 52, "\u201cI\u2019m ready\u201d")
    d.box(c1, r3, w, h, GREEN, "8. Log and reply", ["write the audit record,", "save the chat, send the answer"], title_size=24)
    d.arrow(c2 - 2, r3 + 65, c1 + w + 2, r3 + 65)

    px, py, pw, ph = c3, 520, 380, 235
    d.panel(px, py, pw, ph)
    d.text(px + 24, py + 36, "A normal run (1 round)", size=19, weight=700)
    for i, line in enumerate(["You ask: Where is Ravi based?",
                              "Pick: long-term memory.",
                              "Fetch: 2 facts, Mumbai is newer.",
                              "Claude: \u201cMumbai (updated from Pune)\u201d.",
                              "Guard: nothing invented. Logged."]):
        d.text(px + 24, py + 70 + 28 * i, line, size=15, fill=LABEL)
    d.text(px + 24, py + 218, "If any step fails it is logged and you get an", size=14, fill=MUTED)
    d.text(px + 24, py + 236, "honest reply, never a crash.", size=14, fill=MUTED)
    return d


if __name__ == "__main__":
    build_architecture().save("architecture")
    build_chat_flow().save("chat-flow")
