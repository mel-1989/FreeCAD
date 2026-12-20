# SPDX-License-Identifier: LGPL-2.1-or-later
"""Configurations for PartDesign bodies (cad-fork G15 slice 7a): a design table in a spreadsheet drives a body
through one manager object, headless.

A configuration table is a ``Spreadsheet::Sheet``. Row 1 from ``B1`` holds column names, column ``A`` from ``A2``
holds configuration names, and each cell holds that configuration's value. One ``App::FeaturePython`` manager at
document level (``ConfigurationTable``) links the sheet and carries one dynamic property per column. Features are
bound to those properties by ordinary expressions (``<Manager>.<column>``) and a suppression column drives the
``Suppressed`` property of PartDesign features. ``activate`` makes one row current inside one undo step and
restores everything when the row cannot be recomputed. The manager lives outside the body, because a body member
that refers to a property of its own body is a cycle.

``activate`` needs the document's undo: when ``UndoMode`` is 0 it sets it to 1 and leaves it on (the same reading as
the feature libraries of slice 6a), because one undo step per switch is part of the contract.

Behaviour comes from FreeCAD's own spreadsheet, expression and feature-suppression documentation, from generic
design-table practice, and from RFC 4180 for the CSV form. No other vendor's format or wording is mirrored.
"""

import csv
import io
import math
import re

import FreeCAD

import PartDesignLibrary as _PL

PROXY_KIND = "ConfigurationTable"
GROUP = "Configuration"

MSG_SHEET = "the table must be a spreadsheet"
MSG_EMPTY = "the table needs at least one column and one configuration"
MSG_OPEN_TRANSACTION = "a transaction is already open"
MSG_FIRST = "the first feature of a body cannot be suppressed"
MSG_ONLY_FEATURES = "only PartDesign features can be suppressed"
MSG_ELEMENT = "uses an element of"
MSG_UNREADABLE = "the table file could not be read"
MSG_ALREADY = "already driven"
MSG_USE_SUPPRESSION = "use bindSuppression"

TOL = 1e-9
NO_VOLUME = 1e-6  # mm^3: a bound body with a solid and no more volume than this is a failed row
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
LEADING_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?(?=\s|$)")
NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
DECIMAL_COMMA = re.compile(r"^([+-]?\d*),(\d+)((?:\s.*)?)$")
ADDRESS = re.compile(r"^([A-Z]+)(\d+)$")
DELIMITERS = (",", ";", "\t")
LINK_PROPS_SKIP = ("BaseFeature", "_Body")
# Names the freeze treats as unit tokens although this FreeCAD build accepts them as aliases (litre, day).
UNIT_LIKE = ("L", "d")

_NAME_CACHE = {}
_RESERVED = []


# ----------------------------------------------------------------------------------------------
# proxy
# ----------------------------------------------------------------------------------------------
class ConfigurationTable:
    """Manager of a configuration table. All state lives in properties, so a document restored without this module
    keeps the table, the names and the active values (stable FreeCAD then shows the saved configuration frozen)."""

    def __init__(self, fp):
        fp.Proxy = self
        _add_manager_properties(fp)

    def execute(self, fp):
        sheet = fp.Table
        if sheet is None:
            raise ValueError("the manager has no table")
        grid = _read_grid(sheet)
        names = _row_names(grid)
        active = fp.Active
        if active not in names:
            raise ValueError("the configuration %s is not in the table" % active)
        row = names.index(active) + 2
        for i, column in enumerate(list(fp.Columns)):
            kind = _property_kind(fp, column)
            value = _cell_value(grid, _address(i + 2, row), kind, _clamps(fp, column))
            setattr(fp, column, value)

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


def _add_manager_properties(fp):
    fp.addProperty("App::PropertyLink", "Table", GROUP, "The spreadsheet that holds the configurations")
    fp.addProperty("App::PropertyStringList", "Names", GROUP, "Configuration names, from column A")
    fp.addProperty("App::PropertyStringList", "Columns", GROUP, "Column names, from row 1")
    fp.addProperty("App::PropertyEnumeration", "Active", GROUP, "The active configuration")


