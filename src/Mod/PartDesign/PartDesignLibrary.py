# SPDX-License-Identifier: LGPL-2.1-or-later
"""Feature libraries for PartDesign (cad-fork G15 slice 6a): write a group of features to a file, read what a
file holds, and insert the group into another body.

A library is an ordinary ``.FCStd`` file. It holds a stub body, copies of the group (sketches, datum objects,
solid features, parameter ``App::VarSet`` objects) and one ``App::FeaturePython`` named ``Library`` whose string
properties describe the group: ``Roles``, ``Members``, ``Params``, ``Descriptors`` and ``Kind``. Everything the
group links to outside itself is a role. A planar face is picked at insert, an origin plane or axis is bound to
the target body's own. A sub reference to an element of another member (a fillet's edge) is stored as a
geometric descriptor in the frame of the anchor sketch, and found again on the recomputed copy, because the
element names change when the group lands on a different face.

Behaviour comes from FreeCAD's own copy, attachment and expression machinery and from generic library-feature
practice in public CAD documentation. No other vendor's format or wording is mirrored.
"""

import json
import re

import FreeCAD

SPEC_KIND = "PartDesignLibrary"
MANIFEST = "Library"
META_KEY = "library"
META_VALUE = "feature-library/1"
MARKER = "LibraryInsert"

MSG_ONE_FEATURE = "a library needs at least one feature"
MSG_ONE_BODY = "the members must belong to one body"
MSG_CONSECUTIVE = "the members must be consecutive features of the body"
MSG_ROLE = "cannot be a role"
MSG_EXPRESSION = "an expression leaves the group"
MSG_SUFFIX = "the library file must end in .FCStd"
MSG_NO_MANIFEST = "the library has no Library manifest"
MSG_OPEN_TRANSACTION = "a transaction is already open"
MSG_OFF_FACE = "the position vertex is not on the face"
MSG_NO_MATCH = "an inside reference could not be found"
MSG_OUTSIDE = "an outside reference was not rebound"
MSG_FAILED = "the library feature failed"
MSG_ONE_ANCHOR = "a library attaches outside through one sketch or datum plane"
MSG_LANDING = "the profile does not lie on the target face"
MSG_FOLDER = "the library path is a folder"
MSG_OPEN_FILE = "the library file is open"
MSG_UNREADABLE = "the library file could not be read"
MSG_OFFSET = "the offset must be two numbers"

ORIGIN_KINDS = {"_Plane": "origin-plane", "_Axis": "origin-axis"}
SKIP_PROPS = ("BaseFeature", "_Body")
VARSET_BASE = ("ExpressionEngine", "Label", "Label2", "Visibility", "Proxy")
ELEMENT = re.compile(r"^(Edge|Face|Vertex)\d+$")
SUBTRACTIVE = ("Pocket", "Hole", "Groove", "SubtractiveBox", "SubtractiveCylinder", "SubtractiveSphere", "SubtractiveCone",
               "SubtractiveEllipsoid", "SubtractiveTorus", "SubtractivePrism", "SubtractiveWedge", "SubtractiveLoft",
               "SubtractivePipe", "SubtractiveHelix", "FeatureSubtractivePython")
TOL_RADIUS, TOL_CENTRE, TOL_NORMAL = 1e-7, 1e-6, 1e-9
TOL_PLANE = 1e-6
TOL_NOCHANGE = 1e-9


# ----------------------------------------------------------------------------------------------
# proxies
# ----------------------------------------------------------------------------------------------
class _Proxy:
    """Proxy without state: the data lives in string properties, which stable FreeCAD keeps without this module."""

    def execute(self, fp):
        pass

    def onChanged(self, fp, prop):
        pass

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


class LibraryManifest(_Proxy):
    def __init__(self, fp):
        fp.Proxy = self
        fp.addProperty("App::PropertyStringList", "Roles", "Library", "One entry per link that leaves the group: name|kind|object|property|index")
        fp.addProperty("App::PropertyStringList", "Members", "Library", "Names of the group's objects in chain order")
        fp.addProperty("App::PropertyStringList", "Params", "Library", "One entry per parameter: VarSet.property|type|value")
        fp.addProperty("App::PropertyStringList", "Descriptors", "Library", "One entry per inside sub reference: object|property|entry|sub|descriptor")
        fp.addProperty("App::PropertyString", "Kind", "Library", "Marker of a feature library")
        fp.Kind = SPEC_KIND


