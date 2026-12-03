# SPDX-License-Identifier: LGPL-2.1-or-later
"""Multibody split for PartDesign (cad-fork G15 slice 1).

``split_shape`` cuts every solid of a shape with a set of tool shapes and returns the pieces in a
fixed order. ``makeSplit`` adds a ``Split`` feature (a ``PartDesign::FeaturePython``) to a body: its
tools are links, ``Keep`` lists the 1-based pieces that stay in the body. ``pieceToBody`` sends one
piece, kept or not, to a new body through a ``SplitPiece`` (a ``Part::FeaturePython``) that becomes
the new body's ``BaseFeature``.

Order rule: pieces are sorted by centroid, lexicographically on (x, y, z), each coordinate rounded
to 1e-6 mm, in the coordinates of the shape as given (for a feature, the body's own coordinates, so
a placed body gives the same pieces as the same body at the origin); a tie goes to the larger volume.

Slice 2 adds a ``Container`` (an ``App::Part``) to ``SplitPiece``: the piece is then computed in that
container's frame at every recompute, so a piece body placed in the same ``App::Part`` is drawn where it
was cut after the part or the source body moves. ``LinkedSolid`` and ``insertIntoNewPart`` send a body to a
new part file through an ``App::PropertyXLink``.

A split that divides nothing, a ``Keep`` index outside 1..PieceCount and a ``SplitPiece.Index``
that no longer exists are errors, never silently repaired.

Public sources (no software read): cutting a solid with surfaces into several solids is described
in the public documentation of multibody parts in common CAD packages; the geometry is OCCT's
general fuse through ``BOPTools.SplitAPI`` (OCCT BOPAlgo documentation, FreeCAD Part API); the
feature plumbing follows the FreeCAD Python feature API.
"""

import os

import FreeCAD
import Part

from BOPTools import SplitAPI

V = FreeCAD.Vector

ROUND_DIGITS = 6
MSG_NOTHING = "the tools do not divide the solid: the cut gives %d solid(s) from %d, nothing was split"


# ----------------------------------------------------------------------------------------------
# Geometry
# ----------------------------------------------------------------------------------------------


def _order_key(solid):
    c = solid.CenterOfMass
    return (
        round(c.x, ROUND_DIGITS) + 0.0,
        round(c.y, ROUND_DIGITS) + 0.0,
        round(c.z, ROUND_DIGITS) + 0.0,
        -solid.Volume,
    )


def _ordered(solids):
    return sorted(solids, key=_order_key)


def _bake(shape, placement=None):
    """A copy of ``shape`` with ``placement`` (default: its own) built into the geometry.

    The copy has an identity Placement, so it survives a ``fp.Shape = ...`` assignment on a
    FeaturePython (which drops a non-identity Shape.Placement) and gives the same global geometry.
    """
    pl = placement if placement is not None else shape.Placement
    out = shape.copy()
    out.Placement = FreeCAD.Placement()
    if not pl.isIdentity():
        out = out.transformShape(pl.toMatrix(), True)
    return out


def _tool_faces(shape):
    """The tool geometry of one shape: the faces of solids and compsolids, the shape itself otherwise."""
    if shape.Solids:
        return list(shape.Faces)
    return [shape]


def split_shape(shape, tools):
    """Cut every solid of ``shape`` with every shape in ``tools``; return the solids in the order rule.

    Raises ValueError for a shape with no solid, an empty tool list, or a cut that divides nothing.
    Neither argument is modified.
    """
    if shape is None or shape.isNull() or not shape.Solids:
        raise ValueError("the shape has no solid to split")
    tools = list(tools or [])
    if not tools:
        raise ValueError("no tools: a split needs at least one tool shape")
    solids = [s.copy() for s in shape.Solids]
    tool_shapes = []
    for t in tools:
        if t is None or t.isNull():
            raise ValueError("a tool shape is empty")
        tool_shapes.extend(f.copy() for f in _tool_faces(t))
    if not tool_shapes:
        raise ValueError("the tools have no faces to cut with")
    base = Part.makeCompound(solids)
    result = SplitAPI.slice(base, tool_shapes, "Split")
    pieces = [s.copy() for s in result.Solids]
    if len(pieces) <= len(solids):
        raise ValueError(MSG_NOTHING % (len(pieces), len(solids)))
    return _ordered(pieces)


# ----------------------------------------------------------------------------------------------
# Tool links
# ----------------------------------------------------------------------------------------------


def _is_plane_object(obj):
    return obj.isDerivedFrom("App::Plane") or obj.isDerivedFrom("PartDesign::Plane")


def _body_of(fp):
    body = fp.getParentGeoFeatureGroup() if hasattr(fp, "getParentGeoFeatureGroup") else None
    return body if body is not None and body.isDerivedFrom("PartDesign::Body") else None


