"""Draw docs/rating-light.svg and docs/rating-dark.svg from the CCRL-style runs in docs/RATINGS.md.

Runs before 2026-11-01 used faster games, which read higher, so they are not drawn on the same line.
"""
import re
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
TOP, TOP_LABEL = 3790, "First place on the CCRL Blitz list, about 3790 (November 2026)"
LOW, HIGH, STEP = 3300, 3800, 100
W, H, LEFT, RIGHT, ABOVE, BELOW = 760, 380, 56, 66, 84, 40
THEMES = {
    "light": dict(surface="#ffffff", ink="#191919", soft="#666666", grid="#e7e7e7", line="#257de0"),
    "dark": dict(surface="#191919", ink="#efefef", soft="#9c9c9c", grid="#303030", line="#257de0"),
}


def runs():
    for row in (HERE / "RATINGS.md").read_text(encoding="utf-8").splitlines():
        found = re.match(r"\| (\d{4}-\d\d-\d\d) \|.*CCRL-style.*\| \**(\d{4}) ± (\d+)\** \|", row)
        if found:
            yield date.fromisoformat(found[1]), int(found[2]), int(found[3])


def draw(points, c):
    first, last = points[0][0], points[-1][0]
    x = lambda d: LEFT + (d - first).days / (last - first).days * (W - LEFT - RIGHT)
    y = lambda r: ABOVE + (HIGH - r) / (HIGH - LOW) * (H - ABOVE - BELOW)
    text = lambda px, py, s, size=13, ink="soft", anchor="start", weight=400: (
        f'<text x="{px:.1f}" y="{py:.1f}" font-size="{size}" font-weight="{weight}" fill="{c[ink]}" text-anchor="{anchor}" paint-order="stroke" stroke="{c['surface']}" stroke-width="5" stroke-linejoin="round">{s}</text>')
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        f"<title>ChessSI rose from {points[0][1]} to {points[-1][1]} between {first} and {last}</title>",
        f'<rect width="{W}" height="{H}" rx="6" fill="{c["surface"]}"/>',
        text(16, 28, "ChessSI's measured strength", 17, "ink", weight=600),
        text(16, 49, "Our estimate on the CCRL Blitz scale. Vertical bars show the margin of error."),
    ]
    for r in range(LOW, HIGH + 1, STEP):
        out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y(r):.1f}" y2="{y(r):.1f}" stroke="{c["grid"]}"/>')
        out.append(text(LEFT - 10, y(r) + 4, f"{r}", 12, anchor="end"))
    out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y(TOP):.1f}" y2="{y(TOP):.1f}" stroke="{c["soft"]}" stroke-width="1.5" stroke-dasharray="6 4"/>')
    out.append(text(LEFT + 4, y(TOP) + 18, TOP_LABEL, 12))
    for month in (date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)):
        out.append(text(x(month), H - 14, f"{month:%B}", 12))
    for d, r, e in points:
        out.append(f'<line x1="{x(d):.1f}" x2="{x(d):.1f}" y1="{y(r + e):.1f}" y2="{y(r - e):.1f}" stroke="{c["line"]}" stroke-width="1.5" opacity="0.45"/>')
    path = " ".join(f"{x(d):.1f},{y(r):.1f}" for d, r, _ in points)
    out.append(f'<polyline points="{path}" fill="none" stroke="{c["line"]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    for d, r, e in points:
        out.append(f'<circle cx="{x(d):.1f}" cy="{y(r):.1f}" r="4.5" fill="{c["line"]}" stroke="{c["surface"]}" stroke-width="2"><title>{d}: {r} ± {e}</title></circle>')
    out.append(text(x(first) + 10, y(points[0][1]) + 16, f"{points[0][1]}", 14, "ink", weight=600))
    out.append(text(x(last) + 10, y(points[-1][1]) + 5, f"{points[-1][1]}", 14, "ink", weight=600))
    return "\n".join(out + ["</svg>", ""])


points = list(runs())
assert len(points) > 1, "no CCRL-style runs found in RATINGS.md"
for theme, colors in THEMES.items():
    (HERE / f"rating-{theme}.svg").write_text(draw(points, colors), encoding="utf-8", newline="\n")
print(len(points), "runs drawn, last", *points[-1])