class LibraryInsert(_Proxy):
    def __init__(self, fp):
        fp.Proxy = self
        fp.addProperty("App::PropertyString", "Source", "Library", "The library file this group came from")
        fp.addProperty("App::PropertyLinkListGlobal", "Members", "Library", "The inserted objects")
        fp.addProperty("App::PropertyStringList", "Bindings", "Library", "role|Object.SubName for every bound role")
        fp.addProperty("App::PropertyStringList", "Parameters", "Library", "name=value for every parameter")


# ----------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------
def _is_varset(obj):
    return obj.TypeId == "App::VarSet"


def _is_solid(obj):
    return obj.isDerivedFrom("PartDesign::Feature")


def _is_subtractive(obj):
    return obj.TypeId.split("::")[-1] in SUBTRACTIVE


def _name(obj, prop):
    return "%s.%s" % (obj.Name, prop)


def _links(obj):
    """[(property, type id, [(object, (sub, ...)), ...])] for every link property of ``obj``."""
    out = []
    for prop in obj.PropertiesList:
        kind = obj.getTypeIdOfProperty(prop)
        if not (kind.startswith("App::PropertyLink") or kind.startswith("App::PropertyXLink")):
            continue
        value = getattr(obj, prop)
        entries = []
        if value is None:
            pass
        elif isinstance(value, tuple) and len(value) == 2 and (value[0] is None or hasattr(value[0], "Name")):
            if value[0] is not None:
                entries.append((value[0], tuple([value[1]] if isinstance(value[1], str) else value[1])))
        elif isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, tuple) and len(item) == 2 and hasattr(item[0], "Name"):
                    entries.append((item[0], tuple([item[1]] if isinstance(item[1], str) else item[1])))
                elif hasattr(item, "Name"):
                    entries.append((item, ()))
        elif hasattr(value, "Name"):
            entries.append((value, ()))
        out.append((prop, kind, entries))
    return out


def _element(shape, sub):
    try:
        return shape.getElement(sub)
    except Exception:
        return None


def _is_planar_face(face):
    try:
        return face is not None and face.ShapeType == "Face" and type(face.Surface).__name__ == "Plane"
    except Exception:
        return False


def _vec(v):
    return [float(v.x), float(v.y), float(v.z)]


def _opened(path):
    """(document, True when this call opened it). A file that is already open is used and left open."""
    path = str(path)
    for doc in FreeCAD.listDocuments().values():
        if doc.FileName and _same_file(doc.FileName, path):
            return doc, False
    return FreeCAD.openDocument(path, True), True


def _same_file(a, b):
    import os

    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _open_document_of(path):
    """The open document whose file is ``path`` (the same file by real path), else None."""
    import os

    real = os.path.realpath(path)
    for doc in FreeCAD.listDocuments().values():
        if doc.FileName and (os.path.realpath(doc.FileName) == real or _same_file(doc.FileName, path)):
            return doc
    return None


def _check_offset(offset):
    try:
        pair = tuple(offset)
    except TypeError:
        raise ValueError(MSG_OFFSET)
    if len(pair) != 2 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pair):
        raise ValueError(MSG_OFFSET)
    return pair


def _open_library(path, session):
    """The library document of ``path`` (opened hidden and tracked when this call opened it)."""
    try:
        doc, opened = _opened(path)
    except Exception as e:
        raise ValueError("%s: %s" % (MSG_UNREADABLE, e))
    if opened:
        session.track(doc)
    return doc


def _is_parameter(obj, prop):
    """True for a user property of a parameter VarSet that a caller may set: a number, string or boolean that no
    expression drives and that is neither read-only nor hidden."""
    if prop in VARSET_BASE:
        return False
    for path, _expr in obj.ExpressionEngine:
        path = path.lstrip(".")
        if path == prop or path.startswith(prop + ".") or path.startswith(prop + "["):
            return False
    try:
        state = list(obj.getPropertyStatus(prop)) + list(obj.getEditorMode(prop))
    except Exception:
        state = []
    if "ReadOnly" in state or "Hidden" in state:
        return False
    value = getattr(obj, prop)
    value = getattr(value, "Value", value)
    return isinstance(value, (bool, int, float, str))


class _Session:
    """Keeps the active document and closes a hidden library document on every path."""

    def __init__(self):
        self.active = FreeCAD.ActiveDocument.Name if FreeCAD.ActiveDocument else None
        self.close = []

    def track(self, doc):
        self.close.append(doc.Name)

    def finish(self):
        for name in self.close:
            try:
                FreeCAD.closeDocument(name)
            except Exception:
                pass
        self.close = []
        if self.active and self.active in FreeCAD.listDocuments():
            try:
                FreeCAD.setActiveDocument(self.active)
            except Exception:
                pass


def _manifest(doc):
    obj = doc.getObject(MANIFEST)
    if obj is None or "Roles" not in obj.PropertiesList or "Members" not in obj.PropertiesList:
        raise ValueError(MSG_NO_MANIFEST)
    return obj


