# What BlueSky adds to FreeCAD

This list covers what is in the `fork/main` branch as of 2026-12-20 and is not in stock FreeCAD. Command names are written as they appear in the menus. If you cannot find one, press Ctrl+Shift+K and type part of its name: the command palette searches every workbench.

Everything not listed here works as it does in FreeCAD 27.1 development builds, and the [FreeCAD wiki](https://wiki.freecad.org) describes it.

## Everywhere

| Feature | Where | Notes |
|---|---|---|
| Command palette | Ctrl+Shift+K, or "Command palette..." | Searches all commands in all workbenches and runs the one you pick |
| Plainer error messages | Report view, tree tooltips, status bar | The most common recompute failures are explained in one sentence. Errors outside that catalogue still show FreeCAD's original text |
| Large assemblies | No command | Faster tree, lower memory use. Two further speed-ups, hiding very small parts at far zoom and shared drawing of repeated parts, exist as preferences and are off by default |

## The Open Sky look

BlueSky ships two optional themes, Open Sky and its darker variant, Open Sky Dusk. They are preference packs: open Preferences, go to General, find them in the list of preference packs and press Apply, then restart, because some icons only change after a restart. To go back, apply FreeCAD Light or FreeCAD Dark in the same place.

Known limits: the look is a first version. Some Part Design and Sketcher tools still show the old icons, and a toolbar row can look squeezed after switching back to FreeCAD Light until the next restart.

## References that survive edits

In stock FreeCAD, a sketch attached to a face, a dimension on an edge or a joint between two parts can end up on the wrong face or edge after an earlier feature changes. This is known as the topological naming problem.

In BlueSky a reference follows its face or edge through more kinds of edit: a feature inserted earlier in the tree, a fillet that trims an edge, undo and redo. When a reference cannot be followed with confidence, the object is marked as broken and says so, where stock FreeCAD may move it to a similar-looking face.

This applies in Part Design, TechDraw dimensions, Measure, Surface, Assembly joints, FEM constraints and CAM. There is no command for it. The way to test it is to change early features in a model with many dependent features and watch what happens downstream.

Known limit: a broken reference is reported but there is no panel yet that helps you re-attach it.

Several crashes in stock FreeCAD were fixed along the way, among them a group or link that contains itself, closing a document that another document's expression reads, and deleting an object that an expression points to. Undo and redo also no longer lose a property that one step replaced with another of the same name, a fault that stock FreeCAD has too.

## Sketcher

| Command | What it does |
|---|---|
| Diagnose sketch | For an over-constrained or conflicting sketch, shows the smallest sets of constraints that conflict and suggests which to remove |
| Fully define sketch | Proposes sets of constraints that remove the remaining free movement, each tried on a copy first. You pick one and it is applied as a single undo step |
| Sketch relations | Lists every constraint on the selected element, and can highlight or filter them |
| Sketch blocks | Defines a block from selected geometry. Each copy moves as one rigid piece, editing the definition changes every copy, and blocks can be saved to a library folder and loaded into other sketches |

The solver is also much faster on very large sketches. A sketch with 5,000 constraints that takes most of a minute to re-solve in stock FreeCAD re-solves in a fraction of a second.

## Part Design

| Command | What it does |
|---|---|
| Split body | Cuts a body with origin planes, datum planes or shape binder faces, lists the pieces with their volumes, and lets you choose which to keep and which become bodies of their own |
| Piece to body | Sends one piece of a split to its own body |
| Bodies folder | Collects the bodies of a multibody part in one folder in the tree |
| Insert into new part | Saves a body as a new part file that stays linked to the source |
| Dome | A spherical or elliptical dome on a circular flat face, or a dent when reversed |
| Rib | Thickens one straight sketch line into a wall that grows until it meets the body |
| Indent | Presses another body into this one, with a clearance |
| Twisted sweep, Twisted sweep cut | A closed sketch swept along a line or arc while it turns and scales, as added or removed material |
| Boundary, Boundary cut | A solid bounded by closed sketches and guide curves, as added or removed material |
| Wrap sketch on face... | Lays the closed regions of a sketch on a cylindrical face and raises them, engraves them or imprints them as lines |
| Configurations... | Drives the dimensions and suppressed features of a body from a table of named configurations, which can be switched, edited, and imported or exported as CSV |
| Save as library feature... | Writes the selected features, with the sketches and datum objects they need, to a library file |
| Insert library feature... | Inserts the features of a library file into a body, where you choose the faces they attach to and their sizes |

## Assembly

| Command | What it does |
|---|---|
| Check interference | Finds overlapping parts, lists them in a report panel and highlights the overlap in 3D |
| Replace component | Swaps one part for another and shows, before anything changes, which joint references carry over, which are ambiguous and which cannot be matched |
| Repair joint reference | Re-attaches a joint whose reference was lost |
| Assembly cut, Assembly hole, Edit assembly cut or hole | Cuts and holes made at assembly level, through several parts, without changing the part files |
| Configurations | Named variants of an assembly: sets of suppressed parts, alternative parts and joint values |
| Publish skeleton geometry, Subscribe to skeleton item | Top-down design: a skeleton part publishes faces, edges, sketches or datums under a name, and other parts subscribe to them and follow when the skeleton changes |
| Create dynamic analysis, Edit dynamic analysis | A motion study of the assembly over time, with playback and plots |
| Add gravity, Add force, Add torque, Add spring, Add damper, Add contact | Loads and elements for a dynamic analysis |

## Sheet Metal workbench

New in BlueSky as a built-in workbench. Its base is the LGPL part of the community SheetMetal add-on. Edge flange, hem and the tools below it in this table were written for BlueSky.

| Command | What it does |
|---|---|
| Make Base Wall | Starts a sheet metal part from a sketch |
| Make Bend, Fold a Wall, Extend Face, Extend by Sketch, Make Relief | Basic walls, bends and reliefs |
| Edge flange | Adds a bend and a straight wall to one or more straight end edges |
| Hem | Folds the sheet back on itself along an edge, closed or open |
| Jog | Offsets the sheet beyond a sketched line, with two opposite bends |
| Corner relief | A round, square or obround relief cut where two bends meet |
| Lightening cutout | Cuts a closed profile through the sheet, alone or as a pattern |
| Lofted bend | A faceted sheet metal transition between two open profiles on parallel planes |
| Make Forming in Wall | Presses a forming tool shape into a flat face |
| Convert solid to sheet metal | Turns a solid into a sheet metal part: you pick the fixed face, the edges that become bends and the faces left open |
| Unfold, Unfold Update, Unattended Unfold | The flat pattern, using a K-factor or a bend table |
| Export flat pattern to DXF | The flat pattern of an Unfold, with its bend lines, as a DXF file |

Known limits: a part with formed features will not unfold, and says so. Sheet metal parts made of several bodies are not supported yet.

## Weldment workbench

New in BlueSky.

| Command | What it does |
|---|---|
| Structural member | Sweeps a standard profile along selected straight edges or a sketch. The tables hold 12 profile families from EN, AISC and JIS |
| Mitre joint; Butt joint, A trimmed; Butt joint, B trimmed | End treatment where two members meet |
| Trim to face | Extends or trims the nearer end of a member to a flat face |
| Gusset, End cap | A triangular or chamfered corner plate between two members, and a cap plate on or in the end of a member |
| Weld bead | A fillet weld bead along the edges where two bodies meet |
| Cut list | Lists the selected members, plates and welds in groups, and exports the list as CSV |

## Routing workbench

New in BlueSky.

| Command | What it does |
|---|---|
| Pipe route | A bent pipe or tube along a sketch, a Draft wire or picked points |
| Fitted run | Straight pipes with welded elbows along a sketch, a Draft wire or picked points |
| Pipe fitting | An elbow, tee, reducer or flange, free or docked at a port of a pipe or fitting |
| Clash check | Finds pipes and fittings that overlap, touch or come too close |
| Pipe list | Pipes and fittings with cut lengths and masses, saved as CSV |
| Wire harness | A wire harness built from selected sketches or Draft wires |
| Nailboard drawing, Export nailboard | The harness laid flat at full size on a drawing sheet with lengths, node names and a wire list, saved as SVG, PDF or DXF |

## Surface workbench: analysis, surfacing and moulds

| Command | What it does |
|---|---|
| Curvature analysis, Draft analysis, Zebra stripes, Isophote lines, Curvature combs, Clear analysis | Surface quality display on the model |
| Gordon surface | A surface through a network of crossing curves |
| Two-rail sweep | A profile swept along two guide curves |
| Blend surface | Bridges the gap between an edge of one face and an edge of another with position, tangent or curvature continuity |
| Edit control points | Moves the control points of a face by numbers or by dragging, keeps the continuity of chosen sides, and updates curvature, zebra or isophote display as you go |
| Match surface | Moves one side of a B-spline face onto an edge of another face with position, tangent or curvature continuity, with a live preview |
| Mould analysis | Colours faces by draft angle and undercut for a pull direction, and draws the parting line |
| Parting surface, Shut-off surfaces | The surfaces needed to split a mould, including patches over holes and windows |
| Core and cavity | Splits a tooling block into core and cavity around the part |
| Side actions | Finds the undercut faces of a part and sweeps each one along the direction its slide moves out |
| Mould base | Plates, guide pillars and bushes, return pins and ejector pins around the selected core and cavity |

## TechDraw

| Command | What it does |
|---|---|
| Insert parts list | The parts of the selected assembly as a table that follows the assembly |
| Insert hole table, Insert bend table | A table of the holes in a view, with position and size, and a table of sheet metal bends |
| Add revision | A new revision row. The page's revision table and the title block's revision fields follow it |
| Make sheet set, Add sheet to set | Groups pages so that sheet numbers and shared title block fields follow the set |
| Chain dimension set, Baseline dimension set, Ordinate dimension set, Edit dimension set | Dimension sets created and edited as one object |

Also changed: 3D annotations (PMI) are projected onto drawing views, moving a view on a page with thousands of faces is much faster because hidden-line results are cached, exported SVG files keep their fonts, and DXF export of a page writes layers and true dimensions.

## PMI and data exchange (Part workbench)

| Command or setting | What it does |
|---|---|
| Author PMI... | Adds a dimension, datum or geometric tolerance to the faces you pick and checks it against the rules of the standards |
| Save PMI view, Activate PMI view | Named views that store the camera and the annotations shown |
| STEP import and export | AP242 is the default schema. Part numbers, attributes, layers, validation properties and PMI are written and read. Import warns when validation properties disagree with the geometry it built |

Known limit: BlueSky's STEP files have been read back by BlueSky and checked against the standard, but have not been tried in other CAD systems. Reports from people who can open them in SOLIDWORKS, NX, Creo, Inventor or Fusion are especially welcome.

## PDM workbench

New in BlueSky.

| Command | What it does |
|---|---|
| Connect to vault | Chooses the vault, which is a git repository of documents, and your working copy |
| Check out, Check in | Locks a document for editing and returns it as a new revision |
| Revisions | The revision history of a document |
| Where used | Which assemblies and drawings use a part |
| Lifecycle | Shows the lifecycle transitions allowed for the document, such as releasing it, and applies one |
| Vault documents | Lists the documents in the vault, to open one or check it out |

Behind the vault is a save format that stores a document as a folder of text files, so that git can show what changed between two revisions. From the Python console: `doc.saveAsFolder(path)` and `App.openDocument(path)`.

A multi-user server (locks, roles, change orders with two-person approval, a read-only web page) exists in the source tree. It has only been run on a single machine and there is no hosted instance, so it is not part of this test round.

## For AI agents

| Feature | What it does |
|---|---|
| MCP server | Lets an AI agent read the model, make changes, run checks and render a picture through the Model Context Protocol |
| Agent turns | Everything an agent does in one turn is a single undo step |
| Review pending agent changes | Reopens the review panel for the newest agent turn that has no decision yet. It shows what the turn added and removed, in green and red, and a person accepts or rejects it |
| Wall thickness check | `shape.minWallThickness()` from Python, with a per-face map |

## Built but not in this branch yet

These exist on side branches and are waiting for a final check. They are not in `fork/main`, so you will not find them in your build.

- The rest of the Open Sky look: a properties card beside the picked face, named dock groups, and softer lighting on the part.
- Automatic layout of annotations on drawings, and balloons tied to the parts list.
- A static stress study in one call, with a clear verdict on whether the result can be trusted.
- 3MF export with colours and units, and a fix for one family of swept shapes in STEP.
- Dragging in very large sketches, 3D sketches, and recomputing a model on several processor cores.

Not started: readers for the JT and Parasolid formats, 5-axis CAM, and a new rendering engine.
