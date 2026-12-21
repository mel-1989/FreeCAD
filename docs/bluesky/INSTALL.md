# Installing BlueSky

There is no installer yet. You build BlueSky from source, which sounds worse than it is: one tool downloads the compilers and every library, and four commands do the rest. Nothing is installed system-wide, and everything lives in one folder that you can delete afterwards.

These steps were last checked on 2026-12-20 on a Mac with Apple Silicon, starting from a fresh copy of this repository.

## What you need

| | |
|---|---|
| Computer | A Mac with Apple Silicon (M1 or later) and macOS 14 or later. See [Other platforms](#other-platforms) for Intel Macs, Linux and Windows |
| Disk | About 8 GB free. The toolchain takes 4 GB, the source 1 GB and the build 1 GB |
| Time | Half an hour to an hour on a recent Mac, most of it the build, which runs unattended. Older or smaller Macs take longer |
| Internet | Needed for steps 2 and 3, which download a few gigabytes |
| Apple's command line tools | Run `xcode-select --install` in Terminal if you have never installed them. The full Xcode app is not needed |
| git | Comes with Apple's command line tools |
| pixi 0.82.1 or later | The package manager that fetches the toolchain. Install it as shown below |

## 1. Install pixi

With [Homebrew](https://brew.sh):

```bash
brew install pixi
```

Or with pixi's own installer, after which you open a new Terminal window:

```bash
curl -fsSL https://pixi.sh/install.sh | sh
```

Check it:

```bash
pixi --version
```

## 2. Get the source

Choose a folder whose full path has no spaces in it. Some of the build tools fail on paths with spaces, so `~/src/bluesky` works and `~/My Projects/bluesky` does not.

```bash
mkdir -p ~/src
```

```bash
cd ~/src
```

```bash
git clone --branch fork/main --depth 1 https://github.com/mel-1989/FreeCAD.git bluesky
```

```bash
cd bluesky
```

`fork/main` is the branch that holds BlueSky. The repository's `main` branch is a copy of stock FreeCAD, so a clone without `--branch fork/main` gives you plain FreeCAD.

## 3. Configure

```bash
pixi run configure-release
```

The first run downloads the toolchain (compiler, Qt, OpenCASCADE, Python and about 400 packages in all) into a `.pixi` folder inside the source folder, fetches five small sub-projects, and prepares the build. Expect a few minutes, most of it download.

## 4. Build

```bash
pixi run build-release
```

This compiles about 9,000 files and takes 20 to 40 minutes on a 10-core M4, depending on what else the machine is doing, and longer on Macs with fewer cores. It uses every processor core, so the machine will be busy. You can stop it with Ctrl+C and run the same command again later: it carries on where it stopped.

## 5. Run

```bash
FREECAD_USER_HOME="$HOME/bluesky-profile" pixi run freecad-release
```

The first part of that line gives BlueSky its own folder for settings and recent files. Without it, BlueSky shares the settings of any FreeCAD you have installed, and each may change the other's preferences. Keep using the same line every time you start it.

The window title and the About box say FreeCAD 27.1 (development). That is expected for now. To confirm you are running BlueSky, press Ctrl+Shift+K: a command palette opens, which stock FreeCAD does not have. The workbench selector also lists Sheet Metal, Weldment, Routing and PDM.

To check the build without opening a window:

```bash
pixi run build/release/bin/FreeCADCmd --version
```

## Updating

From the source folder, fetch the newest version and switch to it:

```bash
git fetch --depth 1
```

```bash
git checkout -B fork/main origin/fork/main
```

Then rebuild:

```bash
pixi run build-release
```

Only the files that changed are rebuilt, so an update usually takes a few minutes. If the toolchain itself changed, pixi downloads the new packages first.

The quick start makes a shallow clone, which holds only the newest version of the source, and these two commands keep it that way. If you have edited a source file that the update also changes, the second command stops and names the file instead of overwriting it. A plain `git pull` works too, but on a shallow clone it downloads most of FreeCAD's history, about 2.7 GB.

## Removing it

Delete the source folder and the profile folder. Nothing else was installed.

```bash
rm -rf ~/src/bluesky ~/bluesky-profile
```

pixi keeps a download cache that other projects can share. To free that as well, run `pixi clean cache`. To remove pixi itself, see [pixi's documentation](https://pixi.sh/latest/installation/).

## When something goes wrong

| What you see | What to do |
|---|---|
| `pixi: command not found` | Open a new Terminal window after installing pixi, or install it with Homebrew |
| An error about the pixi version being too old | Update it: `brew upgrade pixi` or `pixi self-update` |
| Configure or build fails with odd "file not found" errors and the path has a space in it | Move the folder to a path without spaces, delete its `build` folder, and run configure again |
| The build is killed, or the Mac becomes unusable while it runs | Use fewer cores: `CMAKE_BUILD_PARALLEL_LEVEL=4 pixi run build-release` |
| The build fails after an update | Delete the `build` folder and run the configure and build steps again |
| BlueSky starts with your FreeCAD settings, or FreeCAD now behaves oddly | You started it without `FREECAD_USER_HOME`. Use the full line from step 5 |
| It crashes at startup after changing preferences | Start once with a fresh profile: use a different folder name in `FREECAD_USER_HOME` |

If none of this helps, open an [issue](https://github.com/mel-1989/FreeCAD/issues) with the last 50 lines of the terminal output and the output of `pixi info`.

## Other platforms

The build recipe comes from FreeCAD and covers Intel Macs, Linux (x86-64 and ARM) and Windows, with the same commands. BlueSky itself has only been built and tested on Apple Silicon Macs so far. The automated builds on other systems are not switched on yet, so on any other platform you would be the first to try. If you do, please say how it went, whether it worked or not.

On Windows, FreeCAD's build needs Microsoft's C++ build tools first. See the FreeCAD [Developers Handbook](https://freecad.github.io/DevelopersHandbook/gettingstarted/) for the prerequisites on each system.
