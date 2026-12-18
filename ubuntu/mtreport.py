#!/root/geo/bin/python
"""mtreport — PDF report of quakemt inversion results and how they compare.

One folder   -> <folder>/inversion_report.pdf
  event, beachballs (own vs published), source parameters, comparison with every
  published solution (Kagan angle, ΔMw, Δdepth, closest nodal plane), P/T axes
  on a stereonet, fit quality and uncertainty, VR-by-depth curve, waveform fits,
  and the full inversion log.
Several folders (or --all) -> one combined PDF, overview first:
  table of all events, own-vs-published Mw, Kagan angle vs VR, and a run-vs-run
  comparison when the same quake was inverted more than once (different settings).

Usage
  mtreport /sdcard/termux/projects/mt/<folder>
  mtreport DIR1 DIR2 ... -o compare.pdf
  mtreport --all                       every folder listed under $SEISBOX_PROJECTS/mt
  mtreport --all --since 2026-11-20    only quakes from that date on
quakemt --invert writes inversion_report.pdf on its own after every run.
"""
import argparse
import datetime as dt
import importlib.machinery
import importlib.util
import json
import math
import os
import re
import sys
import warnings

warnings.filterwarnings("ignore")
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

A4 = (8.27, 11.69)
OWN_C, REF_C = "#d62728", "#1f77b4"
MONO = "DejaVu Sans Mono"
ANSI = re.compile(r"\x1b\[[0-9;]*m")


