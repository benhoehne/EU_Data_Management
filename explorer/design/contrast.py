"""Contrast check for explorer/ui/src/styles/tokens.css (WCAG 2 formula, stdlib only).

Usage: python -I explorer/design/contrast.py [path/to/tokens.css]

Reads custom properties from :root and the prefers-color-scheme: dark block, resolves
var() references (brand layer included), composites rgba over the background and checks
every text pair in light and dark mode. Exit code 1 on any failure.
(Python instead of Node because Node is only installed in B1; CI can run either.)
"""

import re
import sys
from pathlib import Path

default = Path(__file__).resolve().parent.parent / "ui" / "src" / "styles" / "tokens.css"
path = Path(sys.argv[1]) if len(sys.argv) > 1 else default
css = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S).replace("\r\n", "\n")


def decls(block):
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;]+);", block)}


light = decls(re.search(r":root\s*\{(.*?)\n\}", css, re.S).group(1))
dark_m = re.search(r"prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{(.*?)\n  \}", css, re.S)
if not dark_m:
    sys.exit("dark block not found")
dark = {**light, **decls(dark_m.group(1))}


def resolve(vars_, value, depth=0):
    m = re.fullmatch(r"var\((--[\w-]+)\)", value)
    if m and depth < 10:
        return resolve(vars_, vars_[m.group(1)], depth + 1)
    return value


def parse(s):
    s = s.strip().lower()
    m = re.fullmatch(r"#([0-9a-f]{6})", s)
    if m:
        v = int(m.group(1), 16)
        return (v >> 16, (v >> 8) & 255, v & 255, 1.0)
    m = re.fullmatch(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+))?\s*\)", s)
    if m:
        return (float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4) or 1))
    raise ValueError("cannot parse colour: " + s)


def over(fg, bg):
    a = fg[3]
    return tuple(a * f + (1 - a) * b for f, b in zip(fg[:3], bg[:3])) + (1.0,)