# ----------------------------------------------------------------------------------------------
# cells, grids, addresses
# ----------------------------------------------------------------------------------------------
def _col_letters(n):
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _col_number(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def _address(col, row):
    return "%s%d" % (_col_letters(col), row)


def _split(addr):
    m = ADDRESS.match(addr)
    return _col_number(m.group(1)), int(m.group(2))


def _table(cfg):
    sheet = cfg.Table
    if sheet is None or getattr(sheet, "TypeId", "") != "Spreadsheet::Sheet":
        raise ValueError(MSG_SHEET)
    return sheet


def _read_grid(sheet):
    """{address: contents} for every non-empty cell."""
    grid = {}
    for addr in sheet.getNonEmptyCells():
        text = sheet.getContents(addr)
        if text != "":
            grid[addr] = text
    return grid


def _label(text):
    """A name cell's text: the contents without the text-marker apostrophe."""
    text = text.strip()
    if text.startswith("'"):
        text = text[1:]
    return text


def _row_names(grid):
    names = []
    row = 2
    while grid.get(_address(1, row), "").strip():
        names.append(_label(grid[_address(1, row)]))
        row += 1
    return names


def _column_names(grid):
    names = []
    col = 2
    while grid.get(_address(col, 1), "").strip():
        names.append(_label(grid[_address(col, 1)]))
        col += 1
    return names


def _classify(text):
    """(kind, value) of a cell's contents: number, length (mm), angle (deg), other or text; empty -> ('empty', None)."""
    t = text.strip()
    if t.startswith("'"):
        return "text", None
    if t.startswith("="):
        t = t[1:].strip()
    if t == "":
        return "empty", None
    if NUMBER.match(t):
        v = float(t)
        return ("number", v) if math.isfinite(v) else ("nonfinite", None)
    if re.match(r"^[+-]?(nan|inf(inity)?)(?=\s|$)", t, re.I):
        return "nonfinite", None
    lead = LEADING_NUMBER.match(t)
    if lead and not math.isfinite(float(lead.group(0))):
        return "nonfinite", None
    try:
        q = FreeCAD.Units.Quantity(t)
    except Exception:
        return "text", None
    if not math.isfinite(q.Value):
        return "nonfinite", None
    unit = q.Unit
    if unit == FreeCAD.Units.Length:
        return "length", q.getValueAs("mm").Value
    if unit == FreeCAD.Units.Angle:
        return "angle", q.getValueAs("deg").Value
    if unit == FreeCAD.Units.Unit():
        return "number", q.Value
    return "other", None


def _describe(kind):
    return {"empty": "is empty", "text": "is text", "other": "has a unit other than mm or deg", "number": "is a plain number",
            "length": "is a length", "angle": "is an angle", "nonfinite": "is not a finite number"}.get(kind, kind)


def _property_kind(fp, column):
    try:
        tid = fp.getTypeIdOfProperty(column)
    except Exception:
        raise ValueError("the manager has no property %s (reload the table)" % column)
    kinds = {"App::PropertyFloat": "number", "App::PropertyLength": "length", "App::PropertyAngle": "angle",
             "App::PropertyBool": "bool", "App::PropertyDistance": "length"}
    if tid not in kinds:
        raise ValueError("the manager property %s has an unexpected type" % column)
    return kinds[tid]


def _clamps(fp, column):
    """True when the manager property of ``column`` is an App::PropertyLength, which clamps negative values to zero."""
    try:
        return fp.getTypeIdOfProperty(column) == "App::PropertyLength"
    except Exception:
        return False


def _cell_value(grid, addr, kind, clamped=False):
    """The value of a cell for a column of ``kind``, or ValueError naming the cell. ``clamped``: the column's property
    would clamp a negative length to zero, so a negative cell is refused instead of applied wrongly."""
    k, v = _classify(grid.get(addr, ""))
    if kind == "bool":
        if k == "number" and v in (0.0, 1.0):
            return bool(v)
        raise ValueError("the cell %s must be 0 or 1 (it %s)" % (addr, _describe(k) if k != "number" else "holds %r" % v))
    if k != kind:
        raise ValueError("the cell %s %s, but its column holds %s" % (addr, _describe(k), {"number": "plain numbers",
                         "length": "lengths", "angle": "angles"}[kind]))
    if clamped and kind == "length" and v < 0:
        raise ValueError("the cell %s is negative; reload the table" % addr)
    return v


# ----------------------------------------------------------------------------------------------
# column name validation
# ----------------------------------------------------------------------------------------------
def _reserved_names(doc):
    if not _RESERVED:
        tmp = doc.addObject("App::FeaturePython", "CfgScratch")
        try:
            _add_manager_properties(tmp)
            _RESERVED.append(set(tmp.PropertiesList) | {"Proxy", "Label", "Label2", "Visibility", "ExpressionEngine"})
        finally:
            doc.removeObject(tmp.Name)
    return _RESERVED[0]


def _name_problem(doc, name):
    """None when ``name`` can be a column, else a short reason. Tests exactly what FreeCAD rejects: the spreadsheet
    alias rule and the expression parser, on temporary objects that are removed again."""
    if name in _NAME_CACHE:
        return _NAME_CACHE[name]
    reason = None
    if not IDENT.match(name):
        reason = "not an identifier"
    elif name in _reserved_names(doc) or name in UNIT_LIKE:
        reason = "reserved"
    else:
        sheet = doc.addObject("Spreadsheet::Sheet", "CfgScratchSheet")
        tmp = doc.addObject("App::FeaturePython", "CfgScratch")
        try:
            try:
                sheet.setAlias("A1", name)
            except Exception:
                reason = "a unit token or cell address"
            if reason is None:
                try:
                    tmp.addProperty("App::PropertyFloat", name, "x")
                    tmp.addProperty("App::PropertyFloat", "CfgProbe", "x")
                    tmp.setExpression("CfgProbe", "%s.%s" % (tmp.Name, name))
                except Exception:
                    reason = "a unit token"
        finally:
            doc.removeObject(tmp.Name)
            doc.removeObject(sheet.Name)
    _NAME_CACHE[name] = reason
    return reason


# ----------------------------------------------------------------------------------------------
# the model of a table
# ----------------------------------------------------------------------------------------------
class _Model:
    def __init__(self, names, columns):
        self.names = names
        self.columns = columns  # [(name, kind, [value per row])]


def _build_model(doc, grid):
    """Validate a grid of contents and return its model. Raises ValueError and changes nothing."""
    columns = _column_names(grid)
    names = _row_names(grid)
    if not columns or not names:
        raise ValueError(MSG_EMPTY)
    nc, nr = len(columns), len(names)
    for a in grid:
        c, r = _split(a)
        if c == 1 and r == 1:
            continue
        if r > nr + 1 and c <= nc + 1:
            raise ValueError("the cell %s is empty, but the cell %s below it is not" % (_address(1, nr + 2), a))
        if c > nc + 1 and r <= nr + 1:
            raise ValueError("the cell %s is empty, but the cell %s after it is not" % (_address(nc + 2, 1), a))
        if c > nc + 1 or r > nr + 1:
            raise ValueError("the cell %s lies outside the table" % a)
    for what, items in (("column", columns), ("configuration", names)):
        seen = set()
        for item in items:
            if item in seen:
                raise ValueError("the %s name %s appears twice" % (what, item))
            seen.add(item)
    for col in columns:
        reason = _name_problem(doc, col)
        if reason:
            raise ValueError("the column name %s cannot be used (%s)" % (col, reason))
    out = []
    for i, col in enumerate(columns):
        c = i + 2
        kinds = [(_address(c, r), _classify(grid.get(_address(c, r), ""))) for r in range(2, nr + 2)]
        if col.startswith("Suppress"):
            kind = "bool"
        else:
            counts = {}
            for _a, (k, _v) in kinds:
                if k in ("number", "length", "angle"):
                    counts[k] = counts.get(k, 0) + 1
            if counts:  # the kind most cells have (the first of them on a tie); the cells that differ are refused
                best = max(counts.values())
                kind = next(k for _a, (k, _v) in kinds if counts.get(k) == best)
            else:
                raise ValueError("the cell %s %s" % (kinds[0][0], _describe(kinds[0][1][0])))
        values = [_cell_value(grid, addr, kind) for addr, _k in kinds]
        out.append((col, kind, values))
    return _Model(names, out)


_TYPES = {"number": "App::PropertyFloat", "length": "App::PropertyLength", "angle": "App::PropertyAngle",
          "bool": "App::PropertyBool"}


def _column_type(kind, values):
    """The property type of a column. App::PropertyLength clamps at zero, so a length column that holds a negative
    cell is an App::PropertyDistance (also a length), which does not."""
    if kind == "length" and any(v < 0 for v in values):
        return "App::PropertyDistance"
    return _TYPES[kind]


def _apply_model(cfg, model):
    """Make the manager's columns and names those of ``model``; the active name stays when it still exists."""
    old_columns = list(cfg.Columns)
    prior = cfg.Active if cfg.Active in model.names else model.names[0]
    keep = {name: kind for name, kind, _v in model.columns}
    for name in old_columns:
        if name not in keep and name in cfg.PropertiesList:
            cfg.removeProperty(name)
    for name, kind, values in model.columns:
        want = _column_type(kind, values)
        if name in cfg.PropertiesList and cfg.getTypeIdOfProperty(name) != want:
            cfg.removeProperty(name)
        if name not in cfg.PropertiesList:
            cfg.addProperty(want, name, GROUP, "Configuration column")
    cfg.Names = list(model.names)
    cfg.Columns = [name for name, _k, _v in model.columns]
    cfg.Active = list(model.names)
    cfg.Active = prior


# ----------------------------------------------------------------------------------------------
# expressions, bindings, dependents
# ----------------------------------------------------------------------------------------------
def _expressions(obj):
    out = []
    try:
        engine = obj.ExpressionEngine
    except Exception:
        return out
    for path, expr in engine:
        out.append((path.lstrip("."), str(expr)))
    return out


def _refs(cfg_name, expr):
    return re.findall(r"(?<![\w.])%s\.(\w+)" % re.escape(cfg_name), expr)


def _uses(cfg):
    """[(object, path, column)] for every expression that refers to a column of the manager."""
    out = []
    for obj in cfg.Document.Objects:
        if obj == cfg:
            continue
        for path, expr in _expressions(obj):
            for col in _refs(cfg.Name, expr):
                out.append((obj, path, col))
    return out


def _ref(cfg, column):
    return "%s.%s" % (cfg.Name, column)


def _bound_to(cfg, obj, path, column):
    for p, expr in _expressions(obj):
        if p == path and expr.strip() == _ref(cfg, column):
            return True
    return False


def _body_of(obj):
    if obj.TypeId == "PartDesign::Body":
        return obj
    try:
        parent = obj.getParentGeoFeatureGroup()
    except Exception:
        parent = None
    if parent is not None and parent.TypeId == "PartDesign::Body":
        return parent
    return getattr(obj, "_Body", None)


def _first_solid(body):
    for o in body.Group:
        if o.isDerivedFrom("PartDesign::Feature"):
            return o
    return None


def _dependents(doc, targets):
    """[(dependent, property, target)]: objects that link to a target through a sub-element name or any other link
    (a pattern's Originals), apart from the body's own bookkeeping (BaseFeature, _Body, Group, Tip, Origin)."""
    out = []
    names = {t.Name for t in targets}
    for obj in doc.Objects:
        for prop, _kind, entries in _PL._links(obj):
            if prop in LINK_PROPS_SKIP:
                continue
            if obj.TypeId == "PartDesign::Body" and prop in ("Group", "Tip", "Origin"):
                continue
            for target, subs in entries:
                if target.Name in names and target.Name != obj.Name:
                    out.append((obj, prop, target))
    return out


def _suppression_bindings(cfg):
    """{feature: column} for every feature whose Suppressed is bound to a suppression column."""
    out = {}
    columns = [c for c in cfg.Columns if c.startswith("Suppress")]
    for obj in cfg.Document.Objects:
        for path, expr in _expressions(obj):
            if path == "Suppressed" and any(expr.strip() == _ref(cfg, c) for c in columns):
                out[obj] = expr.strip().split(".", 1)[1]
    return out


def _check_dependents(doc, guarded, accepted, why):
    """Raise ValueError when a dependent of a guarded feature is not in ``accepted`` (a set of names)."""
    problems = _dependent_problems(doc, guarded, accepted)
    if problems:
        raise ValueError("%s; %s" % ("; ".join(problems), why))


def _dependent_problems(doc, guarded, accepted):
    problems = []
    for dep, prop, target in _dependents(doc, guarded):
        if dep.Name in accepted:
            continue
        problems.append("%s.%s %s %s" % (dep.Name, prop, MSG_ELEMENT, target.Name))
    return problems


def _row_problems(cfg, grid, row_name, retyping=()):
    names = _row_names(grid)
    if row_name not in names:
        return ["the table has no configuration %s" % row_name]
    row = names.index(row_name) + 2
    problems = []
    values = {}
    for i, column in enumerate(list(cfg.Columns)):
        try:
            values[column] = _cell_value(grid, _address(i + 2, row), _property_kind(cfg, column),
                                         _clamps(cfg, column) and column not in retyping)
        except ValueError as e:
            problems.append(str(e))
    bound = _suppression_bindings(cfg)
    suppressed = []
    for feature, column in bound.items():
        if values.get(column):
            suppressed.append(feature)
    for obj in cfg.Document.Objects:
        if obj not in bound and obj.isDerivedFrom("PartDesign::Feature") and "Suppressed" in obj.PropertiesList \
                and obj.Suppressed and not any(p == "Suppressed" for p, _e in _expressions(obj)):
            suppressed.append(obj)
    for feature in suppressed:
        body = _body_of(feature)
        if feature in bound and body is not None and _first_solid(body) == feature:
            problems.append("%s: the configuration %s suppresses %s" % (MSG_FIRST, row_name, feature.Name))
    if suppressed:
        accepted = {f.Name for f in suppressed}
        pairs = _dependent_problems(cfg.Document, suppressed, accepted)
        if pairs:
            problems.append("%s; the configuration %s suppresses %s" % ("; ".join(pairs), row_name,
                                                                        ", ".join(f.Name for f in suppressed)))
    return problems


# ----------------------------------------------------------------------------------------------
# public API
# ----------------------------------------------------------------------------------------------
def makeConfigurations(doc, table, name="Configurations"):
    """Validate ``table`` and create the manager. Raises ValueError (nothing is created) on a refusal."""
    if table is None or getattr(table, "TypeId", "") != "Spreadsheet::Sheet":
        raise ValueError(MSG_SHEET)
    doc.recompute()
    model = _build_model(doc, _read_grid(table))
    cfg = doc.addObject("App::FeaturePython", name)
    try:
        ConfigurationTable(cfg)
        cfg.Table = table
        _apply_model(cfg, model)
        doc.recompute()
    except Exception:
        doc.removeObject(cfg.Name)
        raise
    return cfg


def _used_columns(cfg, model):
    gone = {c for c in cfg.Columns} - {name for name, _k, _v in model.columns}
    for obj, path, column in _uses(cfg):
        if column in gone:
            raise ValueError("the column %s is used by %s.%s" % (column, obj.Name, path))


def reloadTable(cfg):
    """Take structural changes of the table (rows, columns, kinds). Returns ``checkConfigurations(cfg)``."""
    doc = cfg.Document
    model = _build_model(doc, _read_grid(_table(cfg)))
    _used_columns(cfg, model)
    _apply_model(cfg, model)
    doc.recompute()
    return checkConfigurations(cfg)


def bind(cfg, obj, prop, column):
    """Drive ``obj.prop`` by the manager's column. Never recomputes."""
    table = _table(cfg)
    if obj is None or obj == cfg or obj == table:
        raise ValueError("the manager and its table cannot be bound")
    if column not in cfg.Columns:
        raise ValueError("the table has no column %s" % column)
    if column.startswith("Suppress"):
        raise ValueError("%s: the column %s is a suppression column" % (MSG_USE_SUPPRESSION, column))
    path = prop.lstrip(".")
    if any(p == path for p, _e in _expressions(obj)):
        raise ValueError("%s.%s is %s by an expression" % (obj.Name, path, MSG_ALREADY))
    obj.setExpression(path, _ref(cfg, column))


def _check_suppression(cfg, features, column, new=False):
    """The refusals of ``bindSuppression``, without changing anything (``new``: the column is about to be added)."""
    if column not in cfg.Columns and not new:
        raise ValueError("the table has no column %s" % column)
    if not column.startswith("Suppress"):
        raise ValueError("the column %s is not a suppression column" % column)
    for f in features:
        if f is None or not f.isDerivedFrom("PartDesign::Feature") or "Suppressed" not in f.PropertiesList:
            raise ValueError("%s: %s" % (MSG_ONLY_FEATURES, getattr(f, "Name", f)))
    bodies = {_body_of(f).Name if _body_of(f) is not None else None for f in features}
    if len(bodies) != 1 or None in bodies:
        raise ValueError("the features must belong to one body")
    for f in features:
        if _first_solid(_body_of(f)) == f:
            raise ValueError("%s (%s)" % (MSG_FIRST, f.Name))
    accepted = {f.Name for f in features}
    for obj in cfg.Document.Objects:
        if _bound_to(cfg, obj, "Suppressed", column):
            accepted.add(obj.Name)
    _check_dependents(cfg.Document, features, accepted,
                      "suppress them together or bind them to %s too (suppressing %s)" % (column, ", ".join(f.Name for f in features)))
    for f in features:
        if any(p == "Suppressed" for p, _e in _expressions(f)):
            raise ValueError("%s.Suppressed is %s by an expression" % (f.Name, MSG_ALREADY))


def bindSuppression(cfg, features, column):
    """Drive ``Suppressed`` of each of ``features`` by a suppression column."""
    features = list(features)
    _check_suppression(cfg, features, column)
    for f in features:
        f.setExpression("Suppressed", _ref(cfg, column))


def _bound_bodies(cfg):
    bodies = {}
    for obj, _path, _col in _uses(cfg):
        body = _body_of(obj)
        if body is not None:
            bodies[body.Name] = body
    for obj in _suppression_bindings(cfg):
        body = _body_of(obj)
        if body is not None:
            bodies[body.Name] = body
    return bodies


def _volume(body):
    try:
        return body.Shape.Volume
    except Exception:
        return 0.0


def _check_idle(doc):
    if doc.HasPendingTransaction or FreeCAD.getActiveTransaction() is not None:
        raise ValueError(MSG_OPEN_TRANSACTION)


def _switch_failure(cfg, before, bodies, single):
    """After a recompute: the reason the present state is not acceptable, or None. ``before`` is the set of names
    that were invalid before the change, ``single`` the bodies that held one solid."""
    doc = cfg.Document
    bodies = list(bodies.values())
    for o in doc.Objects:
        if "Invalid" in o.State and (o.Name not in before or _body_of(o) in bodies):
            text = "%s is invalid" % o.Name
            if o.Name in before:
                text += "; %s was already invalid before the switch" % o.Name
            return text
    for n in sorted(single):
        b = doc.getObject(n)
        count = len(b.Shape.Solids) if b is not None else 0
        if count != 1:
            return "the body %s has %d solids" % (n, count)
    for b in bodies:
        try:
            if b.Shape.Solids and b.Shape.Volume <= NO_VOLUME:
                return "the body %s has no volume" % b.Name
        except Exception:
            pass
    return None


def _transact(doc, label, work):
    """Run ``work()`` inside one transaction; abort and restore on any exception. The caller has checked everything
    it can before this opens anything."""
    _check_idle(doc)
    if doc.UndoMode == 0:
        doc.UndoMode = 1
    doc.openTransaction(label)
    try:
        result = work()
    except BaseException:
        doc.abortTransaction()
        try:
            doc.recompute()
        except Exception:
            pass
        raise
    doc.commitTransaction()
    return result


def activate(cfg, name):
    """Make ``name`` the active configuration inside one transaction. Returns {"active", "bodies", "solids"}."""
    doc = cfg.Document
    grid = _read_grid(_table(cfg))
    if name not in _row_names(grid) or name not in list(cfg.Names):
        raise ValueError("the table has no configuration %s" % name)
    _check_idle(doc)
    problems = _row_problems(cfg, grid, name)
    if problems:
        raise ValueError("; ".join(problems))
    before = {o.Name for o in doc.Objects if "Invalid" in o.State}
    bodies = _bound_bodies(cfg)
    single = {n for n, b in bodies.items() if len(b.Shape.Solids) == 1}
    if doc.UndoMode == 0:
        doc.UndoMode = 1
    doc.openTransaction("Activate configuration %s" % name)
    failed = None
    try:
        cfg.Active = name
        doc.recompute()
        failed = _switch_failure(cfg, before, bodies, single)
    except Exception as e:
        failed = "%s is invalid (%s)" % (cfg.Name, e)
    if failed is not None:
        doc.abortTransaction()
        doc.recompute()
        raise ValueError("the configuration %s failed: %s" % (name, failed))
    doc.commitTransaction()
    now = _bound_bodies(cfg)
    return {"active": name, "bodies": {n: _volume(b) for n, b in now.items()},
            "solids": {n: len(b.Shape.Solids) for n, b in now.items()}}


def checkConfigurations(cfg):
    """Report without switching anything: bindings, per-row problems, named driving constraints that nothing drives."""
    doc = cfg.Document
    grid = _read_grid(_table(cfg))
    bindings = []
    for obj in doc.Objects:
        if obj == cfg:
            continue
        for path, expr in _expressions(obj):
            if expr.strip() in [_ref(cfg, c) for c in cfg.Columns]:
                bindings.append("%s.%s=%s" % (obj.Name, path, expr.strip().split(".", 1)[1]))
    rows = {}
    for row_name in _row_names(grid):
        rows[row_name] = _row_problems(cfg, grid, row_name)
    unbound = []
    bodies = _bound_bodies(cfg)
    for obj in doc.Objects:
        if obj.TypeId != "Sketcher::SketchObject":
            continue
        body = _body_of(obj)
        if body is None or body.Name not in bodies:
            continue
        driven = {p for p, _e in _expressions(obj)}
        for c in obj.Constraints:
            if c.Name and c.Driving and "Constraints.%s" % c.Name not in driven:
                unbound.append("%s.%s" % (obj.Name, c.Name))
    invalid = [o.Name for o in doc.Objects if "Invalid" in o.State and _body_of(o) is not None
               and _body_of(o).Name in bodies]
    return {"bindings": bindings, "rows": rows, "unbound": unbound, "invalid": invalid}


# ----------------------------------------------------------------------------------------------
# CSV
# ----------------------------------------------------------------------------------------------
def _store_text(text):
    """The text to store in a cell so that it evaluates: numbers as they are, quantities as expressions."""
    t = text.strip()
    if t == "" or t.startswith("=") or t.startswith("'"):
        return t
    if NUMBER.match(t):
        return t
    kind, _v = _classify(t)
    if kind in ("length", "angle", "other", "number"):
        return "=" + t
    return t


def _detect_delimiter(first_line):
    quoted = False
    for ch in first_line:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in DELIMITERS:
            return ch
    return ","


def _read_csv(path, delimiter):
    if delimiter is not None and delimiter not in DELIMITERS:
        raise ValueError("%s: the delimiter must be a comma, a semicolon or a tab" % MSG_UNREADABLE)
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError, TypeError) as e:
        raise ValueError("%s: %s" % (MSG_UNREADABLE, e))
    if delimiter is None:
        delimiter = _detect_delimiter(text.split("\n", 1)[0])
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
    except csv.Error as e:
        raise ValueError("%s: %s" % (MSG_UNREADABLE, e))
    rows = [row for row in rows if any(cell.strip() != "" for cell in row)]  # blank rows are not rows
    grid = {}
    for r, row in enumerate(rows, 1):
        for c, cell in enumerate(row, 1):
            text = cell.strip()
            if text != "" and delimiter != "," and r > 1 and c > 1:
                text = DECIMAL_COMMA.sub(r"\1.\2\3", text)
            if text != "":
                grid[_address(c, r)] = text
    return grid