def _parse_roles(manifest):
    out = []
    for text in manifest.Roles:
        name, kind, obj, prop, index = text.split("|")
        out.append((name, kind, obj, prop, int(index)))
    return out


def _parse_params(manifest):
    out = []
    for text in manifest.Params:
        name, kind, value = text.split("|", 2)
        out.append((name, kind, json.loads(value)))
    return out


def _description(doc):
    """The dict ``readLibrary`` returns, read from an open library document."""
    manifest = _manifest(doc)
    roles, seen = [], set()
    for name, kind, _o, _p, _i in _parse_roles(manifest):
        if name not in seen:
            seen.add(name)
            roles.append((name, kind))
    labels = []
    for name in manifest.Members:
        obj = doc.getObject(name)
        labels.append(obj.Label if obj is not None else name)
    return {"roles": roles, "params": {name: value for name, _k, value in _parse_params(manifest)}, "members": labels}


# ----------------------------------------------------------------------------------------------
# descriptors
# ----------------------------------------------------------------------------------------------
def _describe(shape, sub, frame):
    """The geometric descriptor of element ``sub`` of ``shape`` in ``frame`` (a placement), or None."""
    element = _element(shape, sub)
    if element is None:
        return None
    inv = frame.inverse()
    rot = inv.Rotation
    kind = element.ShapeType
    out = {"type": kind, "class": None, "radius": None, "normal": None}
    if kind == "Vertex":
        centre = element.Point
    elif kind == "Edge":
        centre = element.CenterOfMass
        curve = element.Curve
        out["class"] = type(curve).__name__
        if hasattr(curve, "Radius"):
            out["radius"] = float(curve.Radius)
    else:
        centre = element.CenterOfMass
        surface = element.Surface
        out["class"] = type(surface).__name__
        if hasattr(surface, "Radius"):
            out["radius"] = float(surface.Radius)
        if out["class"] == "Plane":
            out["normal"] = _vec(rot.multVec(element.normalAt(0, 0)))
    out["centre"] = _vec(inv.multVec(centre))
    return out


def _find(shape, desc, frame):
    """The names of the elements of ``shape`` that match ``desc`` in ``frame``."""
    kind = desc["type"]
    pool = {"Edge": shape.Edges, "Face": shape.Faces, "Vertex": shape.Vertexes}[kind]
    inv = frame.inverse()
    rot = inv.Rotation
    hits = []
    for index, element in enumerate(pool, 1):
        if kind == "Vertex":
            centre = element.Point
        else:
            centre = element.CenterOfMass
        c = inv.multVec(centre)
        if max(abs(c.x - desc["centre"][0]), abs(c.y - desc["centre"][1]), abs(c.z - desc["centre"][2])) > TOL_CENTRE:
            continue
        cls = None
        radius = None
        if kind == "Edge":
            cls = type(element.Curve).__name__
            radius = getattr(element.Curve, "Radius", None)
        elif kind == "Face":
            cls = type(element.Surface).__name__
            radius = getattr(element.Surface, "Radius", None)
        if cls != desc["class"]:
            continue
        if (radius is None) != (desc["radius"] is None):
            continue
        if radius is not None and abs(radius - desc["radius"]) > TOL_RADIUS:
            continue
        if desc["normal"] is not None:
            n = rot.multVec(element.normalAt(0, 0))
            if max(abs(n.x - desc["normal"][0]), abs(n.y - desc["normal"][1]), abs(n.z - desc["normal"][2])) > TOL_NORMAL:
                continue
        hits.append("%s%d" % (kind, index))
    return hits


# ----------------------------------------------------------------------------------------------
# export
# ----------------------------------------------------------------------------------------------
def _expression_targets(obj):
    """The objects an expression of ``obj`` refers to (objects it depends on without a link property)."""
    explained = set()
    for _prop, _kind, entries in _links(obj):
        for target, _subs in entries:
            explained.add(target.Name)
    texts = [expr for _path, expr in obj.ExpressionEngine]
    out = []
    for target in obj.OutList:
        if target.Name in explained:
            token = re.compile(r"(?<![\w.])%s(?![\w])|<<%s>>" % (re.escape(target.Name), re.escape(target.Label)))
            if not any(token.search(text) for text in texts):
                continue
        out.append(target)
    return out if texts else []


def _expression_properties(obj, target):
    token = re.compile(r"(?<![\w.])%s(?![\w])|<<%s>>" % (re.escape(target.Name), re.escape(target.Label)))
    return [path for path, expr in obj.ExpressionEngine if token.search(expr)] or [path for path, _e in obj.ExpressionEngine][:1]


