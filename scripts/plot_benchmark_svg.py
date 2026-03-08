#!/usr/bin/env python3
import glob
import json
import math
import os
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "outputs"
GRAPH_DIR = OUT_DIR / "graphs"
GRAPH_DIR.mkdir(parents=True, exist_ok=True)


def load_runs():
    runs = []
    for p in glob.glob(str(OUT_DIR / "benchmark-*.json")):
        if p.endswith("benchmark-compare.json"):
            continue
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        run = data["run"]
        run["summary"] = data["summary"]
        run["avg_p50"] = sum(q["p50_duration_ms"] for q in data["summary"]) / max(1, len(data["summary"]))
        runs.append(run)
    return runs


def color_for_value(v, vmin, vmax):
    if vmax <= vmin:
        t = 0.5
    else:
        t = (v - vmin) / (vmax - vmin)
    # blue -> red gradient
    r = int(30 + 220 * t)
    g = int(120 - 80 * t)
    b = int(220 - 170 * t)
    return f"rgb({r},{g},{b})"


def write_profile_heatmap_svg(runs):
    scales = sorted({int(r["scale"]) for r in runs})
    suites = sorted({r["suite"] for r in runs if r["suite"] != "all"})
    profiles = sorted({r["index_profile"] for r in runs if r["index_profile"] != "unknown"})

    grid = {}
    for r in runs:
        if r["suite"] == "all" or r["index_profile"] == "unknown":
            continue
        key = (int(r["scale"]), r["suite"], r["index_profile"])
        grid[key] = r["avg_p50"]

    vals = list(grid.values())
    if not vals:
        return None
    vmin, vmax = min(vals), max(vals)

    cell_w = 105
    cell_h = 32
    left = 210
    top = 70
    cols = len(scales) * len(profiles)
    rows = len(suites)
    width = left + cols * cell_w + 40
    height = top + rows * cell_h + 110

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<style>text{font-family:Arial,sans-serif;fill:#111} .small{font-size:11px} .mid{font-size:12px} .title{font-size:18px;font-weight:700}</style>',
        f'<text x="20" y="30" class="title">Benchmark Heatmap: Avg p50(ms) by Suite / Scale / Profile</text>',
        f'<text x="20" y="50" class="small">Lower is better. Colors move from blue (fast) to red (slow).</text>',
    ]

    for i, suite in enumerate(suites):
        y = top + i * cell_h + 21
        parts.append(f'<text x="20" y="{y}" class="mid">{suite}</text>')

    x_idx = 0
    for s in scales:
        sx = left + x_idx * cell_w
        parts.append(f'<text x="{sx + 6}" y="{top - 18}" class="mid">scale={s:,}</text>')
        for p in profiles:
            x = left + x_idx * cell_w
            parts.append(f'<text x="{x + 6}" y="{top - 4}" class="small">{p}</text>')
            for ri, suite in enumerate(suites):
                y = top + ri * cell_h
                val = grid.get((s, suite, p))
                if val is None:
                    fill = "#f2f2f2"
                    label = "n/a"
                else:
                    fill = color_for_value(val, vmin, vmax)
                    label = f"{val:.2f}"
                parts.append(f'<rect x="{x}" y="{y}" width="{cell_w-3}" height="{cell_h-3}" fill="{fill}" stroke="#fff"/>')
                parts.append(f'<text x="{x + 8}" y="{y + 20}" class="small">{label}</text>')
            x_idx += 1

    # legend
    lx = 20
    ly = height - 45
    lw = 250
    steps = 40
    for i in range(steps):
        x = lx + int(i * lw / steps)
        v = vmin + (vmax - vmin) * (i / max(1, steps - 1))
        c = color_for_value(v, vmin, vmax)
        parts.append(f'<rect x="{x}" y="{ly}" width="{math.ceil(lw/steps)}" height="14" fill="{c}"/>')
    parts.append(f'<text x="{lx}" y="{ly-4}" class="small">fast {vmin:.2f} ms</text>')
    parts.append(f'<text x="{lx+lw-90}" y="{ly-4}" class="small">slow {vmax:.2f} ms</text>')

    parts.append('</svg>')
    out = GRAPH_DIR / "profile_heatmap.svg"
    out.write_text("\n".join(parts), encoding="utf-8")
    return out