def _write_cells(sheet, grid):
    for addr, text in grid.items():
        sheet.set(addr, text)
        c, r = _split(addr)
        if (c == 1 and r > 1) or (r == 1 and c > 1):
            if _label(sheet.getContents(addr)) != text:  # a name that the sheet read as something else
                sheet.set(addr, "'" + text)


def importTable(cfg, path, delimiter=None):
    """Replace the table's cells by the CSV file at ``path`` and reload the manager. Nothing changes on a refusal."""
    doc = cfg.Document
    sheet = _table(cfg)
    raw = _read_csv(path, delimiter)
    new = {}
    for addr, text in raw.items():
        c, r = _split(addr)
        new[addr] = text if (r == 1 or c == 1) else _store_text(text)
    model = _build_model(doc, new)
    _used_columns(cfg, model)
    old = _read_grid(sheet)
    try:
        for addr in old:
            if addr not in new:
                sheet.clear(addr)
        _write_cells(sheet, new)
        _apply_model(cfg, model)
        doc.recompute()
    except Exception:
        for addr in _read_grid(sheet):
            sheet.clear(addr)
        for addr, text in old.items():
            sheet.set(addr, text)
        doc.recompute()
        raise
    return cfg


def _fmt(value):
    return "%.15g" % value


def exportTable(cfg, path):
    """Write the table as CSV (comma, RFC 4180): lengths with mm, angles with deg, suppression cells as 0 or 1."""
    grid = _read_grid(_table(cfg))
    names = _row_names(grid)
    columns = list(cfg.Columns)
    rows = [[_label(grid.get("A1", ""))] + columns]
    for r, name in enumerate(names, 2):
        line = [name]
        for i, column in enumerate(columns):
            kind = _property_kind(cfg, column)
            addr = _address(i + 2, r)
            value = _cell_value(grid, addr, kind)
            if kind == "bool":
                line.append("1" if value else "0")
            elif kind == "length":
                line.append(_fmt(value) + " mm")
            elif kind == "angle":
                line.append(_fmt(value) + " deg")
            else:
                text = grid[addr].strip()
                line.append(text if NUMBER.match(text) else _fmt(value))
        rows.append(line)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        for line in rows:
            writer.writerow(line)
    return path


