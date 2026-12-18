# SEISBOX

**A Python seismology workstation on an Android phone.** It runs in Termux, with no root.

SEISBOX gives you a full Python 3.12 scientific and seismology stack on your phone:
ObsPy, Pyrocko, OpenQuake Engine, MSNoise, PyGMT (with GMT 6.5), GeoPandas, hvsrpy, NumPy, SciPy,
pandas, numba and more. You also get plots in the terminal, real plot windows through
Termux:X11, and a live seismogram viewer.

<p align="center">
  <img src="docs/media/events.gif" width="440" alt="Events: live list of the latest earthquakes worldwide">
  &nbsp;
  <img src="docs/media/welcome.png" width="300" alt="SEISBOX welcome screen in Termux">
</p>

<p align="center">
  <img src="docs/media/seismogram.gif" width="600" alt="Animated seismograms of the M6.8 Banda Sea earthquake, 21 Nov 2026">
</p>

```
geo                 # enter the Python environment
python my_script.py # use obspy, pygmt, openquake ... as on a PC
seislive IU.ANMO.00.BHZ --filter 0.5 5   # live waveforms from EarthScope SeedLink
```

---

## Easiest: the SEISBOX app (one APK)

Download **[SEISBOX.apk](https://github.com/NimaDolatabadi/SEISBOX/releases/latest/download/SEISBOX.apk)**
(64-bit ARM, Android 7+), install it and open it. On first start it sets up everything itself:
Termux packages, the ready-made Ubuntu 24.04 + Python image (765 MB, built by the `rootfs`
workflow), the SEISBOX tools, and it offers Termux:X11 and SEISBOX:API with one tap each.
Needs about 6 GB free. It is a separate app (`com.seisbox`), so it installs next to Termux.
Step-by-step for both ways (app or Termux): **[INSTALL.md](INSTALL.md)**.
App source: the [`app` branch](https://github.com/NimaDolatabadi/SEISBOX/tree/app).

Already using Termux? `SEISBOX_PREBUILT=1 bash install.sh` uses the same ready-made image
instead of building the Python environment on the phone (minutes instead of up to an hour).

## Contents

1. [How it works](#1-how-it-works)
2. [Requirements](#2-requirements)
3. [Install from zero (quick)](#3-install-from-zero-quick)
4. [Install from zero (step by step, manual)](#4-install-from-zero-step-by-step-manual)
5. [Daily use](#5-daily-use)
6. [Plotting: terminal, X11 windows, files](#6-plotting)
7. [Included tools](#7-included-tools)
8. [Repository layout](#8-repository-layout)
9. [Updating, backup, uninstall, offline bundle](#9-updating-backup-uninstall)
10. [Troubleshooting](#10-troubleshooting)

---

## 1. How it works

```
Android
 └─ Termux app              (Linux userland, Android libc "Bionic")
     ├─ termux-x11          (X server → shows windows in the Termux:X11 app)
     ├─ aliases: geo, ubx, gpy, seislive
     └─ proot-distro
         └─ Ubuntu 24.04    (normal glibc Linux, runs without root via proot)
             ├─ apt: python3.12, GMT 6.5, GDAL 3.8, Tk, compilers
             └─ /root/geo   ← Python venv with all science packages
```

**Why not just use Termux's own Python?**

* Termux only ships the newest Python (3.14 at the time of writing). OpenQuake, numba and
  others need 3.12.
* Termux uses Android's C library (Bionic), not glibc. The ready-made Linux wheels on PyPI
  (`manylinux_aarch64`) only work on glibc. In Termux, NumPy, SciPy, numba, Shapely, pyproj and
  other packages would all have to be **compiled from source**, which takes hours, often
  fails, and can break on Termux updates.
* GMT, which PyGMT needs, is not packaged for Termux.

Inside Ubuntu, `pip install` downloads prebuilt wheels and `apt install gmt` simply works.
proot is **not** a virtual machine: code runs at native CPU speed. Only heavy file I/O is
somewhat slower. The cost is about 3–5 GB of storage.

`/sdcard` (your phone's shared storage) is visible inside Ubuntu at the same path. You
can edit scripts with any Android editor and run them in `geo`.

---

## 2. Requirements

| Item | Notes |
|---|---|
| Android 7+ phone, **64-bit ARM (aarch64)** | Almost every phone from the last 7 years |
| **~5 GB free** internal storage | Ubuntu, compilers, Python packages |
| Internet | ~1.5 GB of downloads during install |
| **Termux** app | From **F-Droid** or **GitHub**, *not* Google Play (the Play version is outdated) |
| **Termux:X11** app (optional) | Only for plot windows and `seislive` |
| 30–90 minutes | Mostly pip downloading/compiling (pyrocko builds from source) |

Download links:

* Termux: <https://f-droid.org/packages/com.termux/> or <https://github.com/termux/termux-app/releases>
  (pick `termux-app_*_arm64-v8a.apk`)
* Termux:X11: <https://github.com/termux/termux-x11/releases> (download the `app-arm64-v8a-debug.apk` from the *nightly* release)

> Install all Termux apps from the **same source** (all GitHub or all F-Droid). Mixing them
> gives a signature error.

---

## 3. Install from zero (quick)

1. Install the **Termux** app (and optionally **Termux:X11**) from the links above. Open Termux.
2. Paste:

   ```bash
   pkg update -y && pkg install -y git
   git clone https://github.com/NimaDolatabadi/SEISBOX ~/SEISBOX
   bash ~/SEISBOX/install.sh
   ```

3. Tap **Allow** when Android asks for storage permission.
4. Wait. It ends with a self-test that prints `ok` for each package and `All good.`
5. Close Termux completely (swipe it away, or type `exit`) and open it again. You will see the
   SEISBOX welcome screen.

Keep the screen on, or keep Termux in the foreground, during the install. Android may pause
background apps. You can also pull down the Termux notification and tap **Acquire wakelock**.

**Install options**, set before `bash install.sh`:

```bash
SEISBOX_PY=latest bash ~/SEISBOX/install.sh        # newest package versions instead of the tested lock
SEISBOX_PROJECTS=/sdcard/Documents/seis bash ~/SEISBOX/install.sh   # different work folder
```

The default (`lock`) installs exactly the versions in `requirements-lock.txt`, which are known to
work together. `install.sh` is safe to run again: finished steps are skipped.

---

## 4. Install from zero (step by step, manual)

This is exactly what `install.sh` does, so you can understand it, repeat it or fix one step.

### 4.1 Termux base

```bash
pkg update -y && pkg upgrade -y
pkg install -y proot-distro git curl wget chafa gnuplot x11-repo
pkg install -y termux-x11-nightly          # X server for plot windows (needs x11-repo)
termux-setup-storage                       # tap "Allow" → gives Termux /sdcard access
mkdir -p /sdcard/termux/projects           # your work folder
```

| Package | Why |
|---|---|
| `proot-distro` | Installs and runs the Ubuntu container without root |
| `git`, `curl`, `wget` | Downloading |
| `chafa` | Draws images as text characters (terminal plots) |
| `gnuplot` | Optional quick plotting in Termux itself |
| `x11-repo`, `termux-x11-nightly` | X11 server that shows Linux windows in the Termux:X11 app |

### 4.2 Ubuntu 24.04 container

```bash
proot-distro install --name ubuntu ubuntu:24.04
proot-distro login ubuntu          # you are now root@localhost inside Ubuntu
```

The version is pinned to **24.04** on purpose: it ships Python 3.12 and GDAL 3.8.4, which this
stack is tested with. Its files live in
`$PREFIX/var/lib/proot-distro/containers/ubuntu/rootfs`.

> Never put the container or the venv on `/sdcard`. Shared storage does not allow executables
> or symlinks.

### 4.3 System packages inside Ubuntu

Run these as root inside Ubuntu (`proot-distro login ubuntu`):

```bash
apt-get update
apt-get install -y \
  python3 python3-venv python3-dev python3-pip python3-tk \
  build-essential gfortran pkg-config git curl ca-certificates \
  gmt gmt-dcw gmt-gshhg libgmt-dev ghostscript \
  libgdal-dev gdal-bin \
  chafa x11-utils
```

| Package | Why |
|---|---|
| `python3*` | Python 3.12 + venv + headers |
| `python3-tk` | Tk backend so matplotlib can open windows on X11 |
| `build-essential`, `gfortran`, `pkg-config` | Compile packages that have no ARM wheel (pyrocko, GDAL bindings) |
| `gmt gmt-dcw gmt-gshhg libgmt-dev ghostscript` | GMT 6.5 with coastlines/borders, required by PyGMT |
| `libgdal-dev gdal-bin` | GDAL library for the `osgeo.gdal` bindings (OpenQuake, rasters) |
| `chafa` | Terminal image display used by `tplot` |

### 4.4 The `geo` Python venv

```bash
python3 -m venv /root/geo
/root/geo/bin/pip install -U pip setuptools wheel

# GDAL's Python bindings must match the system GDAL exactly (3.8.4)
/root/geo/bin/pip install numpy==2.2.6
/root/geo/bin/pip install --no-build-isolation gdal==$(gdal-config --version)

# Everything else, exact versions (repo copied/bound at /opt/seisbox)
/root/geo/bin/pip install --no-deps -r /opt/seisbox/requirements-lock.txt
```

`--no-deps` is used because OpenQuake declares `gdal~=3.13`, but Ubuntu 24.04 has GDAL 3.8.4.
The lock file already lists every dependency, so pip doesn't need to resolve anything. OpenQuake
works with 3.8.4. `pip check` will report this mismatch; that is expected. If a raster
input to OpenQuake ever fails, this is the first thing to suspect.

Notable pins:

* `numpy==2.2.6`, `numba==0.61.2`: numba only supports specific NumPy versions.
* `plotext==5.3.2`: version 6 removed the `plt.plot()` style API.
* `setuptools<81`: MSNoise 1.6.5 still imports `pkg_resources`, which setuptools 81 removed.
  You may see a harmless `pkg_resources is deprecated` warning when running `msnoise`.

### 4.5 Terminal plotting helper (`tplot`)

```bash
cp /opt/seisbox/ubuntu/tplot.py /root/geo/lib/python3.12/site-packages/
```

### 4.6 `geo` shell startup file

```bash
cp /opt/seisbox/ubuntu/geo_rc /root/.geo_rc
```

It loads the normal `.bashrc` and activates the venv. When an X11 display is present (`ubx`),
it also sets matplotlib to the Tk backend.

### 4.7 Termux side: shortcuts and welcome screen

Back in Termux (`exit` out of Ubuntu):

```bash
install -m 755 ~/SEISBOX/termux/bin/seislive $PREFIX/bin/
cp ~/SEISBOX/termux/seisbox.bashrc ~/.seisbox.bashrc
echo '[ -f ~/.seisbox.bashrc ] && . ~/.seisbox.bashrc' >> ~/.bashrc
cp ~/SEISBOX/termux/welcome.txt ~/.termux_welcome
cp ~/SEISBOX/termux/gnuplot ~/.gnuplot
touch ~/.hushlogin
cp -rn ~/SEISBOX/projects/. /sdcard/termux/projects/
source ~/.bashrc
```

---

## 5. Daily use

All commands are typed in **Termux**:

| Command | What it does |
|---|---|
| `geo` | Opens an Ubuntu shell with the venv active, so `python` means Python 3.12 + all packages. `exit` returns to Termux. |
| `ubx` | Same as `geo`, plus it starts the X server and sets `DISPLAY=:0`. Matplotlib windows open in the Termux:X11 app. |
| `gpy script.py` | Runs one script with the geo Python without opening a shell. Use full paths, e.g. `gpy /sdcard/termux/projects/x.py`. |
| `seislive ...` | Live waveform viewer (see below). |
| `Events` | Latest earthquakes worldwide, filterable (see below). Runs in Termux directly, so it starts instantly. |
| `welcome` | Shows the command list again. |

Typical session:

```bash
geo
cd /sdcard/termux/projects
python my_analysis.py
ipython                       # interactive
exit
```

Example (ObsPy):

```python
from obspy.clients.fdsn import Client
from obspy import UTCDateTime
import tplot, matplotlib.pyplot as plt

st = Client("EARTHSCOPE").get_waveforms("IU", "ANMO", "00", "BHZ",
                                        UTCDateTime() - 3600, UTCDateTime() - 3000)
st.filter("bandpass", freqmin=0.5, freqmax=5)
st.plot(show=False); plt.show()          # drawn right in the terminal
```

---

## 6. Plotting

There are three ways to see plots:

<p align="center"><img src="docs/media/tplot.png" width="620" alt="A real seismogram drawn inside the terminal with tplot"></p>

1. **In the terminal (`tplot`)**: add `import tplot` at the top of a script. After that,
   `plt.show()` draws any matplotlib figure in the terminal with `chafa`, using braille dots
   (2×4 per character, so lines stay sharp). Use `plt.show(size="120x35")` to choose the size,
   and zoom out in Termux (pinch) for more detail. Try `python /sdcard/termux/projects/tplot_demo.py`.
   If your font shows boxes instead of dots, switch to the older filled-block look:
   `export TPLOT_SYMBOLS=block+border+space TPLOT_ARGS=" "`.
2. **Real windows (`ubx`)**: open the Termux:X11 app once, then run `ubx` in Termux. Matplotlib
   uses TkAgg, and windows appear in Termux:X11 with zoom and pan. Switch back to Termux with
   the Android app switcher.
3. **Files**: `plt.savefig("/sdcard/termux/projects/fig.png", dpi=200)` and open it in the gallery.
   PyGMT: `fig.savefig("/sdcard/.../map.png")`.

**`plotext`** (5.3.2, also installed) draws line plots natively in the terminal. The axes, ticks and
labels are real characters, so text is sharper than with `tplot`, but it only does simple plot
types. The same seismogram ([`docs/tools/quake_plotext.py`](docs/tools/quake_plotext.py)):

<p align="center"><img src="docs/media/plotext.png" width="620" alt="The same seismogram drawn with plotext"></p>

PyGMT and GMT 6.5 work fully inside `geo`. This map of the last 30 days of M4.5+ quakes is made on the
phone by [`docs/tools/make_map.py`](docs/tools/make_map.py):

<p align="center"><img src="docs/media/quakes-map.png" width="700" alt="PyGMT world map of M4.5+ earthquakes, last 30 days"></p>

The animated seismograms at the top come from [`docs/tools/make_seismogram.py`](docs/tools/make_seismogram.py).
It downloads the M6.8 Banda Sea earthquake (21 Nov 2026) from five stations 8°–124° away via
ObsPy, and marks the TauP P and S arrival times.

---

## 7. Included tools

Copied to your work folder (`/sdcard/termux/projects`) on install.

### `seislive`: live seismograms

Streams real-time data from the EarthScope (IRIS) SeedLink server and draws a scrolling
plot in Termux:X11. It is fast enough for phones: it uses ring buffers, stateful causal filtering
and pixel-column min/max decimation.

```bash
seislive                                        # default: IU.ANMO.00.BHZ, 10 min
seislive IU.ANMO.00.BHZ IU.COLA.00.BHZ --minutes 10 --filter 0.5 5
```

### `Events`: latest earthquakes worldwide

A full-screen list of recent earthquakes from **USGS**, **EMSC** and **GFZ GEOFON** (FDSN event
services, no account needed). With source `All`, a quake reported by several agencies is shown
once, with all of them in the `Src` column (e.g. `USGS+EMSC+GFZ`). It uses only Python's standard
library and runs on Termux's own Python, so it starts instantly and doesn't need `geo`.

```bash
Events                         # last 3 days, M≥4, all sources
Events -m 5 -c japan           # start with filters
Events -s emsc -d 7 -c iran    # one source, 7 days
Events --list -m 4.5 -c chile  # plain table instead of the TUI (for scripts / piping)
Events --live                  # start in live mode (30 s); Events --live 15 for every 15 s
```

| Key | Action |
|---|---|
| ↑ ↓ PgUp PgDn | move |
| `i` (or `F`) | focal mechanism **+ own waveform inversion** (see `quakemt` below) |
| Enter | details: time, location, depth, agencies, web link, and a ready ObsPy snippet to fetch waveforms |
| `o` | open the quake's page in the browser |
| `s` | source: All → USGS → EMSC → GFZ |
| `m` | minimum magnitude |
| `c` or `/` | country/region filter; commas mean OR (`japan,chile`). Country names and ISO codes (`iran`, `IRN`, `usa`, `uk`, `türkiye`) use **real country borders** (Natural Earth 1:50m, incl. islands and overseas territories): the epicentre must be inside the country, or offshore within 200 km of its coast. Any other text (`banda sea`, `aleutian`) is matched against the region name |
| `d` | time window: 1 → 3 → 7 → 30 days |
| `r` | reload now (it also refreshes itself every 5 minutes) |
| `f` | **focal mechanism**: published USGS/GFZ moment tensors of the selected quake (see below) |
| `l` | **live mode** on/off: reloads every 30 s with a countdown in the header. Quakes that arrive while you watch get a green `●` for 10 minutes and an **Android notification** (via Termux:API, with vibration; turn off with `--no-notify`). The terminal also beeps, if Termux's bell is enabled |
| `?` / `q` | help / quit |

<p align="center"><img src="docs/media/events-details.png" width="440" alt="Events details popup with ObsPy waveform snippet"></p>

Magnitudes are coloured: yellow ≥ 4, red ≥ 5, inverted red ≥ 6. A service returns at most 1000
events per request, so `Events` pages back in time until the whole window is covered (up to 10
requests per service; for example M1+ over 7 days is about 3400 events). Only if that is still not
enough does the bottom bar warn that older events are cut off.

USGS and EMSC usually answer in under a second, while GFZ can take 5–10 s. The list fills in as each
service answers, and a service that fails keeps its previous results on screen.

### `quakemt`: focal mechanisms and moment tensors

Select a quake in `Events` and press **`f`** (published) or **`i`** (own inversion; `F` also works),
or run `quakemt` directly (`quakemt --help`).

The terminal shows only the **source parameters and mechanism**: Mw, M0, depth, both nodal planes,
P/T/B axes, fault type and DC/CLVD %. For your own inversion it also shows the depth range and fit
quality. Everything else goes into the saved summary file.

**Where results are saved.** Before a run, `Events` asks for a folder name. Press Enter to accept
the suggested name, or type your own. The folder is created under `/sdcard/termux/projects/mt/`:

```
mt/
├── index.csv                                   ← one line per run: time, magnitude, region, folder, result
└── 2026-11-21_0942UTC_M6.8_Banda-Sea/          ← date_time_magnitude_region (or your own name)
    ├── published_mechanisms.png                ← f: USGS/GFZ beachballs
    ├── published_summary.txt                   ← f: full text incl. tensors, agency comparison
    ├── published.json
    ├── inversion_mechanism.png                 ← F: own solution (red) next to USGS/GFZ (blue)
    ├── inversion_waveform_fits.png             ← F: data (black) vs synthetics (red), per station
    ├── inversion_depth_misfit.png              ← F: misfit by trial depth, mechanism at each depth
    ├── inversion_resampling.png                ← F: station bootstrap + jackknife distributions
    ├── inversion_band_sweep.png                ← F with --band-sweep: solution per period band
    ├── inversion_summary.txt                   ← F: full log: stations, depth search, fit, Kagan angles
    ├── inversion_report.pdf                    ← F: PDF report (see "PDF reports" below)
    └── inversion.json
```

`f` and `i` write different files, so running both keeps both. On the command line, `--name` sets the
folder name.

**PDF reports (`mtreport`).** Every own inversion also writes `inversion_report.pdf` (turn it off with
`quakemt --no-report`). Page 1 has the beachballs, a source-parameter table, the comparison with each
published solution (Kagan angle, ΔMw, Δdepth, closest nodal planes, verdict, and whether the difference
is inside the inversion's own 90 % uncertainty), P/T/B axes on a stereonet, fit quality (including
the bootstrap ranges) and the VR-by-depth curve. Then come the waveform fits, the misfit-by-depth
figure, the bootstrap/jackknife figure, the band sweep (if run) and the full log. To compare several runs in one PDF:

```bash
mtreport /sdcard/termux/projects/mt/<folder>          # redo one folder's report
mtreport DIR1 DIR2 -o compare.pdf                     # chosen runs, overview page first
mtreport --all --since 2026-11-20 --inverted-only     # every run in mt/ → mt/mt_report_<date>.pdf
```

The overview page lists every run with its Kagan angle to the preferred published solution, and plots
own vs published Mw and Kagan angle vs VR. Runs of the same quake (e.g. different `--band` or
`--stations`) are compared pairwise.

**Viewing images.** Images are never drawn in the terminal. After a run, press `o` (mechanism) or
`w` (waveform fits) to open them in **Termux:X11** with zoom and pan. The same works for any image:

```bash
seisview /sdcard/termux/projects/mt/2026-11-21_0942UTC_M6.8_Banda-Sea/*.png   # ←/→ next, q close
```

<p align="center"><img src="docs/media/mt-report.png" width="760" alt="SEISBOX moment tensor (red) next to USGS and GFZ solutions (blue)"></p>

**Layer 1 (`f`, seconds): published solutions.** Every moment tensor or focal mechanism USGS has for
the event (W-phase *Mww*, centroid *Mwc*, body-wave *Mwb*, regional *Mwr*, first-motion), plus the
GFZ GEOFON moment tensor. They usually appear 20–60 min after an M5+ quake.

**Layer 2 (`i`, about 1–5 min): own inversion from raw waveforms.** M5.5 and up: teleseismic mode (below); M4–5.5: regional mode (further down).

1. Requests about 48 global broadband stations (IU, II, G, GE, IC, CU, GT, MN) 25–90° away, spread
   evenly in azimuth, and downloads 3-component long-period (LH, 1 sample/s) data and instrument
   responses from all FDSN data centres through the IRIS federator. Any sensor location code with
   all three components is used. Of the usable stations, up to 30 with the best azimuth spread are kept.
2. Removes the response and rotates to Z/R/T displacement, filtered at 50–100 s (35–80 s below M6).
   It also cuts **body-wave windows** (P on Z, SH on T) at 15–50 s (12–40 s below M6) for
   stations 30–90° away. Each window is long enough to include the depth phases pP/sP, whose
   delay after P/S fixes the depth. **Below M6 only the body waves are used**: the long-period
   waveforms are too weak there. Use `--with-surface` to add them anyway.
3. Gets Green's functions from **IRIS Syngine** (AxiSEM, anisotropic PREM): six unit moment tensors
   for all stations at each trial depth. The heavy computation happens on IRIS's servers. They
   are convolved with a triangular **source time function** whose half-duration comes from the
   magnitude (GCMT scaling, about 6 s for M6.8; `--no-stf` to turn off).
4. Solves a **deviatoric moment tensor** by linear least squares on full waveforms (body and
   surface waves). It grid-searches centroid depth (extending the search if the best depth is at the
   edge) and centroid time shift. Each station gets a small time lag (±30 s, separately for
   Rayleigh Z/R and Love T; ±6 s for P and SH) to absorb 3-D Earth travel-time errors, as in the
   CAP method. The lags are fitted once at the catalogue depth and then kept fixed during the depth
   search. `--no-body` uses the long-period waveforms only.
5. Drops traces it cannot fit and re-solves. M0 is then taken from the median amplitude ratio of
   the well-fitting traces, which is less biased low than the least-squares fit over all traces.
   It reports Mw, M0, both nodal planes, P/T/B axes, fault type, double-couple / CLVD %, centroid
   depth (with the range that fits nearly as well), variance reduction (VR), azimuthal gap, and the
   **Kagan angle** (difference) to each published solution. Uncertainty comes from a station
   bootstrap and jackknife (see "Checking a solution" below).
6. **Refuses** instead of guessing when VR < 35 %, when Mw is more than 1 unit off the catalogue,
   or when too few records have clear signal. It also warns if a bigger quake in the 3 h before may be
   masking the event.

**Regional mode (M4–5.5, automatic below M5.5; `--mode regional|teleseismic` to force).**
Small quakes are too weak at teleseismic distances, so the inversion switches to nearby stations:

1. Broadband BH/HH stations of **any network** 0.7–8° away (about 80–900 km), preferring ~1.5° for
   M<4.5 and ~3° above. If fewer than 8 are found it widens to 12° and uses 25–60 s.
2. Full 3-component waveforms (Pnl + Rayleigh + Love) at **10–30 s** (M<4.5), 15–40 s (M4.5–4.8)
   or 20–50 s (M4.8+), Green's functions from Syngine **ak135f_5s** (35 km continental crust),
   CAP-style per-station lags (half the shortest period), depth grid in 4 km steps from 2 km.
3. **Pure double couple** by grid search over strike/dip/rake (5° steps); the free tensor drifted into
   large false CLVD on small quakes. `--full-mt` gives the free deviatoric tensor.
4. **Uncertainty**: the spread (Kagan angle, 90 %) of all mechanisms that fit nearly as well, and a
   leave-one-station-out test that names the station the result depends on most.
5. Results with VR 20–40 %, fewer than 6 stations or an azimuthal gap over 180° are shown with a
   **LOW CONFIDENCE** label and the reasons. Below VR 20 % it refuses: the 1-D model then does not
   explain the records, and any mechanism fits about equally badly.

| Quake | Stations | SEISBOX result | Published | Difference |
|---|---|---|---|---|
| M5.0 Pinnacles CA, 20 Nov 2026 | 27, gap 175° | Mw 5.04, strike-slip, 6 km, VR 52 %, ±21° | USGS Mwr 4.97, 134°/82°/173° | Kagan **3° (Mwr)**, 8° (Mw), 19° (Mww); ΔMw +0.07 |
| M4.7 Aladağ Turkey, 9 Nov 2026 | 24, gap 53° | Mw 4.68, strike-slip, 18 km, VR 31 %, low confidence | USGS Mwr 4.61 · GFZ 4.55 | Kagan **10° (GFZ)**, 15° (USGS); ΔMw +0.06 / +0.12 |
| M4.2 Sykia Greece, 31 Oct 2026 | 16, gap 80° | Mw 4.26, strike-slip, 10 km, VR 37 %, low confidence | USGS Mwr 4.19 · GFZ 4.22 | Kagan 25° (GFZ), 30° (USGS); ΔMw +0.04 / +0.07 |
| M4.0 Lake Pillsbury CA, 28 Oct 2026 | 9 with clear signal | **refused** (VR 18 %) | USGS Mwr 4.06 | at VR 18 % the best fit was 64–70° wrong, which is why the cut-off is 20 % |
| M4.3 Surab Pakistan, 24 Nov 2026 | nearest 750 km, gap 206° | **refused** (VR 1–2 % in all bands) | none | no open data close enough |

The uncertainty numbers are lower limits: they show how well the data pin the mechanism down for
the 1-D model, not how wrong the model is (Greece: ±14° reported, 25–30° from USGS/GFZ).

Validation on recent quakes (teleseismic mode):

| Quake | Stations | SEISBOX result | Published | Difference |
|---|---|---|---|---|
| M6.8 Banda Sea, 21 Nov 2026, 116 km | 30 stations (139 traces, 55 body-wave), gap 34° | Mw 6.74, thrust, **116 km**, VR 57 % | USGS Mww 6.81, 128°/25°/98° (other plane 299°/65°/86°), 100 km · Mwc 103 km · Mwb 129 km · GFZ 6.79, 129 km | Kagan **1–3°**, ΔMw −0.02 to −0.07 |
| M6.7 Peru, 21 Nov 2026, 108 km | 29 stations (139 traces, 57 body-wave), gap 47° | Mw 6.66, strike-slip, **128 km**, VR 46 % | USGS Mww 6.73, 21°/82°/−4°, 130 km · Mwb 126 km · GFZ 6.68, 115 km | Kagan **7–11°**, ΔMw −0.01 (GFZ) to −0.07 (USGS) |
| M5.9 Peru (San Juan), 18 Nov 2026, 22 km | body waves only | Mw 5.84, 12 km, VR 71 % | USGS Mww 5.9 · GFZ | Kagan **1° (GFZ), 6° (USGS)**, ΔMw +0.02 / −0.04 |
| M5.4 Colombia, 3 Nov 2026, 10 km | body waves only | Mw 5.39, 10 km, VR 65 % | USGS Mww 5.4 · GFZ (USGS and GFZ differ by 21°) | Kagan **9° (GFZ)**, 30° (USGS), ΔMw +0.09 / +0.02 |
| M5.5 Guatemala, 10 Nov 2026, 60 km | body waves only | Mw 5.60, 30 km, VR 59 % | USGS Mww 5.5 · GFZ | Kagan 18–21°, ΔMw +0.03 / +0.07 |
| M5.9 Yanglong China · M5.7 off Japan | — | **refused**, correctly | GFZ / USGS | Came 63 and 78 min after an M6.8 and an M6.4 whose waves still dominated the records at 12–100 s. The tool names the masking quake. |

Before body waves and the source time function, the same Banda Sea quake gave 136 km depth with a flat
misfit curve, and all M5.4–5.9 quakes were refused (or, worse, a 61–81° wrong "poor" result).

**Checking a solution.** Three checks show how far an inversion can be trusted. The first two run
on every inversion; the band sweep runs only with `--band-sweep`. Example results:

| Check | M6.8 Banda Sea (teleseismic) | M4.7 Güvercinlik (regional) |
|---|---|---|
| misfit by depth | clear minimum at 129 km; same mechanism at all depths (1–3°) | flat 6–14 km; same mechanism 6–18 km, 15° off at 2 km |
| station bootstrap (90 %) | ±4°, depth 129 km in 100 %, Mw 6.74–6.79 | ±11°, depth 6–14 km, Mw 4.46–4.57 |
| leave-one-station-out | max 1° | max 4° |
| band sweep | **stable**: within 14°, Mw 6.65–6.77 | **band-dependent**: 8–30 s fits poorly (VR 24–27 %) and is 47–84° off; 20–60 s within 23° |

**Misfit by depth.** `inversion_depth_misfit.png` plots the misfit (100 − VR) at each trial
depth, with the mechanism found at that depth and its Kagan angle to the best. The depths that
fit nearly as well are shaded, and the catalogue and published depths are marked. A mechanism
that stays the same while the misfit changes means the depth is resolved separately from the
mechanism. A mechanism that rotates with depth means the two trade off. The values are also
saved as `depth_solutions` in inversion.json, and the figure is a page in the PDF report.

**Station jackknife and bootstrap (both modes).** After the inversion, the stations are resampled
with replacement (200 times by default, `--bootstrap N`, 0 = off), and the depth is searched again
for each resample. The log then gives 90 % ranges for the mechanism (Kagan angle), strike, dip,
rake, depth and Mw, plus how often the best depth is chosen. The leave-one-station-out test also
searches depth again, and reports for each station the change in mechanism, depth and Mw.
Each station's normal equations are computed once per depth, so all of this takes seconds. The
figure is `inversion_resampling.png`, also a page in the PDF report. These ranges show how much
the result depends on which stations are used. They still do not include errors from the 1-D
Earth model (issue #15).

**Frequency-band sweep (`--band-sweep`).** After the inversion, the same records are inverted
again in several period bands, each with its own depth search. The data and Green's functions are
not downloaded again: they are stored raw and filtered for each band, so the sweep adds only
computing time. Default bands: regional 8–25, 10–30, 15–40, 20–50 and 25–60 s; teleseismic 30–60 to
60–150 s; below M6 the body-wave band is swept (8–25 to 20–60 s). You can also give your own
bands, e.g. `--band-sweep 10-30,15-40,20-50`. For each band the log lists VR, Mw, depth,
strike/dip/rake and the Kagan angle to the main solution. It then marks the result **stable**
(all bands within 25° and 0.2 Mw) or **band-dependent**. The figure `inversion_band_sweep.png`
is also a page in the PDF report. A band-dependent result usually means the 1-D model or noise
controls the shorter periods. Trust the longer-period answer more in that case.

**Limits.**
- Teleseismic mode works from about **M5.4** (body waves only below M6). Regional mode reaches
  about **M4–4.5** where open broadband stations lie within a few hundred km (Europe, Turkey, the
  US, Japan, ...). Around M4.0 it is at its limit, and in sparsely covered regions (e.g. Pakistan,
  Iran, much of Africa) small quakes usually cannot be solved. It fails when a bigger quake shortly before still dominates the records; the
  tool then says so.
- **Depth** comes mainly from the body-wave depth phases. Without body waves (`--no-body`) the
  long-period fit hardly resolves depth: Banda Sea gave 136 km with a flat misfit curve, and
  116 km with body waves. Still check the reported depth range.
- The two nodal planes fit equally well, so the waveforms **cannot tell which one is the real
  fault**. Aftershocks, surface rupture or known faults decide that.
- Rupture length, area and slip are not measured by this method.
- Quality drops with fewer stations or a large azimuthal gap (ocean regions). Check VR and the
  fit plot before trusting a result. The comparison with USGS/GFZ is the quickest sanity check.

### `irsc_bulletin`: Iranian Seismological Center catalogue

IRSC has no FDSN service, but it reports to the ISC as agency `TEH`. This tool queries the ISC
and keeps the IRSC origins and magnitudes, then writes a CSV.

```bash
geo
cd /sdcard/termux/projects/irsc_bulletin
python irsc_bulletin.py --start 2024-06-01 --end 2024-07-01
python irsc_bulletin.py --start 2024-01-01 --lat 35.7 --lon 51.4 --radius 2
python irsc_tui.py            # full-screen form (curses)
```

### MSNoise: ambient-noise monitoring (dv/v)

MSNoise 1.6.5 is installed with a SQLite database backend (no MySQL server needed). MSNoise 1.6.5
was written for SQLAlchemy 1.x. SEISBOX adds a small compatibility layer
([`ubuntu/msnoise_sa2_compat.py`](ubuntu/msnoise_sa2_compat.py), loaded only by MSNoise) so it runs
with the SQLAlchemy 2 that pandas 3 and ObsPy need. Each project is a folder holding its `db.ini`
and database. A complete run, tested with three days of IU.ANMO and IU.TUC data:

```bash
geo
mkdir -p /sdcard/termux/projects/noise && cd /sdcard/termux/projects/noise
msnoise db init                          # choose 1 (sqlite), then accept defaults
msnoise config set data_folder=/sdcard/termux/projects/noise/SDS
msnoise config set data_structure=SDS
msnoise config set startdate=2026-11-10   # one setting per command
msnoise config set enddate=2026-11-12
msnoise config set ref_begin=2026-11-10   # ← reference period must overlap your data!
msnoise config set ref_end=2026-11-12
msnoise config set components_to_compute=ZZ
msnoise config set mov_stack=2
msnoise populate                         # station table from the archive
python -c "from msnoise.api import *; db=connect(); \
  update_station(db,'IU','ANMO',-106.4572,34.9459,1850,coordinates='DEG'); \
  update_station(db,'IU','TUC',-110.7847,32.3098,906,coordinates='DEG'); \
  update_filter(db,1,0.1,0.1,1.0,1.0,0.0,10.0,5.0,True)"     # X=longitude, Y=latitude; filter 0.1-1 Hz
msnoise scan_archive --init
msnoise new_jobs --init
msnoise compute_cc                       # cross-correlations
msnoise stack -r                         # reference stack
msnoise reset STACK
msnoise stack -m                         # moving stacks
msnoise compute_mwcs                     # moving-window cross-spectral analysis
msnoise compute_dtt                      # dt/t (= -dv/v), results in DTT/
msnoise info -j                          # job status
```

Common pitfalls:
- **`ref_begin`/`ref_end`** default to 1970–2021. If they don't overlap your data, no reference
  stack is made, and MWCS/DTT finish "successfully" without writing anything.
- **No filter defined** gives `NO FILTERS DEFINED, exiting` in `compute_cc`. Add one with
  `update_filter` (above) or in `msnoise admin`.
- `update_station(..., X, Y, ...)` takes **longitude first**.

`msnoise admin` starts the web configuration page. Open the printed `http://localhost:5000`
address in your phone's browser.

Ambient-noise processing is heavy. On a phone, start with a few stations and days, and keep
Termux in the foreground (or use **Acquire wakelock**).

---

## 8. Repository layout

```
SEISBOX/
├── install.sh                  # run in Termux: does everything (online)
├── seisbox-pack.sh             # make an offline bundle of this phone's setup
├── seisbox-restore.sh          # install that bundle on another phone
├── requirements-lock.txt       # exact tested versions (default)
├── requirements.txt            # main packages, unpinned (SEISBOX_PY=latest)
├── ubuntu/
│   ├── setup.sh                # runs inside Ubuntu: apt + venv + pip + self-test
│   ├── quakemt.py              # → /root/geo/bin/quakemt (focal mechanisms / MT inversion)
│   ├── mtreport.py             # → /root/geo/bin/mtreport (PDF reports of inversions)
│   ├── imgview.py              # → /root/geo/bin/imgview (X11 image window for seisview)
│   ├── geo_rc                  # → /root/.geo_rc
│   └── tplot.py                # → venv site-packages
├── termux/
│   ├── seisbox.bashrc          # → ~/.seisbox.bashrc (aliases geo, ubx, gpy, welcome)
│   ├── welcome.txt             # → ~/.termux_welcome
│   ├── gnuplot                 # → ~/.gnuplot (braille terminal output)
│   └── bin/
│       ├── seislive            # → $PREFIX/bin/seislive
│       ├── Events              # → $PREFIX/bin/Events (+ events)
│       ├── quakemt             # → $PREFIX/bin/quakemt (runs the geo tool below)
│       ├── mtreport            # → $PREFIX/bin/mtreport (PDF reports, runs in geo)
│       └── seisview            # → $PREFIX/bin/seisview (open images in Termux:X11)
├── docs/
│   ├── media/                  # README images and GIFs
│   └── tools/                  # scripts that make them (see "Regenerating the images")
├── examples/tplot_demo.py
└── projects/
    ├── seis_live/seis_live.py
    └── irsc_bulletin/{irsc_bulletin.py, irsc_tui.py}
```

---

## 9. Updating, backup, uninstall

**Add a package**: `geo`, then `pip install <name>`.

**Update SEISBOX files**: `cd ~/SEISBOX && git pull && bash install.sh`.

**Back up the whole environment** (to restore later or move to another phone):

```bash
proot-distro backup ubuntu --output /sdcard/seisbox-ubuntu.tar.gz
proot-distro restore /sdcard/seisbox-ubuntu.tar.gz
```

### Offline bundle: copy your setup to other phones

No internet or compiling is needed on the other phone. Make the bundle on a phone where SEISBOX
already works:

```bash
bash ~/SEISBOX/seisbox-pack.sh            # → /sdcard/SEISBOX-bundle/  (~2–3 GB, 10–30 min)
```

The bundle folder contains:

| File | What |
|---|---|
| `Termux.apk`, `Termux-X11.apk`, `Termux-API.apk` | The apps, copied from your phone |
| `termux-prefix.tar.gz` | All Termux packages |
| `ubuntu.tar.gz` | Ubuntu 24.04 + the whole `geo` Python environment |
| `seisbox-repo.tar.gz` | This repo (shortcuts, welcome screen, projects) |
| `seisbox-restore.sh`, `README.txt`, `SHA256SUMS` | Installer, instructions, checksums |

These are **not** included: your Termux home folder, shell histories, pip caches,
Claude Code data and logins, SSH host keys (new ones are generated), temp files and logs.

Copy the folder to the new phone (USB cable, SD card, Google Drive, …), then on that phone:

1. Install `Termux.apk` (and `Termux-X11.apk`). Uninstall any Termux from Google Play first.
2. Open Termux and wait until the first setup finishes.
3. `termux-setup-storage` → **Allow**
4. `bash /sdcard/SEISBOX-bundle/seisbox-restore.sh`
5. Close and reopen Termux, then type `geo`.

The new phone must be 64-bit ARM (aarch64) and have about 6 GB free. The restore replaces that
phone's Termux packages and Ubuntu container. Its Termux home folder is kept.

The bundle is too large for git. Share it as a file, or attach it to a GitHub Release
(files must be < 2 GB each: `split -b 1900M ubuntu.tar.gz ubuntu.tar.gz.part-`, and
rejoin with `cat ubuntu.tar.gz.part-* > ubuntu.tar.gz`).

**Rebuild just the venv**:

```bash
proot-distro login ubuntu -- rm -rf /root/geo
bash ~/SEISBOX/install.sh
```

**Uninstall everything**:

```bash
proot-distro remove ubuntu
rm -f $PREFIX/bin/seislive ~/.seisbox.bashrc ~/.termux_welcome ~/.hushlogin
sed -i '/seisbox.bashrc/d' ~/.bashrc
```

### Regenerating the images

All README media are made on the phone from real data. proot-distro shares the Termux home
folder with Ubuntu (at the same path), so `geo` can read the repo directly. The commands below
also bind it as `/opt/seisbox`, which gives the scripts a short fixed path:

```bash
cd ~/SEISBOX
G="proot-distro login ubuntu --bind $HOME/SEISBOX:/opt/seisbox -- bash -c"

# PyGMT map and animated seismograms (geo Python)
$G 'cd /opt/seisbox && /root/geo/bin/python docs/tools/make_map.py'
$G 'cd /opt/seisbox && /root/geo/bin/python docs/tools/make_seismogram.py'

# terminal screenshots: record in Termux (needs: pip install pyte), draw in geo (Pillow)
python docs/tools/term_capture.py events docs/media/events.json
$G 'cd /opt/seisbox && /root/geo/bin/python docs/tools/term_render.py docs/media/events.json docs/media/events.gif --title "Termux — Events"'
rm docs/media/events.json
```

The same works for `welcome` and `tplot` (`term_capture.py welcome|tplot`). Use `--frame N` to save
one frame as PNG.

---

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| `[Process completed (signal 9)]` or Termux gets killed during long jobs | Android 12+ "phantom process killer". On Android 14+: Developer options → **Disable child process restrictions**. On Android 12–13, from a PC: `adb shell "/system/bin/device_config put activity_manager max_phantom_processes 2147483647"` |
| Install stops when the screen turns off | Termux notification → **Acquire wakelock**, then run `install.sh` again |
| `Permission denied` on `/sdcard` | Run `termux-setup-storage` and allow. On Android 11+ check App info → Permissions → Files → Allow all |
| `ubx` / `seislive` shows nothing | Open the Termux:X11 app. If it is stuck: `pkill -f termux-x11`, then run `ubx` again |
| `_tkinter` / `TclError: no display` | You are in `geo`, not `ubx`. Use `import tplot`, or start with `ubx` |
| pip fails building a package | Check that `build-essential python3-dev` are installed (step 4.3). Re-run `install.sh`; finished steps are skipped |
| `pip check` complains about `gdal` and `openquake-engine` | Expected (see 4.4), harmless |
| Termux app installs fail with a signature error | All Termux apps must come from the same source (GitHub *or* F-Droid) |
| `pkg` mirror errors | `termux-change-repo` and choose another mirror |

---

Built and used on Android 17 (aarch64) with Ubuntu 24.04.5 under proot-distro and Python 3.12.3.