def _to_local(obj, body):
    """Placement taking ``obj``'s own coordinates into the body's coordinates.

    Objects inside the body (features, binders, datum and origin planes) already live in the body's
    coordinates, so that is the identity; an object anywhere else is taken through the global frame.
    """
    if body is None or obj.getParentGeoFeatureGroup() == body:
        return FreeCAD.Placement()
    return body.getGlobalPlacement().inverse().multiply(obj.getGlobalPlacement().multiply(obj.Placement.inverse()))


def _infinite_plane(obj, to_local, bbox):
    """A large planar face standing for the plane of an origin plane or a datum plane object.

    The face is sized from the bounding box so it reaches past the whole solid.
    """
    local = to_local.multiply(obj.Placement)
    centre = V((bbox.XMin + bbox.XMax) / 2, (bbox.YMin + bbox.YMax) / 2, (bbox.ZMin + bbox.ZMax) / 2)
    q = local.inverse().multVec(centre)
    size = 4.0 * bbox.DiagonalLength + 10.0
    face = Part.makePlane(size, size, V(q.x - size / 2, q.y - size / 2, 0), V(0, 0, 1))
    face.Placement = local.multiply(face.Placement)
    return face


def _link_entries(tools):
    """Normalise a tool list to [(object, [sub names])]; accepts objects, (obj, sub) and (obj, [subs])."""
    entries = []
    for item in tools:
        if isinstance(item, (tuple, list)):
            obj = item[0]
            subs = item[1] if len(item) > 1 else []
            if isinstance(subs, str):
                subs = [subs]
            subs = [s for s in subs if s]
        else:
            obj, subs = item, []
        entries.append((obj, list(subs)))
    return entries


def _tool_shapes(entries, body, frame, bbox):
    out = []
    for obj, subs in entries:
        if obj is None:
            continue
        to_local = _to_local(obj, body)
        if _is_plane_object(obj):
            out.append(_infinite_plane(obj, to_local, bbox))
            continue
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull():
            raise ValueError("tool %s has no shape" % obj.Name)
        pieces = []
        if subs:
            for sub in subs:
                try:
                    pieces.append(shape.getElement(sub))
                except Exception:
                    raise ValueError("tool %s has no element %s" % (obj.Name, sub))
        else:
            pieces.append(shape)
        for p in pieces:
            c = p.copy()
            c.Placement = frame.inverse().multiply(to_local.multiply(c.Placement))
            out.append(c)
    return out


# ----------------------------------------------------------------------------------------------
# Split feature
# ----------------------------------------------------------------------------------------------


def _fail(fp, message):
    """Leave no shape behind: a failed split must not look like a result."""
    try:
        fp.Shape = Part.Shape()
    except Exception:
        pass
    raise ValueError(message)


def _attach_view(fp, class_name):
    """In the GUI, give ``fp`` a view provider proxy: without one a Python feature is not drawn."""
    if not FreeCAD.GuiUp:
        return
    vo = getattr(fp, "ViewObject", None)
    if vo is None or vo.Proxy:
        return
    import PartDesignMultibodyGui as G

    vo.Proxy = getattr(G, class_name)()


def _hide(fp):
    vo = getattr(fp, "ViewObject", None) if FreeCAD.GuiUp else None
    if vo is not None:
        vo.Visibility = False


def _set_piece_count(fp, n):
    try:
        fp.setPropertyStatus("PieceCount", "-ReadOnly")
        fp.PieceCount = n
    finally:
        fp.setPropertyStatus("PieceCount", "ReadOnly")


def _base_shape(fp):
    base = fp.BaseFeature
    if base is None:
        raise ValueError("the split has no base feature: add it to a body that has a solid")
    shape = base.Shape
    if shape.isNull() or not shape.Solids:
        raise ValueError("the base feature has no solid to split")
    return shape


def compute_pieces(fp):
    """(pieces in the order rule, frame) of a Split feature, ignoring Keep.

    The base shape is taken where it actually is in the body's coordinates: its own placement is built
    into the geometry, so the pieces carry an identity placement and ``frame`` is the identity.
    """
    base = _base_shape(fp)
    frame = FreeCAD.Placement()
    local = _bake(base)
    entries = _link_entries(fp.Tools)
    if not entries:
        raise ValueError("the split has no tools")
    tools = _tool_shapes(entries, _body_of(fp), frame, local.BoundBox)
    return split_shape(local, tools), frame