def _gather(members):
    """The ordered group: validated members plus every VarSet an expression reaches."""
    members = list(dict.fromkeys(members))
    for m in members:
        if not isinstance(m, FreeCAD.DocumentObject):
            raise ValueError("the members must be document objects")
    if not any(_is_solid(m) for m in members):
        raise ValueError(MSG_ONE_FEATURE)
    doc = members[0].Document
    body = None
    for m in members:
        if _is_varset(m):
            continue
        parent = m.getParentGeoFeatureGroup()
        if m.Document != doc or parent is None or not parent.isDerivedFrom("PartDesign::Body") or (body is not None and parent != body):
            raise ValueError(MSG_ONE_BODY)
        body = parent
    chain = [o for o in body.Group if _is_solid(o)]
    where = sorted(chain.index(m) for m in members if _is_solid(m))
    if where != list(range(where[0], where[0] + len(where))):
        raise ValueError(MSG_CONSECUTIVE)
    group = list(members)
    names = {m.Name for m in group}
    queue = list(group)
    while queue:
        m = queue.pop(0)
        for target in _expression_targets(m):
            if target.Name in names:
                continue
            if _is_varset(target):
                group.append(target)
                names.add(target.Name)
                queue.append(target)
            else:
                raise ValueError("%s: %s (%s refers to %s)" % (MSG_EXPRESSION, ", ".join(_name(m, p) for p in _expression_properties(m, target)),
                                                              m.Name, target.Name))
    order = {o.Name: i for i, o in enumerate(body.Group)}
    group.sort(key=lambda o: (0, 0) if _is_varset(o) and o.Name not in order else (1, order.get(o.Name, -1)))
    return body, group


def _is_frame_carrier(obj):
    return obj.isDerivedFrom("Sketcher::SketchObject") or obj.TypeId == "PartDesign::Plane" or obj.isDerivedFrom("Part::Datum") and "AttachmentSupport" in obj.PropertiesList


def _anchor_name(objects, roles):
    """The name of the anchor and its kind. ``objects`` are the group's objects in chain order, ``roles`` the
    (name, kind, member, property, index) entries. The anchor is the first sketch or datum plane attached to a
    planar-face role, else the first attached to an origin role, else there is none (the body's origin frame)."""
    for wanted in ("planar-face", "origin"):
        for obj in objects:
            if not _is_frame_carrier(obj):
                continue
            for _n, kind, member, prop, _i in roles:
                if member == obj.Name and prop == "AttachmentSupport" and (kind == wanted or (wanted == "origin" and kind.startswith("origin"))):
                    return obj.Name, wanted
    return None, None


def _origin_feature(body, obj):
    return obj.TypeId in ("App::Plane", "App::Line") and obj in body.Origin.OriginFeatures


def _classify(body, group):
    """(roles, descriptors) of the group. roles: [(name, kind, member, prop, index)], one per outside link."""
    inside = {o.Name for o in group}
    roles, faces, descriptors = [], {}, []
    for m in group:
        for prop, kind, entries in _links(m):
            if prop in SKIP_PROPS or not entries:
                continue
            outside = [e for e in entries if e[0].Name not in inside]
            if outside and len(outside) != len(entries):
                raise ValueError("%s %s (an outside and an inside link in one property)" % (_name(m, prop), MSG_ROLE))
            for index, (target, subs) in enumerate(entries):
                if target.Name in inside:
                    if prop == "ExternalGeometry" or not _is_solid(target):
                        continue
                    for k, sub in enumerate(subs):
                        if ELEMENT.match(sub):
                            descriptors.append((m.Name, prop, index, k, target.Name, sub))
                    continue
                if _origin_feature(body, target) and (not subs or subs == ("",)):
                    role = target.Role
                    suffix = "_Plane" if role.endswith("_Plane") else "_Axis" if role.endswith("_Axis") else None
                    if suffix is None:
                        raise ValueError("%s %s" % (_name(m, prop), MSG_ROLE))
                    roles.append((role, ORIGIN_KINDS[suffix], m.Name, prop, index))
                    continue
                if len(subs) == 1 and subs[0].startswith("Face") and ELEMENT.match(subs[0]) and getattr(target, "Shape", None) is not None \
                        and _is_planar_face(_element(target.Shape, subs[0])):
                    key = (target.Name, subs[0])
                    if key not in faces:
                        faces[key] = "face%d" % (len(faces) + 1)
                    roles.append((faces[key], "planar-face", m.Name, prop, index))
                    continue
                raise ValueError("%s %s: it must be a planar face, an origin plane or an origin axis (not %s)"
                                 % (_name(m, prop), MSG_ROLE, target.Name + ("." + subs[0] if subs else "")))
    return roles, descriptors


