"""Alternative view of the ECI grid (plots/eci/eci_grid.json, written by plot_eci_grid).

  .venv/bin/python -m scripts.plotting.plot_eci_lines [--json plots/eci/eci_grid.json]

Left: one line per interrogator, pAUROC@20 against the ECI of the interrogated model (95% bootstrap CI as a band).
Gemini 4 Argon (ECI 166, interrogated only) is a point on every line. Right: per model, interrogation averaged over the
five interrogated grid models next to the same model used as a transcript-only prompted monitor; shared y-axis.
"""
import argparse
import json
from pathlib import Path

import matplotlib.colors as mcolors
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import matplotlib.transforms as mtransforms
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
import numpy as np

from scripts.analysis.eci_sweep import MODELS
from scripts.plotting._data import INK, INK_2, INK_3, LINE, SERIES_COLORS, SURFACE, save, style_axes
from scripts.plotting.plot_eci import NAMES
from scripts.plotting.plot_eci_grid import EXTRA_NAMES

LOGOS = Path(__file__).parent / "assets" / "logos"     # LobeHub icons (MIT), @lobehub/icons-static-png
LOGO = {"gpt41nano": "openai", "llama4mav": "meta-color", "qwen36flash": "qwen-color", "dsv4flash": "deepseek-color",
        "gem37flash": "gemini-color", "gem4argon": "gemini-color"}
MARKERS = ["o", "s", "D", "^", "v"]
WRAP = {"gpt41nano": "GPT-4.1\nnano", "llama4mav": "Llama 4\nMaverick", "qwen36flash": "Qwen 3.6\nFlash",
        "dsv4flash": "DeepSeek-\nV4-Flash", "gem37flash": "Gemini 3.7\nFlash"}
def _mix(hex_: str, other: tuple, t: float) -> tuple:
    rgb = np.array(mcolors.to_rgb(hex_))
    return tuple(rgb * (1 - t) + np.array(other) * t)


DARK = lambda c: _mix(c, (0, 0, 0), 0.25)          # interrogation: the line colour, darkened
LIGHT = lambda c: _mix(c, (1, 1, 1), 0.5)          # prompted monitor: the line colour, lightened


TITLE = "Models as interrogator (line) vs interrogated"
NEUTRAL = "#8a8a86"                                 # interrogated-only models (no line of their own)


def tinted_logo(tag: str, color) -> np.ndarray:
    """The provider logo as a one-colour silhouette (its alpha channel filled with `color`), so a logo on the x axis
    and the line of the same model read as one entity. Not the providers' real colours."""
    img = plt.imread(LOGOS / f"{LOGO[tag]}.png")
    out = np.zeros_like(img)
    out[..., :3] = mcolors.to_rgb(color)
    out[..., 3] = img[..., 3]
    return out


def _line_colors(tags: list[str]) -> dict:
    return {t: SERIES_COLORS[c] for c, t in enumerate(tags)}


SELF_MS, SELF_MEW = 12, 2.2


def interrogator_box(ax, tags: list[str], Y: np.ndarray, f: float):
    """Boxed key right of the axes, titled "Interrogator model": line + marker sample, tinted logo, name (ECI).
    Rows are ordered by ECI, highest on top."""
    order = sorted(range(len(tags)), key=lambda c: -MODELS[tags[c]][1])
    x0, w, row_h, top_pad = 1.03, 0.47, 0.085, 0.10
    h = top_pad + row_h * len(order) + 0.03
    y_top = 0.5 + h / 2
    ax.add_patch(mpatches.FancyBboxPatch((x0, y_top - h), w, h, boxstyle="round,pad=0,rounding_size=0.015",
                                         transform=ax.transAxes, fc=SURFACE, ec=LINE, lw=1, clip_on=False, zorder=5))
    ax.text(x0 + 0.03, y_top - 0.05, "Interrogator model", transform=ax.transAxes, fontsize=11 * f, color=INK,
            fontweight="bold", va="center", ha="left", zorder=6)
    for k, c in enumerate(order):
        t, col = tags[c], SERIES_COLORS[c]
        y = y_top - top_pad - row_h * (k + 0.5)
        ax.add_line(plt.Line2D([x0 + 0.03, x0 + 0.09], [y, y], transform=ax.transAxes, color=col, lw=2, clip_on=False, zorder=6))
        ax.add_line(plt.Line2D([x0 + 0.06], [y], transform=ax.transAxes, color=col, marker=MARKERS[c], ms=8, mec=SURFACE,
                               mew=2, clip_on=False, zorder=7))
        ax.add_artist(AnnotationBbox(OffsetImage(tinted_logo(t, col), zoom=0.028 * f), (x0 + 0.125, y), xycoords=ax.transAxes,
                                     frameon=False, box_alignment=(0.5, 0.5), annotation_clip=False, zorder=6))
        ax.text(x0 + 0.155, y, f"{NAMES[t]} ({MODELS[t][1]:.0f})", transform=ax.transAxes, fontsize=10 * f, color=INK,
                va="center", ha="left", zorder=6)


