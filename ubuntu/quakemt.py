#!/root/geo/bin/python
"""quakemt — focal mechanism / moment tensor of an earthquake (runs in geo).

Layer 1  published solutions (seconds):
         USGS (W-phase Mww, body-wave Mwb, centroid Mwc, regional Mwr, first-motion)
         and GFZ GEOFON moment tensors for the event.
Layer 2  own fast inversion (--invert, ~2-5 min):
         downloads long-period 3-component waveforms (LH, 1 sps) from global
         networks via the IRIS federator (all FDSN data centres), computes Green's
         functions with IRIS Syngine (AxiSEM, PREM), and solves a deviatoric
         moment tensor by least squares with a grid search over centroid depth and
         time shift. Long-period (40-100 s) full waveforms: Mw >= ~5.5 at 25-90 deg.
         Below M5.5 (or --mode regional): regional mode for M4+. Broadband BH/HH
         stations 0.7-8 deg away (all networks; 12 deg if sparse), full 3-component
         waveforms at 10-30 s (M<4.5), 15-40 s, 20-50 s (M4.8+), Green's functions from
         Syngine ak135f_5s (continental crust), CAP-style per-station lags, pure
         double couple by grid search, uncertainty (mechanism spread + station
         jackknife and bootstrap); VR 20-40 % is reported as low confidence, below 20 % refused.

Usage
  quakemt --time 2026-11-21T09:42:07 --lat -7.62 --lon 127.39 --depth 116 --mag 6.8
  quakemt ... --invert                 also run the waveform inversion
  quakemt ... --invert --stations 30 --depths 90,110,130
Output: text summary + beachballs in the terminal, and files in a folder named
after the quake (or --name), under $SEISBOX_PROJECTS/mt/:
  published_mechanisms.png  published_summary.txt  published.json      (layer 1 run)
  inversion_mechanism.png   inversion_waveform_fits.png
  inversion_summary.txt     inversion.json   inversion_report.pdf      (--invert run)
and one line per run in $SEISBOX_PROJECTS/mt/index.csv.
"""
import argparse
import io
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
import warnings
from concurrent.futures import ThreadPoolExecutor

warnings.filterwarnings("ignore")
import numpy as np  # noqa: E402
from obspy import UTCDateTime, read_events  # noqa: E402
from obspy.geodetics import gps2dist_azimuth  # noqa: E402
from obspy.imaging.beachball import MomentTensor, aux_plane, mt2axes, mt2plane  # noqa: E402

UA = {"User-Agent": "SEISBOX-quakemt/1.0"}
NETWORKS = "IU,II,G,GE,IC,CU,GT,MN"     # global broadband networks with long-period LH data
MODEL = "prem_a_10s"                    # Syngine/AxiSEM database (18000 s long)
VR_MIN = 35.0                           # below this the mechanism is not reported (issue #3)
DT = 2.0                                # common sampling interval for the inversion (s)
PAD = 600.0                             # seconds of padding before origin
SNR_MIN = 3.0                           # trace kept if its strongest arrival is this far above noise
SNR_FULL = 10.0                         # traces at or above this SNR get full weight (issue #16)
AMP_OUTLIER = 10.0                      # station amplitude off the median by more than this: bad metadata
                                        # (site amplification reaches 3-5x; tested 5x dropped good stations)
TRACE_W = {}                            # (station, comp) -> SNR weight, set per inversion
# regional mode (M4-5.5): local/regional broadband stations, continental 1-D model
REG_MODEL = "ak135f_5s"                 # Syngine DB with a 35 km continental crust, >= 5 s
REG_DT = 1.0
REG_PAD = 300.0
REG_DMIN, REG_DMAX = 0.7, 8.0           # deg (~80-900 km): beyond near field, before 3-D/crust gets too strong
REG_DMAX_WIDE = 12.0                    # fallback when fewer than 8 stations within REG_DMAX
REG_GAP_WARN = 180.0                    # azimuthal gap above which a regional result is shaky
REG_BAND_WIDE = (25.0, 60.0)            # widened (>8 deg) paths: longer periods see less of the 3-D crust
REG_T_OFFSET = 10.0                     # s; best centroid shift was +9-10 s on every regional test
REG_T_HALF = 6.0                        # (Syngine ak135f_5s time reference); search offset +- this
REG_VR_MIN = 20.0                       # regional: below this refuse; REG_VR_MIN..VR_MIN = low confidence
REG_VR_OK = 40.0                        # regional: at or above this (and decent coverage) not "low confidence"
REG_CHANNELS = ("BH", "HH")             # broadband, preferred in this order
REG_MAG_MAX = 5.5                       # auto mode: regional below this magnitude
# --band-sweep defaults (issue #20): period bands (s) around each mode's main band
SWEEP_REG = ((8.0, 25.0), (10.0, 30.0), (15.0, 40.0), (20.0, 50.0), (25.0, 60.0))
SWEEP_TELE = ((30.0, 60.0), (35.0, 80.0), (40.0, 100.0), (50.0, 100.0), (60.0, 150.0))
SWEEP_BODY = ((8.0, 25.0), (10.0, 30.0), (12.0, 40.0), (15.0, 50.0), (20.0, 60.0))
C = {"ok": "\033[32m", "warn": "\033[33m", "bad": "\033[31m", "h": "\033[1;36m", "dim": "\033[2m",
     "b": "\033[1m", "0": "\033[0m"}


TEE = None          # set in main(): copies terminal output into the summary file


def say(msg, kind="h"):
    print(f"{C[kind]}{msg}{C['0']}", flush=True)


def detail(msg):
    """Only for the saved summary file, not the terminal."""
    if TEE is not None:
        TEE.buf.append(msg + "\n")


def progress(msg):
    """One self-overwriting status line on the terminal (not saved)."""
    out = TEE.stream if TEE is not None else sys.stdout
    out.write(f"\r\033[K{C['dim']}  {msg}{C['0']}" if msg else "\r\033[K")
    out.flush()


def show(text):
    """Print lines; lines starting with '~' go to the summary file only."""
    for line in text.splitlines():
        if line.startswith("~"):
            detail(line[1:])
        else:
            print(line)


def http(url, timeout=40):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ===================================================================== MT maths
def fault_type(p_pl, t_pl, b_pl):
    """Classify by principal-axis plunges (after Frohlich 1992)."""
    if t_pl >= 50:
        return "thrust (reverse)"
    if p_pl >= 60:
        return "normal"
    if b_pl >= 60:
        return "strike-slip"
    if t_pl >= p_pl:
        return "oblique thrust" if b_pl < t_pl else "oblique strike-slip / thrust"
    return "oblique normal" if b_pl < p_pl else "oblique strike-slip / normal"


def slip_sense(rake):
    r = (rake + 180) % 360 - 180
    if -30 <= r <= 30:
        return "left-lateral"
    if r >= 150 or r <= -150:
        return "right-lateral"
    if 60 <= r <= 120:
        return "reverse"
    if -120 <= r <= -60:
        return "normal"
    return ("reverse" if r > 0 else "normal") + (" + left-lateral" if abs(r) < 90 else " + right-lateral")


def mt_props(m):
    """m = [Mrr, Mtt, Mpp, Mrt, Mrp, Mtp] in N·m  ->  source parameters."""
    m = np.asarray(m, float)
    M = np.array([[m[0], m[3], m[4]], [m[3], m[1], m[5]], [m[4], m[5], m[2]]])
    iso = np.trace(M) / 3
    ev = np.linalg.eigvalsh(M - iso * np.eye(3))
    M0 = math.sqrt(np.sum(M ** 2) / 2)                  # Silver & Jordan (1982)
    Mw = 2 / 3 * (math.log10(M0) - 9.1)                 # Hanks & Kanamori, N·m
    o = np.argsort(np.abs(ev))
    eps = -ev[o[0]] / abs(ev[o[2]]) if ev[o[2]] else 0
    dc = max(0.0, 100 * (1 - 2 * abs(eps)))
    expo = int(math.floor(math.log10(M0)))
    mt = MomentTensor(list(m / 10 ** expo), expo)
    np1 = mt2plane(mt)
    s2, d2, r2 = aux_plane(np1.strike, np1.dip, np1.rake)
    t, b, p = mt2axes(mt)
    return {
        "m": [float(x) for x in m], "M0": M0, "Mw": Mw, "dc": dc, "clvd": 100 - dc,
        "np1": [np1.strike % 360, np1.dip, np1.rake], "np2": [s2 % 360, d2, r2],
        "T": [t.strike % 360, t.dip], "P": [p.strike % 360, p.dip], "B": [b.strike % 360, b.dip],
        "type": fault_type(p.dip, t.dip, b.dip),
    }


def kagan_angle(m1, m2):
    """Minimum rotation angle (deg) between two double-couple mechanisms."""
    def axes(m):
        M = np.array([[m[0], m[3], m[4]], [m[3], m[1], m[5]], [m[4], m[5], m[2]]])
        w, v = np.linalg.eigh(M)
        v = v[:, [2, 1, 0]]                             # T, B, P
        v[:, 2] = np.cross(v[:, 0], v[:, 1])            # right-handed frame
        return v
    a, b = axes(m1), axes(m2)
    best = 180.0
    for s in ([1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]):
        R = a @ np.diag(s) @ b.T
        ang = math.degrees(math.acos(max(-1, min(1, (np.trace(R) - 1) / 2))))
        best = min(best, ang)
    return best


# ===================================================================== layer 1
def usgs_solutions(ev):
    q = dict(format="geojson", starttime=(ev["time"] - 120).isoformat(),
             endtime=(ev["time"] + 120).isoformat(), latitude=ev["lat"], longitude=ev["lon"],
             maxradius=3, minmagnitude=max(0, ev["mag"] - 1.2))
    feats = json.loads(http("https://earthquake.usgs.gov/fdsnws/event/1/query?" +
                            urllib.parse.urlencode(q)))["features"]
    if not feats:
        return [], None
    f = min(feats, key=lambda f: abs(f["properties"]["time"] / 1000 - ev["time"].timestamp))
    det = json.loads(http(f["properties"]["detail"]))
    out = []
    for typ in ("moment-tensor", "focal-mechanism"):
        for p in det["properties"]["products"].get(typ, []):
            pr = p["properties"]
            label = pr.get("derived-magnitude-type") or pr.get("beachball-type") or typ
            sol = {"agency": f"USGS {label}", "source": p["source"],
                   "depth": float(pr["derived-depth"]) if pr.get("derived-depth") else None,
                   "preferred": p.get("preferredWeight", 0)}
            if pr.get("tensor-mrr"):
                sol.update(mt_props([float(pr[f"tensor-{k}"]) for k in
                                     ("mrr", "mtt", "mpp", "mrt", "mrp", "mtp")]))
            elif pr.get("nodal-plane-1-strike"):
                sol["np1"] = [float(pr[f"nodal-plane-1-{k}"]) for k in ("strike", "dip", "rake")]
                sol["np2"] = [float(pr[f"nodal-plane-2-{k}"]) for k in ("strike", "dip", "rake")]
            else:
                continue
            out.append(sol)
    out.sort(key=lambda s: -s["preferred"])
    return out, f["id"]


def gfz_solutions(ev):
    q = dict(format="text", starttime=(ev["time"] - 120).isoformat(),
             endtime=(ev["time"] + 120).isoformat(), latitude=ev["lat"], longitude=ev["lon"],
             maxradius=3)
    txt = http("https://geofon.gfz-potsdam.de/fdsnws/event/1/query?" +
               urllib.parse.urlencode(q)).decode()
    ids = [ln.split("|")[0] for ln in txt.splitlines() if ln and not ln.startswith("#")]
    out = []
    for eid in ids[:1]:
        xml = http("https://geofon.gfz-potsdam.de/fdsnws/event/1/query?" +
                   urllib.parse.urlencode({"eventid": eid, "includefocalmechanism": "true"}))
        cat = read_events(io.BytesIO(xml))
        for fm in cat[0].focal_mechanisms:
            mt = fm.moment_tensor
            if mt and mt.tensor:
                t = mt.tensor
                sol = {"agency": "GFZ MT", "source": eid, "preferred": 1}
                sol.update(mt_props([t.m_rr, t.m_tt, t.m_pp, t.m_rt, t.m_rp, t.m_tp]))
                if mt.variance_reduction:
                    sol["vr"] = float(mt.variance_reduction) * (100 if mt.variance_reduction <= 1 else 1)
                org = next((o for o in cat[0].origins if o.resource_id == mt.derived_origin_id), None)
                sol["depth"] = org.depth / 1000 if org and org.depth else None
                out.append(sol)
    return out


