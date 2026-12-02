# SPDX-License-Identifier: LGPL-2.1-or-later
"""The path the Routing commands build along, read from the selection (cad-fork G17 slice 5c-2a). No PySide here: the
commands ask ``source_is_active`` on every selection change, and the panels (``RoutingPanels``) are imported only when one
opens.

Exactly one sketch or Draft wire (the whole object or any of its sub-elements) is the source. Otherwise two or more vertex
picks are: global points in pick order (``Gui.Selection.getCompleteSelection`` keeps the order across objects), in the shared
container of the picked objects or the document root.
"""

import FreeCAD as App
import FreeCADGui as Gui

import RouteSource
from Harness import is_harness
from Nailboard import is_nailboard
from Route import is_fitting, is_route
from RouteSpec import RoutingError


class Source:
    """The path a panel builds along: ``points`` (global, None when the path was refused with ``error``), the container
    that will hold the features (None for the document root), the document and a ``label`` for the Source line.
    ``refs`` names what it was read from (object and document names, never wrappers) so ``reread`` can read it again."""

    def __init__(self, label, points, container, doc, error="", refs=None):
        self.refs = refs
        self.label = label
        self.points = points
        self.container = container
        self.doc = doc
        self.error = error


def _key(obj):
    return (obj.Document.Name, obj.Name)


def _picks():
    """One ``(top, subname, leaf, element)`` per pick of the whole selection, in global pick order."""
    out = []
    try:
        selection = Gui.Selection.getCompleteSelection(0)
    except Exception:
        return out
    for sel in selection:
        top = sel.Object
        for name in list(sel.SubElementNames) or [""]:
            cut = name.rfind(".") + 1
            prefix, element = name[:cut], name[cut:]
            leaf = top.getSubObject(prefix, 1) if prefix else top
            if leaf is not None and hasattr(leaf, "Document"):
                out.append((top, name, leaf, element))
    return out


def _is_vertex(element):
    return element.startswith("Vertex") and element[6:].isdigit()


def _vertex_point(top, name):
    import Part

    try:
        return App.Vector(Part.getShape(top, name, needSubElement=True, transform=True).Point)
    except Exception:
        return None


class SourceDeleted(RoutingError):
    """The objects a source was read from are gone."""

    def __init__(self):
        super().__init__("the source was deleted")


def _source_from(picks):
    leaves = {}
    for _top, _name, leaf, _el in picks:
        leaves.setdefault(_key(leaf), leaf)
    if len(leaves) == 1:
        obj = next(iter(leaves.values()))
        if RouteSource.is_path_object(obj):
            refs = ("object", obj.Document.Name, obj.Name)
            container = RouteSource.target_container(obj)
            try:
                return Source(obj.Label, RouteSource.path_from_object(obj), container, obj.Document, refs=refs)
            except RoutingError as e:
                return Source(obj.Label, None, container, obj.Document, str(e), refs=refs)
    points, objects, refs = [], [], []
    for top, name, leaf, element in picks:
        if _is_vertex(element):
            p = _vertex_point(top, name)
            if p is not None:
                points.append(p)
                objects.append(leaf)
                refs.append((top.Document.Name, top.Name, name, leaf.Document.Name, leaf.Name))
    if len(points) < 2:
        return None
    containers = {}
    for obj in objects:
        c = RouteSource.target_container(obj)
        containers[None if c is None else _key(c)] = c
    container = next(iter(containers.values())) if len(containers) == 1 else None
    return Source("%d picked points" % len(points), points, container, objects[0].Document, refs=("points", refs))


def resolve_source():
    """The ``Source`` of the current selection, or None when nothing usable is selected.

    Exactly one sketch or Draft wire (the whole object or any of its sub-elements): that object. Otherwise two or more
    vertex picks: the picks, global points in pick order, in the shared container of the picked objects or the root."""
    return _source_from(_picks())


def _object(doc_name, name):
    doc = App.getDocument(doc_name) if doc_name in App.listDocuments() else None
    obj = None if doc is None else doc.getObject(name)
    if obj is None:
        raise SourceDeleted()
    return obj


def reread(source):
    """The source read again from the objects it names: the path follows edits, and ``SourceDeleted`` says an object is
    gone. A source made without ``refs`` is returned as it is."""
    if source is None or source.refs is None:
        return source
    kind, *rest = source.refs
    if kind == "object":
        obj = _object(*rest)
        picks = [(obj, "", obj, "")]
    else:
        picks = []
        for top_doc, top_name, sub, leaf_doc, leaf_name in rest[0]:
            top, leaf = _object(top_doc, top_name), _object(leaf_doc, leaf_name)
            picks.append((top, sub, leaf, sub[sub.rfind(".") + 1:]))
    fresh = _source_from(picks)
    if fresh is None:
        raise SourceDeleted()
    return fresh