# ----------------------------------------------------------------------------------------------
# building and editing a table (slice 7b). Each public call is one transaction; the ``_...`` parts assume that a
# transaction is open and change the document only after every check that can be made beforehand has passed.
# ----------------------------------------------------------------------------------------------
MSG_NAME = "a configuration needs a name"
MSG_HAS_TABLE = "the document already has a configuration table"
MSG_ACTIVE = "the active configuration cannot be removed"
SOLID_DIMENSIONS = ("Length", "Length2", "Radius", "Size", "Angle", "Depth", "Diameter", "Value")
SKETCH_DIMENSIONS = ("Distance", "DistanceX", "DistanceY", "Radius", "Diameter", "Angle")


def managerOf(doc):
    """The document's configuration manager, or None."""
    for obj in doc.Objects:
        if obj.TypeId == "App::FeaturePython" and all(p in obj.PropertiesList for p in ("Table", "Names", "Columns", "Active")) \
                and (isinstance(getattr(obj, "Proxy", None), ConfigurationTable) or obj.getGroupOfProperty("Table") == GROUP):
            return obj
    return None


def _property_hidden(obj, prop):
    try:
        status = set(obj.getPropertyStatus(prop))
        modes = set(obj.getEditorMode(prop))
    except Exception:
        return True
    return bool(status & {"ReadOnly", "Hidden"}) or bool(modes & {"ReadOnly", "Hidden"})