def exportLibrary(members, path, names=None):
    """Write ``members`` (features of one body that follow each other, with their sketches, datum objects and
    parameter ``App::VarSet`` objects) to the library file ``path`` and return what ``readLibrary`` returns.
    ``names`` renames ``faceN`` roles. The source document is not modified."""
    path = str(path)
    if not path.endswith(".FCStd"):
        raise ValueError(MSG_SUFFIX)
    import os

    if os.path.isdir(path):
        raise ValueError("%s: %s" % (MSG_FOLDER, path))
    if _open_document_of(path) is not None:
        raise ValueError("%s: %s (saving over it would destroy the model)" % (MSG_OPEN_FILE, path))
    body, group = _gather(members)
    roles, inside_refs = _classify(body, group)
    carriers = []
    for _n, _k, member, prop, _i in roles:
        if prop == "AttachmentSupport" and member not in carriers and _is_frame_carrier(_obj(group, member)):
            carriers.append(member)
    if len(carriers) > 1:
        raise ValueError("%s: %s attaches outside as well as %s; attach the other sketches to the first or to a member's face"
                         % (MSG_ONE_ANCHOR, carriers[1], carriers[0]))
    rename = dict(names or {})
    present = {r[0] for r in roles if r[1] == "planar-face"}
    for old in rename:
        if old not in present:
            raise ValueError("the library has no role %s to rename" % old)
    new_names = {name: rename.get(name, name) for name in present}
    if len(set(new_names.values())) != len(new_names) or set(new_names.values()) & {r[0] for r in roles if r[1] != "planar-face"}:
        raise ValueError("the role names must be different from each other")
    roles = [(new_names.get(n, n), k, m, p, i) if k == "planar-face" else (n, k, m, p, i) for n, k, m, p, i in roles]

    anchor_id, _anchor_kind = _anchor_name(group, roles)
    anchor = _obj(group, anchor_id) if anchor_id is not None else None
    frame = FreeCAD.Placement(anchor.Placement) if anchor is not None else FreeCAD.Placement()
    params = []
    for m in group:
        if _is_varset(m):
            for prop in m.PropertiesList:
                if not _is_parameter(m, prop):
                    continue
                value = getattr(m, prop)
                value = getattr(value, "Value", value)
                params.append((m.Name, prop, m.getTypeIdOfProperty(prop), value))
    describe = []
    for member, prop, index, k, target, sub in inside_refs:
        desc = _describe(_obj(group, target).Shape, sub, frame)
        if desc is None:
            raise ValueError("%s: the element %s.%s does not exist" % (_name(_obj(group, member), prop), target, sub))
        describe.append((member, prop, index, k, sub, desc))

    session = _Session()
    try:
        lib = FreeCAD.newDocument("LibraryExport", "LibraryExport", True)
        session.track(lib)
        manifest = lib.addObject("App::FeaturePython", MANIFEST)
        LibraryManifest(manifest)
        lib.addObject("PartDesign::Body", "Stub")
        copies = lib.copyObject(group, False)
        if len(copies) != len(group):
            raise ValueError("the members could not be copied")
        into = {src.Name: dup.Name for src, dup in zip(group, copies)}
        manifest.Members = [into[m.Name] for m in group]
        manifest.Roles = ["|".join((n, k, into[m], p, str(i))) for n, k, m, p, i in roles]
        manifest.Params = ["%s.%s|%s|%s" % (into[v], p, t, json.dumps(val)) for v, p, t, val in params]
        manifest.Descriptors = ["|".join((into[m], p, str(i), str(k), json.dumps(d, sort_keys=True))) for m, p, i, k, _s, d in describe]
        lib.Meta = {META_KEY: META_VALUE}
        lib.saveAs(path)
    finally:
        session.finish()
    return readLibrary(path)


def libraryMembers(objects):
    """The members of a library group for a selection: the solid features among ``objects`` and every sketch
    and datum object of their body that they need (followed through links; solid features, origin features and
    parameter sets stop the walk), in the body's chain order. Raises ``ValueError`` like ``exportLibrary``."""
    objs = list(dict.fromkeys(o for o in (objects or []) if isinstance(o, FreeCAD.DocumentObject)))
    if not any(_is_solid(o) for o in objs):
        raise ValueError(MSG_ONE_FEATURE)
    body = None
    for o in objs:
        if _is_varset(o):
            continue
        parent = o.getParentGeoFeatureGroup()
        if parent is None or not parent.isDerivedFrom("PartDesign::Body") or (body is not None and parent != body) \
                or (body is not None and o.Document != body.Document):
            raise ValueError(MSG_ONE_BODY)
        body = parent
    origin = {o.Name for o in body.Origin.OriginFeatures} | {body.Origin.Name}
    wanted = {o.Name for o in objs if not _is_varset(o)}
    queue = [o for o in objs if not _is_varset(o)]
    while queue:
        o = queue.pop(0)
        for _prop, _kind, entries in _links(o):
            for target, _subs in entries:
                if target.Name in wanted or target.Name in origin or _is_solid(target) or _is_varset(target):
                    continue
                if target.getParentGeoFeatureGroup() != body:
                    continue
                wanted.add(target.Name)
                queue.append(target)
    ordered = [o for o in body.Group if o.Name in wanted]
    return [o for o in objs if _is_varset(o)] + ordered