def source_is_active():
    """True when the selection holds a sketch or Draft wire, or two or more vertex picks."""
    try:
        return resolve_source() is not None
    except Exception:
        return False


def is_pipe_feature(obj):
    """True for a Route or Fitting feature of this module."""
    return is_route(obj) or is_fitting(obj)


def document_features(doc):
    """The Route and Fitting features of ``doc`` in ``doc.Objects`` order."""
    return [o for o in doc.Objects if is_pipe_feature(o)]


def active_features():
    """The Route and Fitting features of the active document (empty without one)."""
    gdoc = Gui.ActiveDocument
    return [] if gdoc is None else document_features(gdoc.Document)


def selected_features():
    """The Route and Fitting features among the selected objects, in pick order, one entry per object."""
    out, seen = [], set()
    for _top, _name, leaf, _el in _picks():
        if is_pipe_feature(leaf) and _key(leaf) not in seen:
            seen.add(_key(leaf))
            out.append(leaf)
    return out


def resolve_target():
    """The one Route or Fitting feature the selection is (the whole object or any of its sub-elements), else None."""
    leaves = {}
    for _top, _name, leaf, _el in _picks():
        leaves.setdefault(_key(leaf), leaf)
    if len(leaves) != 1:
        return None
    obj = next(iter(leaves.values()))
    return obj if is_pipe_feature(obj) else None


def resolve_harness():
    """The one harness feature the selection is (the whole object or any of its sub-elements), else None."""
    leaves = {}
    for _top, _name, leaf, _el in _picks():
        leaves.setdefault(_key(leaf), leaf)
    if len(leaves) != 1:
        return None
    obj = next(iter(leaves.values()))
    return obj if is_harness(obj) else None


def selected_paths():
    """The sketches and Draft wires the selection is, one entry per object in pick order; empty when nothing is selected or
    any selected object is not a sketch or Draft wire (a sketch that is invalid still counts)."""
    leaves = {}
    for _top, _name, leaf, _el in _picks():
        leaves.setdefault(_key(leaf), leaf)
    objs = list(leaves.values())
    return objs if objs and all(RouteSource.is_path_object(o) for o in objs) else []


def harness_command_active():
    """True when ``Routing_Harness`` applies: one or more sketches or Draft wires, or exactly one harness feature."""
    try:
        return bool(selected_paths()) or resolve_harness() is not None
    except Exception:
        return False


def document_nailboards(doc):
    """The nailboard features of ``doc`` in ``doc.Objects`` order."""
    return [o for o in doc.Objects if is_nailboard(o)]


def active_nailboards():
    """The nailboard features of the active document (empty without one)."""
    gdoc = Gui.ActiveDocument
    return [] if gdoc is None else document_nailboards(gdoc.Document)


def nailboard_pages(doc, flat):
    """``(drawing page, wire-list page)`` of a nailboard feature, each None when it is gone.

    The drawing page is the page whose views include a view part with the feature in its ``Source``; the wire-list page is the
    page whose views include a spreadsheet view of the sheet named ``<feature name>WireList``."""
    drawing = wirelist = None
    for page in (o for o in doc.Objects if o.isDerivedFrom("TechDraw::DrawPage")):
        for view in page.Views:
            if view.isDerivedFrom("TechDraw::DrawViewPart") and any(s == flat for s in view.Source):
                drawing = drawing or page
            if view.isDerivedFrom("TechDraw::DrawViewSpreadsheet") and getattr(view.Source, "Name", None) == flat.Name + "WireList":
                wirelist = wirelist or page
    return drawing, wirelist


def nailboard_of(doc, obj):
    """The nailboard feature ``obj`` belongs to: itself, its harness-side sheet, its pages and everything on them; else None."""
    for flat in document_nailboards(doc):
        if obj == flat or obj.Name == flat.Name + "WireList":
            return flat
        for page in nailboard_pages(doc, flat):
            if page is not None and (obj == page or obj == page.Template or obj in page.Views):
                return flat
    return None


def selection_snapshot():
    """The whole selection as ``(document name, object name, subname)`` tuples, to be put back with ``restore_selection``."""
    out = []
    try:
        selection = Gui.Selection.getCompleteSelection(0)
    except Exception:
        return out
    for sel in selection:
        for name in list(sel.SubElementNames) or [""]:
            out.append((sel.Object.Document.Name, sel.Object.Name, name))
    return out


def restore_selection(snapshot):
    Gui.Selection.clearSelection()
    for doc_name, name, sub in snapshot:
        try:
            Gui.Selection.addSelection(doc_name, name, sub)
        except Exception:
            pass
