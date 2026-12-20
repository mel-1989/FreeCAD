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
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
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
            value = _cell_value(grid, _address(i + 2, row), kind)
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
        return "number", float(t)
    try:
        q = FreeCAD.Units.Quantity(t)
    except Exception:
        return "text", None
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
            "length": "is a length", "angle": "is an angle"}.get(kind, kind)


def _property_kind(fp, column):
    try:
        tid = fp.getTypeIdOfProperty(column)
    except Exception:
        raise ValueError("the manager has no property %s (reload the table)" % column)
    kinds = {"App::PropertyFloat": "number", "App::PropertyLength": "length", "App::PropertyAngle": "angle",
             "App::PropertyBool": "bool"}
    if tid not in kinds:
        raise ValueError("the manager property %s has an unexpected type" % column)
    return kinds[tid]


def _cell_value(grid, addr, kind):
    """The value of a cell for a column of ``kind``, or ValueError naming the cell."""
    k, v = _classify(grid.get(addr, ""))
    if kind == "bool":
        if k == "number" and v in (0.0, 1.0):
            return bool(v)
        raise ValueError("the cell %s must be 0 or 1 (it %s)" % (addr, _describe(k) if k != "number" else "holds %r" % v))
    if k != kind:
        raise ValueError("the cell %s %s, but its column holds %s" % (addr, _describe(k), {"number": "plain numbers",
                         "length": "lengths", "angle": "angles"}[kind]))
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


def _apply_model(cfg, model):
    """Make the manager's columns and names those of ``model``; the active name stays when it still exists."""
    old_columns = list(cfg.Columns)
    prior = cfg.Active if cfg.Active in model.names else model.names[0]
    keep = {name: kind for name, kind, _v in model.columns}
    for name in old_columns:
        if name not in keep and name in cfg.PropertiesList:
            cfg.removeProperty(name)
    for name, kind, _v in model.columns:
        if name in cfg.PropertiesList and cfg.getTypeIdOfProperty(name) != _TYPES[kind]:
            cfg.removeProperty(name)
        if name not in cfg.PropertiesList:
            cfg.addProperty(_TYPES[kind], name, GROUP, "Configuration column")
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


def _row_problems(cfg, grid, row_name):
    names = _row_names(grid)
    if row_name not in names:
        return ["the table has no configuration %s" % row_name]
    row = names.index(row_name) + 2
    problems = []
    values = {}
    for i, column in enumerate(list(cfg.Columns)):
        try:
            values[column] = _cell_value(grid, _address(i + 2, row), _property_kind(cfg, column))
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


def bindSuppression(cfg, features, column):
    """Drive ``Suppressed`` of each of ``features`` by a suppression column."""
    features = list(features)
    if column not in cfg.Columns:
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