def _obj(group, name):
    return next(o for o in group if o.Name == name)


# ----------------------------------------------------------------------------------------------
# read
# ----------------------------------------------------------------------------------------------
def readLibrary(path):
    """``{"roles": [(name, kind)], "params": {"VarSet.property": value}, "members": [labels]}`` of a library file."""
    path = str(path)
    session = _Session()
    try:
        doc = _open_library(path, session)
        return _description(doc)
    finally:
        session.finish()


def libraryParameters(path):
    """``[(name, property type id, value)]`` of the parameters of a library file, in file order."""
    session = _Session()
    try:
        doc = _open_library(str(path), session)
        return [(name, kind, value) for name, kind, value in _parse_params(_manifest(doc))]
    finally:
        session.finish()


# ----------------------------------------------------------------------------------------------
# insert
# ----------------------------------------------------------------------------------------------
def _set_link(obj, prop, entries):
    """Set a link property to ``entries``, a list of (object, sub) pairs, whatever the property's type."""
    kind = obj.getTypeIdOfProperty(prop)
    if "LinkSubList" in kind:
        setattr(obj, prop, [(o, s) for o, s in entries])
    elif "LinkSub" in kind:
        o, s = entries[0]
        setattr(obj, prop, (o, [s]))
    elif "LinkList" in kind:
        setattr(obj, prop, [o for o, _s in entries])
    else:
        setattr(obj, prop, entries[0][0])


def _targets_ok(body, inserted):
    """Names of the objects an inserted object may depend on."""
    allowed = {body.Name, body.Origin.Name} | {o.Name for o in body.Origin.OriginFeatures} | {o.Name for o in body.Group}
    allowed |= {o.Name for o in inserted}
    return allowed


def _check_pick(role, pick):
    if not (isinstance(pick, (tuple, list)) and len(pick) == 2 and isinstance(pick[0], FreeCAD.DocumentObject) and isinstance(pick[1], str)):
        raise ValueError("the role %s needs a planar face" % role)
    obj, sub = pick
    face = _element(obj.Shape, sub) if getattr(obj, "Shape", None) is not None and not obj.Shape.isNull() else None
    if not (sub.startswith("Face") and _is_planar_face(face)):
        raise ValueError("the role %s needs a planar face" % role)


def insertLibrary(body, path, picks=None, params=None, at=None, offset=(0, 0)):
    """Insert the group of the library file ``path`` after ``body``'s tip and return the inserted objects.

    ``picks`` maps every ``planar-face`` role to ``(object, "FaceN")``, ``params`` maps ``VarSet.property`` to a
    value, ``offset`` moves the group in the anchor's face frame and ``at`` is ``(object, "VertexN")``: the
    group's origin goes to that vertex (a number, the group does not follow the vertex later). The whole insert
    is one transaction: a refusal raises ``ValueError`` and leaves the document as it was."""
    return _insert_checked(body, path, picks, params, at, offset, False)


def insertLibraryHeld(body, path, picks=None, params=None, at=None, offset=(0, 0)):
    """``insertLibrary`` for a caller that already holds the document's transaction (a task panel). The insert
    neither opens, commits nor aborts a transaction: on a refusal it raises ``ValueError`` and the caller must
    abort its transaction, which removes whatever the insert had made. The document's undo must be on."""
    return _insert_checked(body, path, picks, params, at, offset, True)


