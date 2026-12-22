"""A tour: the test campus at SWMM's own steps, booked a day at a time.

    uv run --group examples python examples/tour.py

Runs the campus (tests/models.py) twice, once stepped by SWMM's 30 s routing
steps to draw its outfalls' flow, once a day at a time as a ledger would, and
writes:

- docs/figures/tour-outfalls.png: both outfalls' flow at every routing step,
  with each day's volume, split at midnight;
- the day-by-day ledger table in the README, printed as Markdown.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from models import write_campus  # noqa: E402

from epaswmm_bmi import SINCE_MARK, SwmmBmi, windowed  # noqa: E402

# reference palette (dataviz skill): surface, text, recessive chrome, categorical slots 1 and 2
SURFACE, INK, INK_2, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#8a8984", "#e4e3de"
SERIES = ("#2a78d6", "#eb6834")
DAY = 86400.0


def value(m, name):
    out = np.empty(m.get_grid_size(m.get_var_grid(name)))
    return m.get_value(name, out)


def stepped(inp):
    """Every routing step: time (h) and each outfall's flow (L/s)."""
    m = SwmmBmi(last_update=False)
    m.initialize(str(inp))
    t, q = [0.0], [value(m, "outfall_water__volume_flow_rate") * 1000]
    try:
        while m.get_current_time() < m.get_end_time():
            m.update()
            t.append(m.get_current_time() / 3600)
            q.append(value(m, "outfall_water__volume_flow_rate") * 1000)
        names = m.object_ids(2)
    finally:
        m.finalize()
    return np.array(t), np.array(q), names


def daily(inp):
    """A day at a time: each day's terms (m3, kg) as a ledger books them."""
    m = SwmmBmi()
    m.initialize(str(inp))
    rows = []
    try:
        while m.get_current_time() < m.get_end_time():
            m.mark()
            m.update_until(m.next_midnight())
            d = {k: value(m, windowed(v, SINCE_MARK)) for k, v in {
                "rain": "land_surface_water__time_integral_of_precipitation_leq-volume_flow_rate",
                "evap": "land_surface_water__time_integral_of_evaporation_volume_flow_rate",
                "infil": "subcatchment_water__time_integral_of_infiltration_volume_flow_rate",
                "dwf": "drainage-system_water~incoming~dry-weather__time_integral_of_volume_flow_rate",
                "gw": "drainage-system_water~incoming~groundwater__time_integral_of_volume_flow_rate",
                "out": "outfall_water__time_integral_of_volume_flow_rate",
                "flood": "drainage-system_water__time_integral_of_flooding_volume_flow_rate",
                "pond": "storage-unit_water__time_integral_of_exfiltration_volume_flow_rate",
                "tss": "outfall_water_tss__time_integral_of_mass_flow_rate",
            }.items()}
            rows.append({k: float(v.sum()) if k != "out" else v for k, v in d.items()})
        c = m.continuity()
    finally:
        m.finalize()
    return rows, c


def figure(t, q, names, rows, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK_2,
                         "xtick.color": INK_2, "ytick.color": INK_2, "text.color": INK})
    fig, ax = plt.subplots(figsize=(9, 3.8), dpi=150, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    for k, name in enumerate(names):
        ax.plot(t, q[:, k], color=SERIES[k], lw=1.6, label=name, solid_capstyle="round")
    top = q.max() * 1.18
    for k, name in enumerate(names):            # direct labels beside each peak
        i = int(np.argmax(q[:, k]))
        ax.text(t[i] + 0.8 + 1.4 * k, q[i, k], name, color=INK_2, fontsize=8.5, va="center")
    for d in (1, 2):
        ax.axvline(24 * d, color=MUTED, lw=1, ls=(0, (3, 3)), zorder=0)
    for d, row in enumerate(rows):
        v = row["out"]
        ax.text(24 * d + 17, top * 0.97, f"day {d + 1}\n{names[0]} {v[0]:,.0f} m³\n{names[1]} {v[1]:,.0f} m³",
                ha="center", va="top", fontsize=8.5, color=INK_2, linespacing=1.4)
    ax.set_xlim(0, 72)
    ax.set_ylim(0, top)
    ax.set_xticks(range(0, 73, 12))
    ax.set_xlabel("hours since the start (dashed: midnight)")
    ax.set_ylabel("outfall flow (L/s)")
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(length=0)
    ax.legend(frameon=False, loc="center right")
    ax.set_title("Two outfalls at every 30 s routing step, split into days at midnight", loc="left",
                 fontsize=11, color=INK)
    fig.tight_layout()
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def table(rows, c):
    lines = ["| Day | Rain | Infiltration | Evaporation | Dry weather + groundwater in | Outfalls | Flooded | "
             "Pond seepage | TSS out (kg) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for d, r in enumerate(rows):
        lines.append(f"| {d + 1} | {r['rain']:,.0f} | {r['infil']:,.0f} | {r['evap']:,.0f} | "
                     f"{r['dwf'] + r['gw']:,.0f} | {r['out'].sum():,.0f} | {r['flood']:,.0f} | {r['pond']:,.0f} | "
                     f"{r['tss']:,.1f} |")
    s, rt = c["land_surface"], c["drainage_system"]
    lines.append("")
    lines.append(f"Run's residuals: land surface {s['residual']:+.2f} m³ (SWMM: {s['swmm_error_pct']:+.3f}%), "
                 f"drainage system {rt['residual']:+.2f} m³ (SWMM: {rt['swmm_error_pct']:+.3f}%).")
    return "\n".join(lines)


def main() -> None:
    runs = ROOT / "examples" / "runs"
    inp = write_campus(runs, "CMS", name="tour.inp")
    t, q, names = stepped(inp)
    rows, c = daily(inp)
    out = ROOT / "docs" / "figures"
    out.mkdir(parents=True, exist_ok=True)
    figure(t, q, names, rows, out / "tour-outfalls.png")
    print(table(rows, c))
    print(f"\nwrote {out / 'tour-outfalls.png'}")


if __name__ == "__main__":
    main()