def published(ev):
    sols, usgs_id = [], None
    with ThreadPoolExecutor(2) as ex:
        fu, fg = ex.submit(usgs_solutions, ev), ex.submit(gfz_solutions, ev)
        try:
            s, usgs_id = fu.result()
            sols += s
        except Exception as e:
            say(f"  USGS: not available ({e.__class__.__name__})", "warn")
        try:
            sols += fg.result()
        except Exception as e:
            say(f"  GFZ: not available ({e.__class__.__name__})", "warn")
    return sols, usgs_id


# ===================================================================== layer 2
BODY_COMPS = ("BZ", "BT")      # P on the vertical, SH on the transverse (body-wave windows)
BODY_LAG = 6.0                 # max per-station lag for body waves, s
BODY_DMIN, BODY_DMAX = 30.0, 90.0   # body waves: avoid upper-mantle triplications and the core shadow
COMP_TITLES = {"Z": "Z", "R": "R", "T": "T", "BZ": "P (Z)", "BT": "SH (T)"}


def body_band_for(mag):
    """Period band (s) for the body-wave windows; depth phases pP/sP live here (issue #1)."""
    return (12.0, 40.0) if mag < 6.0 else (15.0, 50.0)


def expand(raw, dist, band, bband, use_body):
    """Raw Z/R/T grids -> filtered traces per inversion component."""
    out = {c: filt(raw[c], band) for c in "ZRT"}
    if use_body and BODY_DMIN <= dist <= BODY_DMAX:
        out["BZ"] = filt(raw["Z"], bband)
        out["BT"] = filt(raw["T"], bband)
    return out


def band_for(mag, regional=False):
    """Period band (s) for long-period full-waveform inversion."""
    if regional:
        # regional practice (TDMT, CAP, USGS Mwr): 10-50 s; ak135 crust is too crude below ~15 s,
        # and an M4 quake has little energy above ~40 s
        if mag < 4.5:
            return 10.0, 30.0       # M4-4.4: little energy beyond 30 s; use close stations (REG_PREF)
        return (15.0, 40.0) if mag < 4.8 else (20.0, 50.0)
    # Tested on M6.8 Banda Sea (2026-11-21): 50-100 s gave VR 65 % and a mechanism 8-9 deg
    # from USGS/GFZ; 40-100 s only VR 52 % (more 3-D Earth effects at shorter periods).
    # Below M6: 35-80 s at 25-90 deg was the least bad of three setups tested on
    # M5.4-5.9 quakes (issue #3); results there are often unreliable (refused below VR_MIN).
    if mag < 6.0:
        return 35.0, 80.0
    return 50.0, 100.0          # Syngine DBs are accurate up to ~100 s periods


def reg_pref(mag):
    """Preferred station distance (deg) in regional mode: small quakes need close stations."""
    return 1.5 if mag < 4.5 else 3.0