class Split:
    """Proxy of the ``Split`` feature (PartDesign::FeaturePython)."""

    def __init__(self, fp):
        fp.Proxy = self
        self._props(fp)

    @staticmethod
    def _props(fp):
        if "Tools" not in fp.PropertiesList:
            fp.addProperty(
                "App::PropertyLinkSubList",
                "Tools",
                "Split",
                "Faces, datum planes, origin planes or shape binders that cut the solid",
            )
        if "Keep" not in fp.PropertiesList:
            fp.addProperty(
                "App::PropertyIntegerList",
                "Keep",
                "Split",
                "1-based pieces that stay in this body; empty keeps all",
            )
        if "PieceCount" not in fp.PropertiesList:
            fp.addProperty(
                "App::PropertyInteger",
                "PieceCount",
                "Split",
                "Number of pieces the tools cut the solid into",
            )
        fp.setPropertyStatus("PieceCount", "ReadOnly")
        fp.setEditorMode("PieceCount", 1)

    def onDocumentRestored(self, fp):
        fp.Proxy = self
        self._props(fp)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None

    def execute(self, fp):
        try:
            pieces, frame = compute_pieces(fp)
        except ValueError as e:
            _fail(fp, str(e))
        n = len(pieces)
        _set_piece_count(fp, n)
        keep = list(fp.Keep)
        for k in keep:
            if k < 1 or k > n:
                _fail(fp, "Keep index %d is out of range: the tools cut %d piece(s), valid indices are 1 to %d" % (k, n, n))
        chosen = pieces if not keep else [pieces[k - 1] for k in sorted(set(keep))]
        shape = _bake(Part.makeCompound([p.copy() for p in chosen]), frame)
        fp.Shape = shape


def makeSplit(body, tools, keep=None, name="Split"):
    """Add a Split feature after the tip of ``body`` and make it the tip; return the feature."""
    fp = body.newObject("PartDesign::FeaturePython", name)
    Split(fp)
    _attach_view(fp, "ViewProviderSplit")
    fp.Tools = [(obj, subs or [""]) for obj, subs in _link_entries(tools)]
    fp.Keep = list(keep) if keep else []
    fp.Document.recompute()
    return fp


# ----------------------------------------------------------------------------------------------
# Pieces to bodies
# ----------------------------------------------------------------------------------------------


class SplitPiece:
    """Proxy of ``SplitPiece`` (Part::FeaturePython): piece ``Index`` of a Split's full result."""

    def __init__(self, fp):
        fp.Proxy = self
        self._props(fp)

    @staticmethod
    def _props(fp):
        if "Split" not in fp.PropertiesList:
            fp.addProperty("App::PropertyLinkGlobal", "Split", "Piece", "The Split feature this piece comes from")
        if "Index" not in fp.PropertiesList:
            fp.addProperty("App::PropertyInteger", "Index", "Piece", "1-based piece of the full split result")
        if "Container" not in fp.PropertiesList:
            # a hidden link, so the part that holds the piece's body does not depend on its own content
            fp.addProperty(
                "App::PropertyLinkHidden",
                "Container",
                "Piece",
                "The App::Part whose frame the piece is computed in; empty means global coordinates",
            )
        if "SourceBody" not in fp.PropertiesList:
            fp.addProperty(
                "App::PropertyLinkHidden",
                "SourceBody",
                "Piece",
                "The body of the Split: the piece is recomputed when its Placement changes (a hidden link, so a Boolean in that body may use the piece's body)",
            )

    def onDocumentRestored(self, fp):
        fp.Proxy = self
        self._props(fp)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None

    def execute(self, fp):
        split = fp.Split
        try:
            if split is None:
                raise ValueError("the piece has no Split to take a piece from")
            pieces, frame = compute_pieces(split)
            n = len(pieces)
            if fp.Index < 1 or fp.Index > n:
                raise ValueError(
                    "piece index %d does not exist: %s now has %d piece(s), valid indices are 1 to %d"
                    % (fp.Index, split.Name, n, n)
                )
        except ValueError as e:
            _fail(fp, str(e))
        body = fp.SourceBody if fp.SourceBody is not None else _body_of(split)
        glob = (body.getGlobalPlacement() if body is not None else FreeCAD.Placement()).multiply(frame)
        container = fp.Container
        if container is not None:
            glob = container.getGlobalPlacement().inverse().multiply(glob)
        fp.Shape = _bake(pieces[fp.Index - 1], glob)