def write_partition_breakdown_svg(runs):
    part_runs = [r for r in runs if r["suite"] == "partition"]
    if not part_runs:
        return None

    data = defaultdict(dict)  # (scale, profile) -> query->p50
    scales = sorted({int(r["scale"]) for r in part_runs})
    profiles = sorted({r["index_profile"] for r in part_runs})
    queries = ["partition_year_pruned_sql", "partition_cross_year_sql", "partition_baseline_non_partition_sql"]

    for r in part_runs:
        m = {q["query_name"]: q["p50_duration_ms"] for q in r["summary"]}
        data[(int(r["scale"]), r["index_profile"])] = m

    vals = []
    for key in data:
        for q in queries:
            if q in data[key]:
                vals.append(data[key][q])
    if not vals:
        return None
    vmax = max(vals)

    width = 1400
    height = 560
    left = 70
    top = 70
    chart_w = width - 120
    chart_h = 380

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<style>text{font-family:Arial,sans-serif;fill:#111} .small{font-size:11px} .mid{font-size:12px} .title{font-size:18px;font-weight:700}</style>',
        '<text x="20" y="30" class="title">Partition Query Breakdown (p50 ms)</text>',
        '<text x="20" y="50" class="small">Blue=year_pruned, Orange=cross_year, Green=baseline_non_partition</text>',
        f'<rect x="{left}" y="{top}" width="{chart_w}" height="{chart_h}" fill="#fafafa" stroke="#ddd"/>',
    ]

    # y grid
    for i in range(6):
        y = top + chart_h - i * (chart_h / 5)
        v = vmax * i / 5
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{left+chart_w}" y2="{y:.1f}" stroke="#e6e6e6"/>')
        parts.append(f'<text x="10" y="{y+4:.1f}" class="small">{v:.0f}</text>')

    colors = {
        "partition_year_pruned_sql": "#2563eb",
        "partition_cross_year_sql": "#ea580c",
        "partition_baseline_non_partition_sql": "#16a34a",
    }

    groups = [(s, p) for s in scales for p in profiles if (s, p) in data]
    if not groups:
        return None
    gw = chart_w / len(groups)
    bar_w = max(6, gw / 5)

    for idx, g in enumerate(groups):
        gx = left + idx * gw
        s, p = g
        for q_i, q in enumerate(queries):
            val = data[g].get(q, 0)
            h = 0 if vmax == 0 else (val / vmax) * (chart_h - 8)
            x = gx + 8 + q_i * (bar_w + 3)
            y = top + chart_h - h
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" fill="{colors[q]}"/>')
        parts.append(f'<text x="{gx+4:.1f}" y="{top+chart_h+14}" class="small">{s//1000}k</text>')
        parts.append(f'<text x="{gx+4:.1f}" y="{top+chart_h+28}" class="small">{p}</text>')

    # legend
    lx = 90
    ly = height - 60
    for q in queries:
        parts.append(f'<rect x="{lx}" y="{ly}" width="16" height="10" fill="{colors[q]}"/>')
        parts.append(f'<text x="{lx+22}" y="{ly+9}" class="small">{q}</text>')
        ly += 18

    parts.append('</svg>')
    out = GRAPH_DIR / "partition_breakdown.svg"
    out.write_text("\n".join(parts), encoding="utf-8")
    return out


