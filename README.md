# BlueSky

BlueSky is an experimental fork of [FreeCAD](https://www.freecad.org), the open-source parametric 3D modeler. It adds the tools that people coming from SOLIDWORKS tend to miss: sheet metal, weldments, pipe and harness routing, mould tools, multibody parts, assembly checks and motion studies, a document vault, and references that hold up when the model changes.

Most of the code that differs from FreeCAD was written by AI agents working under human direction, and each change had to pass FreeCAD's test suites and a separate review before it was merged. That is an unusual way to build CAD software, so it needs people who know CAD well to say where it is wrong.

> [!IMPORTANT]
> This is an early test build. Use it on copies of your files, expect rough edges, and do not rely on it for production work. It is not an official FreeCAD release and is not affiliated with the FreeCAD project or with Dassault Systèmes.

## Status

| | |
|---|---|
| Stage | Early testing with a small group. No stable release yet |
| Based on | FreeCAD 27.1 development branch, with upstream changes up to 2026-12-16 merged in |
| Size of the fork | About 1,000 commits on top of FreeCAD, 111 new commands, 5 new workbenches |
| Tested on | macOS on Apple Silicon. Linux and Windows build recipes exist but have not been tried with this fork |
| Installers | None yet. You build it from source with four commands ([Install](docs/bluesky/INSTALL.md)) |
| Name in the app | Still "FreeCAD" in the window title, the About box and the settings folder. The rename has only reached the documents so far |
| Licence | LGPL-2.1-or-later, the same as FreeCAD |

## What is different from FreeCAD

The full list, with the menu name of every new command, is in [docs/bluesky/FEATURES.md](docs/bluesky/FEATURES.md). The short version:

| Area | What BlueSky adds |
|---|---|
| Model robustness | A sketch, dimension or constraint follows its face or edge when the model changes. When it cannot, it reports the break and no longer jumps silently to a different face |
| Sketcher | Diagnose an over-constrained sketch, fully define a sketch in one step, list the relations on any element, reusable sketch blocks with a library, and a much faster solver for very large sketches |
| Part Design | Split a body into several, send a piece to its own body, insert a part into a new linked file, configurations driven by a table, library features that can be saved and inserted on other parts, a sketch wrapped onto a cylinder, and dome, rib, indent, twisted sweep and boundary features |
| Assembly | Interference check, replace a component and keep its joints, assembly-level cuts and holes, configurations, skeleton geometry shared between parts, and dynamic analysis with forces, springs, dampers and contact |
| Sheet Metal (new workbench) | Base wall, bends, edge flange, hem, jog, corner relief, lofted bend, forming tools, convert a solid, unfold, and flat-pattern DXF export |
| Weldment (new workbench) | Structural members from EN, AISC and JIS profiles, mitre and butt joints, gussets, end caps, weld beads and a cut list |
| Routing (new workbench) | Pipe routes with fittings, a clash check and a pipe list, plus wire harnesses with a flat nailboard drawing |
| Surfaces and moulds | Curvature, draft, zebra and isophote analysis, Gordon, two-rail and blend surfaces, control-point editing, and mould tools: parting surface, shut-offs, core and cavity, side actions and a mould base |
| Drawings | Parts lists, hole and bend tables, revision blocks, sheet sets, and chain, baseline and ordinate dimension sets |
| PMI and STEP | Author 3D annotations (PMI) on a part, and exchange them through STEP AP242, which is now the default STEP schema |
| PDM (new workbench) | A vault with check-out and check-in, revisions, where-used and lifecycle states, and a save format made of text files that git can compare |
| Everywhere | A command palette (Ctrl+Shift+K) that searches every command, plainer error messages, and faster handling of large assemblies |
| Look | Two optional themes, Open Sky and Open Sky Dusk. The stock FreeCAD themes are unchanged and remain the default |
| For AI agents | A built-in MCP server, and a review panel where a person accepts or rejects what an agent changed, as one undo step |

Some things are built but not in this branch yet, among them automatic drawing layout and balloons, and a static stress study in one call. They are listed at the end of [FEATURES.md](docs/bluesky/FEATURES.md) so that nobody goes looking for them.

## Get it running

You need a Mac with Apple Silicon, git, about 8 GB of free disk and [pixi](https://pixi.sh), which downloads the compilers and libraries for you. The build takes about 20 minutes on a recent Mac.

```bash
git clone --branch fork/main --depth 1 https://github.com/mel-1989/FreeCAD.git bluesky
cd bluesky
pixi run configure-release
pixi run build-release
```

Then start it with its own settings folder, so that a FreeCAD you already have installed is left alone:

```bash
FREECAD_USER_HOME="$HOME/bluesky-profile" pixi run freecad-release
```

[docs/bluesky/INSTALL.md](docs/bluesky/INSTALL.md) has the details: what to install first, how long each step takes, how to update, how to remove it, and what to do when a step fails.

## Testing and feedback

If you were invited to test, start with [docs/bluesky/TESTING.md](docs/bluesky/TESTING.md). It has a ten-minute first run, a list of things worth trying in each area, and what to put in a report.

Report problems in the [Issues](https://github.com/mel-1989/FreeCAD/issues) of this repository, or by replying to whoever invited you. Please do not report BlueSky problems to the FreeCAD bug tracker, forum or Discord. The FreeCAD volunteers did not write this code and should not have to support it.

The most useful reports say what you did, what you expected from your experience with other CAD systems, and what happened instead, with the file attached.

## How it is built

The work follows a written plan that splits the gap between FreeCAD and commercial CAD into modules, each with its own acceptance checks. For each piece, an agent writes the change on its own branch, a second agent that did not write it tries to break it, and a merge gate then builds the result and runs the Python and C++ test suites, a set of stored geometry comparisons and, for user-interface work, screenshot comparisons. A branch that fails any of these is not merged. At the last full count the fork passed 6,533 Python tests and 2,580 C++ tests with no new failures against stock FreeCAD.

A change can pass every test and still be wrong in ways that only someone who uses CAD for a living would notice, which is why the fork is going to testers now.

The work is clean-room. Commercial CAD systems are used only as a yardstick for capability, described from public documentation and published standards. None of their code, file-format internals, interface text or icons is used.

## Relationship to FreeCAD

BlueSky is built on FreeCAD, and this repository keeps all of FreeCAD's history and credit. Changes from upstream FreeCAD are merged in regularly.

Nothing from this fork is being submitted to FreeCAD. The FreeCAD project's [AI policy](AI_POLICY.md) asks for contributions that a person fully understands and presents, and bulk agent-written changes do not meet that standard. If you want the stable, community-supported modeler, use [FreeCAD](https://www.freecad.org/downloads.php) itself. Its [wiki](https://wiki.freecad.org) and [forum](https://forum.freecad.org) remain the best place to learn the parts of BlueSky that are unchanged from FreeCAD, which is most of it.

## Licence and trademarks

BlueSky is free software under the [GNU Lesser General Public License, version 2.1 or later](LICENSE), like FreeCAD. New files carry the same licence.

The FreeCAD name and logo belong to the FreeCAD project. SOLIDWORKS is a registered trademark of Dassault Systèmes SolidWorks Corporation. Both names are used here only to describe what this software is based on and what it is compared with.