def lum(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def ratio(a, b):
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


BGS = ["--bg", "--bg-2", "--bg-grouped", "--bg-cell", "--bg-inspector"]
PAIRS = []  # (foreground token, background token, minimum ratio)
for bg in BGS:
    for fg in ["--label", "--label-2", "--accent-text", "--success", "--warning", "--danger", "--info"]:
        PAIRS.append((fg, bg, 4.5))
# Team badges (B14): filled badge = fg on its own bg (opaque); outlined (inherited) badge = fg on the surfaces
for n in range(1, 7):
    PAIRS.append((f"--team-{n}-fg", f"--team-{n}-bg", 4.5))
    for bg in ["--bg", "--bg-cell", "--bg-inspector"]:
        PAIRS.append((f"--team-{n}-fg", bg, 4.5))
PAIRS += [("--placeholder", "--bg", 4.5), ("--placeholder", "--bg-cell", 4.5)]
PAIRS += [("--on-accent", "--accent-fill", 4.5), ("--on-accent", "--accent-pressed", 4.5)]
PAIRS += [("--focus-ring", "--bg", 3.0)]  # non-text: 3:1

# State and boundary pairs (G-D2): (foreground, [background layers bottom -> top], minimum, what).
# Translucent fills (--fill, --fill-2) are composited over the surface they sit on, so selected rows,
# hovered rows, the selected sidebar item and the search field are checked as drawn.
STATES = [
    ("--label", ["--bg-cell", "--fill"], 4.5, "text on a selected table row"),
    ("--team-1-fg", ["--bg-cell", "--fill"], 4.5, "outlined team badge 1 on a selected table row"),
    ("--team-1-fg", ["--bg-cell", "--fill-2"], 4.5, "outlined team badge 1 on a hovered table row"),
    ("--team-2-fg", ["--bg-cell", "--fill"], 4.5, "outlined team badge 2 on a selected table row"),
    ("--team-2-fg", ["--bg-cell", "--fill-2"], 4.5, "outlined team badge 2 on a hovered table row"),
    ("--team-3-fg", ["--bg-cell", "--fill"], 4.5, "outlined team badge 3 on a selected table row"),
    ("--team-3-fg", ["--bg-cell", "--fill-2"], 4.5, "outlined team badge 3 on a hovered table row"),
    ("--team-4-fg", ["--bg-cell", "--fill"], 4.5, "outlined team badge 4 on a selected table row"),
    ("--team-4-fg", ["--bg-cell", "--fill-2"], 4.5, "outlined team badge 4 on a hovered table row"),
    ("--team-5-fg", ["--bg-cell", "--fill"], 4.5, "outlined team badge 5 on a selected table row"),
    ("--team-5-fg", ["--bg-cell", "--fill-2"], 4.5, "outlined team badge 5 on a hovered table row"),
    ("--team-6-fg", ["--bg-cell", "--fill"], 4.5, "outlined team badge 6 on a selected table row"),
    ("--team-6-fg", ["--bg-cell", "--fill-2"], 4.5, "outlined team badge 6 on a hovered table row"),
    ("--label", ["--bg-cell", "--fill-2"], 4.5, "text on a hovered / ticked table row"),
    ("--label", ["--bg-grouped", "--fill"], 4.5, "text on the selected sidebar item"),
    ("--label-2", ["--bg-grouped"], 4.5, "sidebar group heading"),
    ("--label-2", ["--bg", "--fill-2"], 4.5, "search field icon"),
    ("--placeholder", ["--bg", "--fill-2"], 4.5, "search field placeholder"),
    ("--accent-text", ["--bg-grouped", "--fill"], 3.0, "icon of the selected sidebar item (non-text)"),
    ("--accent-text", ["--bg-cell", "--fill-2"], 3.0, "tick mark on a ticked row (non-text)"),
    ("--accent", ["--bg-cell", "--fill"], 3.0, "selection bar on a selected row (non-text)"),
    ("--focus-ring", ["--bg-cell", "--fill"], 3.0, "focus ring on a selected row (non-text)"),
    ("--focus-ring", ["--bg-inspector"], 3.0, "focus ring in the inspector (non-text)"),
    ("--focus-ring", ["--bg-grouped"], 3.0, "focus ring on the sidebar / Settings (non-text)"),
    ("--control-border", ["--bg-cell"], 3.0, "text field boundary on a card (non-text)"),
    ("--control-border", ["--bg-inspector"], 3.0, "text field boundary in the inspector (non-text)"),
    ("--control-border", ["--bg"], 3.0, "text field boundary on the window (non-text)"),
    ("--control-border", ["--bg-grouped"], 3.0, "text field boundary on Settings sections (non-text)"),
]


def stack(vars_, layers):
    c = (255, 255, 255, 1.0)
    for token in layers:
        c = over(parse(resolve(vars_, vars_[token])), c)
    return c


fails = 0
for mode, vars_ in (("light", light), ("dark", dark)):
    print(f"\n{mode}")
    for fg, bg, minimum in PAIRS:
        b = over(parse(resolve(vars_, vars_[bg])), (255, 255, 255, 1))
        r = ratio(over(parse(resolve(vars_, vars_[fg])), b), b)
        ok = r >= minimum
        fails += not ok
        print(f"  {'pass' if ok else 'FAIL'}  {r:5.2f}:1 (min {minimum})  {fg} on {bg}")
for mode, vars_ in (("light", light), ("dark", dark)):
    print(f"\n{mode} (states and boundaries)")
    for fg, layers, minimum, what in STATES:
        b = stack(vars_, layers)
        r = ratio(over(parse(resolve(vars_, vars_[fg])), b), b)
        ok = r >= minimum
        fails += not ok
        print(f"  {'pass' if ok else 'FAIL'}  {r:5.2f}:1 (min {minimum})  {what}")
print(f"\n{fails} failing pair(s)" if fails else "\nall pairs pass")
sys.exit(1 if fails else 0)
