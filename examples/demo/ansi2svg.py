"""Minimal SGR renderer for the demo. Every terminal line comes from a subprocess."""

import html
import re

SGR = re.compile(r"\x1b\[([\d;]*)m")
PALETTE = {
    30: "#748299",
    31: "#ff818b",
    32: "#60e8ac",
    33: "#ffcf7b",
    34: "#93adff",
    35: "#d09fff",
    36: "#7ed9f5",
    37: "#f3f6fc",
}


def plain(text):
    return SGR.sub("", text)


def spans(line, default):
    color = default
    weight = 450
    index = 0
    for m in SGR.finditer(line + "\033[0m"):
        if m.start() > index:
            content = html.escape(line[index : m.start()])
            yield f'<tspan fill="{color}" font-weight="{weight}">{content}</tspan>'
        for code in (int(part or 0) for part in m[1].split(";")):
            if code == 0:
                color, weight = default, 450
            elif code == 1:
                weight = 750
            elif code == 2:
                color = "#97a9c3"
            elif code in PALETTE:
                color = PALETTE[code]
        index = m.end()


def excerpt(output):
    """Keep the banner, rules and replay results. Full hints remain in the terminal."""
    for line in output.splitlines():
        text = plain(line)
        if text.startswith("honest-green "):
            yield "verdict", line
        elif text in {"HIGH", "MEDIUM", "LOW"}:
            yield "level", line
        elif re.match(r"^  [a-z-]+  .+:\d+$", text):
            yield "finding", line
        elif re.match(r"^  (Current|Original)\s+tests ", text):
            yield "run", line


def render(path, panels):
    width = 920
    rows = []

    def text(x, y, value, size=20, color="#dae4f3", font="mono"):
        content = "".join(spans(value, color))
        rows.append(
            f'<text x="{x}" y="{y}" class="{font}" font-size="{size}" '
            f'xml:space="preserve">{content}</text>'
        )

    def rect(x, y, w, h, fill, radius=0):
        rows.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}"/>')

    rect(0, 0, width, 55, "#1a2332")
    for x, color in zip((34, 57, 80), ("#f78188", "#f4c778", "#53d5a3")):
        rows.append(f'<circle cx="{x}" cy="28" r="7" fill="{color}"/>')
    text(347, 34, "honest-green  /  demo", 18, "#bac9dd")
    y = 55
    for (test_output, report), title in zip(panels, ("Agent patch", "After the fix")):
        accent = "#ff818b" if title == "Agent patch" else "#60e8ac"
        rect(0, y, width, 1, "#2b384b")
        y += 43
        text(34, y, "\033[1m" + title, 24, "#f5f8fd", "sans")
        text(310, y, "pytest", 19, "#9fafc5")
        text(407, y, test_output.strip().splitlines()[-1], 19)
        y += 23
        rect(32, y, width - 64, 56, "#1f202f" if title == "Agent patch" else "#112a28", 9)
        rect(32, y + 8, 4, 40, accent, 2)
        y += 36
        for kind, line in excerpt(report):
            if kind == "verdict":
                text(54, y, line, 23)
                y += 21
            elif kind == "level":
                text(54, y + 32, line, 16)
            elif kind == "finding":
                y += 32
                text(143, y, line, 19)
            elif kind == "run":
                if "Current" in plain(line):
                    y += 12
                y += 32
                text(30, y, line, 20)
        y += 33

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{y}" viewBox="0 0 {width} {y}" role="img">
<title>honest-green demo · captured pytest and replay output</title>
<style>
.mono {{font-family:'JetBrains Mono','DejaVu Sans Mono',monospace;font-variant-ligatures:none}}
.sans {{font-family:Inter,Arial,sans-serif}}
</style>
<rect width="100%" height="100%" fill="#0e1622"/>
{chr(10).join(rows)}
</svg>
"""
    path.write_text(svg, encoding="utf-8")
    return width, y