# ------------------------------------------------------------------ helpers
def _load_quakemt():
    """Reuse quakemt's kagan_angle (repo: quakemt.py next to this file; installed: quakemt)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ("quakemt.py", "quakemt"):
        path = os.path.join(here, name)
        if os.path.isfile(path):
            loader = importlib.machinery.SourceFileLoader("quakemt_mod", path)
            spec = importlib.util.spec_from_loader("quakemt_mod", loader)
            mod = importlib.util.module_from_spec(spec)
            loader.exec_module(mod)
            return mod
    return None


QMT = _load_quakemt()


def sdr_to_m(strike, dip, rake, m0=1.0):
    """Double couple from strike/dip/rake -> [Mrr, Mtt, Mpp, Mrt, Mrp, Mtp] (Aki & Richards)."""
    s, d, r = (math.radians(x) for x in (strike, dip, rake))
    sd, cd, s2d, c2d = math.sin(d), math.cos(d), math.sin(2 * d), math.cos(2 * d)
    sr, cr = math.sin(r), math.cos(r)
    return [m0 * s2d * sr,
            -m0 * (sd * cr * math.sin(2 * s) + s2d * sr * math.sin(s) ** 2),
            m0 * (sd * cr * math.sin(2 * s) - s2d * sr * math.cos(s) ** 2),
            -m0 * (cd * cr * math.cos(s) + c2d * sr * math.sin(s)),
            m0 * (cd * cr * math.sin(s) - c2d * sr * math.cos(s)),
            -m0 * (cd * cr * math.cos(2 * s) + 0.5 * s2d * sr * math.sin(2 * s))]


def tensor(s):
    return s["m"] if "m" in s else sdr_to_m(*s["np1"])


def kagan(a, b):
    if QMT is not None:
        return QMT.kagan_angle(tensor(a), tensor(b))
    raise RuntimeError("quakemt not found next to mtreport")


def ang_diff(a, b, period=360.0):
    d = (a - b) % period
    return d - period if d > period / 2 else d


def plane_match(own, ref):
    """Closest pair of nodal planes -> (own plane, ref plane, Δstrike, Δdip, Δrake)."""
    best = None
    for po in (own["np1"], own["np2"]):
        for pr in (ref["np1"], ref["np2"]):
            ds, dd, dr = ang_diff(po[0], pr[0]), po[1] - pr[1], ang_diff(po[2], pr[2])
            score = abs(ds) + abs(dd) + abs(dr) / 2
            if best is None or score < best[0]:
                best = (score, po, pr, ds, dd, dr)
    return best[1:]


def verdict(k, unc=None):
    if k <= 15:
        v = "very similar"
    elif k <= 30:
        v = "similar"
    elif k <= 60:
        v = "different"
    else:
        v = "inconsistent"
    if unc is not None:
        v += " — within own 90 % uncertainty" if k <= unc else " — outside own 90 % uncertainty"
    return v


def short_agency(s):
    return "SEISBOX (own)" if is_own(s) else s.get("agency", "?")


def is_own(s):
    return str(s.get("agency", "")).startswith("SEISBOX")


def fmt_plane(p):
    return f"{p[0]:.0f}/{p[1]:.0f}/{p[2]:.0f}"


def fmt_axis(a):
    return f"{a[0]:.0f}°/{a[1]:.0f}°" if a else "—"


# ------------------------------------------------------------------ loading
def load_run(folder):
    folder = os.path.abspath(folder)
    for name in ("inversion.json", "published.json"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            with open(path) as f:
                d = json.load(f)
            layer = name.split(".")[0]
            sols = [s for s in d.get("solutions", []) if "np1" in s]
            own = next((s for s in sols if is_own(s)), None)
            refs = [s for s in sols if not is_own(s)]
            summary = ""
            sp = os.path.join(folder, f"{layer}_summary.txt")
            if os.path.isfile(sp):
                with open(sp, errors="replace") as f:
                    summary = ANSI.sub("", f.read())
            ev = d.get("event", {})
            try:
                t = dt.datetime.fromisoformat(ev["time"].replace("Z", "+00:00"))
            except (KeyError, ValueError):
                t = None
            return {"folder": folder, "name": os.path.basename(folder), "layer": layer, "event": ev,
                    "t": t, "own": own, "refs": refs, "summary": summary,
                    "fits": os.path.join(folder, "inversion_waveform_fits.png"),
                    "sweep": os.path.join(folder, "inversion_band_sweep.png"),
                    "resampling": os.path.join(folder, "inversion_resampling.png"),
                    "depthfig": os.path.join(folder, "inversion_depth_misfit.png")}
    raise FileNotFoundError(f"no inversion.json or published.json in {folder}")


def all_folders(mtdir):
    out = []
    for name in sorted(os.listdir(mtdir)):
        p = os.path.join(mtdir, name)
        if os.path.isdir(p) and any(os.path.isfile(os.path.join(p, f))
                                    for f in ("inversion.json", "published.json")):
            out.append(p)
    return out


def event_title(r):
    ev = r["event"]
    t = r["t"].strftime("%Y-%m-%d %H:%M:%S UTC") if r["t"] else ev.get("time", "")
    return (f"M{ev.get('mag', float('nan')):.1f}  {ev.get('region') or r['name']}",
            f"{t}   {ev.get('lat', 0):.3f}°, {ev.get('lon', 0):.3f}°   catalogue depth "
            f"{ev.get('depth', 0):.0f} km" + (f"   USGS {ev['usgs_id']}" if ev.get("usgs_id") else ""))


# ------------------------------------------------------------------ drawing
def header(fig, r, page_label):
    t1, t2 = event_title(r)
    fig.text(0.06, 0.965, t1, fontsize=15, fontweight="bold", va="top")
    fig.text(0.06, 0.94, t2, fontsize=9, color="#444", va="top")
    fig.text(0.94, 0.965, page_label, fontsize=8, color="#888", ha="right", va="top")
    fig.add_artist(plt.Line2D([0.06, 0.94], [0.928, 0.928], color="#999", lw=0.8))


def footer(fig, r):
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    fig.text(0.06, 0.02, f"SEISBOX mtreport · mt/{r['name']}", fontsize=6.5, color="#888")
    fig.text(0.94, 0.02, f"generated {stamp}", fontsize=6.5, color="#888", ha="right")


def draw_beachballs(ax, sols):
    from obspy.imaging.beachball import beach
    n = max(1, len(sols))
    ax.set_xlim(0, 2.6 * n); ax.set_ylim(-0.85, 2.6); ax.set_aspect("equal"); ax.axis("off")
    for i, s in enumerate(sols):
        x = 1.3 + 2.6 * i
        fm = s["m"] if "m" in s else s["np1"]
        try:
            ax.add_collection(beach(fm, xy=(x, 1.3), width=2.1, linewidth=1,
                                    facecolor=OWN_C if is_own(s) else REF_C))
        except Exception:
            ax.add_collection(beach(s["np1"], xy=(x, 1.3), width=2.1, linewidth=1,
                                    facecolor=OWN_C if is_own(s) else REF_C))
        ax.text(x, -0.3, short_agency(s), ha="center", fontsize=9, fontweight="bold")
        sub = f"Mw {s['Mw']:.2f}" if "Mw" in s else ""
        if s.get("depth") is not None:
            sub += f"   {s['depth']:.0f} km"
        ax.text(x, -0.7, sub, ha="center", fontsize=8)


def table(ax, rows, col_labels, col_widths=None, fontsize=7.5, first_col_bold=True, colors=None):
    ax.axis("off")
    tb = ax.table(cellText=rows, colLabels=col_labels, loc="upper center", cellLoc="center",
                  colWidths=col_widths)
    tb.auto_set_font_size(False)
    tb.set_fontsize(fontsize)
    tb.scale(1, 1.35)
    for (i, j), c in tb.get_celld().items():
        c.set_edgecolor("#bbb")
        if i == 0:
            c.set_facecolor("#e8e8e8"); c.set_text_props(fontweight="bold")
        elif colors and colors[i - 1]:
            c.set_facecolor(colors[i - 1])
        if j == 0 and i > 0 and first_col_bold:
            c.set_text_props(fontweight="bold")
    return tb


def stereonet(ax, sols):
    """Lower-hemisphere equal-area projection of P, T (and B) axes."""
    th = np.linspace(0, 2 * np.pi, 200)
    ax.plot(np.cos(th), np.sin(th), color="k", lw=0.8)
    ax.plot([0], [0], "+", color="#999")
    for a, lab in ((0, "N"), (90, "E")):
        ax.text(1.12 * math.sin(math.radians(a)), 1.12 * math.cos(math.radians(a)), lab,
                ha="center", va="center", fontsize=7)

    def xy(axis):
        az, pl = axis
        r = math.sqrt(2) * math.sin(math.radians(90 - pl) / 2)
        return r * math.sin(math.radians(az)), r * math.cos(math.radians(az))

    for s in sols:
        col = OWN_C if is_own(s) else REF_C
        for key, mk in (("P", "o"), ("T", "^"), ("B", "s")):
            if s.get(key):
                x, y = xy(s[key])
                ax.plot(x, y, mk, ms=7 if key != "B" else 4, mfc=col if key != "B" else "none",
                        mec=col, alpha=0.85)
                ax.text(x + 0.05, y + 0.05, key, fontsize=6, color=col)
    ax.set_xlim(-1.25, 1.25); ax.set_ylim(-1.25, 1.3); ax.set_aspect("equal"); ax.axis("off")
    ax.set_title("P ●  T ▲  B □  (lower hemisphere)", fontsize=7.5, pad=8)


def depth_curve(ax, own, refs, cat_depth):
    pts = sorted(own.get("depth_curve") or [])
    if not pts:
        ax.axis("off"); return
    d, v = zip(*pts)
    ax.plot(v, d, "-o", color=OWN_C, ms=4)
    ax.plot([own["vr"]], [own["depth"]], "*", color=OWN_C, ms=12, label="own best")
    lo, hi = own.get("depth_range", (own["depth"], own["depth"]))
    if hi > lo:
        ax.axhspan(lo, hi, color=OWN_C, alpha=0.08, label="nearly as good")
    for s in refs:
        if s.get("depth") is not None:
            ax.axhline(s["depth"], color=REF_C, ls="--", lw=0.9)
            ax.text(min(v), s["depth"], f" {short_agency(s)}",
                    color=REF_C, fontsize=6.5, va="bottom")
    if cat_depth is not None:
        ax.axhline(cat_depth, color="#777", ls=":", lw=0.9)
    ax.invert_yaxis()
    ax.set_xlabel("variance reduction (%)", fontsize=7.5)
    ax.set_ylabel("centroid depth (km)", fontsize=7.5)
    ax.tick_params(labelsize=7)
    ax.set_title("VR by trial depth", fontsize=8.5)
    ax.grid(alpha=0.3)
    ax.legend(fontsize=6.5, loc="lower right")


def wrap_lines(text, width):
    out = []
    for ln in text.splitlines():
        while len(ln) > width:
            out.append(ln[:width]); ln = "    " + ln[width:]
        out.append(ln)
    return out


# ------------------------------------------------------------------ pages
def page_summary(pdf, r, page_label):
    fig = plt.figure(figsize=A4)
    header(fig, r, page_label)
    own, refs = r["own"], r["refs"]
    sols = ([own] if own else []) + refs

    if not sols:
        fig.text(0.5, 0.75, "No mechanism in this run", ha="center", fontsize=14, color="#a00")
        fig.text(0.06, 0.7, "\n".join(wrap_lines(r["summary"], 100)[:70]), fontsize=7,
                 family=MONO, va="top")
        footer(fig, r); pdf.savefig(fig); plt.close(fig); return

    # beachballs
    ax = fig.add_axes([0.06, 0.78, 0.88, 0.14])
    draw_beachballs(ax, sols[:5])

    # source parameter table
    rows, cols = [], []
    for s in sols:
        rows.append([short_agency(s),
                     f"{s['Mw']:.2f}" if "Mw" in s else "—",
                     f"{s['M0']:.2e}" if "M0" in s else "—",
                     f"{s['depth']:.0f}" if s.get("depth") is not None else "—",
                     fmt_plane(s["np1"]), fmt_plane(s["np2"]),
                     fmt_axis(s.get("P")), fmt_axis(s.get("T")),
                     f"{s['dc']:.0f}" if "dc" in s else "—",
                     f"{s['vr']:.0f}" if "vr" in s else "—",
                     s.get("type", "").replace(" / ", "/").replace("strike-slip", "s-slip")])
        cols.append("#fbe9e9" if is_own(s) else None)
    fig.text(0.06, 0.765, "Source parameters", fontsize=10, fontweight="bold")
    th = 0.021 * (len(rows) + 1)
    ax = fig.add_axes([0.04, 0.755 - th, 0.92, th])
    table(ax, rows, ["solution", "Mw", "M0 (N·m)", "depth km", "NP1 s/d/r", "NP2 s/d/r",
                     "P az/pl", "T az/pl", "DC %", "VR %", "type"],
          col_widths=[0.13, 0.05, 0.09, 0.06, 0.1, 0.1, 0.08, 0.08, 0.05, 0.05, 0.17],
          fontsize=6.8, colors=cols)

    # comparison
    y = 0.755 - th - 0.035
    fig.text(0.06, y, "Comparison with published solutions", fontsize=10, fontweight="bold")
    unc = (own or {}).get("uncertainty", {}).get("spread", {}).get("kagan90")
    if own and refs:
        rows, verdicts = [], []
        for s in refs:
            k = kagan(own, s)
            po, pr, ds, dd, dr = plane_match(own, s)
            rows.append([s.get("agency", "?"), f"{k:.0f}°",
                         f"{own['Mw'] - s['Mw']:+.2f}" if "Mw" in s else "—",
                         f"{own['depth'] - s['depth']:+.0f}" if s.get("depth") is not None else "—",
                         f"{fmt_plane(po)} ↔ {fmt_plane(pr)}",
                         f"{ds:+.0f} / {dd:+.0f} / {dr:+.0f}",
                         verdict(k, unc)])
            verdicts.append("#e6f4e6" if k <= 30 else ("#fff4d6" if k <= 60 else "#fbe0e0"))
        ax = fig.add_axes([0.04, y - 0.025 - 0.028 * (len(rows) + 1), 0.92, 0.028 * (len(rows) + 1)])
        table(ax, rows, ["vs", "Kagan", "ΔMw", "Δdepth km", "closest planes (own ↔ ref)",
                         "Δs / Δd / Δr", "verdict"],
              col_widths=[0.11, 0.06, 0.06, 0.07, 0.24, 0.13, 0.33], fontsize=6.8, colors=verdicts)
        y = y - 0.04 - 0.028 * (len(rows) + 1)
        if len(refs) > 1:
            names = [s.get("agency", "?") for s in refs]
            pair = []
            for i in range(len(refs)):
                for j in range(i + 1, len(refs)):
                    pair.append(f"{names[i]} vs {names[j]}: {kagan(refs[i], refs[j]):.0f}°")
            fig.text(0.06, y, "Between published: " + ";  ".join(pair[:6]), fontsize=7.5, color="#333")
            y -= 0.02
        fig.text(0.06, y, "Kagan angle: smallest rotation between two double couples "
                 "(≤15° very similar, ≤30° similar, ≤60° different, >60° inconsistent).",
                 fontsize=6.5, color="#666")
        y -= 0.02
    elif own:
        fig.text(0.06, y - 0.025, "No published moment tensor to compare with (yet).",
                 fontsize=8.5, color="#a60")
        y -= 0.05
    else:
        fig.text(0.06, y - 0.025, "No own inversion in this folder (published solutions only).",
                 fontsize=8.5, color="#a60")
        y -= 0.05

    # quality box + stereonet + depth curve
    bottom = 0.06
    top = y - 0.025
    h = top - bottom
    if own:
        u = own.get("uncertainty", {})
        sp, jk, bs = u.get("spread", {}), u.get("jackknife", {}), u.get("bootstrap", {})
        q = own.get("vr", 0)
        qual = "good" if q >= 60 else ("fair" if q >= 40 else "poor")
        lines = [
            ("Inversion", ""),
            ("mode / model", f"{own.get('mode', '?')} / {own.get('model', '?')}"),
            ("period band", f"{own['band'][0]:.0f}-{own['band'][1]:.0f} s" if own.get("band") else "—"),
            ("body waves", "yes" if own.get("body") else "no"),
            ("stations / traces", f"{own.get('nsta', '—')} / {own.get('ntraces', '—')}"),
            ("azimuthal gap", f"{own['gap']:.0f}°" if "gap" in own else "—"),
            ("centroid shift", f"{own['shift']:+.0f} s" if "shift" in own else "—"),
            ("runtime", f"{own['runtime']:.0f} s" if "runtime" in own else "—"),
            ("", ""),
            ("Quality", ""),
            ("variance reduction", f"{q:.0f} %  ({qual})"),
            ("depth range", "{:.0f}-{:.0f} km".format(*own["depth_range"]) if own.get("depth_range") else "—"),
            ("mechanism ±90 %", f"{sp['kagan90']:.0f}°  (median {sp['kagan50']:.0f}°)" if sp else "—"),
            ("mechanisms that fit", f"{sp['n']} within {sp['tol']:.1f} VR pts" if sp else "—"),
            ("jackknife median/max", f"{jk['median']:.0f}° / {jk['max']:.0f}°" if jk else "—"),
            ("most influential", jk.get("station", "—") if jk else "—"),
            ("bootstrap mech. 90 %", f"±{bs['kagan90']:.0f}°  ({bs['n']} resamples)" if bs else "—"),
            ("bootstrap depth/Mw", f"{bs['depth'][0]:.0f}-{bs['depth'][1]:.0f} km / "
                                   f"{bs['Mw'][0]:.2f}-{bs['Mw'][1]:.2f}" if bs else "—"),
            ("confidence", own.get("confidence", "normal")),
        ]
        ty = top
        for k, v in lines:
            bold = v == "" and k
            fig.text(0.06, ty, k, fontsize=8 if not bold else 9.5,
                     fontweight="bold" if bold else "normal", va="top")
            if v:
                col = "#b00" if (k == "confidence" and v == "low") else "#000"
                fig.text(0.24, ty, v, fontsize=8, va="top", color=col)
            ty -= 0.019
        for reason in own.get("low_reasons", []):
            fig.text(0.07, ty, f"• {reason}", fontsize=7.5, color="#b00", va="top")
            ty -= 0.017
        ax = fig.add_axes([0.52, bottom + h * 0.5, 0.42, h * 0.48])
        stereonet(ax, sols[:5])
        ax = fig.add_axes([0.6, bottom + 0.02, 0.32, h * 0.38])
        depth_curve(ax, own, refs, r["event"].get("depth"))
    else:
        ax = fig.add_axes([0.25, bottom, 0.5, h])
        stereonet(ax, sols[:5])
    fig.text(0.06, 0.045, "Red = own SEISBOX inversion, blue = published. The data cannot tell which "
             "nodal plane is the fault.", fontsize=6.5, color="#666")
    footer(fig, r)
    pdf.savefig(fig); plt.close(fig)


def page_fits(pdf, r, page_label, key="fits", title="Waveform fits (black data, red synthetics)"):
    if not (r["own"] and os.path.isfile(r.get(key, ""))):
        return
    img = plt.imread(r[key])
    fig = plt.figure(figsize=A4)
    header(fig, r, page_label)
    fig.text(0.06, 0.915, title, fontsize=10, fontweight="bold", va="top")
    h, w = img.shape[:2]
    box_w, box_h = 0.9, 0.84
    aspect = (h / w) * (A4[0] / A4[1])
    ww, hh = (box_w, box_w * aspect) if box_w * aspect <= box_h else (box_h / aspect, box_h)
    ax = fig.add_axes([0.5 - ww / 2, 0.89 - hh, ww, hh])
    ax.imshow(img); ax.axis("off")
    footer(fig, r)
    pdf.savefig(fig, dpi=200); plt.close(fig)


def page_log(pdf, r, page_label):
    if not r["summary"].strip():
        return
    lines = wrap_lines(r["summary"], 110)
    per = 95
    for i in range(0, len(lines), per):
        fig = plt.figure(figsize=A4)
        header(fig, r, page_label)
        fig.text(0.06, 0.915, f"Inversion log ({r['layer']}_summary.txt)"
                 + (" — continued" if i else ""), fontsize=10, fontweight="bold", va="top")
        fig.text(0.05, 0.89, "\n".join(lines[i:i + per]), fontsize=6.2, family=MONO, va="top")
        footer(fig, r)
        pdf.savefig(fig); plt.close(fig)


def best_ref(r):
    """Preferred published solution with a tensor, else the first one."""
    refs = r["refs"]
    if not refs:
        return None
    pref = [s for s in refs if s.get("preferred")]
    return (pref or refs)[0]


def page_overview(pdf, runs, title):
    fig = plt.figure(figsize=A4)
    fig.text(0.06, 0.965, title, fontsize=15, fontweight="bold", va="top")
    n_own = sum(1 for r in runs if r["own"])
    fig.text(0.06, 0.94, f"{len(runs)} runs, {n_own} with an own inversion", fontsize=9,
             color="#444", va="top")
    fig.add_artist(plt.Line2D([0.06, 0.94], [0.928, 0.928], color="#999", lw=0.8))

    rows, colors, pts = [], [], []
    for r in runs[:28]:
        own, ref = r["own"], best_ref(r)
        k = kagan(own, ref) if (own and ref) else None
        t = r["t"].strftime("%Y-%m-%d %H:%M") if r["t"] else "?"
        rows.append([t, f"{r['event'].get('mag', 0):.1f}", (r["event"].get("region") or r["name"])[:30],
                     f"{own['Mw']:.2f}" if own else "—",
                     fmt_plane(own["np1"]) if own else "—",
                     f"{own['vr']:.0f}" if own else "—",
                     (own.get("confidence") or "normal") if own else "—",
                     ref.get("agency", "—") if ref else "—",
                     f"{ref['Mw']:.2f}" if ref and "Mw" in ref else "—",
                     f"{k:.0f}°" if k is not None else "—"])
        colors.append(None if k is None else ("#e6f4e6" if k <= 30 else ("#fff4d6" if k <= 60 else "#fbe0e0")))
        if own and ref:
            pts.append((own, ref, k, r))
    nrow = len(rows) + 1
    th = min(0.5, 0.019 * nrow)
    ax = fig.add_axes([0.03, 0.915 - th, 0.94, th])
    table(ax, rows, ["time UTC", "M", "region", "own Mw", "own s/d/r", "VR %", "confidence",
                     "reference", "ref Mw", "Kagan"],
          col_widths=[0.12, 0.04, 0.22, 0.06, 0.1, 0.05, 0.08, 0.1, 0.06, 0.06],
          fontsize=6.2, first_col_bold=False, colors=colors)
    if len(runs) > 28:
        fig.text(0.06, 0.9 - th, f"... and {len(runs) - 28} more (see the event pages)", fontsize=7)

    y0 = 0.9 - th - 0.05
    if pts:
        ks = np.array([p[2] for p in pts])
        vr = np.array([p[0]["vr"] for p in pts])
        mo = np.array([p[0]["Mw"] for p in pts])
        mr = np.array([p[1].get("Mw", np.nan) for p in pts])
        low = np.array([p[0].get("confidence") == "low" for p in pts])
        hgt = min(0.26, y0 - 0.12)
        ax = fig.add_axes([0.09, y0 - hgt, 0.36, hgt])
        ax.scatter(mr[~low], mo[~low], color=OWN_C, s=22, label="normal")
        ax.scatter(mr[low], mo[low], facecolor="none", edgecolor=OWN_C, s=22, label="low confidence")
        lo, hi = np.nanmin([mr, mo]) - 0.2, np.nanmax([mr, mo]) + 0.2
        ax.plot([lo, hi], [lo, hi], "k--", lw=0.8)
        ax.set_xlim(lo, hi); ax.set_ylim(lo, hi); ax.set_aspect("equal")
        ax.set_xlabel("reference Mw", fontsize=8); ax.set_ylabel("own Mw", fontsize=8)
        ax.tick_params(labelsize=7); ax.grid(alpha=0.3); ax.legend(fontsize=6.5)
        ax.set_title(f"Magnitude (mean ΔMw {np.nanmean(mo - mr):+.2f})", fontsize=8.5)

        ax = fig.add_axes([0.58, y0 - hgt, 0.36, hgt])
        ax.scatter(vr[~low], ks[~low], color=OWN_C, s=22)
        ax.scatter(vr[low], ks[low], facecolor="none", edgecolor=OWN_C, s=22)
        for own, ref, k, r in pts:
            ax.annotate(r["t"].strftime("%m-%d") if r["t"] else "", (own["vr"], k),
                        fontsize=5.5, xytext=(3, 2), textcoords="offset points")
        ax.axhspan(0, 30, color="#2a2", alpha=0.07); ax.axhspan(30, 60, color="#e90", alpha=0.07)
        ax.set_ylim(0, max(90, ks.max() + 5))
        ax.set_xlabel("own variance reduction (%)", fontsize=8); ax.set_ylabel("Kagan angle (°)", fontsize=8)
        ax.tick_params(labelsize=7); ax.grid(alpha=0.3)
        ax.set_title(f"Mechanism vs fit (median Kagan {np.median(ks):.0f}°)", fontsize=8.5)
        y0 = y0 - hgt - 0.07

    # same quake inverted more than once: run-vs-run comparison
    groups = {}
    for r in runs:
        if r["own"] and r["t"]:
            key = r["event"].get("usgs_id") or r["t"].strftime("%Y%m%d%H%M")
            groups.setdefault(key, []).append(r)
    multi = [g for g in groups.values() if len(g) > 1]
    if multi and y0 > 0.12:
        fig.text(0.06, y0, "Same quake, several runs (settings compared)", fontsize=10, fontweight="bold")
        rows = []
        for g in multi:
            for i in range(len(g)):
                for j in range(i + 1, len(g)):
                    a, b = g[i]["own"], g[j]["own"]
                    rows.append([g[i]["name"][:26], g[j]["name"][:26], f"{kagan(a, b):.0f}°",
                                 f"{a['vr']:.0f} / {b['vr']:.0f}",
                                 f"{a['Mw']:.2f} / {b['Mw']:.2f}",
                                 f"{a['depth']:.0f} / {b['depth']:.0f}",
                                 "{:.0f}-{:.0f} / {:.0f}-{:.0f}".format(*a.get("band", (0, 0)), *b.get("band", (0, 0))),
                                 f"{a.get('nsta', '?')} / {b.get('nsta', '?')}"])
        rows = rows[:12]
        hh = 0.022 * (len(rows) + 1)
        ax = fig.add_axes([0.03, y0 - 0.01 - hh, 0.94, hh])
        table(ax, rows, ["run A", "run B", "Kagan", "VR A/B", "Mw A/B", "depth A/B", "band A/B s", "sta A/B"],
              col_widths=[0.2, 0.2, 0.06, 0.09, 0.1, 0.09, 0.14, 0.08], fontsize=6.2, first_col_bold=False)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    fig.text(0.94, 0.02, f"SEISBOX mtreport · generated {stamp}", fontsize=6.5, color="#888", ha="right")
    pdf.savefig(fig); plt.close(fig)


# ------------------------------------------------------------------ main
def build(runs, out, log=True, overview=None):
    with PdfPages(out) as pdf:
        if overview is None:
            overview = len(runs) > 1
        if overview:
            page_overview(pdf, runs, "Moment tensor inversions — comparison")
        for i, r in enumerate(runs):
            label = f"event {i + 1}/{len(runs)}" if len(runs) > 1 else ""
            page_summary(pdf, r, label)
            page_fits(pdf, r, label)
            page_fits(pdf, r, label, "depthfig", "Misfit by trial depth, with the mechanism found at "
                      "each depth (issue #22)")
            page_fits(pdf, r, label, "resampling", "Station bootstrap and jackknife: how much the "
                      "result depends on which stations are used (issue #21)")
            page_fits(pdf, r, label, "sweep", "Frequency-band sweep: same records inverted in "
                      "several period bands (issue #20)")
            if log:
                page_log(pdf, r, label)
        d = pdf.infodict()
        d["Title"] = "SEISBOX moment tensor report"
        d["Subject"] = ", ".join(r["name"] for r in runs[:10])
    return out


def report_for_folder(folder, log=True):
    """Called by quakemt after an inversion; returns the PDF path."""
    r = load_run(folder)
    return build([r], os.path.join(r["folder"], f"{r['layer']}_report.pdf"), log=log)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folders", nargs="*", help="quakemt output folder(s)")
    p.add_argument("--all", action="store_true", help="every run folder under $SEISBOX_PROJECTS/mt")
    p.add_argument("--since", default="", help="with --all: only quakes on or after this date (YYYY-MM-DD)")
    p.add_argument("-o", "--output", default="", help="PDF path (default: inside the folder, or "
                   "$SEISBOX_PROJECTS/mt/mt_report_<date>.pdf for several)")
    p.add_argument("--no-log", action="store_true", help="leave out the inversion log pages")
    p.add_argument("--inverted-only", action="store_true", help="skip folders without an own inversion")
    a = p.parse_args()

    mtdir = os.path.join(os.environ.get("SEISBOX_PROJECTS", "/sdcard/termux/projects"), "mt")
    folders = list(a.folders)
    if a.all:
        folders += all_folders(mtdir)
    if not folders:
        p.error("give one or more folders, or --all")
    runs, seen = [], set()
    for f in folders:
        f = os.path.abspath(f)
        if f in seen:
            continue
        seen.add(f)
        try:
            r = load_run(f)
        except (FileNotFoundError, json.JSONDecodeError) as e:
            print(f"skip {f}: {e}", file=sys.stderr)
            continue
        if a.inverted_only and not r["own"]:
            continue
        if a.since and r["t"] and r["t"].strftime("%Y-%m-%d") < a.since:
            continue
        runs.append(r)
    if not runs:
        sys.exit("mtreport: nothing to report")
    runs.sort(key=lambda r: (r["t"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc), r["name"]))
    if a.output:
        out = a.output
    elif len(runs) == 1:
        out = os.path.join(runs[0]["folder"], f"{runs[0]['layer']}_report.pdf")
    else:
        out = os.path.join(mtdir, f"mt_report_{dt.datetime.now():%Y-%m-%d_%H%M}.pdf")
    build(runs, out, log=not a.no_log)
    print(f"Saved: {out}  ({len(runs)} run{'s' if len(runs) > 1 else ''})")


if __name__ == "__main__":
    main()