def _insert_checked(body, path, picks, params, at, offset, held):
    if body is None or not body.isDerivedFrom("PartDesign::Body"):
        raise ValueError("the first argument must be a PartDesign::Body")
    doc = body.Document
    if not held and (doc.HasPendingTransaction or FreeCAD.getActiveTransaction() is not None):
        raise ValueError(MSG_OPEN_TRANSACTION)
    path = str(path)
    if not path.endswith(".FCStd"):
        raise ValueError(MSG_SUFFIX)
    picks = dict(picks or {})
    params = dict(params or {})
    offset = _check_offset(offset)
    session = _Session()
    try:
        lib = _open_library(path, session)
        manifest = _manifest(lib)
        roles = _parse_roles(manifest)
        library_params = {name: (kind, value) for name, kind, value in _parse_params(manifest)}
        face_roles = []
        for name, kind, _o, _p, _i in roles:
            if kind == "planar-face" and name not in face_roles:
                face_roles.append(name)
        for name in picks:
            if name not in face_roles:
                raise ValueError("the library has no role %s (only a planar-face role takes a pick)" % name)
        for name in face_roles:
            if name not in picks:
                raise ValueError("the role %s has no pick" % name)
            _check_pick(name, picks[name])
        for name in params:
            if name not in library_params:
                raise ValueError("the library has no parameter %s" % name)
        member_names = list(manifest.Members)
        if any(lib.getObject(n) is None for n in member_names):
            raise ValueError(MSG_NO_MANIFEST)
        return _insert(body, doc, lib, manifest, roles, face_roles, library_params, picks, params, at, offset, path, held)
    finally:
        session.finish()


def _insert(body, doc, lib, manifest, roles, face_roles, library_params, picks, params, at, offset, path, held=False):
    sources = [lib.getObject(n) for n in manifest.Members]
    if not held:
        if doc.UndoMode == 0:
            doc.UndoMode = 1
        doc.openTransaction("Insert library feature")
    try:
        copies = doc.copyObject(sources, False)
        if len(copies) != len(sources) or any(c.TypeId != s.TypeId for c, s in zip(copies, sources)):
            raise ValueError("%s: the members could not be copied" % MSG_FAILED)
        copy = {s.Name: c for s, c in zip(sources, copies)}
        features = [c for c in copies if not _is_varset(c)]
        for c in features:
            body.addObject(c)
        solids = [c for c in features if _is_solid(c)]
        if solids:
            body.Tip = solids[-1]

        bindings = _rebind(body, copy, roles, picks)
        _apply_params(copy, library_params, params)
        anchor = _position(body, copy, roles, picks, at, offset, list(manifest.Members))

        inserted = list(copies)
        allowed = _targets_ok(body, inserted)
        for c in inserted:
            for target in c.OutList:
                if target.Name not in allowed:
                    prop = next((p for p, _k, e in _links(c) if any(t == target for t, _s in e)), None)
                    raise ValueError("%s: %s" % (MSG_OUTSIDE, _name(c, prop or "ExpressionEngine")))
        for _name_, _kind, member, prop, _index in roles:
            if not any(entries for p, _k, entries in _links(copy[member]) if p == prop):
                raise ValueError("%s: %s" % (MSG_OUTSIDE, _name(copy[member], prop)))

        frame = anchor.Placement if anchor is not None else FreeCAD.Placement()
        _resolve_and_recompute(copy, manifest, features, frame)

        doc.recompute()
        _verify(body, inserted, features)

        marker = doc.addObject("App::FeaturePython", MARKER)
        LibraryInsert(marker)
        marker.Source = path
        marker.Members = inserted
        marker.Bindings = bindings
        marker.Parameters = ["%s=%r" % (name, _final_value(copy, library_params, params, name)) for name in library_params]
        if not held:
            doc.commitTransaction()
        return inserted
    except ValueError:
        if not held:
            doc.abortTransaction()
        raise
    except Exception as e:
        if not held:
            doc.abortTransaction()
        raise ValueError("%s: %s" % (MSG_FAILED, e))


def _rebind(body, copy, roles, picks):
    """Point every outside link of the copies at the pick or at the target body's origin; return the Bindings texts."""
    origin = {o.Role: o for o in body.Origin.OriginFeatures}
    grouped = {}
    bindings = []
    for name, kind, member, prop, index in roles:
        if kind == "planar-face":
            target, sub = picks[name]
        else:
            target, sub = origin[name], ""
        grouped.setdefault((member, prop), []).append((index, target, sub))
        text = "%s|%s.%s" % (name, target.Name, sub)
        if text not in bindings:
            bindings.append(text)
    for (member, prop), items in grouped.items():
        items.sort(key=lambda x: x[0])
        _set_link(copy[member], prop, [(t, s) for _i, t, s in items])
    return bindings


def _final_value(copy, library_params, params, name):
    if name in params:
        return params[name]
    return library_params[name][1]


def _apply_params(copy, library_params, params):
    for name, value in params.items():
        varset, prop = name.rsplit(".", 1)
        setattr(copy[varset], prop, value)