def dimensions(body):
    """[(object, path, kind, value)] of what in ``body`` can be bound and is not driven by an expression yet."""
    out = []
    for obj in body.Group:
        driven = {p for p, _e in _expressions(obj)}
        if obj.TypeId == "Sketcher::SketchObject":
            for c in obj.Constraints:
                if c.Name and c.Driving and c.Type in SKETCH_DIMENSIONS and "Constraints.%s" % c.Name not in driven:
                    if c.Type == "Angle":
                        out.append((obj, "Constraints.%s" % c.Name, "angle", FreeCAD.Units.Quantity(c.Value, FreeCAD.Units.Angle).getValueAs("deg").Value))
                    else:
                        out.append((obj, "Constraints.%s" % c.Name, "length", float(c.Value)))
        elif obj.isDerivedFrom("PartDesign::Feature") and obj.TypeId != "PartDesign::Body":
            for prop in SOLID_DIMENSIONS:
                if prop not in obj.PropertiesList or prop in driven or _property_hidden(obj, prop):
                    continue
                try:
                    q = getattr(obj, prop)
                    kind, value = _quantity_kind(q)
                except Exception:
                    continue
                if kind in ("length", "angle"):
                    out.append((obj, prop, kind, value))
    return out


def _quantity_kind(q):
    """(kind, value) of an evaluated expression: length in mm, angle in deg, or a plain number."""
    if isinstance(q, FreeCAD.Units.Quantity):
        if q.Unit == FreeCAD.Units.Length:
            return "length", q.getValueAs("mm").Value
        if q.Unit == FreeCAD.Units.Angle:
            return "angle", q.getValueAs("deg").Value
        if q.Unit == FreeCAD.Units.Unit():
            return "number", float(q.Value)
        return "other", None
    if isinstance(q, (int, float)) and not isinstance(q, bool):
        return "number", float(q)
    return "other", None