class _PlacementWatcher:
    """Touches what follows a Placement it cannot see through a link.

    The SplitPieces of a body whose Placement changes (a link to the body would make a Boolean in that body
    that uses the piece's body cyclic), and the LinkedSolids, in any open document, whose source is a body
    of the document of a body or App::Part that moves (a cross-document link only follows the body itself).
    """

    def slotChangedObject(self, obj, prop):
        if prop != "Placement":
            return
        try:
            is_body = obj.isDerivedFrom("PartDesign::Body")
            if not (is_body or obj.isDerivedFrom("App::Part")):
                return
            if is_body:
                for o in obj.Document.Objects:
                    if o.TypeId == "Part::FeaturePython" and isinstance(getattr(o, "Proxy", None), SplitPiece):
                        if o.SourceBody == obj:
                            o.touch()
            for d in list(FreeCAD.listDocuments().values()):
                for o in d.Objects:
                    if o.TypeId == "Part::FeaturePython" and isinstance(getattr(o, "Proxy", None), LinkedSolid):
                        src = o.Source
                        if src is not None and src.Document == obj.Document:
                            o.touch()
        except Exception as e:
            FreeCAD.Console.PrintError("Multibody placement observer: %s\n" % e)


_watcher = _PlacementWatcher()
FreeCAD.addDocumentObserver(_watcher)


def pieceToBody(split, index, name=None, container=None):
    """Send piece ``index`` (1-based, of the full result) of ``split`` to a new body; return the body.

    With ``container`` (an ``App::Part``) the piece and the new body go into it and the piece is computed
    in its frame; without, both are at the document root in global coordinates.
    """
    doc = split.Document
    piece = doc.addObject("Part::FeaturePython", name or ("%sPiece%d" % (split.Name, index)))
    SplitPiece(piece)
    _attach_view(piece, "ViewProviderSplitPiece")
    if container is not None:
        container.addObject(piece)
        piece.Container = container
    piece.Split = split
    piece.SourceBody = _body_of(split)
    piece.Index = index
    doc.recompute()
    body = doc.addObject("PartDesign::Body", "Body")
    if container is not None:
        container.addObject(body)
    body.BaseFeature = piece
    doc.recompute()
    _hide(piece)
    return body


# ----------------------------------------------------------------------------------------------
# A body of another document (slice 2b)
# ----------------------------------------------------------------------------------------------


class LinkedSolid:
    """Proxy of ``LinkedSolid`` (Part::FeaturePython): the global shape of the body in ``Source``."""

    def __init__(self, fp):
        fp.Proxy = self
        self._props(fp)

    @staticmethod
    def _props(fp):
        if "Source" not in fp.PropertiesList:
            fp.addProperty("App::PropertyXLink", "Source", "Link", "The body, in this or another document, whose solid this is")

    def onDocumentRestored(self, fp):
        fp.Proxy = self
        self._props(fp)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None

    def execute(self, fp):
        src = fp.Source
        if src is None:
            _fail(fp, "the source body is not available: its file is missing or not loaded")
        shape = getattr(src, "Shape", None)
        if shape is None or shape.isNull() or not shape.Solids:
            _fail(fp, "the source has no solid")
        local = shape.copy()
        local.Placement = FreeCAD.Placement()
        fp.Shape = _bake(local, src.getGlobalPlacement())


def _same_file(a, b):
    """True when ``a`` and ``b`` name the same file: ``samefile`` when both exist, else case-folded real paths."""
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.normcase(os.path.realpath(a)).casefold() == os.path.normcase(os.path.realpath(b)).casefold()


def insertIntoNewPart(body, path, name=None):
    """Save a new part file at ``path`` whose body is based on the solid of ``body``; return the new document.

    The new document holds a ``LinkedSolid`` (a link to ``body`` in its file) and a new ``PartDesign::Body``
    based on it. Raises ``ValueError`` when ``body``'s document has no file name or ``body`` has no solid.
    """
    if not body.Document.FileName:
        raise ValueError("the source document has no file name: save it before inserting its body into a new part")
    shape = body.Shape
    if shape.isNull() or not shape.Solids:
        raise ValueError("the body has no solid to insert")
    path = os.fspath(path)
    for d in FreeCAD.listDocuments().values():
        if d.FileName and _same_file(path, d.FileName):
            raise ValueError("%s is the file of the open document %s: choose another file" % (path, d.Name))
    existed = os.path.exists(path)
    doc = FreeCAD.newDocument(os.path.splitext(os.path.basename(path))[0] or "Part")
    try:
        # a link to another document needs its owner saved first, so the file name is stored relative to it
        doc.saveAs(path)
        linked = doc.addObject("Part::FeaturePython", name or "LinkedSolid")
        LinkedSolid(linked)
        _attach_view(linked, "ViewProviderLinkedSolid")
        linked.Source = body
        doc.recompute()
        new_body = doc.addObject("PartDesign::Body", "Body")
        new_body.BaseFeature = linked
        doc.recompute()
        _hide(linked)
        doc.save()
    except Exception:
        FreeCAD.closeDocument(doc.Name)
        if not existed and os.path.exists(path):
            os.remove(path)
        raise
    return doc