def write_matrix_line_svg(runs):
    points = defaultdict(dict)  # (suite, profile) -> {scale: avg_p50}
    for r in runs:
        suite = r.get("suite")
        profile = r.get("index_profile")
        if suite in {"all"} or profile in {"unknown"}:
            continue
        points[(suite, profile)][int(r["scale"])] = float(r["avg_p50"])

    if not points:
        return None

    scales = sorted({s for _, m in points.items() for s in m.keys()})
    if len(scales) < 2:
        return None

    y_values = [v for _, m in points.items() for v in m.values()]
    y_min = 0.0
    y_max = max(y_values) if y_values else 1.0
    if y_max <= 0:
        y_max = 1.0

    width = 1900
    height = 980
    left = 90
    top = 80
    right = 820
    bottom = 90
    chart_w = width - left - right
    chart_h = height - top - bottom

    def x_for_scale(scale):
        idx = scales.index(scale)
        return left + (idx / (len(scales) - 1)) * chart_w

    def y_for_val(val):
        return top + chart_h - ((val - y_min) / (y_max - y_min)) * chart_h

    palette = [
        "#2563eb", "#dc2626", "#16a34a", "#ea580c",
        "#7c3aed", "#0891b2", "#4d7c0f", "#be185d",
        "#334155", "#0f766e", "#a16207", "#9333ea",
    ]

    series = sorted(points.items(), key=lambda x: (x[0][0], x[0][1]))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<style>text{font-family:Arial,sans-serif;fill:#111} .small{font-size:13px} .mid{font-size:14px} .title{font-size:20px;font-weight:700}</style>',
        '<text x="20" y="30" class="title">Line Graph: Data Size vs Time (one line per suite/profile matrix)</text>',
        '<text x="20" y="50" class="small">X: scale, Y: avg p50(ms). Lower is better.</text>',
        f'<rect x="{left}" y="{top}" width="{chart_w}" height="{chart_h}" fill="#fafafa" stroke="#ddd"/>',
    ]

    # y-grid
    for i in range(6):
        y = top + chart_h - (i / 5) * chart_h
        v = y_min + (i / 5) * (y_max - y_min)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{left+chart_w}" y2="{y:.1f}" stroke="#e6e6e6"/>')
        parts.append(f'<text x="10" y="{y+4:.1f}" class="small">{v:.1f}</text>')

    # x-axis labels
    for s in scales:
        x = x_for_scale(s)
        lbl = f"{s:,}"
        parts.append(f'<line x1="{x:.1f}" y1="{top+chart_h}" x2="{x:.1f}" y2="{top+chart_h+6}" stroke="#666"/>')
        parts.append(f'<text x="{x-24:.1f}" y="{top+chart_h+24}" class="small">{lbl}</text>')

    # plot series
    for i, ((suite, profile), scale_map) in enumerate(series):
        color = palette[i % len(palette)]
        line_pts = []
        for s in scales:
            if s not in scale_map:
                continue
            line_pts.append((x_for_scale(s), y_for_val(scale_map[s]), scale_map[s]))
        if len(line_pts) < 2:
            continue
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in line_pts)
        parts.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="2.2"/>')
        for x, y, v in line_pts:
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{color}"/>')
            parts.append(f'<title>{suite}:{profile} {v:.3f} ms</title>')

    # legend grouped by suite for readability
    lx = left + chart_w + 24
    ly = top
    grouped = defaultdict(list)
    for i, ((suite, profile), _) in enumerate(series):
        grouped[suite].append((profile, palette[i % len(palette)]))

    parts.append(f'<text x="{lx}" y="{ly-12}" class="mid">Legend (suite : profile)</text>')
    for suite in sorted(grouped.keys()):
        parts.append(f'<text x="{lx}" y="{ly+8}" class="mid">{suite}</text>')
        ly += 16
        for profile, color in grouped[suite]:
            parts.append(f'<line x1="{lx}" y1="{ly+5}" x2="{lx+28}" y2="{ly+5}" stroke="{color}" stroke-width="2.6"/>')
            parts.append(f'<text x="{lx+36}" y="{ly+10}" class="small">{profile}</text>')
            ly += 22
        ly += 10

    parts.append("</svg>")
    out = GRAPH_DIR / "matrix_line_scale_vs_time.svg"
    out.write_text("\n".join(parts), encoding="utf-8")
    return out


def main():
    runs = load_runs()
    if not runs:
        raise SystemExit("No benchmark run json files found.")

    h = write_profile_heatmap_svg(runs)
    p = write_partition_breakdown_svg(runs)
    l = write_matrix_line_svg(runs)

    md = ["# Benchmark Graphs", ""]
    if h:
        md.extend([f"## Profile Heatmap", f"![Profile Heatmap](./{h.name})", ""])
    if p:
        md.extend([f"## Partition Breakdown", f"![Partition Breakdown](./{p.name})", ""])
    if l:
        md.extend([f"## Matrix Line Graph", f"![Matrix Line Graph](./{l.name})", ""])

    summary = GRAPH_DIR / "README.md"
    summary.write_text("\n".join(md), encoding="utf-8")
    print(f"Generated: {h}")
    print(f"Generated: {p}")
    print(f"Generated: {l}")
    print(f"Generated: {summary}")


if __name__ == "__main__":
    main()