def _present(obj, path):
    """(kind, value) now at ``obj.path``."""
    path = path.lstrip(".")
    try:
        q = obj.evalExpression(path)
    except Exception as e:
        raise ValueError("%s.%s cannot be read (%s)" % (obj.Name, path, e))
    kind, value = _quantity_kind(q)
    if kind == "other":
        raise ValueError("%s.%s is not a length, an angle or a number" % (obj.Name, path))
    return kind, value


def _style(kind, value):
    """The text of a cell of a column of ``kind`` that holds ``value``."""
    if kind == "length":
        return "%s mm" % _fmt(value)
    if kind == "angle":
        return "%s deg" % _fmt(value)
    return _fmt(value)


def _set_label(sheet, addr, text):
    sheet.set(addr, text)
    if _label(sheet.getContents(addr)) != text:
        sheet.set(addr, "'" + text)


def _check_new_column(doc, column, taken):
    if column in taken:
        raise ValueError("the column name %s appears twice" % column)
    reason = _name_problem(doc, column)
    if reason:
        raise ValueError("the column name %s cannot be used (%s)" % (column, reason))


def _check_free(obj, path):
    if any(p == path.lstrip(".") for p, _e in _expressions(obj)):
        raise ValueError("%s.%s is %s by an expression" % (obj.Name, path.lstrip("."), MSG_ALREADY))


def _bodies_of_items(body, items):
    bodies = {}
    if body is not None:
        bodies[body.Name] = body
    for obj, _path, _col in items:
        b = _body_of(obj)
        if b is not None:
            bodies[b.Name] = b
    return bodies


