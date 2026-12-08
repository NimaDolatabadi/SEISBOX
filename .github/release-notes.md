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
- SEISBOX is a separate app (`com.seisbox`) built on [Termux](https://github.com/termux/termux-app): it installs **next to** Termux and does not touch it.
- `pkg install` is switched off inside SEISBOX (Termux's repositories are built for Termux); everything SEISBOX needs is included, and `apt`/`pip` work inside `geo`.
- Full guide, including the Android 12+ "signal 9" fix: [INSTALL.md](https://github.com/NimaDolatabadi/SEISBOX/blob/main/INSTALL.md).
- App source code: the [`app` branch](https://github.com/NimaDolatabadi/SEISBOX/tree/app) of this repository (GPLv3, a Termux fork). The tools inside are on the `main` branch.
