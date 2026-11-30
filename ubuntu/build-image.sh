#!/bin/bash
# Builds the ready-made SEISBOX Ubuntu image. Runs inside a fresh ubuntu:24.04 (aarch64)
# container with the repo at /opt/seisbox (see .github/workflows/rootfs.yml).
set -euo pipefail
bash /opt/seisbox/ubuntu/setup.sh
# setup.sh only prints FAIL for a broken import; here it stops the build
/root/geo/bin/python - <<'PY'
import importlib
mods = ["numpy", "scipy", "pandas", "matplotlib", "obspy", "pyrocko", "hvsrpy",
        "pygmt", "geopandas", "msnoise", "shapely", "pyproj", "trimesh", "numba",
        "openquake.engine", "osgeo.gdal", "tkinter", "tplot"]
for m in mods:
    importlib.import_module(m)
print("image self-test passed")
PY
apt-get clean
rm -rf /var/lib/apt/lists/* /root/.cache /tmp/* /var/tmp/* /var/log/*.log /var/log/apt/*
