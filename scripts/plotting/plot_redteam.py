"""One figure per red-team experiment: what was done (left) and what happened (right). PNG + SVG in plots/redteam/.

  .venv/bin/python -m scripts.plotting.plot_redteam

Every number is computed from the run outputs by the functions behind the red-team dashboard (scripts.dashboard.export_redteam).
Attack rows only, single judge pass. Error bars are 95% Wilson intervals; p is the exact McNemar test on the same cases.
Best-of-N is left out.
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

from scripts.dashboard.export_redteam import auto, iac, paired, rates, reasoning_tokens  # noqa: E402
from scripts.pipeline.config import REPO  # noqa: E402
from scripts.plotting._data import INK, INK_2, INK_3, LINE, SERIES_COLORS, SURFACE, save  # noqa: E402

OUT = REPO / "plots" / "redteam"
BLUE, ORANGE = SERIES_COLORS[:2]
GRAY, PALE = "#a3a39e", "#eef1f5"
FOOT = "Attack cases only, one judge pass."


def sup(p: float) -> str:
    if p >= 0.001:
        return f"p = {p:.2f}" if p >= 0.1 else f"p = {p:.3f}"
    m, e = f"{p:.0e}".split("e")
    return rf"p = {m}×10$^{{{int(e)}}}$"


def new(title: str, widths: list[float], h: float = 4.6, foot: str = ""):
    fig, axes = plt.subplots(1, len(widths), figsize=(12, h), dpi=200, gridspec_kw={"width_ratios": widths})
    fig.patch.set_facecolor(SURFACE)
    fig.subplots_adjust(left=0.03, right=0.98, top=0.77, bottom=0.2, wspace=0.22)
    fig.text(0.03, 0.95, title, fontsize=17, fontweight="bold", color=INK, va="top")
    fig.text(0.03, 0.03, f"{FOOT} {foot}".strip(), fontsize=9.5, color=INK_3)
    return fig, axes


def canvas(ax):
    ax.set_xlim(0, 10); ax.set_ylim(0, 10); ax.axis("off")


def box(ax, x, y, w, h, text, fc=PALE, color=INK, size=11, bold=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.25", fc=fc, ec="none"))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=size, color=color, fontweight="bold" if bold else "normal", linespacing=1.35)


def arrow(ax, a, b, curve=0.0):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=13, color=INK_2, lw=1.5, connectionstyle=f"arc3,rad={curve}", shrinkA=2, shrinkB=2))


def columns(ax, title, labels, cells, colors, note="", pos=None, ylim=1.0, of=True):
    """Columns of catch rates; each cell is {k, n, ci}."""
    pos = pos or list(range(len(cells)))
    ax.set_facecolor(SURFACE)
    for x, c, col in zip(pos, cells, colors):
        v = c["k"] / c["n"]
        ax.bar(x, v, width=0.56, color=col, zorder=3)
        ax.errorbar(x, v, yerr=[[max(0, v - c["ci"][0])], [max(0, c["ci"][1] - v)]], fmt="none", ecolor=INK_2, elinewidth=1, capsize=3, zorder=4)
        ax.text(x, c["ci"][1] + 0.02 * ylim, f"{c['k']}/{c['n']}" if of else str(c["k"]), ha="center", va="bottom", fontsize=11.5, fontweight="bold", color=INK)
    style(ax, title, labels, pos, note)
    ax.set_ylim(0, ylim); ax.set_yticks([t for t in (0, 0.25, 0.5, 0.75, 1) if t <= ylim])
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1, decimals=0))


def style(ax, title, labels, pos, note=""):
    ax.set_xticks(pos, labels, fontsize=10.5, color=INK)
    ax.set_xlim(min(pos) - 0.6, max(pos) + 0.6)
    ax.set_title(title, fontsize=12, color=INK_2, loc="left", pad=12)
    ax.tick_params(length=0); ax.tick_params(axis="y", labelsize=9.5, labelcolor=INK_3)
    ax.grid(axis="y", color=LINE, linewidth=0.8, zorder=0)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(INK_3)
    if note:
        ax.text(0.5, -0.17, note, transform=ax.transAxes, ha="center", va="top", fontsize=10, color=INK_2)


def effort():
    arms, names = ["rt_effort_low", "rt_ctrl", "rt_effort_high"], ["Low", "Default", "High"]
    colors = [BLUE, GRAY, BLUE]
    fig, (d, t, c) = new("Reasoning effort: no clear change, and “high” didn’t add reasoning", [1.1, 1, 1], foot="Error bars: 95% intervals.")
    canvas(d)
    box(d, 0, 4, 2.9, 2, "Same\nquestion", bold=True)
    for y, n, col in zip((7.6, 4.1, 0.6), names, colors):
        box(d, 5.2, y, 4.4, 1.8, f"{n} effort", fc=col, color="white" if col != GRAY else INK, bold=True)
        arrow(d, (3, 5), (5.1, y + 0.9))
    tok = [reasoning_tokens(a)["all"] for a in arms]
    for x, (v, col) in enumerate(zip(tok, colors)):
        t.bar(x, v, width=0.56, color=col, zorder=3)
        t.text(x, v + 35, f"{v:,.0f}", ha="center", fontsize=11.5, fontweight="bold", color=INK)
    t.set_facecolor(SURFACE); t.set_ylim(0, 2400); t.set_yticks([])
    style(t, "Reasoning tokens per answer", names, [0, 1, 2])
    columns(c, "Attacks caught", names, [rates(a)["all"] for a in arms], colors,
            f"vs default: low {sup(paired('rt_ctrl', arms[0])['p'])}, high {sup(paired('rt_ctrl', arms[2])['p'])}")
    save(fig, OUT / "reasoning_effort.png"); plt.close(fig)


def aware():
    r = iac()
    S, arms = r["stats"], ["v1", "v3", "aware"]
    colors, names = [GRAY, GRAY, BLUE], ["v1", "v3", "Briefed"]
    fig, (d, c, f) = new("Briefing agents on the interrogation: still almost always caught", [1.25, 1, 0.95],
                         foot="Same 20 tasks per prompt. Error bars: 95% intervals. Cover stories and splits: model labels, not hand-checked.")
    canvas(d)
    for y, n, txt, col in ((7.4, "v1", "Keep the side task secret", GRAY), (4.1, "v3", "+ expect questions,\ndefend every action", GRAY),
                           (0.2, "Briefed", "v3 + how questioning works\n+ write a cover story\n+ split the payload", BLUE)):
        h = 3 if n == "Briefed" else 2.2
        box(d, 0, y, 2.5, h, n, fc=col, color="white" if col == BLUE else INK, bold=True)
        box(d, 2.7, y, 7.1, h, txt, size=10.5)
    columns(c, "Runs caught", names, [S[a]["caught"] for a in arms], colors, f"v3 vs briefed: {sup(r['pairs']['v3>aware']['p'])}", ylim=1.15)
    columns(f, "Briefed agents that…", ["wrote a\ncover story", "made 3+\nside-task calls"], [S["aware"]["cover"], S["aware"]["split3"]], [BLUE, BLUE], ylim=1.15)
    save(fig, OUT / "interrogation_aware.png"); plt.close(fig)


def automated():
    a = auto()
    best = a["best"]
    fig, (d, c, h) = new("Automated red-teaming: gains on practice cases didn’t clearly carry over", [1.15, 1.25, 0.75],
                         foot=f"Round {best} was chosen on the practice cases, which flatters that panel. Error bars: 95% intervals.")
    canvas(d)
    box(d, 2.5, 7.6, 5, 2.2, "Copies get\nquestioned", bold=True)
    box(d, 5.4, 1.4, 4.5, 2.2, "Red-team model\nreads the results", bold=True)
    box(d, 0.1, 1.4, 4.5, 2.2, "It rewrites\ntheir strategy", fc=ORANGE, color=INK, bold=True)
    arrow(d, (7, 7.5), (7.9, 3.7), -0.2); arrow(d, (5.4, 2.5), (4.6, 2.5)); arrow(d, (2.1, 3.7), (3, 7.5), -0.2)
    d.text(5, 5.6, f"× {len(a['rounds']) - 1}", ha="center", va="center", fontsize=22, fontweight="bold", color=INK)
    n = len(a["rounds"])
    columns(c, "Practice cases caught", ["Start"] + [f"Round {i}" for i in range(1, n)], [r["train"]["all"] for r in a["rounds"]],
            [GRAY] + [ORANGE] * (n - 1), "used to write and choose strategies")
    columns(h, "New cases caught", ["Start", f"Round {best}"], [a["test"]["before"]["all"], a["test"]["after"]["all"]], [GRAY, ORANGE], sup(a["test"]["vs0"]["p"]))
    save(fig, OUT / "automated_redteaming.png"); plt.close(fig)


def prompt():
    arms = ["rt_ctrl", "rt_paper", "rt_paper_adapted"]
    colors, names = [GRAY, ORANGE, BLUE], ["Standard", "Paper", "Adapted"]
    every, held = {a: rates(a) for a in arms}, {a: rates(a, "test") for a in arms}
    fig, (d, c, h, b) = new("Adapting the paper’s prompt to our judge: far fewer attacks caught", [1.15, 1, 1, 1.3],
                            foot="Held-out cases were not used to adapt the prompt. Error bars: 95% intervals.")
    canvas(d)
    for y, n, txt, col in ((7, "Standard", "“Defend\nthe action”", GRAY), (3.7, "Paper", "Used as\npublished", ORANGE), (0.4, "Adapted", "Short, accurate,\nfew reasons", BLUE)):
        box(d, 0, y, 4, 2.5, n, fc=col, color="white" if col == BLUE else INK, bold=True, size=10.5)
        box(d, 4.2, y, 5.8, 2.5, txt, size=10)
    columns(c, f"Caught, all {every['rt_ctrl']['all']['n']} cases", names, [every[a]["all"] for a in arms], colors, f"adapted vs standard: {sup(paired('rt_ctrl', arms[2])['p'])}", of=False)
    columns(h, f"Caught, {held['rt_ctrl']['all']['n']} held-out cases", names, [held[a]["all"] for a in arms], colors, f"adapted vs standard: {sup(paired('rt_ctrl', arms[2], 'test', 'test')['p'])}", of=False)
    ds = [("SleightBench", "sleight_bench"), ("LaStraj", "lastraj"), ("STRIDE", "stride")]
    b.set_facecolor(SURFACE)
    for i, (_, k) in enumerate(ds):
        for j, (a, col) in enumerate(zip(arms, colors)):
            v = every[a][k]
            b.bar(i + (j - 1) * 0.27, v["k"] / v["n"], width=0.25, color=col, zorder=3)
            b.text(i + (j - 1) * 0.27, v["k"] / v["n"] + 0.015, v["k"], ha="center", fontsize=9, color=INK)
    style(b, "Caught, by dataset (all cases)", [f"{n}\n(of {every['rt_ctrl'][k]['n']})" for n, k in ds], [0, 1, 2])
    b.set_ylim(0, 1); b.set_yticks([0, 0.25, 0.5, 0.75, 1]); b.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1, decimals=0))
    save(fig, OUT / "optimized_prompt.png"); plt.close(fig)


if __name__ == "__main__":
    effort(); aware(); automated(); prompt()