def _position(body, copy, roles, picks, at, offset, order):
    """Place the anchor sketch: library rotation, library translation plus ``offset`` or the picked vertex."""
    ordered = [copy[n] for n in order]
    first, kind = _anchor_name(ordered, [(n, k, copy[m].Name, p, i) for n, k, m, p, i in roles])
    anchor = copy[next(n for n in order if copy[n].Name == first)] if first is not None else None
    if at is not None and kind != "planar-face":
        raise ValueError(MSG_OFF_FACE)
    if anchor is None:
        return None
    lib_offset = FreeCAD.Placement(anchor.AttachmentOffset)
    ox, oy = float(offset[0]), float(offset[1])
    if at is None:
        base = lib_offset.Base
        anchor.AttachmentOffset = FreeCAD.Placement(FreeCAD.Vector(base.x + ox, base.y + oy, base.z), lib_offset.Rotation)
        anchor.recompute()
        return anchor
    anchor.AttachmentOffset = FreeCAD.Placement(FreeCAD.Vector(0, 0, 0), FreeCAD.Rotation())
    anchor.recompute()
    if "Invalid" in anchor.State:
        raise ValueError("%s: %s" % (MSG_FAILED, anchor.getStatusString()))
    if not (isinstance(at, (tuple, list)) and len(at) == 2 and isinstance(at[0], FreeCAD.DocumentObject) and isinstance(at[1], str)
            and at[1].startswith("Vertex") and ELEMENT.match(at[1])):
        raise ValueError(MSG_OFF_FACE)
    vertex = _element(at[0].Shape, at[1]) if getattr(at[0], "Shape", None) is not None and not at[0].Shape.isNull() else None
    if vertex is None or vertex.ShapeType != "Vertex":
        raise ValueError(MSG_OFF_FACE)
    local = anchor.Placement.inverse().multVec(vertex.Point)
    if abs(local.z) > TOL_PLANE:
        raise ValueError(MSG_OFF_FACE)
    base = lib_offset.Base
    anchor.AttachmentOffset = FreeCAD.Placement(FreeCAD.Vector(local.x + ox, local.y + oy, base.z), lib_offset.Rotation)
    anchor.recompute()
    return anchor


def _resolve_and_recompute(copy, manifest, features, frame):
    """In chain order: put every inside sub reference of a member on the element the descriptor finds, then recompute it."""
    by_member = {}
    for text in manifest.Descriptors:
        member, prop, index, k, blob = text.split("|", 4)
        by_member.setdefault(member, []).append((prop, int(index), int(k), json.loads(blob)))
    names = {c.Name: n for n, c in copy.items()}
    for c in features:
        lib_name = names[c.Name]
        grouped = {}
        for prop, index, k, desc in by_member.get(lib_name, []):
            grouped.setdefault(prop, []).append((index, k, desc))
        for prop, items in grouped.items():
            kind = c.getTypeIdOfProperty(prop)
            value = getattr(c, prop)
            entries = [value] if "LinkSubList" not in kind and isinstance(value, tuple) else list(value)
            entries = [(o, list(s) if not isinstance(s, str) else [s]) for o, s in entries]
            for index, k, desc in items:
                target = entries[index][0]
                hits = _find(target.Shape, desc, frame)
                if len(hits) != 1:
                    raise ValueError("%s: %s (%d candidates)" % (MSG_NO_MATCH, _name(c, prop), len(hits)))
                entries[index][1][k] = hits[0]
            if "LinkSubList" in kind:
                setattr(c, prop, [(o, s) for o, s in entries])
            else:
                setattr(c, prop, (entries[0][0], entries[0][1]))
        if _is_varset(c):
            continue
        c.recompute()
        if "Invalid" in c.State:
            raise ValueError("%s: %s: %s" % (MSG_FAILED, c.Name, c.getStatusString()))


def _verify(body, inserted, features):
    for c in inserted:
        if "Invalid" in c.State:
            raise ValueError("%s: %s: %s" % (MSG_FAILED, c.Name, c.getStatusString()))
    solids = [c for c in features if _is_solid(c)]
    if not solids:
        return
    first_base = solids[0].BaseFeature
    base_count = len(first_base.Shape.Solids) if first_base is not None and not first_base.Shape.isNull() else 0
    shape = body.Shape
    if base_count == 1 and (shape.isNull() or len(shape.Solids) != 1):
        raise ValueError(MSG_LANDING)
    if not shape.isNull() and not shape.isValid():
        raise ValueError("%s: the result is not a valid solid" % MSG_FAILED)
    for c in solids:
        if _is_subtractive(c) and c.BaseFeature is not None and not c.BaseFeature.Shape.isNull():
            before = c.BaseFeature.Shape.Volume
            if abs(before - c.Shape.Volume) <= TOL_NOCHANGE * max(abs(before), 1.0):
                raise ValueError(MSG_LANDING)
