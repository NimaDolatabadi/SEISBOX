# Installing SEISBOX

There are two ways to install SEISBOX. Both end with the same tools (`Events`, `quakemt`, `mtreport`,
`seislive`, `geo` with Python 3.12, ObsPy, Pyrocko, PyGMT/GMT, OpenQuake, MSNoise, ...).

| | **A. SEISBOX app** (easiest) | **B. Inside Termux** |
|---|---|---|
| You install | one APK | Termux, then a script |
| Steps | install, open, wait | about 5 commands |
| Next to Termux? | yes, it is a separate app (`com.seisbox`) | it *is* your Termux |
| Time | 10-30 min (downloads a ready-made image) | 10-30 min with `SEISBOX_PREBUILT=1`, up to 1 h without |
| Extra Termux packages (`pkg install`) | no (everything SEISBOX needs is built in; `apt`/`pip` work inside `geo`) | yes |

Requirements for both: 64-bit ARM Android phone (almost all since 2017), Android 7 or newer,
about **6 GB free** internal storage, internet during setup.

---

## A. SEISBOX app

1. On the phone, download **SEISBOX.apk** from
   <https://github.com/NimaDolatabadi/SEISBOX/releases/latest>
   (direct link: <https://github.com/NimaDolatabadi/SEISBOX/releases/latest/download/SEISBOX.apk>).
2. Open the downloaded file and tap **Install**. The first time, Android asks to allow installs
   from your browser or file manager: allow it.
3. Open **SEISBOX**. The first start sets everything up by itself:
   - unpacks the base system, downloads the SEISBOX tools and the ready-made Ubuntu image (~765 MB);
   - asks for **storage access** (tap Allow), so projects are saved in `/sdcard/termux/projects`;
   - offers **Termux:X11** (plot windows) and **SEISBOX:API** (notifications): tap Install for each,
     or press Enter to skip.

   Keep the app open. If the network drops, close and reopen the app: it continues where it stopped.
4. When it says *SEISBOX is ready*, type `welcome` to see the commands.

To remove it: uninstall the SEISBOX app (and SEISBOX:API). Your projects in `/sdcard/termux/projects` stay.

## B. Inside Termux

1. Install **Termux** from [F-Droid](https://f-droid.org/packages/com.termux/) or
   [GitHub](https://github.com/termux/termux-app/releases) (not from Google Play: that version is outdated).
   For plot windows also install [Termux:X11](https://github.com/termux/termux-x11/releases/tag/nightly),
   for notifications [Termux:API](https://f-droid.org/packages/com.termux.api/).
2. Open Termux and run:
   ```bash
   pkg install -y git
   git clone https://github.com/NimaDolatabadi/SEISBOX ~/SEISBOX
   SEISBOX_PREBUILT=1 bash ~/SEISBOX/install.sh
   ```
   `SEISBOX_PREBUILT=1` downloads the ready-made Ubuntu image. Leave it out to build the Python
   environment on the phone instead (slower, same result).
3. Close Termux completely, open it again, type `welcome`.

Update later with `git -C ~/SEISBOX pull` and run `install.sh` again (it skips what is done).

---

## Android 12 and newer: processes getting killed

Android 12+ may stop long jobs (`[Process completed (signal 9)]`). If that happens during long
inversions or OpenQuake runs, turn off the "phantom process" limit once from a computer with
[adb](https://developer.android.com/tools/adb) (USB debugging on):

```bash
# Android 12L, 13 and newer
adb shell "settings put global settings_enable_monitor_phantom_procs false"
# Android 12 (not 12L)
adb shell "device_config set_sync_disabled_for_tests persistent; device_config put activity_manager max_phantom_processes 2147483647"
```

On Android 14+ the same switch is also under Developer options → *Disable child process restrictions*.

## What gets installed where

| Part | Location |
|---|---|
| App base system (A) | `/data/data/com.seisbox/files/usr` |
| Termux packages (B) | `/data/data/com.termux/files/usr` |
| Ubuntu 24.04 + Python `geo` env | `$PREFIX/var/lib/proot-distro/containers/ubuntu` (`/root/geo` inside) |
| SEISBOX repo | `~/SEISBOX` |
| Your projects and results | `/sdcard/termux/projects` (shared by A and B) |

Built by GitHub Actions: the Ubuntu image by the `rootfs` workflow of this repository
(release [`rootfs`](https://github.com/NimaDolatabadi/SEISBOX/releases/tag/rootfs)), the app by
the [`app` branch](https://github.com/NimaDolatabadi/SEISBOX/tree/app).