def _shape_key(body):
    try:
        s = body.Shape
        bb = s.BoundBox
        return (s.Volume, bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax, len(s.Solids))
    except Exception:
        return None


def _unchanged(before, bodies):
    for n, key in before.items():
        now = _shape_key(bodies[n])
        if key is None or now is None:
            continue
        if now[-1] != key[-1] or max(abs(a - b) / max(1.0, abs(a)) for a, b in zip(key[:-1], now[:-1])) > TOL:
            raise ValueError("the body %s would change shape (%s -> %s)" % (n, key[0], now[0]))


def createTable(body, items, name="Default"):
    """A table of one row ``name`` holding the present values of ``items`` ((object, path, column)), the manager,
    and every item bound. Returns the manager. One undo step; nothing changes on a refusal."""
    doc = body.Document
    _check_idle(doc)
    items = [(o, str(p).lstrip("."), c) for o, p, c in items]
    if not items:
        raise ValueError(MSG_EMPTY)
    if not str(name).strip():
        raise ValueError(MSG_NAME)
    if managerOf(doc) is not None:
        raise ValueError(MSG_HAS_TABLE)
    columns = {}  # column -> (kind, value)
    seen = set()
    for obj, path, col in items:
        if (obj.Name, path) in seen:
            raise ValueError("%s.%s is %s by an expression" % (obj.Name, path, MSG_ALREADY))
        seen.add((obj.Name, path))
        _check_free(obj, path)
        if col.startswith("Suppress"):
            raise ValueError("%s: the column %s is a suppression column" % (MSG_USE_SUPPRESSION, col))
        if col not in columns:
            _check_new_column(doc, col, ())
        kind, value = _present(obj, path)
        if col in columns:
            k0, v0 = columns[col]
            if k0 != kind or abs(v0 - value) > TOL * max(1.0, abs(v0)):
                raise ValueError("the column %s would hold different values (%s and %s)" % (col, _style(k0, v0), _style(kind, value)))
        else:
            columns[col] = (kind, value)
    bodies = _bodies_of_items(body, items)
    before = {n: _shape_key(b) for n, b in bodies.items()}

    def work():
        sheet = doc.addObject("Spreadsheet::Sheet", "ConfigurationTable")
        sheet.Label = "Configuration table"
        for i, (col, (kind, value)) in enumerate(columns.items()):
            _set_label(sheet, _address(i + 2, 1), col)
            sheet.set(_address(i + 2, 2), _store_text(_style(kind, value)))
        _set_label(sheet, "A2", str(name).strip())
        doc.recompute()
        cfg = doc.addObject("App::FeaturePython", "Configurations")
        ConfigurationTable(cfg)
        cfg.Table = sheet
        _apply_model(cfg, _build_model(doc, _read_grid(sheet)))
        for obj, path, col in items:
            bind(cfg, obj, path, col)
        doc.recompute()
        _unchanged(before, bodies)
        return cfg

    return _transact(doc, "Create configuration table", work)


def _append_column(cfg, column, kind, text):
    """Add a column holding ``text`` in every row. Assumes an open transaction."""
    doc = cfg.Document
    sheet = _table(cfg)
    grid = _read_grid(sheet)
    col = len(_column_names(grid)) + 2
    _set_label(sheet, _address(col, 1), column)
    for r in range(len(_row_names(grid))):
        sheet.set(_address(col, r + 2), _store_text(text))
    _apply_model(cfg, _build_model(doc, _read_grid(sheet)))


def _taken_columns(cfg):
    return set(cfg.Columns) | set(_column_names(_read_grid(_table(cfg))))


def _prepare_dimension(cfg, obj, path, column, taken):
    path = str(path).lstrip(".")
    _table(cfg)
    if obj is None or obj == cfg or obj == cfg.Table:
        raise ValueError("the manager and its table cannot be bound")
    if column.startswith("Suppress"):
        raise ValueError("%s: the column %s is a suppression column" % (MSG_USE_SUPPRESSION, column))
    _check_free(obj, path)
    _check_new_column(cfg.Document, column, taken)
    kind, value = _present(obj, path)
    return path, kind, value


def _add_dimension(cfg, obj, path, column, prepared):
    path, kind, value = prepared
    _append_column(cfg, column, kind, _style(kind, value))
    bind(cfg, obj, path, column)


def addDimension(cfg, obj, path, column):
    """A new last column holding the present value of ``obj.path`` in every row, bound to it. One undo step."""
    return addDimensions(cfg, [(obj, path, column)])


def addDimensions(cfg, items):
    """``addDimension`` for each of ``items`` ((object, path, column)) in one undo step; none on a refusal."""
    doc = cfg.Document
    _check_idle(doc)
    items = list(items)
    taken = _taken_columns(cfg)
    prepared = []
    seen = set()
    for obj, path, column in items:
        if (obj.Name, str(path).lstrip(".")) in seen:
            raise ValueError("%s.%s is %s by an expression" % (obj.Name, str(path).lstrip("."), MSG_ALREADY))
        seen.add((obj.Name, str(path).lstrip(".")))
        prepared.append(_prepare_dimension(cfg, obj, path, column, taken))
        taken.add(column)
    if not items:
        raise ValueError(MSG_EMPTY)
    bodies = _bodies_of_items(None, items)
    before = {n: _shape_key(b) for n, b in bodies.items()}

    def work():
        for (obj, path, column), prep in zip(items, prepared):
            _add_dimension(cfg, obj, path, column, prep)
        doc.recompute()
        _unchanged(before, bodies)

    _transact(doc, "Add configuration column", work)
    return cfg


def addSuppression(cfg, features, column):
    """A new last suppression column, 0 in every row, bound to ``features``. One undo step."""
    doc = cfg.Document
    _check_idle(doc)
    features = list(features)
    _table(cfg)
    if not column.startswith("Suppress"):
        raise ValueError("the column %s is not a suppression column" % column)
    _check_new_column(doc, column, _taken_columns(cfg))
    _check_suppression(cfg, features, column, new=True)
    bodies = _bodies_of_items(None, [(f, "", "") for f in features])
    before = {n: _shape_key(b) for n, b in bodies.items()}

    def work():
        _append_column(cfg, column, "bool", "0")
        bindSuppression(cfg, features, column)
        doc.recompute()
        _unchanged(before, bodies)

    _transact(doc, "Add suppression column", work)
    return cfg