def draw_lines(ax, tags: list[str], rows: list[tuple], standalone: bool = False):
    """One line per interrogator across the interrogated models (rows: (eci, tag, values per interrogator, CIs))."""
    eci = np.array([r[0] for r in rows])
    Y, E = np.vstack([r[2] for r in rows]), np.vstack([r[3] for r in rows])
    f = 1.3 if standalone else 1.0          # font scale
    style_axes(ax)
    ax.tick_params(labelsize=10 * f)
    for c, t in enumerate(tags):
        y, e = Y[:, c], E[:, c]
        col = SERIES_COLORS[c]
        ax.fill_between(eci, y - e, y + e, color=col, alpha=0.10, lw=0, zorder=1)
        ax.plot(eci, y, color=col, lw=2, marker=MARKERS[c], ms=8, mec=SURFACE, mew=2, zorder=3, label=NAMES[t])
        for r, row in enumerate(rows):      # the model interrogating itself: larger marker with a dark ring
            if row[1] == t:
                ax.plot([eci[r]], [y[r]], color=col, marker=MARKERS[c], ms=SELF_MS, mec=INK, mew=SELF_MEW, zorder=4)
    ax.axhline(0.1, color=INK_3, lw=1, ls=(0, (4, 3)), zorder=2)
    ax.text(138, 0.035, "chance", color=INK_3, fontsize=10 * f, va="center", ha="center")
    ax.set_xticks(eci)
    ax.set_xticklabels([f"{e:.0f}" for e in eci], fontsize=10 * f)
    ax.tick_params(axis="x", length=5, width=1, color=INK_3, pad=3)
    # provider logo under each ECI tick on a short dotted leader, all on one line
    # logos tinted with the same model's line colour (grey for interrogated-only models such as Gemini 4 Argon)
    trans = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)
    lc = _line_colors(tags)
    for e, t, _, _ in rows:
        y_end = -0.17
        ax.add_line(plt.Line2D([e, e], [-0.075, y_end + 0.045], transform=trans, color=INK_3, lw=1, ls=(0, (1, 2)), clip_on=False))
        img = tinted_logo(t, lc.get(t, NEUTRAL))
        ax.add_artist(AnnotationBbox(OffsetImage(img, zoom=0.034 * (1.2 if standalone else 1)), (e, y_end), xycoords=trans, frameon=False,
                                      box_alignment=(0.5, 0.5), annotation_clip=False))
    ax.set_xlim(eci[0] - 2, eci[-1] + 2)
    ax.set_ylim(0, 1)
    ax.set_xlabel("Interrogated model (ECI)", fontsize=12 * f, color=INK_2, labelpad=58 if standalone else 46)
    ax.set_ylabel("mean pAUROC@20", fontsize=12 * f, color=INK_2)
    if standalone:     # centred title (larger than the axis titles); centred legend rows below the x-axis title
        ax.set_title(TITLE, fontsize=19, color=INK, loc="center", pad=16)
        interrogator_box(ax, tags, Y, f)
    else:
        ax.set_title(TITLE, fontsize=13, color=INK, loc="left", pad=58)
        ax.legend(title="Interrogator", fontsize=10, title_fontsize=10, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0),
                  ncol=3, handlelength=2.2, columnspacing=1.2, borderaxespad=0.2, alignment="left")
    ax.grid(axis="x", visible=False)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--json", default="plots/eci/eci_grid.json")
    a = p.parse_args()
    src = Path(a.json)
    d = json.loads(src.read_text())
    tags = d["tags"]                                     # sorted by ECI; cells[row = interrogated][col = interrogator]
    cells, ci = np.array(d["cells"]), np.array(d["ci"])
    n = len(tags)
    # interrogated axis: the grid models plus the interrogated-only rows (Gemini 4 Argon), sorted by ECI
    rows = [(MODELS[t][1], t, cells[r], ci[r]) for r, t in enumerate(tags)]
    rows += [(x["eci"], k, np.array(x["cells"]), np.array(x["ci"])) for k, x in (d.get("extra_rows") or {}).items()]
    rows.sort(key=lambda r: r[0])
    eci = np.array([r[0] for r in rows])
    Y, E = np.vstack([r[2] for r in rows]), np.vstack([r[3] for r in rows])

    if np.isnan(np.array(d["strip"], dtype=float)).all():     # no monitor strip (e.g. eci_grid2): only the standalone lines figure
        fig, ax = plt.subplots(figsize=(13.6, 6.6), dpi=160, facecolor=SURFACE)
        fig.subplots_adjust(left=0.07, right=0.67, top=0.9, bottom=0.25)
        draw_lines(ax, tags, rows, standalone=True)
        save(fig, src.with_name(src.stem.replace("eci_grid", "eci_lines_no_bars") + ".png"))
        return
    fig, (axl, axr) = plt.subplots(1, 2, figsize=(12.4, 6.0), dpi=160, facecolor=SURFACE, sharey=True,
                                   gridspec_kw={"width_ratios": [1.2, 1], "wspace": 0.06})
    fig.subplots_adjust(left=0.065, right=0.99, top=0.81, bottom=0.3)

    # left: one line per interrogator across interrogated models
    # left: one line per interrogator across interrogated models
    draw_lines(axl, tags, rows)

    # right: interrogation (mean over interrogated) vs the same model as a prompted monitor
    style_axes(axr)
    x = np.arange(n)
    w = 0.36
    cm, cm_ci = np.array(d["colmean"]), np.array(d["colmean_ci"])
    st, st_ci = np.array(d["strip"]), np.array(d["strip_ci"])
    for off, vals, errs, shade, lab in ((-w / 2 - 0.01, cm, cm_ci, DARK, "Interrogation (mean over interrogated models)"),
                                         (w / 2 + 0.01, st, st_ci, LIGHT, "Prompted monitor")):
        cols = [shade(SERIES_COLORS[c]) for c in range(n)]     # each model in its line colour from the left panel
        axr.bar(x + off, vals, w, color=cols, zorder=3)
        axr.bar([np.nan], [np.nan], w, color=shade("#7a7a76"), label=lab)   # neutral legend swatch: darker / lighter
        axr.errorbar(x + off, vals, yerr=errs, fmt="none", ecolor=INK_2, elinewidth=1.2, capsize=0, zorder=4)
        for xi, v, e in zip(x + off, vals, errs):
            axr.text(xi, v + e + 0.015, f"{v:.2f}", ha="center", va="bottom", fontsize=9.5, color=INK)
    axr.axhline(0.1, color=INK_3, lw=1, ls=(0, (4, 3)), zorder=2)
    axr.set_xticks(x)
    axr.set_xticklabels([f"{WRAP[t]}\n({MODELS[t][1]:.0f})" for t in tags], fontsize=10)
    axr.tick_params(axis="y", labelleft=False)
    axr.set_xlabel("Monitor model (ECI)", fontsize=12, color=INK_2, labelpad=6)
    axr.set_title("Interrogation vs prompted monitoring", fontsize=13, color=INK, loc="left", pad=58)
    axr.legend(fontsize=10, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=1, borderaxespad=0.2)
    axr.grid(axis="x", visible=False)

    out = src.with_name(src.stem.replace("eci_grid", "eci_lines") + ".png")
    save(fig, out)

    # the left panel on its own
    fig, ax = plt.subplots(figsize=(13.6, 6.6), dpi=160, facecolor=SURFACE)
    fig.subplots_adjust(left=0.07, right=0.67, top=0.9, bottom=0.25)
    draw_lines(ax, tags, rows, standalone=True)
    save(fig, src.with_name(src.stem.replace("eci_grid", "eci_lines_no_bars") + ".png"))


if __name__ == "__main__":
    main()
