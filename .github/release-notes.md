**SEISBOX for Android (64-bit ARM)**: a Python seismology workstation in one app.

### Install
1. Download **SEISBOX.apk** below and open it. Android asks to allow installs from your browser or file manager the first time; allow it.
2. Open SEISBOX. On first start it downloads and installs everything by itself: about 1 GB, 10-30 minutes on a good connection. Keep the app open.
3. During setup Android asks you to:
   - allow storage access, so your projects go to `/sdcard/termux/projects`;
   - install **Termux:X11** (plot windows) and **SEISBOX:API** (notifications). Tap Install for each, or skip them.
4. When it says *SEISBOX is ready*, type `welcome` to see the commands.

Needs Android 7+ on a 64-bit ARM phone (almost every phone since 2017) and about 6 GB free space.

**SEISBOX-API.apk** is only needed if you skipped it during setup.

### Notes
- SEISBOX is built on [Termux](https://github.com/termux/termux-app) and uses the same package name, so it **cannot be installed next to the Termux app**. Uninstall Termux first if you have it.
- Source code: this repository (GPLv3, a Termux fork). The tools inside are developed in [NimaDolatabadi/SEISBOX](https://github.com/NimaDolatabadi/SEISBOX).