def _new_name(cfg, name):
    name = str(name).strip()
    if not name:
        raise ValueError(MSG_NAME)
    if name in _row_names(_read_grid(_table(cfg))) or name in list(cfg.Names):
        raise ValueError("the configuration name %s appears twice" % name)
    return name


def addConfiguration(cfg, name, source=None):
    """A new last row, a copy of row ``source`` (the active one when None). Does not switch. One undo step."""
    doc = cfg.Document
    _check_idle(doc)
    sheet = _table(cfg)
    grid = _read_grid(sheet)
    name = _new_name(cfg, name)
    names = _row_names(grid)
    source = cfg.Active if source is None else source
    if source not in names:
        raise ValueError("the table has no configuration %s" % source)
    src = names.index(source) + 2
    new = len(names) + 2
    ncols = len(_column_names(grid))

    def work():
        _set_label(sheet, _address(1, new), name)
        for c in range(2, ncols + 2):
            text = grid.get(_address(c, src))
            if text is not None:
                sheet.set(_address(c, new), text)
        _apply_model(cfg, _build_model(doc, _read_grid(sheet)))
        doc.recompute()

    # validate the grid that will result before anything is written
    trial = dict(grid)
    trial[_address(1, new)] = name
    for c in range(2, ncols + 2):
        if _address(c, src) in grid:
            trial[_address(c, new)] = grid[_address(c, src)]
    _build_model(doc, trial)
    _transact(doc, "Add configuration %s" % name, work)
    return cfg


def removeConfiguration(cfg, name):
    """Remove row ``name`` and close the gap. One undo step."""
    doc = cfg.Document
    _check_idle(doc)
    sheet = _table(cfg)
    grid = _read_grid(sheet)
    names = _row_names(grid)
    if name not in names or name not in list(cfg.Names):
        raise ValueError("the table has no configuration %s" % name)
    if name == cfg.Active:
        raise ValueError(MSG_ACTIVE)
    gone = names.index(name) + 2
    last = len(names) + 1
    ncols = len(_column_names(grid))

    def work():
        for r in range(gone, last):
            for c in range(1, ncols + 2):
                text = grid.get(_address(c, r + 1))
                if text is None:
                    sheet.clear(_address(c, r))
                else:
                    sheet.set(_address(c, r), text)
        for c in range(1, ncols + 2):
            sheet.clear(_address(c, last))
        _apply_model(cfg, _build_model(doc, _read_grid(sheet)))
        doc.recompute()

    _transact(doc, "Remove configuration %s" % name, work)
    return cfg


def _typed_text(kind, text):
    """The cell text for what the user typed: a bare number gets the unit of its column."""
    t = str(text).strip()
    if kind == "length" and NUMBER.match(t):
        t += " mm"
    elif kind == "angle" and NUMBER.match(t):
        t += " deg"
    return _store_text(t)


def setCell(cfg, name, column, text):
    """Write one cell. On the active row the result must pass the checks of ``activate``. One undo step."""
    doc = cfg.Document
    _check_idle(doc)
    sheet = _table(cfg)
    grid = _read_grid(sheet)
    names = _row_names(grid)
    if name not in names or name not in list(cfg.Names):
        raise ValueError("the table has no configuration %s" % name)
    if column not in list(cfg.Columns):
        raise ValueError("the table has no column %s" % column)
    kind = _property_kind(cfg, column)
    addr = _address(list(cfg.Columns).index(column) + 2, names.index(name) + 2)
    new_text = _typed_text(kind, text)
    if new_text == grid.get(addr, ""):
        return cfg
    active = name == cfg.Active
    trial = dict(grid)
    if new_text == "":
        trial.pop(addr, None)
    else:
        trial[addr] = new_text
    try:
        _cell_value(trial, addr, kind)  # the kind only: a negative length retypes the column below
    except ValueError as e:
        raise ValueError(("the configuration %s failed: %s" % (name, e)) if active else str(e))
    if active:
        _check_idle(doc)
        problems = _row_problems(cfg, trial, name, retyping=(column,))
        if problems:
            raise ValueError("the configuration %s failed: %s" % (name, "; ".join(problems)))
        before = {o.Name for o in doc.Objects if "Invalid" in o.State}
        bodies = _bound_bodies(cfg)
        single = {n for n, b in bodies.items() if len(b.Shape.Solids) == 1}

    want = None
    if kind == "length":
        col = list(cfg.Columns).index(column) + 2
        values = []
        for r in range(2, len(names) + 2):
            try:
                values.append(_cell_value(trial, _address(col, r), "length"))
            except ValueError:
                pass
        want = _column_type("length", values)
        if cfg.getTypeIdOfProperty(column) == want:
            want = None

    def work():
        if new_text == "":
            sheet.clear(addr)
        else:
            sheet.set(addr, new_text)
        if want is not None:
            cfg.removeProperty(column)
            cfg.addProperty(want, column, GROUP, "Configuration column")
        cfg.touch()
        doc.recompute()
        if active:
            failed = _switch_failure(cfg, before, bodies, single)
            if failed is not None:
                raise ValueError("the configuration %s failed: %s" % (name, failed))

    try:
        _transact(doc, "Set %s of %s" % (column, name), work)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("the configuration %s failed: %s is invalid (%s)" % (name, cfg.Name, e))
    return cfg


def importTableStep(cfg, path, delimiter=None):
    """``importTable`` as one undo step ("Import configuration table"); nothing changes on a refusal."""
    doc = cfg.Document
    _check_idle(doc)
    return _transact(doc, "Import configuration table", lambda: importTable(cfg, path, delimiter))
