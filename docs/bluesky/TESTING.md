# Testing BlueSky

Thank you for agreeing to try this. BlueSky is a fork of FreeCAD with a large amount of new code written by AI agents. It passes its automated tests, but nobody with years of CAD practice has put it through real work yet, and that is what we are asking of you.

You do not need to test everything, or to be systematic. An hour spent doing something you know how to do in another CAD system, with notes on where BlueSky got in your way or gave a wrong result, is worth more than a full pass through a checklist.

## Before you start

- Build and start BlueSky as described in [INSTALL.md](INSTALL.md), with its own profile folder so that it leaves any FreeCAD you have installed alone.
- Work on copies. Do not open the only copy of a file you care about. A file saved by BlueSky may not open correctly in stock FreeCAD, because it can contain feature types that FreeCAD does not know.
- The app still calls itself FreeCAD in the window title and the About box. That is known.
- If you are new to FreeCAD: most of BlueSky is unchanged FreeCAD, and the [FreeCAD wiki](https://wiki.freecad.org/Getting_started) is the manual for those parts. The model tree, the Part Design workflow of sketches and features inside a body, and the workbench selector are the three things to learn first. The command palette (Ctrl+Shift+K) finds any command by name, which helps when you know what you want but not where FreeCAD keeps it.

## A ten-minute first run

This confirms that your build works and shows the central idea.

1. Start BlueSky. Press Ctrl+Shift+K, type `sketch`, and check that a list of commands appears. Press Escape.
2. Create a new document. Switch to the Part Design workbench, create a body, and sketch a rectangle of about 80 by 50 mm on the XY plane. Pad it 20 mm.
3. Sketch a circle on the top face and make a pocket through the part.
4. Add a fillet to one of the vertical edges.
5. Now go back and edit the first sketch: change the rectangle to 120 by 50 mm. The pocket and the fillet should stay where you put them.
6. Edit the first pad and change its length. Again, everything downstream should follow.
7. Save the file, close it, and open it again.

If any step fails, breaks a later feature, or moves something to the wrong face, that is already worth a report.

## What to try

Pick the areas you know. [FEATURES.md](FEATURES.md) lists every new command with a line on what it does.

### Changing a model after the fact

This is the area with the most work in it and the hardest to test automatically.

- Take a part with twenty or more features. Change dimensions in early sketches, insert a new feature early in the tree, delete one in the middle, reorder where FreeCAD allows it. Watch for a sketch, hole or fillet that jumps to a different face or edge without any warning. A feature that turns red and says its reference is lost is the intended behaviour when the face is really gone. A feature that moves without saying so is a serious bug.
- Do the same with a drawing attached: dimensions on a TechDraw page should follow the edges they measure, or turn red.
- Do the same in an assembly: joints should stay on the faces they were put on.
- Use undo and redo heavily while doing this.

### Sketcher

- Over-constrain a sketch on purpose, then run "Diagnose sketch". Does it name the right constraints, and do its suggested fixes work?
- Run "Fully define sketch" on a loosely drawn sketch. Are the proposed constraints the ones you would have added?
- Make a block with "Sketch blocks", place several copies, edit the definition.

### Part Design

- "Split body" on a part, keeping some pieces and sending others to new bodies.
- "Dome", "Rib", "Indent", "Twisted sweep" and "Boundary". Try them on geometry that is awkward: at the edge of a face, across a hole, on a curved neighbour.
- "Configurations..." on a part you would normally make in several sizes: build the table, switch between rows, import and export it as CSV.
- "Save as library feature..." on a group of features you reuse, such as a mounting boss with its holes, then "Insert library feature..." on a different part.
- "Wrap sketch on face..." to raise or engrave text or a logo on a cylinder.

### Sheet metal

- Build a bracket or an enclosure the way you normally would: base wall, edge flanges, a hem, a jog, corner reliefs. Unfold it. Is the flat pattern the right size? Compare the developed length with what you would calculate or what your usual CAD system gives for the same K-factor.
- Export the flat pattern to DXF and open it in whatever you use for laser or punch programming.
- "Convert solid to sheet metal" on an imported STEP part.

### Weldments

- A frame from a 3D or 2D sketch with "Structural member", mitred corners, a few butt joints, gussets and end caps, then a "Cut list". Are the lengths and end cuts right?

### Assemblies

- "Check interference" on an assembly where you know what overlaps.
- "Replace component" with a revised version of the same part. Do the joints survive? Does the preview tell the truth about which ones will not?
- "Configurations", "Assembly cut" and "Assembly hole".
- A simple mechanism with "Create dynamic analysis": a pendulum or a four-bar linkage with gravity, where you know roughly what should happen.

### Drawings

- A drawing of an assembly with "Insert parts list", a part drawing with "Insert hole table", dimension sets (chain, baseline, ordinate), a revision, and a sheet set over several pages. Export to PDF and DXF. Would this drawing pass a check at your company? What is missing?

### The look

- Apply Open Sky or Open Sky Dusk (Preferences, General, preference packs), restart, and work in it for a while. What is hard to read, hard to find or plainly broken?

### Routing, surfaces, moulds, PDM

- These are newer and thinner. If one of them is your field, please spend your time there: an expert's first impressions are what is needed.

### Data exchange

- Open STEP files from your own work. Export a part or assembly as STEP and open it in another CAD system. If that system reads PMI, add some with "Author PMI..." first and see what arrives.

## Reporting what you find

Use the [Issues](https://github.com/mel-1989/FreeCAD/issues/new/choose) of this repository and choose "BlueSky test report", or reply to whoever invited you. One problem per report is easiest to act on, but a rough list beats no report.

A good report has:

- What you did, as steps someone else can repeat.
- What you expected. "In SOLIDWORKS the flange would stop at the bend line" is useful. Describe it in your own words. Please do not paste screenshots or text from another vendor's documentation.
- What happened instead. A screenshot helps.
- The file, zipped, if it is one you can share. Issues are public, so do not attach anything confidential. A small part made just to show the problem is ideal.
- Version details: in BlueSky, Help > About FreeCAD > Copy to Clipboard, and paste the result.
- For a crash: what you were doing, and whether it happens again when you repeat it.

Reports about things other than bugs are just as useful:

- A workflow that takes ten clicks where you are used to two.
- A command whose name or panel you could not make sense of.
- A result that is technically valid but that no engineer would accept.
- Something you looked for and could not find.
- Something that worked well. It helps to know what not to touch.

## What not to do

- Do not report BlueSky problems to FreeCAD's bug tracker, forum or Discord. The FreeCAD volunteers did not write this code. If you find a problem that also exists in stock FreeCAD of the same version, say so in your BlueSky report, and it will be handled from here.
- Do not use it for real work yet.

## What is already known

- Only Apple Silicon Macs have been tested. Linux and Windows builds have not been tried.
- The app is not yet renamed: title, About box, icon and settings folder all say FreeCAD.
- A lost reference is reported but there is no tool yet that helps re-attach it.
- Formed sheet metal features cannot be unfolded, and sheet metal parts made of several bodies are not supported.
- STEP export with PMI has not been checked against any other CAD system.
- CAM jobs saved by BlueSky open in stable FreeCAD 1.1.3 without their toolpaths, because the development branch of FreeCAD now stores toolpaths in a form that 1.1.3 cannot read.
- The PDM server for several users has no hosted instance, so only the single-user vault can be tried.
- Several finished pieces of work are not in this branch yet. They are listed at the end of [FEATURES.md](FEATURES.md).