def select_stations(ev, nmax, dmin, dmax, regional=False):
    from obspy.clients.fdsn import RoutingClient
    t0 = ev["time"]
    bands = REG_CHANNELS if regional else ("LH",)
    inv = RoutingClient("iris-federator").get_stations(
        network="*" if regional else NETWORKS, channel=",".join(b + "?" for b in bands),
        starttime=t0, endtime=t0 + 3600,
        latitude=ev["lat"], longitude=ev["lon"], minradius=dmin, maxradius=dmax, level="channel")
    cands = {}
    for net in inv:
        for sta in net:
            locs = {}
            for ch in sta:
                locs.setdefault((ch.code[:2], ch.location_code), set()).add(ch.code[-1])
            best = None
            for band in bands:
                for loc in LOC_ORDER:
                    comps = locs.get((band, loc), set())
                    if "Z" in comps and ({"N", "E"} <= comps or {"1", "2"} <= comps):
                        best = (band, loc)
                        break
                if best:
                    break
            if best is None:
                continue
            key = f"{net.code}.{sta.code}"
            if key in cands:                    # same station listed twice (epochs)
                continue
            d, az, baz = gps2dist_azimuth(ev["lat"], ev["lon"], sta.latitude, sta.longitude)
            cands[key] = dict(net=net.code, sta=sta.code, loc=best[1], cha=best[0] + "?",
                              lat=sta.latitude, lon=sta.longitude,
                              dist=d / 111194.9, az=az, baz=baz)
    # spread in azimuth: one station per sector first (prefer a mid distance), then fill
    nb = max(8, nmax)
    sectors = {}
    pref = reg_pref(ev["mag"]) if regional else 60.0
    for c in sorted(cands.values(), key=lambda c: abs(c["dist"] - pref)):
        sectors.setdefault(int(c["az"] // (360 / nb)), []).append(c)
    chosen = []
    while len(chosen) < nmax and any(sectors.values()):
        for k in sorted(sectors):
            if sectors[k] and len(chosen) < nmax:
                chosen.append(sectors[k].pop(0))
    return chosen, len(cands)


def to_grid(tr, t0, n):
    """Resample a trace onto the common time grid t0-PAD + i*DT (zeros outside)."""
    tg = -PAD + np.arange(n) * DT
    tt = tr.times() + (tr.stats.starttime - t0)
    return np.interp(tg, tt, tr.data.astype(float), left=0.0, right=0.0)


def filt(x, band):
    from obspy.signal.filter import bandpass
    from scipy.signal.windows import tukey
    x = x * tukey(len(x), 0.05)
    return bandpass(x, 1 / band[1], 1 / band[0], 1 / DT, corners=4, zerophase=True)


LOC_ORDER = ("00", "10", "", "20", "60", "01")


def pick_location(st, net, sta, cha="LH?"):
    """First location code whose returned data has Z plus two horizontals."""
    comps = {}
    for tr in st.select(network=net, station=sta, channel=cha):
        comps.setdefault(tr.stats.location, set()).add(tr.stats.channel[-1])
    for loc in LOC_ORDER + tuple(sorted(comps)):
        c = comps.get(loc, set())
        if "Z" in c and ({"N", "E"} <= c or {"1", "2"} <= c):
            return loc, comps
    return None, comps


def download_data(ev, stations, t_end, band, n):
    from obspy.clients.fdsn import RoutingClient
    t0 = ev["time"]
    rc = RoutingClient("iris-federator")
    # all location codes: some stations only have data at a second sensor (e.g. II.NIL 10)
    bulk = [(s["net"], s["sta"], "*", s.get("cha", "LH?"), t0 - PAD - 300, t0 + t_end + 300)
            for s in stations]
    st = rc.get_waveforms_bulk(bulk)
    inv = rc.get_stations_bulk(bulk, level="response")
    # issue #19: the federator sometimes returns metadata for only part of the request (Aladag M4.7:
    # 27 stations lost with "No matching response information"); ask again for the missing ones
    missing = [b for b in bulk if len(st.select(network=b[0], station=b[1]))
               and not len(inv.select(network=b[0], station=b[1]))]
    if missing:
        try:
            inv += rc.get_stations_bulk(missing, level="response")
        except Exception as e:
            detail(f"    metadata retry for {len(missing)} stations failed: {str(e)[:60]}")
    data = {}
    for s in stations:
        loc, comps = pick_location(st, s["net"], s["sta"], s.get("cha", "LH?"))
        if loc is None:
            got = ", ".join(f"{l or '--'}:{''.join(sorted(c))}" for l, c in comps.items())
            detail(f"    skip {s['net']}.{s['sta']}: "
                   + (f"incomplete components ({got})" if comps else "no data returned (metadata only)"))
            continue
        s["loc"] = loc
        sub = st.select(network=s["net"], station=s["sta"], location=loc,
                        channel=s.get("cha", "LH?")).copy()
        try:
            gaps = sub.get_gaps()
            if sum(gp[6] for gp in gaps) > 30:            # more than 30 s missing in total
                raise ValueError("data gaps")
            sub.merge(method=1, fill_value="interpolate")   # bridge short gaps
            if len(sub) < 3:
                raise ValueError("missing components")
            t1 = max(tr.stats.starttime for tr in sub)
            t2 = min(tr.stats.endtime for tr in sub)
            if t2 - t1 < t_end + PAD:
                raise ValueError("record too short")
            sub.trim(t1, t2)                                # common span (needed for rotation)
            sub.detrend("linear")
            sub.taper(0.05)
            if sub[0].stats.sampling_rate > 2.5:            # BH/HH: decimate to ~2 sps first
                sub.filter("lowpass", freq=0.4, corners=6, zerophase=True)
                sub.interpolate(2.0)
            sub.remove_response(inventory=inv, output="DISP", pre_filt=(0.002, 0.004, 0.1, 0.2))
            sub.rotate("->ZNE", inventory=inv)
            sub.rotate("NE->RT", back_azimuth=s["baz"])
            data[f"{s['net']}.{s['sta']}"] = {c: to_grid(sub.select(component=c)[0], t0, n)
                                               for c in "ZRT"}        # raw; filtered per band later
        except Exception as e:
            detail(f"    skip {s['net']}.{s['sta']}.{loc or '--'}: {str(e)[:70] or e.__class__.__name__}")
    return data


def thin_by_azimuth(stations, nmax, pref=60.0):
    """Keep at most nmax stations, spread evenly in azimuth."""
    if len(stations) <= nmax:
        return stations
    sectors = {}
    for s in sorted(stations, key=lambda c: abs(c["dist"] - pref)):
        sectors.setdefault(int(s["az"] // (360 / nmax)), []).append(s)
    out = []
    while len(out) < nmax:
        for k in sorted(sectors):
            if sectors[k] and len(out) < nmax:
                out.append(sectors[k].pop(0))
    return out


ELEMENTS = ("Mrr", "Mtt", "Mpp", "Mrt", "Mrp", "Mtp")
UNIT = 1e20


def greens(ev, stations, depth_km, t_end, band, n, model=MODEL):
    """Synthetics for the six unit moment-tensor elements at one depth (Syngine bulk)."""
    from obspy.clients.syngine import Client as SynClient
    sc = SynClient()
    bulk = [{"latitude": s["lat"], "longitude": s["lon"], "networkcode": s["net"],
             "stationcode": s["sta"]} for s in stations]

    def one(i):
        mt = [0.0] * 6
        mt[i] = UNIT
        for attempt in range(3):
            try:
                return sc.get_waveforms_bulk(
                    model=model, bulk=bulk, sourcelatitude=ev["lat"], sourcelongitude=ev["lon"],
                    sourcedepthinmeters=depth_km * 1000, sourcemomenttensor=mt,
                    origintime=ev["time"], starttime=ev["time"], endtime=ev["time"] + t_end + 200,
                    components="ZRT", units="displacement", dt=DT)
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(3)

    with ThreadPoolExecutor(3) as ex:
        streams = list(ex.map(one, range(6)))
    g = {}
    for i, st in enumerate(streams):
        for tr in st:
            key = f"{tr.stats.network}.{tr.stats.station}"
            g.setdefault(key, {}).setdefault(tr.stats.channel[-1], [None] * 6)[i] = \
                to_grid(tr, ev["time"], n)                        # raw; filtered per band later
    return g


def half_duration(mag):
    """Source half-duration (s) from moment scaling (Ekström et al. 2012, GCMT):
    hd = 1.05e-8 * M0^(1/3), M0 in dyne-cm. M6.8 -> ~6 s, M5.5 -> ~1.5 s."""
    m0_dyne_cm = 10 ** (1.5 * mag + 9.1) * 1e7
    return 1.05e-8 * m0_dyne_cm ** (1 / 3)


def stf_kernel(hd):
    """Causal triangle of half-duration hd, unit area, sampled at DT."""
    if hd < DT:
        return None
    t = np.arange(0, 2 * hd + DT, DT)
    k = np.maximum(0, 1 - np.abs(t - hd) / hd)
    return k / k.sum()


def apply_stf(x, k):
    return x if k is None else np.convolve(x, k)[:len(x)]


def expand_greens(graw, stations, band, bband, use_body, stf=None):
    """Raw synthetics -> filtered traces per inversion component, convolved with the
    source time function (issue #2: an instantaneous source overestimates amplitudes)."""
    dist = {f"{s['net']}.{s['sta']}": s["dist"] for s in stations}
    g = {}
    for key, comps in graw.items():
        if not all(all(x is not None for x in comps.get(c, [None])) for c in "ZRT"):
            continue
        comps = {c: [apply_stf(x, stf) for x in comps[c]] for c in "ZRT"}
        g[key] = {c: [filt(x, band) for x in comps[c]] for c in "ZRT"}
        if use_body and BODY_DMIN <= dist.get(key, 0) <= BODY_DMAX:
            g[key]["BZ"] = [filt(x, bband) for x in comps["Z"]]
            g[key]["BT"] = [filt(x, bband) for x in comps["T"]]
    return g


def windows(ev, stations, n, regional=False):
    """(i0, i1, noise-start) per (station, component). Surface components: P-60 s to past
    the Rayleigh wave. Body windows: P (Z) and S (T), long enough for pP/sP depth phases.
    Regional: one window from just before Pn to past the crustal surface waves (Pnl + Rayleigh/Love)."""
    from obspy.taup import TauPyModel
    model = TauPyModel("iasp91")
    w = {}
    dep = max(ev["depth"], 0)
    if regional:
        for s in stations:
            key = f"{s['net']}.{s['sta']}"
            arr = model.get_travel_times(dep, s["dist"], ["P", "p", "Pn"])
            tp = min(a.time for a in arr) if arr else s["dist"] * 111.19 / 7.8
            t1 = s["dist"] * 111.19 / 2.9 + 60              # past the crustal surface waves
            sw = (int((tp - 10 + PAD) / DT), min(n - 1, int((t1 + PAD) / DT)),
                  int((tp - 10 - 150 + PAD) / DT))
            for c in "ZRT":
                w[(key, c)] = sw
        return w
    blen = 60 + 0.5 * dep                                   # covers sP-P delay for deep quakes
    for s in stations:
        key = f"{s['net']}.{s['sta']}"
        arr = model.get_travel_times(dep, s["dist"], ["P", "Pdiff", "p"])
        tp = min(a.time for a in arr) if arr else s["dist"] * 111.19 / 8
        t1 = s["dist"] * 111.19 / 3.4 + 250            # past the fundamental Rayleigh wave
        sw = (int((tp - 60 + PAD) / DT), min(n - 1, int((t1 + PAD) / DT)), int((tp - 60 - 400 + PAD) / DT))
        for c in "ZRT":
            w[(key, c)] = sw
        arr_s = model.get_travel_times(dep, s["dist"], ["S", "s"])
        ts = min(a.time for a in arr_s) if arr_s else None
        w[(key, "BZ")] = (int((tp - 15 + PAD) / DT), min(n - 1, int((tp + blen + PAD) / DT)),
                          int((tp - 15 - 200 + PAD) / DT))
        if ts:
            # SH noise window: just before S (the P coda is the realistic background there)
            w[(key, "BT")] = (int((ts - 15 + PAD) / DT), min(n - 1, int((ts + blen + PAD) / DT)),
                              int((ts - 15 - 120 + PAD) / DT))
    return w


def lag_group(c):
    # Rayleigh (Z, R), Love (T), P and SH each get their own lag per station
    return {"T": "T", "BZ": "P", "BT": "SH"}.get(c, "ZR")


def build_system(keys, data, g, win, shift_s, lags=None):
    """Weighted linear system d = G a for a deviatoric MT (a = Mrr, Mtt, Mrt, Mrp, Mtp).
    shift_s: common centroid time shift; lags: extra per-station/wave-type shifts that
    absorb travel-time errors of the 1-D Earth model (CAP-style)."""
    rows_d, rows_G, idx = [], [], []
    for key, c in keys:
        k = int(round((shift_s + (lags or {}).get((key, lag_group(c)), 0.0)) / DT))
        i0, i1, _ = win[(key, c)]
        d = data[key][c][i0:i1]
        G6 = np.array([gi[i0 - k:i1 - k] for gi in g[key][c]]).T / UNIT
        G5 = np.column_stack([G6[:, 0] - G6[:, 2], G6[:, 1] - G6[:, 2], G6[:, 3], G6[:, 4], G6[:, 5]])
        # normalised to its own peak, then down-weighted by SNR (issue #16: noisy traces
        # used to count as much as clean ones)
        w = TRACE_W.get((key, c), 1.0) / (np.abs(d).max() or 1.0)
        idx.append((key, c, 0, len(d)))
        rows_d.append(d * w)
        rows_G.append(G5 * w)
    return np.concatenate(rows_d), np.vstack(rows_G), idx


def lsq(keys, data, g, win, sh, lags):
    d, G, idx = build_system(keys, data, g, win, sh, lags)
    a, *_ = np.linalg.lstsq(G, d, rcond=None)
    res = d - G @ a
    return {"vr": 100 * (1 - res @ res / (d @ d)), "m": [a[0], a[1], -a[0] - a[1], a[2], a[3], a[4]],
            "a": a, "shift": sh, "d": d, "syn": G @ a, "G": G, "idx": idx, "lags": dict(lags)}


def dc_units(step=5.0):
    """Unit double couples on a strike/dip/rake grid -> (sdr N x 3, a N x 5 = Mrr,Mtt,Mrt,Mrp,Mtp)
    (Aki & Richards in r/theta/phi, GCMT convention)."""
    st, dp, rk = np.meshgrid(np.radians(np.arange(0, 360, step)), np.radians(np.arange(step, 90.1, step)),
                             np.radians(np.arange(-180, 180, step)), indexing="ij")
    st, dp, rk = st.ravel(), dp.ravel(), rk.ravel()
    sd, cd, s2d, c2d = np.sin(dp), np.cos(dp), np.sin(2 * dp), np.cos(2 * dp)
    sr, cr, ss, cs, s2s, c2s = np.sin(rk), np.cos(rk), np.sin(st), np.cos(st), np.sin(2 * st), np.cos(2 * st)
    mrr = s2d * sr
    mtt = -(sd * cr * s2s + s2d * sr * ss ** 2)
    mrt = -(cd * cr * cs + c2d * sr * ss)
    mrp = cd * cr * ss - c2d * sr * cs
    mtp = -(sd * cr * c2s + 0.5 * s2d * sr * s2s)
    return np.degrees(np.column_stack([st, dp, rk])), np.column_stack([mrr, mtt, mrt, mrp, mtp])


def to_dc(sol, units):
    """Best pure double couple for the same weighted system (CAP-style grid search).
    Small quakes: shallow-source surface waves barely resolve Mrt/Mrp, so the free
    deviatoric tensor drifts into large spurious CLVD; the DC constraint stabilises it."""
    G, d = sol["G"], sol["d"]
    GtG, Gtd, dd = G.T @ G, G.T @ d, d @ d
    num = units @ Gtd
    den = np.einsum("ij,jk,ik->i", units, GtG, units)
    vr = np.where(num > 0, num ** 2 / np.maximum(den, 1e-30) / dd, -np.inf)
    i = int(np.argmax(vr))
    a = units[i] * num[i] / den[i]
    syn = G @ a
    out = dict(sol)
    out.update(vr=100 * (1 - (d - syn) @ (d - syn) / dd), a=a, syn=syn,
               m=[a[0], a[1], -a[0] - a[1], a[2], a[3], a[4]], vr_free=sol["vr"], dc_vr=100 * vr)
    return out


def dc_spread(best, units, tol=None):
    """Mechanism uncertainty: Kagan angles from the best DC to every grid mechanism whose VR is
    within tol of the best (tol: 2 VR points or 10 % of VR, whichever is larger)."""
    vr = best["dc_vr"]
    top = float(np.max(vr))
    tol = tol if tol is not None else max(2.0, 0.1 * top)
    idx = np.flatnonzero(vr >= top - tol)
    if len(idx) > 1500:
        idx = np.random.default_rng(0).choice(idx, 1500, replace=False)
    ang = [kagan_angle(best["m"], [u[0], u[1], -u[0] - u[1], u[2], u[3], u[4]]) for u in units[idx]]
    return {"tol": tol, "n": int(np.sum(vr >= top - tol)), "kagan50": float(np.percentile(ang, 50)),
            "kagan90": float(np.percentile(ang, 90))}


def station_normals(sol, data, g, win):
    """Per-station normal equations (GtG, Gtd, dtd) of one depth's weighted system, with that
    depth's centroid shift and station lags (issue #21). Any station subset or resample is
    then a weighted sum of these, so re-solving costs microseconds instead of a new inversion."""
    out = {}
    for key, c in sol["keys"]:
        d, G, _ = build_system([(key, c)], data, g, win, sol["shift"], sol["lags"])
        A = out.setdefault(key, [np.zeros((5, 5)), np.zeros(5), 0.0])
        A[0] += G.T @ G
        A[1] += G.T @ d
        A[2] += float(d @ d)
    return out


class DCGrid:
    """Strike/dip/rake grid prepared for fast best-DC searches from normal equations."""
    def __init__(self, units):
        self.units = units
        iu = np.triu_indices(5)
        self.iu = iu
        self.quad = units[:, iu[0]] * units[:, iu[1]] * np.where(iu[0] == iu[1], 1.0, 2.0)

    def best(self, GtG, Gtd, dd):
        num = self.units @ Gtd
        den = self.quad @ GtG[self.iu]
        vr = np.where(num > 0, num ** 2 / np.maximum(den, 1e-30) / dd, -np.inf)
        i = int(np.argmax(vr))
        return self.units[i] * num[i] / den[i], 100 * float(vr[i])


def normal_solve(norms, weights, grid):
    """Solve from weighted per-station normal equations -> (a, VR %) or None."""
    GtG, Gtd, dd = np.zeros((5, 5)), np.zeros(5), 0.0
    for st, w in weights.items():
        if w and st in norms:
            A = norms[st]
            GtG += w * A[0]; Gtd += w * A[1]; dd += w * A[2]
    if dd <= 0:
        return None
    if grid is not None:
        return grid.best(GtG, Gtd, dd)
    try:
        a = np.linalg.solve(GtG, Gtd)
    except np.linalg.LinAlgError:
        a = np.linalg.lstsq(GtG, Gtd, rcond=None)[0]
    return a, 100 * (1 - (dd - 2 * a @ Gtd + a @ GtG @ a) / dd)


def a_to_m(a):
    return [a[0], a[1], -a[0] - a[1], a[2], a[3], a[4]]


def plane_near(props, ref):
    """Of a solution's two nodal planes, the one closest to ref (strike, dip, rake)."""
    def dist(p):
        return (abs((p[0] - ref[0] + 180) % 360 - 180) + abs(p[1] - ref[1])
                + abs((p[2] - ref[2] + 180) % 360 - 180))
    return min(props["np1"], props["np2"], key=dist)


def resample_stations(results, best, data, gcache, win, units, mw_best, nboot, seed=0):
    """Station jackknife and bootstrap with depth search (issue #21). Each resample re-solves at
    every trial depth (with that depth's shift and lags) and keeps the best-fitting depth."""
    grid = DCGrid(units) if units is not None else None
    norms = {r["depth"]: station_normals(r, data, gcache[r["depth"]], win) for r in results}
    stas = sorted({k for k, _ in best["keys"]})

    def fit(weights):
        top = None
        for dep, nm in norms.items():
            r = normal_solve(nm, weights, grid)
            if r and (top is None or r[1] > top[2]):
                top = (dep, r[0], r[1])
        return top

    full = fit({s: 1.0 for s in stas})
    # Mw offset: the reported Mw carries the amplitude scaling (teleseismic, issue #2)
    mw_off = mw_best - mt_props(a_to_m(full[1]))["Mw"]
    ref = mt_props(best["m"])["np1"]

    def describe(top):
        m = a_to_m(top[1])
        pr = mt_props(m)
        return {"depth": float(top[0]), "Mw": pr["Mw"] + mw_off, "kagan": float(kagan_angle(m, best["m"])),
                "sdr": [float(x) for x in plane_near(pr, ref)]}

    out = {}
    jk = []
    if len(stas) >= 4:
        for st in stas:
            top = fit({s: float(s != st) for s in stas})
            if top:
                dsc = describe(top)
                jk.append({"station": st, "kagan": dsc["kagan"], "depth": dsc["depth"],
                           "dMw": dsc["Mw"] - mw_best})
    if jk:
        worst = max(jk, key=lambda x: x["kagan"])
        out["jackknife"] = {"median": float(np.median([j["kagan"] for j in jk])), "max": worst["kagan"],
                            "station": worst["station"], "n": len(jk),
                            "depth_moves": sum(j["depth"] != best["depth"] for j in jk),
                            "stations": sorted(jk, key=lambda x: -x["kagan"])}
    if nboot and len(stas) >= 4:
        rng = np.random.default_rng(seed)
        samp = []
        for _ in range(nboot):
            cnt = rng.multinomial(len(stas), np.full(len(stas), 1 / len(stas)))
            top = fit({s: float(c) for s, c in zip(stas, cnt)})
            if top:
                samp.append(describe(top))
        if samp:
            def dev(i, wrap):
                v = np.array([x["sdr"][i] - ref[i] for x in samp])
                return (v + 180) % 360 - 180 if wrap else v
            q = lambda v: [float(np.percentile(v, 5)), float(np.percentile(v, 95))]   # noqa: E731
            dep = np.array([x["depth"] for x in samp])
            ang = [x["kagan"] for x in samp]
            out["bootstrap"] = {
                "n": len(samp), "kagan50": float(np.percentile(ang, 50)), "kagan90": float(np.percentile(ang, 90)),
                "strike": q(dev(0, True)), "dip": q(dev(1, False)), "rake": q(dev(2, True)),
                "depth": q(dep), "depth_best_frac": float(np.mean(dep == best["depth"])),
                "Mw": q([x["Mw"] for x in samp]),
                "samples": [[x["depth"], round(x["Mw"], 3), round(x["kagan"], 1)] + [round(v, 1) for v in x["sdr"]]
                            for x in samp]}
    out["ref_sdr"] = [float(x) for x in ref]
    return out


def depth_solutions(results, best, m_raw, mw_best):
    """Mechanism, Mw, VR and centroid shift of every trial depth (issue #22). Mw carries the
    same amplitude scaling as the best solution, so the values are comparable across depths."""
    off = mw_best - mt_props(m_raw)["Mw"]
    out = []
    for r in sorted(results, key=lambda r: r["depth"]):
        m = m_raw if r is best else r["m"]
        pr = mt_props(m)
        out.append({"depth": float(r["depth"]), "vr": float(r["vr"]), "m": pr["m"], "Mw": pr["Mw"] + off,
                    "np1": pr["np1"], "dc": pr["dc"], "shift": float(r["shift"]),
                    "kagan": float(kagan_angle(m, best["m"])), "best": r is best})
    return out


def plot_depth_misfit(mine, refs, ev, outdir):
    """Misfit (100 - VR) against trial depth, with the mechanism found at each depth (issue #22)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from obspy.imaging.beachball import beach
    ds = mine.get("depth_solutions") or []
    if len(ds) < 2:
        return
    blue, orange, ink, ink2, ref_c = "#257de0", "#f47230", "#191919", "#666666", "#1b64be"
    dep = np.array([d["depth"] for d in ds])
    mis = np.array([100 - d["vr"] for d in ds])
    W, H = max(8.0, 1.25 * len(ds) + 2.5), 5.6
    fig, ax = plt.subplots(figsize=(W, H), facecolor="white")
    span = max(dep.max() - dep.min(), 10.0)
    x0, x1 = dep.min() - 0.12 * span, dep.max() + 0.12 * span
    gap = np.min(np.diff(dep)) if len(dep) > 1 else span
    rng = max(mis.max() - mis.min(), 4.0)
    ball_y = 0.32 * rng                          # beachball height in misfit units
    y0, y1 = mis.min() - 0.15 * rng, mis.max() + ball_y * 1.6 + 0.12 * rng
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.86, bottom=0.12)
    lo, hi = mine.get("depth_range", (mine["depth"], mine["depth"]))
    if hi > lo:
        ax.axvspan(lo - 0.3 * gap, hi + 0.3 * gap, color="#ececec", zorder=0)
        ax.text(0.5 * (lo + hi), y0 + 0.02 * (y1 - y0), "fit nearly as well", ha="center", va="bottom",
                fontsize=8, color=ink2)
    ax.plot(dep, mis, color=blue, lw=2, zorder=2)
    ax.scatter(dep, mis, s=64, color=[orange if d["best"] else blue for d in ds], edgecolor="white",
               linewidth=2, zorder=3)
    # beachball size: same physical size on screen, so give width/height in data units separately
    ax_w, ax_h = W * 0.90, H * 0.74
    size_in = min(0.85, 0.8 * ax_w * min(gap, span) / (x1 - x0))
    bw, bh = size_in * (x1 - x0) / ax_w, size_in * (y1 - y0) / ax_h
    for d, x, y in zip(ds, dep, mis):
        yc = y + 0.12 * rng + bh / 2
        ax.add_collection(beach(d["m"], xy=(x, yc), width=(bw, bh), linewidth=0.8,
                                facecolor=orange if d["best"] else blue, zorder=4))
        ax.text(x, yc + bh / 2 + 0.01 * (y1 - y0), f"{d['kagan']:.0f}°" if not d["best"] else "best",
                ha="center", va="bottom", fontsize=7.5, color=ink2, fontweight="bold" if d["best"] else "normal")
    ylab = 0.06 * (y1 - y0)
    if ev.get("depth") is not None:
        ax.axvline(ev["depth"], color=ink2, ls=":", lw=1, zorder=1)
        ax.text(ev["depth"], y1 - ylab * 0.2, " catalogue", fontsize=7.5, color=ink2, va="top")
    for i, s in enumerate(r for r in refs if r.get("depth") is not None):
        ax.axvline(s["depth"], color=ref_c, ls="--", lw=1, zorder=1)
        ax.text(s["depth"], y1 - ylab * (1.0 + 0.8 * i), f" {s['agency']}", fontsize=7.5, color=ref_c, va="top")
    ax.set_xlabel("centroid depth (km)", fontsize=9, color=ink)
    ax.set_ylabel("misfit, 100 − VR (%)", fontsize=9, color=ink)
    ax.tick_params(labelsize=8, colors=ink2)
    ax.grid(axis="y", color="#e0e0e0", lw=0.8); ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    fig.suptitle(f"Misfit by trial depth, M{ev['mag']:.1f} {ev['time'].strftime('%Y-%m-%d %H:%M')} UTC\n"
                 "mechanism found at each depth; orange = best, ° = Kagan angle to the best",
                 fontsize=10.5, color=ink)
    fig.savefig(os.path.join(outdir, "inversion_depth_misfit.png"), dpi=120, bbox_inches="tight")
    plt.close(fig)


def plot_resampling(unc, best_props, outdir, ev):
    """Bootstrap distributions of strike, dip, rake, depth and Mw, and the jackknife by station."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    bs, jk = unc.get("bootstrap"), unc.get("jackknife")
    if not bs:
        return
    blue, orange, ink, ink2 = "#257de0", "#f47230", "#191919", "#666666"
    S = np.array(bs["samples"])               # depth, Mw, kagan, strike, dip, rake
    ref = unc["ref_sdr"]
    fig, axs = plt.subplots(2, 3, figsize=(11, 6.6), facecolor="white")
    panels = [(3, "Strike (°)", ref[0], True), (4, "Dip (°)", ref[1], False), (5, "Rake (°)", ref[2], True),
              (0, "Depth (km)", best_props["depth"], False), (1, "Mw", best_props["Mw"], False)]
    for ax, (col, title, val, wrap) in zip(axs.ravel(), panels):
        v = S[:, col]
        if wrap:                                  # centre angles on the best value
            v = val + ((v - val + 180) % 360 - 180)
        if col == 0:                              # depth grid: one bar per trial depth
            u, c = np.unique(v, return_counts=True)
            w = 0.8 * (np.min(np.diff(u)) if len(u) > 1 else 4.0)
            ax.bar(u, 100 * c / len(v), width=w, color=blue, edgecolor="white", linewidth=2)
            if len(u) == 1:
                ax.set_xlim(u[0] - 10, u[0] + 10)
        elif col >= 3:                            # angles: bins of the grid step, centred on the best
            st = 5.0 if "spread" in unc else 1.0
            k0, k1 = np.floor((v.min() - val) / st + 0.5), np.floor((v.max() - val) / st + 0.5)
            ax.hist(v, bins=val + st * (np.arange(k0, k1 + 2) - 0.5), color=blue, edgecolor="white",
                    linewidth=1.5, weights=np.full(len(v), 100 / len(v)))
        else:
            ax.hist(v, bins=20, color=blue, edgecolor="white", linewidth=1.5,
                    weights=np.full(len(v), 100 / len(v)))
        ax.axvline(val, color=orange, lw=2)
        ax.set_title(f"{title}, best {val:.2f}" if col == 1 else f"{title}, best {val:.0f}",
                     fontsize=10, color=ink, loc="left")
        ax.set_ylabel("% of resamples", fontsize=8, color=ink2)
    ax = axs[1, 2]
    if jk:
        st = jk["stations"][:12][::-1]
        y = np.arange(len(st))
        ax.barh(y, [x["kagan"] for x in st], color=blue, height=0.7)
        ax.set_yticks(y); ax.set_yticklabels([x["station"] for x in st], fontsize=7, color=ink2)
        for yi, x in zip(y, st):
            if x["depth"] != best_props["depth"]:
                ax.text(x["kagan"], yi, f"  {x['depth']:.0f} km", va="center", fontsize=7, color=ink2)
        ax.set_xlim(0, max(5.0, 1.15 * max(x["kagan"] for x in st)))
        ax.set_title("Without one station: Kagan angle (°)", fontsize=10, color=ink, loc="left")
    else:
        ax.axis("off")
    for ax in axs.ravel():
        ax.tick_params(labelsize=8, colors=ink2)
        ax.grid(axis="y" if ax is not axs[1, 2] else "x", color="#e0e0e0", lw=0.8); ax.set_axisbelow(True)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    fig.suptitle(f"Station bootstrap ({bs['n']} resamples) and jackknife, M{ev['mag']:.1f} "
                 f"{ev['time'].strftime('%Y-%m-%d %H:%M')} UTC (orange line = best solution)",
                 fontsize=11, color=ink)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "inversion_resampling.png"), dpi=120, bbox_inches="tight")
    plt.close(fig)


def best_lags(keys, data, g, win, sol, maxlag):
    """Per station and wave group: lag (s) that best aligns synthetic with data."""
    m = np.array(sol["m"])
    groups = {}
    for key, c in keys:
        groups.setdefault((key, lag_group(c)), []).append(c)
    out = {}
    for (key, grp), comps in groups.items():
        nl = int((BODY_LAG if grp in ("P", "SH") else maxlag) / DT)
        k0 = int(round(sol["shift"] / DT))
        best, bl = -np.inf, 0
        for L in range(-nl, nl + 1):
            num = den_s = 0.0
            for c in comps:
                i0, i1, _ = win[(key, c)]
                d = data[key][c][i0:i1]
                syn = sum(m[j] * g[key][c][j][i0 - k0 - L:i1 - k0 - L] for j in range(6)) / UNIT
                num += d @ syn
                den_s += syn @ syn
            cc = num / math.sqrt(den_s or 1)
            if cc > best:
                best, bl = cc, L
        out[(key, grp)] = bl * DT
    return out


def solve_fixed(keys, data, g, win, shifts, lags):
    """Common shift search only; station lags fixed (taken from the catalogue depth)."""
    return max((lsq(keys, data, g, win, sh, lags) for sh in shifts), key=lambda r: r["vr"])


def solve(keys, data, g, win, shifts, maxlag=30.0, iters=4):
    # 1) common centroid shift, no station lags
    best = max((lsq(keys, data, g, win, sh, {}) for sh in shifts), key=lambda r: r["vr"])
    # 2) iterate: align each station's Rayleigh/Love waves to the current model, re-solve
    for _ in range(iters):
        lags = best_lags(keys, data, g, win, best, maxlag)
        new = lsq(keys, data, g, win, best["shift"], lags)
        if new["vr"] <= best["vr"] + 0.2:
            break
        best = new
    return best


def clear_traces(data, stations, win, band):
    """Traces with a clear signal, and their SNR weights in TRACE_W. Signal = rms over the
    strongest stretch of one longest period (issue #16: the rms over the whole long window
    diluted short arrivals)."""
    keys = []
    TRACE_W.clear()
    nseg = max(3, int(round(band[1] / DT)))
    for s in stations:
        key = f"{s['net']}.{s['sta']}"
        for c in data.get(key, {}):
            if (key, c) not in win:
                continue
            i0, i1, n0 = win[(key, c)]
            x = data[key][c]
            noise = np.sqrt(np.mean(x[max(0, n0):i0] ** 2)) if i0 - max(0, n0) > 20 else 0
            p = x[i0:i1] ** 2
            sig = (np.sqrt(np.convolve(p, np.ones(nseg) / nseg, "valid").max()) if len(p) >= nseg
                   else np.sqrt(np.mean(p)) if len(p) else 0.0)
            snr = sig / noise if noise > 0 else np.inf
            if sig > 0 and snr > SNR_MIN:
                keys.append((key, c))
                TRACE_W[(key, c)] = min(1.0, snr / SNR_FULL)
    return keys


def amp_scale(best):
    """Scalar-moment correction: median data/synthetic amplitude ratio of well-fitting traces
    (issue #2). Returns (factor, n traces) or (None, n) when too few traces fit well."""
    tv = trace_vr(best)
    pos, ratios = 0, []
    for key, c, _, nn in best["idx"]:
        d, sy = best["d"][pos:pos + nn], best["syn"][pos:pos + nn]
        if tv[(key, c)] > 50 and sy @ sy > 0:
            ratios.append((d @ sy) / (sy @ sy))   # per-trace amplitude ratio data/synthetic
        pos += nn
    return (float(np.median(ratios)) if len(ratios) >= 6 else None), len(ratios)


def trace_vr(sol):
    out = {}
    pos = 0
    for key, c, _, n in sol["idx"]:
        d, s = sol["d"][pos:pos + n], sol["syn"][pos:pos + n]
        out[(key, c)] = 100 * (1 - np.sum((d - s) ** 2) / (np.sum(d ** 2) or 1))
        pos += n
    return out


def amp_outliers(sol):
    """Stations whose data/synthetic amplitude ratio is off the median of all stations by more
    than AMP_OUTLIER (issue #16). Typically a wrong gain in the response metadata (Greece M4.2:
    HT.KAVA came out 100x too small, issue #19). Every trace is normalised to its own peak, so one such
    station dominates the fit and drags Mw down by a unit. The median is robust even when the
    first solution is already distorted by it. Returns {station: ratio relative to the median}."""
    num, den, pos = {}, {}, 0
    for key, c, _, n in sol["idx"]:
        d, y = sol["d"][pos:pos + n], sol["syn"][pos:pos + n]
        num[key] = num.get(key, 0.0) + d @ d
        den[key] = den.get(key, 0.0) + y @ y
        pos += n
    lr = {k: 0.5 * math.log10(num[k] / den[k]) for k in num if den[k] > 0 and num[k] > 0}
    if len(lr) < 4:
        return {}
    med = float(np.median(list(lr.values())))
    return {k: 10 ** (v - med) for k, v in lr.items() if abs(v - med) > math.log10(AMP_OUTLIER)}


def invert(ev, args, outdir, regional=False):
    global DT, PAD
    DT, PAD = (REG_DT, REG_PAD) if regional else (2.0, 600.0)
    model = REG_MODEL if regional else MODEL
    band = (tuple(float(x) for x in args.band.split(",")) if args.band
            else band_for(ev["mag"], regional))
    bband = body_band_for(ev["mag"])
    use_body = not args.no_body and not regional     # regional: Pnl is inside the full window
    stf = None if args.no_stf else stf_kernel(half_duration(ev["mag"]))
    detail(f"  source time function: " + ("none" if stf is None else
           f"triangle, half-duration {half_duration(ev['mag']):.1f} s"))
    say("\n▶ Own inversion" + (" — regional mode (about 2-5 min)" if regional else " (about 1-3 min)"))
    detail(f"  waveform inversion: {'regional ' if regional else ''}full waveforms "
           f"{band[0]:.0f}-{band[1]:.0f} s"
           + (f" + body waves (P on Z, SH on T) {bband[0]:.0f}-{bband[1]:.0f} s at "
              f"{BODY_DMIN:.0f}-{BODY_DMAX:.0f}°" if use_body else "") + f", model {model}")
    t_start = time.time()
    dmin = args.dmin if args.dmin is not None else (REG_DMIN if regional else 25.0)
    dmax = args.dmax if args.dmax is not None else (REG_DMAX if regional else 90.0)
    bigger = preceding_quakes(ev)
    for b in bigger:
        detail(f"  warning: M{b[1]:.1f} {b[2]} {b[0]:.0f} min before; its surface waves may mask this quake")
    # ask for 2x the stations: some return no data (metadata only) or incomplete components
    stations, ncand = select_stations(ev, int(args.stations * 2), dmin, dmax, regional)
    if regional and args.dmax is None and len(stations) < 8:
        # sparse regions (e.g. Pakistan, Iran, Africa): reach further; 20-50 s crustal
        # surface waves are still usable to ~12 deg with per-station lags
        dmax = REG_DMAX_WIDE
        stations, ncand = select_stations(ev, int(args.stations * 2), dmin, dmax, regional)
        if not args.band:
            band = REG_BAND_WIDE
        detail(f"  fewer than 8 stations within {REG_DMAX:.0f}°: widening to {dmax:.0f}°, "
               f"band {band[0]:.0f}-{band[1]:.0f} s")
    # per-station lag must stay well below the shortest period (no cycle skipping)
    if args.maxlag is not None:
        maxlag = args.maxlag
    elif regional:
        maxlag = 0.5 * band[0]          # 1-D crust vs real crust: a few s at 15-60 s periods
    else:
        maxlag = 30.0 if band[0] >= 50 else 25.0
    if len(stations) < (4 if regional else 6):
        raise RuntimeError(f"only {len(stations)} usable stations at {dmin:.1f}-{dmax:.0f}°"
                           + (" (no open regional broadband data near this quake)" if regional else ""))
    gap = azimuthal_gap([s["az"] for s in stations])
    detail(f"  stations: {len(stations)} requested of {ncand} available at {dmin:.1f}-{dmax:.0f}° "
           f"(azimuthal gap {gap:.0f}°)")
    if regional:
        t_end = max(s["dist"] for s in stations) * 111.19 / 2.5 + 150
    else:
        t_end = max(s["dist"] for s in stations) * 111.19 / 3.4 + 400
    n = int((t_end + PAD) / DT)
    progress(f"downloading waveforms from {len(stations)} stations…")
    data = download_data(ev, stations, t_end, band, n)
    usable = [s for s in stations if f"{s['net']}.{s['sta']}" in data]
    stations = thin_by_azimuth(usable, int(args.stations * 1.25), reg_pref(ev["mag"]) if regional else 60.0)
    data = {k: v for k, v in data.items() if any(f"{s['net']}.{s['sta']}" == k for s in stations)}
    gap = azimuthal_gap([s["az"] for s in stations])
    detail(f"  usable 3-component records: {len(usable)}, kept {len(stations)} (azimuthal gap {gap:.0f}°)")
    if regional and gap > REG_GAP_WARN:
        say(f"  warning: azimuthal gap {gap:.0f}° (stations on one side only); "
            "the mechanism may be poorly constrained", "warn")
    if regional:
        for s in sorted(stations, key=lambda s: s["dist"]):
            detail(f"    {s['net']}.{s['sta']}.{s['loc'] or '--'}.{s['cha']}  {s['dist']:.2f}° "
                   f"({s['dist'] * 111.19:.0f} km)  az {s['az']:.0f}°")
    if len(stations) < (4 if regional else 6):
        raise RuntimeError("too few usable records")
    win = windows(ev, stations, n, regional)
    raw_data = data                         # kept raw for --band-sweep (issue #20)
    data = {s_key: expand(raw, next(s["dist"] for s in stations if f"{s['net']}.{s['sta']}" == s_key),
                          band, bband, use_body) for s_key, raw in data.items()}

    keys = clear_traces(data, stations, win, band)

    # Below M6 the long-period waveforms are too noisy / too model-dependent; body waves
    # alone solved M5.4-5.9 quakes that full waveforms could not (issue #3: Peru M5.9
    # 1-6 deg, Colombia M5.4 9 deg from GFZ, Guatemala M5.5 18-21 deg; VR 59-71 %).
    body_only = use_body and (args.body_only or (ev["mag"] < 6.0 and not args.with_surface))
    if body_only:
        keys = [k for k in keys if k[1] in BODY_COMPS]
        detail("  using body waves only (below M6)")
    nsta_clear = len({k for k, _ in keys})
    nbody = sum(1 for _, c in keys if c in BODY_COMPS)
    detail(f"  traces with clear signal (SNR > {SNR_MIN:.0f}): {len(keys)} ({nbody} body-wave) from {nsta_clear} stations")
    if len(keys) < (6 if regional else 8) or nsta_clear < (3 if regional else 4):
        why = (f" A bigger quake (M{bigger[0][1]:.1f} {bigger[0][2]}) happened {bigger[0][0]:.0f} min "
               "before; its surface waves are probably masking this one." if bigger else
               " The quake may be too small for this method.")
        raise RuntimeError(f"too few records with a clear signal ({len(keys)} traces).{why}")
    if args.depths:
        depths = [float(x) for x in args.depths.split(",")]
    elif regional:
        # small quakes are mostly shallow crustal; catalogue depth is often a fixed 10 km
        d0 = ev["depth"]
        step = 4 if d0 < 40 else 10
        depths = sorted({max(2.0, round(d0 + k * step)) for k in (-2, -1, 0, 1, 2)})
    else:
        d0 = ev["depth"]
        step = 10 if d0 < 70 else 20
        depths = sorted({max(5.0, d0 + k * step) for k in (-2, -1, 0, 1, 2)})
    dmin_depth = 2.0 if regional else 5.0
    # regional: the best centroid shift came out at +9-10 s at all distances (Syngine ak135f_5s
    # time reference). A wide grid let Greece M4.2 jump a cycle to +19 s (85 deg wrong), so
    # search only around that offset (small quakes: centroid ~ origin time)
    shifts = (np.arange(REG_T_OFFSET - REG_T_HALF, REG_T_OFFSET + REG_T_HALF + DT / 2, DT) if regional
              else np.arange(-10, 31, 2.0))
    use_dc = regional and not args.full_mt
    units = dc_units()[1] if use_dc else None
    if use_dc:
        detail("  double-couple constrained (strike/dip/rake grid, 5° steps); --full-mt for a free tensor")
    results = []
    gcache = {}
    graw = {}                               # raw synthetics per depth, for --band-sweep
    dropped = set()                         # stations dropped for bad gain
    step = (depths[1] - depths[0]) if len(depths) > 1 else 10.0
    queue = sorted(depths, key=lambda d: abs(d - ev["depth"]))   # catalogue depth first
    ref_lags = None
    while queue:
        dep = queue.pop(0)
        progress(f"Green's functions + inversion at {dep:.0f} km depth "
                 f"({len(results) + 1}/{len(results) + len(queue) + 1})…")
        graw[dep] = greens(ev, stations, dep, t_end, band, n, model)
        gcache[dep] = expand_greens(graw[dep], stations, band, bband, use_body, stf)
        use = [k for k in keys if k[0] in gcache[dep] and k[1] in gcache[dep][k[0]]
               and all(x is not None for x in gcache[dep][k[0]][k[1]])]
        # station lags are fitted once at the catalogue depth and then kept fixed, so
        # they cannot absorb depth differences (tested in issue #1: mechanism 2-14 deg
        # from USGS, same depth as re-fitting, and faster)
        if ref_lags is not None:
            sol = solve_fixed(use, data, gcache[dep], win, shifts, ref_lags)
        else:
            sol = solve(use, data, gcache[dep], win, shifts, maxlag=maxlag)
            bad = amp_outliers(sol)
            left = [k for k in use if k[0] not in bad]
            if bad and len(left) >= (6 if regional else 8) and len({k for k, _ in left}) >= (3 if regional else 4):
                for k, r in sorted(bad.items()):
                    detail(f"    drop {k}: amplitude {r:.2g}x the median data/synthetic ratio "
                           "(wrong gain in its metadata?)")
                keys = [k for k in keys if k[0] not in bad]
                dropped |= set(bad)
                use = left
                sol = solve(use, data, gcache[dep], win, shifts, maxlag=maxlag)
            ref_lags = sol["lags"]
        # quality control: drop traces the model cannot fit at all, solve again
        tv = trace_vr(sol)
        good = [k for k in use if tv[k] > -20]
        if len(good) >= (6 if regional else 8) and len(good) < len(use):
            sol = (solve_fixed(good, data, gcache[dep], win, shifts, ref_lags) if ref_lags is not None
                   else solve(good, data, gcache[dep], win, shifts, maxlag=maxlag))
            use = good
        if use_dc:
            sol = to_dc(sol, units)
        sol.update(depth=dep, keys=use)
        results.append(sol)
        lg = np.abs(list(sol["lags"].values())) if sol["lags"] else np.zeros(1)
        detail(f"    depth {dep:5.0f} km   VR {sol['vr']:5.1f} %"
               + (f" (free MT {sol['vr_free']:4.1f} %)" if use_dc else "") + f"   shift {sol['shift']:+.0f} s   "
               f"station lags median {np.median(lg):.0f} s   traces {len(use)}")
        if not queue and len(results) < 9 and not args.depths:   # best at an edge -> extend
            done = sorted(r["depth"] for r in results)
            top = max(results, key=lambda r: r["vr"])["depth"]
            if top == done[-1] and top + step <= 700:
                queue.append(top + step)
            elif top == done[0] and top - step >= dmin_depth:
                queue.append(top - step)
            elif top == done[0] and top > dmin_depth and dmin_depth not in done:
                queue.append(dmin_depth)
    best = max(results, key=lambda r: r["vr"])
    # scalar moment from the median amplitude ratio of well-fitting traces: least squares
    # over all traces is pulled low by misfit (issue #2: Banda dMw -0.07 -> -0.02,
    # Peru -0.16 -> -0.11 vs USGS Mww)
    m_raw = list(best["m"])                 # before amplitude scaling (depth_solutions Mw offset)
    if not regional:   # regional tests (CA, Greece): scaling pushed Mw 0.04-0.07 too high
        f, nr = amp_scale(best)
        if f is not None:
            detail(f"  amplitude scaling from {nr} well-fitting traces: x{f:.3f}")
            best["m"] = [x * f for x in best["m"]]
    mw_best = mt_props(best["m"])["Mw"]
    nsta = len({k for k, _ in best["keys"]})
    if regional:
        # few stations / one-sided coverage: report with uncertainty instead of refusing;
        # refuse only when the data are barely explained at all
        if best["vr"] < REG_VR_MIN or abs(mw_best - ev["mag"]) > 1.0:
            raise RuntimeError(f"no solution: best VR {best['vr']:.0f} % (Mw {mw_best:.1f} vs catalogue "
                               f"M{ev['mag']:.1f}); the 1-D model does not explain the records, so "
                               "any mechanism fits about equally badly")
    elif best["vr"] < VR_MIN or abs(mw_best - ev["mag"]) > 1.0:
        raise RuntimeError(f"no reliable solution (best VR {best['vr']:.0f} %, Mw {mw_best:.1f} vs "
                           f"catalogue M{ev['mag']:.1f}); data do not constrain the mechanism")
    near = [r["depth"] for r in results if r["vr"] >= best["vr"] - 2.0]   # depths fitting ~as well
    unc = {}
    progress("uncertainty: station jackknife + bootstrap…")
    if use_dc:
        unc["spread"] = dc_spread(best, units)
    unc.update(resample_stations(results, best, data, gcache, win, units, mw_best, args.bootstrap))
    for j in unc.get("jackknife", {}).get("stations", [])[:5]:
        detail(f"    without {j['station']:12s}: mechanism changes by {j['kagan']:3.0f}°, depth "
               f"{j['depth']:.0f} km, ΔMw {j['dMw']:+.2f}")
    reasons = []
    if regional:
        if best["vr"] < REG_VR_OK:
            reasons.append(f"VR {best['vr']:.0f} %")
        if nsta < 6:
            reasons.append(f"only {nsta} stations")
        if gap > REG_GAP_WARN:
            reasons.append(f"azimuthal gap {gap:.0f}°")
        if unc.get("spread", {}).get("kagan90", 0) > 40:
            reasons.append(f"many mechanisms fit (±{unc['spread']['kagan90']:.0f}°)")
        if unc.get("jackknife", {}).get("max", 0) > 40:
            reasons.append(f"depends on {unc['jackknife']['station']}")
    props = mt_props(best["m"])
    props.update(agency="SEISBOX inversion", depth=best["depth"], vr=best["vr"], body=use_body,
                 shift=best["shift"], depth_range=(min(near), max(near)), ntraces=len(best["keys"]), nsta=len({k for k, _ in best["keys"]}),
                 gap=gap, band=band, model=model, mode="regional" if regional else "teleseismic",
                 runtime=time.time() - t_start, uncertainty=unc,
                 confidence="low" if reasons else "normal", low_reasons=reasons,
                 depth_curve=[(r["depth"], r["vr"]) for r in results],
                 depth_solutions=depth_solutions(results, best, m_raw, mw_best))
    progress("")
    plot_fits(ev, best, stations, win, outdir, band, bband if use_body else None)
    plot_resampling(unc, props, outdir, ev)
    if args.band_sweep:
        ctx = dict(ev=ev, stations=stations, win=win, raw_data=raw_data, graw=graw, band=band,
                   bband=bband, use_body=use_body, body_only=body_only, stf=stf, shifts=shifts,
                   regional=regional, units=units, dropped=dropped, maxlag=args.maxlag)
        props["_sweep"] = (ctx, best)        # run by main() after the solution is shown
    return props


def parse_bands(spec):
    """'10-30,15-40' -> ((10, 30), (15, 40)); periods in s, shorter first."""
    out = []
    for part in spec.split(","):
        lo, hi = (float(x) for x in part.strip().split("-"))
        if not 0 < lo < hi:
            raise ValueError(f"bad period band {part!r} (want Tmin-Tmax in s)")
        out.append((lo, hi))
    return tuple(out)


def band_sweep(ctx, spec, main, mw_main):
    """Frequency-band sweep (issue #20): invert the same records again in several period bands,
    each with its own depth search, using the raw data and synthetics already downloaded.
    A robust solution keeps its mechanism, Mw and depth across bands; drift with band means the
    1-D model or noise controls the shorter periods. Below M6 (body waves only) the body-wave
    band is swept; otherwise the full-waveform band (body-wave band kept fixed)."""
    regional, sweep_body = ctx["regional"], ctx["body_only"]
    ref_band = tuple(ctx["bband"] if sweep_body else ctx["band"])
    if spec == "auto":
        bands = set(SWEEP_REG if regional else SWEEP_BODY if sweep_body else SWEEP_TELE)
        bands = sorted(bands | {ref_band})
    else:
        bands = sorted(set(parse_bands(spec)))
    nyq = 2.5 * DT                              # shortest usable period with this sampling
    bands = [b for b in bands if b[0] >= nyq]
    stations, win = ctx["stations"], ctx["win"]
    dist = {f"{s['net']}.{s['sta']}": s["dist"] for s in stations}
    depths = sorted(ctx["graw"], key=lambda d: abs(d - main["depth"]))   # main best depth first
    nmin_tr, nmin_st = (6, 3) if regional else (8, 4)
    saved_w = dict(TRACE_W)
    say("\n▶ Frequency-band sweep" + (" (body-wave band)" if sweep_body else ""))
    rows = []
    for bi, b in enumerate(bands):
        sb, bb = (ctx["band"], b) if sweep_body else (b, ctx["bband"])
        row = {"band": list(b), "main": b == ref_band}
        progress(f"band sweep {b[0]:.0f}-{b[1]:.0f} s ({bi + 1}/{len(bands)})…")
        try:
            data = {k: expand(raw, dist[k], sb, bb, ctx["use_body"]) for k, raw in ctx["raw_data"].items()}
            keys = [k for k in clear_traces(data, stations, win, b) if k[0] not in ctx["dropped"]]
            if sweep_body:
                keys = [k for k in keys if k[1] in BODY_COMPS]
            if len(keys) < nmin_tr or len({k for k, _ in keys}) < nmin_st:
                raise RuntimeError(f"only {len(keys)} traces with a clear signal")
            if ctx["maxlag"] is not None:
                maxlag = ctx["maxlag"]
            elif regional:
                maxlag = 0.5 * b[0]
            else:
                maxlag = 30.0 if sb[0] >= 50 else 25.0
            res, lags = [], None
            for dep in depths:
                g = expand_greens(ctx["graw"][dep], stations, sb, bb, ctx["use_body"], ctx["stf"])
                use = [k for k in keys if k[0] in g and k[1] in g[k[0]]]
                if len(use) < nmin_tr:
                    continue
                sol = (solve(use, data, g, win, ctx["shifts"], maxlag=maxlag) if lags is None
                       else solve_fixed(use, data, g, win, ctx["shifts"], lags))
                lags = sol["lags"]
                tv = trace_vr(sol)
                good = [k for k in use if tv[k] > -20]
                if nmin_tr <= len(good) < len(use):
                    sol = solve_fixed(good, data, g, win, ctx["shifts"], lags)
                    use = good
                if ctx["units"] is not None:
                    sol = to_dc(sol, ctx["units"])
                sol.update(depth=dep, keys=use)
                res.append(sol)
            if not res:
                raise RuntimeError("no depth with enough traces")
            best = max(res, key=lambda r: r["vr"])
            if not regional:
                f, _ = amp_scale(best)
                if f is not None:
                    best["m"] = [x * f for x in best["m"]]
            pr = mt_props(best["m"])
            row.update(vr=float(best["vr"]), Mw=pr["Mw"], dMw=pr["Mw"] - mw_main, depth=float(best["depth"]),
                       np1=pr["np1"], m=pr["m"], kagan=float(kagan_angle(best["m"], main["m"])),
                       shift=float(best["shift"]), ntraces=len(best["keys"]),
                       nsta=len({k for k, _ in best["keys"]}),
                       depth_curve=sorted((float(r["depth"]), float(r["vr"])) for r in res))
        except Exception as e:
            row["error"] = str(e)
        rows.append(row)
    TRACE_W.clear()
    TRACE_W.update(saved_w)
    progress("")
    detail("  band (s)     VR %    Mw    ΔMw  depth   strike/dip/rake    Kagan  traces")
    for r in rows:
        lab = f"{r['band'][0]:.0f}-{r['band'][1]:.0f}" + ("*" if r["main"] else "")
        if "error" in r:
            detail(f"  {lab:10s}  failed: {r['error']}")
            continue
        s_, d_, k_ = r["np1"]
        detail(f"  {lab:10s} {r['vr']:5.0f}  {r['Mw']:5.2f}  {r['dMw']:+5.2f}  {r['depth']:4.0f}   "
               f"{s_:4.0f}/{d_:3.0f}/{k_:5.0f}     {r['kagan']:4.0f}°  {r['ntraces']:4d}")
    detail("  * main band. Kagan = angle to the main solution.")
    ok = [r for r in rows if "error" not in r and not r["main"]]
    if ok:
        kmax = max(r["kagan"] for r in ok)
        mws = [r["Mw"] for r in ok] + [mw_main]
        deps = [r["depth"] for r in ok] + [main["depth"]]
        stable = kmax <= 25 and max(mws) - min(mws) <= 0.2
        say(f"  across {len(ok) + 1} bands: mechanism within {kmax:.0f}°, Mw {min(mws):.2f}-{max(mws):.2f}, "
            f"depth {min(deps):.0f}-{max(deps):.0f} km: " + ("stable" if stable else "band-dependent"),
            "ok" if stable else "warn")
    return rows


def plot_band_sweep(rows, outdir, ev):
    """Beachball per band, then VR, Mw, Kagan angle and depth against band (issue #20)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from obspy.imaging.beachball import beach
    ok = [r for r in rows if "error" not in r]
    if len(ok) < 2:
        return
    blue, orange, ink, ink2 = "#257de0", "#f47230", "#191919", "#666666"
    labels = [f"{r['band'][0]:.0f}-{r['band'][1]:.0f} s" for r in ok]
    x = np.arange(len(ok))
    fig = plt.figure(figsize=(max(8.0, 1.9 * len(ok)), 9.0), facecolor="white")
    gs = fig.add_gridspec(3, 2, height_ratios=[0.8, 1, 1], hspace=0.5, wspace=0.28)
    ax = fig.add_subplot(gs[0, :])
    ax.set_xlim(-0.6, len(ok) - 0.4); ax.set_ylim(-0.7, 0.48); ax.set_aspect("equal"); ax.axis("off")
    for i, r in enumerate(ok):
        ax.add_collection(beach(r["m"], xy=(i, 0), width=0.85, linewidth=1,
                                facecolor=orange if r["main"] else blue))
        ax.text(i, -0.6, labels[i] + (" (main)" if r["main"] else ""), ha="center", fontsize=9,
                color=ink, fontweight="bold" if r["main"] else "normal")
    panels = [("vr", "Variance reduction (%)"), ("Mw", "Mw"),
              ("kagan", "Kagan angle to main solution (°)"), ("depth", "Best depth (km)")]
    for j, (key, title) in enumerate(panels):
        a = fig.add_subplot(gs[1 + j // 2, j % 2])
        y = [r[key] for r in ok]
        a.plot(x, y, color=blue, lw=2, zorder=2)
        a.scatter(x, y, s=64, color=[orange if r["main"] else blue for r in ok],
                  edgecolor="white", linewidth=2, zorder=3)
        if key == "kagan":
            a.axhspan(0, 25, color="#e8e8e8", zorder=0)
            a.text(x[0] + 0.5, 24, "≤25°: same mechanism", ha="left", va="top", fontsize=8, color=ink2)
            a.set_ylim(0, max(40, max(y) * 1.15))
        if key == "depth":
            a.invert_yaxis()
        a.set_title(title, fontsize=10, color=ink, loc="left")
        a.set_xticks(x); a.set_xticklabels(labels, fontsize=8, color=ink2)
        a.tick_params(axis="y", labelsize=8, colors=ink2)
        a.grid(axis="y", color="#e0e0e0", lw=0.8); a.set_axisbelow(True)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            a.spines[sp].set_color("#bbbbbb")
    fig.suptitle(f"Frequency-band sweep, M{ev['mag']:.1f} {ev['time'].strftime('%Y-%m-%d %H:%M')} UTC "
                 "(orange = main band)", fontsize=11, color=ink)
    fig.savefig(os.path.join(outdir, "inversion_band_sweep.png"), dpi=120, bbox_inches="tight")
    plt.close(fig)


def preceding_quakes(ev, hours=3.0):
    """Larger quakes (M >= mag+0.5, at least M6) in the hours before: their long-period
    surface waves can still dominate the records. Returns [(minutes before, M, place)]."""
    q = dict(format="geojson", starttime=(ev["time"] - hours * 3600).isoformat(),
             endtime=(ev["time"] - 60).isoformat(), minmagnitude=max(6.0, ev["mag"] + 0.5))
    try:
        feats = json.loads(http("https://earthquake.usgs.gov/fdsnws/event/1/query?" +
                                urllib.parse.urlencode(q)))["features"]
    except Exception:
        return []
    return [((ev["time"].timestamp - f["properties"]["time"] / 1000) / 60, f["properties"]["mag"],
             f["properties"]["place"]) for f in feats]


def azimuthal_gap(az):
    a = sorted(x % 360 for x in az)
    return max((b - a_) for a_, b in zip(a, a[1:] + [a[0] + 360])) if a else 360


# ===================================================================== output
def fmt_sol(s):
    name = "Own inversion (SEISBOX)" if s["agency"].startswith("SEISBOX") else s["agency"]
    lines = [f"{C['b']}{name}{C['0']}"]
    if "Mw" in s:
        lines.append(f"  Mw {s['Mw']:.2f}   M0 {s['M0']:.2e} N·m   depth "
                     f"{s['depth']:.0f} km" if s.get("depth") is not None else
                     f"  Mw {s['Mw']:.2f}   M0 {s['M0']:.2e} N·m")
    elif s.get("depth") is not None:
        lines.append(f"  depth {s['depth']:.0f} km")
    lines.append(f"  NP1 strike {s['np1'][0]:5.0f}° dip {s['np1'][1]:3.0f}° rake {s['np1'][2]:5.0f}°"
                 f"  ({slip_sense(s['np1'][2])})")
    lines.append(f"  NP2 strike {s['np2'][0]:5.0f}° dip {s['np2'][1]:3.0f}° rake {s['np2'][2]:5.0f}°"
                 f"  ({slip_sense(s['np2'][2])})")
    if "P" in s:
        lines.append(f"  P axis {s['P'][0]:3.0f}°/{s['P'][1]:2.0f}°  T axis {s['T'][0]:3.0f}°/{s['T'][1]:2.0f}°"
                     f"  B axis {s['B'][0]:3.0f}°/{s['B'][1]:2.0f}°   (azimuth/plunge)")
        lines.append(f"  type: {s['type']}   double-couple {s['dc']:.0f} %  CLVD {s['clvd']:.0f} %")
        m = s["m"]
        e = int(math.floor(math.log10(s["M0"])))
        lines.append(f"~  Mrr {m[0]/10**e:+.2f}  Mtt {m[1]/10**e:+.2f}  Mpp {m[2]/10**e:+.2f}  "
                     f"Mrt {m[3]/10**e:+.2f}  Mrp {m[4]/10**e:+.2f}  Mtp {m[5]/10**e:+.2f}  ×10^{e} N·m")
    if "vr" in s:
        lines.append(f"~  variance reduction {s['vr']:.0f} %")
    return "\n".join(lines)


def beach_figure(sols, title, path, terminal):
    import matplotlib
    import matplotlib.pyplot as plt
    from obspy.imaging.beachball import beach
    sols = [s for s in sols if "np1" in s][:6]
    if not sols:
        return
    fig, ax = plt.subplots(figsize=(2.6 * len(sols), 3.2), facecolor="white")
    ax.set_xlim(0, 2.6 * len(sols)); ax.set_ylim(-0.4, 2.6); ax.set_aspect("equal"); ax.axis("off")
    for i, s in enumerate(sols):
        mine = s["agency"].startswith("SEISBOX")
        fm = s["m"] if "m" in s else s["np1"]
        ax.add_collection(beach(fm, xy=(1.3 + 2.6 * i, 1.3), width=2.1, linewidth=1,
                                facecolor="#d62728" if mine else "#1f77b4"))
        lab = s["agency"].replace("SEISBOX inversion", "SEISBOX (own)")
        sub = f"Mw {s['Mw']:.1f}" if "Mw" in s else ""
        if s.get("depth") is not None:
            sub += f"  {s['depth']:.0f} km"
        ax.text(1.3 + 2.6 * i, -0.1, lab, ha="center", fontsize=10, fontweight="bold")
        ax.text(1.3 + 2.6 * i, -0.38, sub, ha="center", fontsize=9)
    fig.suptitle(title, fontsize=11)
    fig.savefig(path, dpi=110, bbox_inches="tight")
    if terminal:
        try:
            import tplot  # noqa: F401
            plt.show(size=f"{min(100, 26 * len(sols))}x{14}")
        except Exception:
            pass
    plt.close(fig)


def plot_fits(ev, best, stations, win, outdir, band, bband=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    tv = trace_vr(best)
    info = {f"{s['net']}.{s['sta']}": s for s in stations}
    keys = sorted({k for k, _ in best["keys"]}, key=lambda k: info[k]["az"])[:16]
    comps = ["Z", "R", "T"] + (list(BODY_COMPS) if bband else [])
    fig, axes = plt.subplots(len(keys), len(comps), figsize=(3.3 * len(comps), 1.0 * len(keys) + 1),
                             squeeze=False)
    pos = {}
    p = 0
    for key, c, _, n in best["idx"]:
        pos[(key, c)] = (p, n)
        p += n
    for r, key in enumerate(keys):
        for j, c in enumerate(comps):
            ax = axes[r][j]
            ax.axis("off")
            if (key, c) in pos:
                p, n = pos[(key, c)]
                t = np.arange(n) * DT / 60
                ax.plot(t, best["d"][p:p + n], "k", lw=0.7)
                ax.plot(t, best["syn"][p:p + n], "r", lw=0.7)
                ax.text(0.99, 0.85, f"{tv[(key, c)]:.0f}%", transform=ax.transAxes, ha="right", fontsize=7,
                        color="green" if tv[(key, c)] > 50 else "gray")
            if j == 0:
                s = info[key]
                ax.text(-0.02, 0.5, f"{key}\n{s['dist']:.0f}° az{s['az']:.0f}°", transform=ax.transAxes,
                        ha="right", va="center", fontsize=7)
            if r == 0:
                ax.set_title(COMP_TITLES[c], fontsize=9)
    fig.suptitle(f"Waveform fit: data (black) vs synthetic (red), {band[0]:.0f}-{band[1]:.0f} s"
                 + (f" + body waves {bband[0]:.0f}-{bband[1]:.0f} s" if bband else "") + ", "
                 f"depth {best['depth']:.0f} km, VR {best['vr']:.0f} %", fontsize=10)
    fig.savefig(os.path.join(outdir, "inversion_waveform_fits.png"), dpi=100, bbox_inches="tight")
    plt.close(fig)


# ===================================================================== main
def safe_name(text):
    """Folder-safe ASCII: 'M6.8 45 km SE of Ürümqi, China' -> 'M6.8_45km-SE-of-Urumqi-China'."""
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    t = re.sub(r"(\d)\s+km\b", r"\1km", t)
    t = re.sub(r"[^A-Za-z0-9.+-]+", "-", t).strip("-")
    return t[:60]


def default_folder(t, mag, region):
    """e.g. 2026-11-21_0942UTC_M6.8_Banda-Sea (same rule as Events)."""
    return f"{t.strftime('%Y-%m-%d_%H%M')}UTC_M{mag:.1f}_" + safe_name(region or "event")


class Tee:
    """Copy everything printed to a buffer, saved later as the run's summary.txt."""
    def __init__(self, stream):
        self.stream, self.buf = stream, []

    def write(self, x):
        self.buf.append(x)
        return self.stream.write(x)

    def flush(self):
        self.stream.flush()

    def text(self):
        import re
        return re.sub(r"\x1b\[[0-9;]*m", "", "".join(self.buf))


def append_index(mtdir, folder, ev, region, layer, best):
    path = os.path.join(mtdir, "index.csv")
    new = not os.path.exists(path)
    row = [ev["time"].strftime("%Y-%m-%d %H:%M:%S"), f"{ev['mag']:.1f}", region.replace(",", " "),
           f"{ev['lat']:.3f}", f"{ev['lon']:.3f}", layer, folder,
           f"{best['agency']}" if best else "none",
           f"{best['Mw']:.2f}" if best and "Mw" in best else "",
           "/".join(f"{x:.0f}" for x in best["np1"]) if best else "",
           best.get("type", "") if best else "",
           f"{best['vr']:.0f}" if best and "vr" in best else ""]
    with open(path, "a") as f:
        if new:
            f.write("quake_time_utc,catalog_mag,region,lat,lon,layer,folder,solution,Mw,"
                    "strike/dip/rake,fault_type,VR_percent\n")
        f.write(",".join(row) + "\n")


def make_report(outdir):
    """PDF report of this run vs the published solutions (mtreport next to this script)."""
    import importlib.machinery
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ("mtreport.py", "mtreport"):
        path = os.path.join(here, name)
        if os.path.isfile(path):
            break
    else:
        return
    try:
        loader = importlib.machinery.SourceFileLoader("mtreport_mod", path)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("mtreport_mod", loader))
        loader.exec_module(mod)
        pdf = mod.report_for_folder(outdir)
        say(f"Report: {pdf}", "dim")
    except Exception as e:
        say(f"  PDF report failed: {e}", "warn")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--time", required=True, help="origin time (UTC, ISO)")
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--depth", type=float, default=20.0, help="catalogue depth, km")
    p.add_argument("--mag", type=float, default=6.0)
    p.add_argument("--region", default="")
    p.add_argument("--invert", action="store_true", help="also run the waveform inversion")
    p.add_argument("--mode", choices=("auto", "regional", "teleseismic"), default="auto",
                   help=f"inversion setup: regional (M4-5.5, stations {REG_DMIN}-{REG_DMAX:.0f} deg), "
                   f"teleseismic (M5.4+, 25-90 deg); auto = regional below M{REG_MAG_MAX}")
    p.add_argument("--stations", type=int, default=24, help="max stations (default 24)")
    p.add_argument("--dmin", type=float, default=None,
                   help=f"min distance, deg (default 25; regional {REG_DMIN})")
    p.add_argument("--dmax", type=float, default=None,
                   help=f"max distance, deg (default 90; regional {REG_DMAX:.0f})")
    p.add_argument("--depths", default="", help="comma list of trial depths, km")
    p.add_argument("--band", default="", help="period band 'Tmin,Tmax' in s (default by magnitude)")
    p.add_argument("--no-stf", action="store_true",
                   help="no source time function (instantaneous source) in the synthetics")
    p.add_argument("--body-only", action="store_true", help="P/SH body waves only (default below M6)")
    p.add_argument("--with-surface", action="store_true",
                   help="below M6: also fit the long-period waveforms (normally body waves only)")
    p.add_argument("--full-mt", action="store_true",
                   help="regional mode: free deviatoric tensor instead of a pure double couple")
    p.add_argument("--no-body", action="store_true",
                   help="full long-period waveforms only (no P/SH body-wave windows)")
    p.add_argument("--maxlag", type=float, default=None,
                   help="max per-station time lag, s (default 30 for M6+, 0.6 x shortest period below)")
    p.add_argument("--name", default="", help="folder name under $SEISBOX_PROJECTS/mt "
                   "(default: date_time_magnitude_region)")
    p.add_argument("--outdir", default="", help="full output folder path (overrides --name)")
    p.add_argument("--bootstrap", type=int, default=200, metavar="N",
                   help="station bootstrap resamples for the uncertainty (default 200, 0 = off)")
    p.add_argument("--band-sweep", nargs="?", const="auto", default="", metavar="BANDS",
                   help="after the inversion, re-invert in several period bands to test stability "
                   "(default bands for the mode, or e.g. 10-30,15-40,20-50)")
    p.add_argument("--no-report", action="store_true",
                   help="do not write inversion_report.pdf (made with mtreport after --invert)")
    p.add_argument("--no-terminal-plot", action="store_true", help=argparse.SUPPRESS)  # kept for old calls
    a = p.parse_args()
    if a.band_sweep and a.band_sweep != "auto":
        try:
            parse_bands(a.band_sweep)
        except ValueError as e:
            p.error(f"--band-sweep: {e}")

    ev = {"time": UTCDateTime(a.time), "lat": a.lat, "lon": a.lon, "depth": a.depth, "mag": a.mag}
    mtdir = os.path.join(os.environ.get("SEISBOX_PROJECTS", "/sdcard/termux/projects"), "mt")
    folder = safe_name(a.name) if a.name else default_folder(ev["time"], a.mag, a.region)
    outdir = a.outdir or os.path.join(mtdir, folder)
    os.makedirs(outdir, exist_ok=True)
    layer = "inversion" if a.invert else "published"
    global TEE
    tee = TEE = Tee(sys.stdout)
    sys.stdout = tee
    title = f"M{a.mag:.1f} {a.region}  {ev['time'].strftime('%Y-%m-%d %H:%M:%S')} UTC  " \
            f"{a.lat:.2f}°, {a.lon:.2f}°  {a.depth:.0f} km"
    say(f"━━ {title}")

    say("\n▶ Published solutions")
    sols, usgs_id = published(ev)
    if not sols:
        say("  none published (yet). USGS/GFZ usually publish M5+ within ~20-60 min.", "warn")
    for s in sols:
        show(fmt_sol(s))
    if len(sols) > 1 and "m" in sols[0]:
        ref = sols[0]
        for s in sols[1:]:
            if "m" in s:
                detail(f"  {s['agency']} vs {ref['agency']}: Kagan angle "
                       f"{kagan_angle(s['m'], ref['m']):.0f}°")

    mine = None
    if a.invert:
        mode = a.mode if a.mode != "auto" else ("regional" if a.mag < REG_MAG_MAX else "teleseismic")
        if a.mag < 3.8:
            say(f"  M{a.mag:.1f} is too small even for regional inversion (needs ~M4+).", "warn")
        elif mode == "teleseismic" and a.mag < 5.3:
            say(f"  M{a.mag:.1f} is too small for teleseismic inversion (needs ~M5.5+); "
                "use --mode regional.", "warn")
        else:
            try:
                try:
                    mine = invert(ev, a, outdir, regional=(mode == "regional"))
                except RuntimeError as e:
                    # no regional data (oceans, sparse networks): an M5.3+ can still go teleseismic
                    if mode != "regional" or a.mode == "regional" or a.mag < 5.3:
                        raise
                    say(f"  regional mode failed ({e}); trying teleseismic", "warn")
                    a.maxlag = None
                    mine = invert(ev, a, outdir, regional=False)
                show(fmt_sol(mine))
                lo, hi = mine["depth_range"]
                if hi > lo:
                    print(f"  depth range {lo:.0f}-{hi:.0f} km (fits nearly as well)")
                detail(f"  mode {mine['mode']}, model {mine['model']}, band "
                       f"{mine['band'][0]:.0f}-{mine['band'][1]:.0f} s")
                detail(f"  centroid time shift {mine['shift']:+.0f} s   stations {mine['nsta']}  traces "
                       f"{mine['ntraces']}   azimuthal gap {mine['gap']:.0f}°   ({mine['runtime']:.0f} s)")
                curve = "  ".join(f"{d:.0f}km:{v:.0f}%" for d, v in mine["depth_curve"])
                detail(f"  VR by depth  {curve}")
                q = mine["vr"]
                qual = ("good", "ok") if q >= 60 else (("fair", "warn") if q >= 40 else ("poor", "bad"))
                say(f"  fit quality: {qual[0]} (VR {q:.0f} %, {mine['nsta']} stations)", qual[1])
                u = mine.get("uncertainty", {})
                if "spread" in u:
                    sp = u["spread"]
                    print(f"  mechanism uncertainty: ±{sp['kagan90']:.0f}° (90 % of mechanisms within "
                          f"{sp['tol']:.0f} VR points of the best; median {sp['kagan50']:.0f}°)")
                    detail(f"  {sp['n']} grid mechanisms fit within {sp['tol']:.1f} VR points")
                if "bootstrap" in u:
                    bs = u["bootstrap"]
                    ref = u["ref_sdr"]
                    rng = lambda v, q: f"{v:.0f}° ({q[0]:+.0f}/{q[1]:+.0f})"   # noqa: E731
                    print(f"  station bootstrap ({bs['n']}×): mechanism ±{bs['kagan90']:.0f}° (90 %), "
                          f"strike {rng(ref[0], bs['strike'])} dip {rng(ref[1], bs['dip'])} "
                          f"rake {rng(ref[2], bs['rake'])}")
                    print(f"    depth {bs['depth'][0]:.0f}-{bs['depth'][1]:.0f} km (best depth in "
                          f"{100 * bs['depth_best_frac']:.0f} % of resamples), Mw {bs['Mw'][0]:.2f}-{bs['Mw'][1]:.2f}")
                if "jackknife" in u:
                    jk = u["jackknife"]
                    print(f"  leave-one-station-out: median {jk['median']:.0f}°, max {jk['max']:.0f}° "
                          f"(without {jk['station']})"
                          + (f"; depth changes without {jk['depth_moves']} of {jk['n']} stations"
                             if jk.get("depth_moves") else ""))
                if mine.get("confidence") == "low":
                    say("  LOW CONFIDENCE: " + "; ".join(mine["low_reasons"])
                        + ". Treat as an estimate, not a definitive mechanism.", "warn")
                refs = [s for s in sols if "m" in s]
                for s in refs[:3]:
                    detail(f"  vs {s['agency']:12}: Kagan angle {kagan_angle(mine['m'], s['m']):3.0f}°   "
                           f"ΔMw {mine['Mw'] - s['Mw']:+.2f}")
                detail("  Note: the data cannot tell which nodal plane is the actual fault;"
                       " use aftershocks or known faults.")
                try:
                    plot_depth_misfit(mine, [s for s in sols if s.get("depth") is not None], ev, outdir)
                except Exception as e:
                    say(f"  depth figure failed: {e}", "warn")
                if "_sweep" in mine:
                    ctx, best = mine.pop("_sweep")
                    try:
                        mine["band_sweep"] = band_sweep(ctx, a.band_sweep, best, mine["Mw"])
                        plot_band_sweep(mine["band_sweep"], outdir, ev)
                    except Exception as e:
                        progress("")
                        say(f"  band sweep failed: {e}", "warn")
            except Exception as e:
                progress("")
                say(f"  inversion failed: {e}", "bad")

    allsols = ([mine] if mine else []) + sols
    files = []
    if allsols:
        png = "inversion_mechanism.png" if a.invert else "published_mechanisms.png"
        beach_figure(allsols, title, os.path.join(outdir, png), False)   # images: seisview / Termux:X11
        files.append(png)
    if mine:
        files.append("inversion_waveform_fits.png")
        if os.path.isfile(os.path.join(outdir, "inversion_depth_misfit.png")):
            files.append("inversion_depth_misfit.png")
        if os.path.isfile(os.path.join(outdir, "inversion_resampling.png")):
            files.append("inversion_resampling.png")
        if os.path.isfile(os.path.join(outdir, "inversion_band_sweep.png")):
            files.append("inversion_band_sweep.png")
    with open(os.path.join(outdir, f"{layer}.json"), "w") as f:
        json.dump({"event": {**ev, "time": str(ev["time"]), "region": a.region, "usgs_id": usgs_id},
                   "solutions": [{k: v for k, v in s.items() if k not in ("d", "syn", "idx", "G", "a", "_sweep")}
                                 for s in allsols]}, f, indent=1, default=float)
    files += [f"{layer}_summary.txt", f"{layer}.json"]
    say(f"\nSaved: {outdir}/", "dim")
    for fn in files:
        detail(f"   {fn}")
    sys.stdout = tee.stream
    with open(os.path.join(outdir, f"{layer}_summary.txt"), "w") as f:
        f.write(tee.text())
    if a.invert and not a.no_report:
        make_report(outdir)
    try:
        append_index(mtdir, os.path.basename(outdir.rstrip("/")), ev, a.region, layer,
                     mine or (sols[0] if sols else None))
    except OSError:
        pass


if __name__ == "__main__":
    main()
