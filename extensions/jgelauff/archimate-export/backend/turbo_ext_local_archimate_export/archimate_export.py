"""Exports the Turbo EA repository to the ArchiMate Exchange File Format.

Only ``app.services.extensions.sdk`` is imported; everything else is the
standard library.

Important: the SDK bridge ``ctx.data.get_card_types()`` / ``get_relation_types()``
does NOT return the ArchiMate mapping (``data_service._card_type_to_dict`` has
no ``archimate_element``). The mapping therefore comes from the core endpoints
``/api/v1/metamodel/types`` and ``/api/v1/metamodel/relation-types``, which the
frontend fetches with the ``api`` client and posts along as the request body.

Diagrams: the SDK has no diagrams bridge (no ``core.diagrams.read`` grant), so
the frontend fetches the diagram list and payloads with its own session and
posts them along too. Only when the user ticks "Export diagrams as views".
"""
from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.services.extensions.sdk import (
    ExtensionContext,
    ExtensionJob,
    ExtensionMigration,
    get_current_user,
    require_permission,
)

KEY = "local-jgelauff--archimate-export"
EXPORT = f"ext.{KEY}.export"

ARCHIMATE_NS = "http://www.opengroup.org/xsd/archimate/3.0/"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
SCHEMA_LOCATION = (
    "http://www.opengroup.org/xsd/archimate/3.0/ "
    "https://www.opengroup.org/xsd/archimate/3.1/archimate3_Model.xsd"
)

ET.register_namespace("xsi", XSI_NS)

router = APIRouter()
_state: dict[str, Any] = {"ctx": None}

_CARD_RE = re.compile(r"[0-9a-fA-F-]{36}")

# --- Card link property -------------------------------------------------------
#
# Since 0.6.0 every exported element (a Turbo EA card) carries a property with
# the link to its card in the Turbo EA web UI:
#   <propertyDefinitions><propertyDefinition identifier="prop-turboea-card"
#       name="Turbo EA card" type="string"/></propertyDefinitions>
#   <element ...><name>…</name><properties><property
#       propertyDefinitionRef="prop-turboea-card"><value>
#       https://ea.example/cards/<uuid></value></property></properties></element>
# The base URL comes from the frontend (window.location.origin); without it
# the value is the relative path /cards/<uuid>.

CARD_LINK_PROP_ID = "prop-turboea-card"
CARD_LINK_PROP_NAME = "Turbo EA card"

# --- ArchiMate stencils on a DrawIO canvas ------------------------------------
#
# Turbo EA's diagram editor can use the draw.io ArchiMate 4 (and 3) stencils
# without a card behind the shape. The style then carries the element type:
#   shape=mxgraph.archimate4.element;appType=product;archiDomain=business;
# The appType alone is often not enough (collab, interface, passive, serv,
# proc, func, event depend on the domain), so the tables below map both.
# These helpers are only used when the user ticks the extra option "ArchiMate
# shapes without a card as elements"; the default export leaves such shapes
# as plain Container nodes.

_ARCH4_PREFIX = "mxgraph.archimate4."
_ARCH3_PREFIX = "mxgraph.archimate3."

# appType -> element type, either a single name or per archiDomain.
_ARCH4_APPTYPE: dict[str, Any] = {
    "role": "BusinessRole",
    "collab": {
        "application": "ApplicationCollaboration",
        "technology": "TechnologyCollaboration",
        "default": "BusinessCollaboration",
    },
    "path": "Path",
    "serv": {
        "application": "ApplicationService",
        "technology": "TechnologyService",
        "default": "BusinessService",
    },
    "proc": {
        "application": "ApplicationProcess",
        "technology": "TechnologyProcess",
        "default": "BusinessProcess",
    },
    "func": {
        "application": "ApplicationFunction",
        "technology": "TechnologyFunction",
        "default": "BusinessFunction",
    },
    "event": {
        "application": "ApplicationEvent",
        "technology": "TechnologyEvent",
        "implementation": "ImplementationEvent",
        "default": "BusinessEvent",
    },
    "grouping": "Grouping",
    "location": "Location",
    "driver": "Driver",
    "assess": "Assessment",
    "goal": "Goal",
    "outcome": "Outcome",
    "principle": "Principle",
    "requirement": "Requirement",
    "meaning": "Meaning",
    "amValue": "Value",
    "resource": "Resource",
    "capability": "Capability",
    "valueStream": "ValueStream",
    "course": "CourseOfAction",
    "actor": "BusinessActor",
    "interface": {
        "business": "BusinessInterface",
        "technology": "TechnologyInterface",
        "default": "ApplicationInterface",
    },
    "interface2": {
        "business": "BusinessInterface",
        "technology": "TechnologyInterface",
        "default": "ApplicationInterface",
    },
    "passive": {
        "application": "DataObject",
        "technology": "Material",
        "default": "BusinessObject",
    },
    "product": "Product",
    "comp": "ApplicationComponent",
    "node": "Node",
    "device": "Device",
    "sysSw": "SystemSoftware",
    "netw": "CommunicationNetwork",
    "distribution": "DistributionNetwork",
    "equipment": "Equipment",
    "facility": "Facility",
    "artifact": "Artifact",
    "material": "Material",
    "workPackage": "WorkPackage",
    "deliverable": "Deliverable",
    "plateau": "Plateau",
}

# ArchiMate 3 stencil shape suffix -> element type (domain-aware where needed,
# the same shape names/values as the ArchiMate 4 appType names).
_ARCH3_SHAPE: dict[str, str] = {
    "role": "role",
    "collaboration": "collab",
    "path": "path",
    "service": "serv",
    "process": "proc",
    "function": "func",
    "event": "event",
    "grouping": "grouping",
    "locationIcon": "location",
    "driver": "driver",
    "assess": "assess",
    "goal": "goal",
    "outcome": "outcome",
    "principle": "principle",
    "requirement": "requirement",
    "meaning": "meaning",
    "value": "amValue",
    "resource": "resource",
    "capability": "capability",
    "valueStream": "valueStream",
    "course": "course",
    "actor": "actor",
    "interface": "interface",
    "businessObject": "passive",
    "product": "product",
    "component": "comp",
    "node": "node",
    "device": "device",
    "sysSw": "sysSw",
    "network": "netw",
    "equipment": "equipment",
    "facility": "facility",
    "distribution": "distribution",
    "material": "material",
    "workPackage": "workPackage",
    "deliverable": "deliverable",
    "plateau": "plateau",
}


def _card_link(base_url: str, card_id: str) -> str:
    """The Turbo EA web UI link of a card: <base>/cards/<card-id>."""
    base = (base_url or "").rstrip("/")
    return f"{base}/cards/{card_id}" if base else f"/cards/{card_id}"


def _add_card_link_property(
    element: ET.Element, base_url: str, card_id: str
) -> None:
    """Add <properties><property propertyDefinitionRef=…><value>…</value>.

    The exchange XSD puts <properties> after <name>/<documentation>.
    """
    props = element.find("properties")
    if props is None:
        props = ET.SubElement(element, "properties")
    prop = ET.SubElement(
        props, "property", {"propertyDefinitionRef": CARD_LINK_PROP_ID}
    )
    ET.SubElement(prop, "value").text = _card_link(base_url, card_id)


def _style_dict(style: str) -> dict[str, str]:
    """Parse a draw.io style string ('a=b;c=d;') into a dict."""
    out: dict[str, str] = {}
    for part in (style or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _resolve_element(key: str, domain: str) -> str | None:
    kind = _ARCH4_APPTYPE.get(key)
    if kind is None:
        return None
    if isinstance(kind, str):
        return kind
    return kind.get(domain) or kind.get("default")


def _stencil_element(style: str) -> str | None:
    """The ArchiMate element type of a draw.io ArchiMate stencil, or None.

    Returns None for a non-ArchiMate shape (a plain rectangle, a layer box, a
    text label) and for an ArchiMate stencil we cannot name reliably (the
    generic 'appType=generic' box).
    """
    st = _style_dict(style)
    shape = st.get("shape", "")
    domain = st.get("archiDomain", "")
    if shape == _ARCH4_PREFIX + "element":
        app = st.get("appType", "")
        if not app or app == "generic":
            return None
        return _resolve_element(app, domain)
    if shape.startswith(_ARCH4_PREFIX):
        suffix = shape[len(_ARCH4_PREFIX):]
        if suffix in _ARCH4_APPTYPE:
            return _resolve_element(suffix, domain)
        return None
    if shape.startswith(_ARCH3_PREFIX):
        suffix = shape[len(_ARCH3_PREFIX):]
        key = _ARCH3_SHAPE.get(suffix)
        if key is None:
            return None
        return _resolve_element(key, domain)
    return None


def _ctx() -> ExtensionContext:
    ctx = _state.get("ctx")
    if ctx is None:
        raise HTTPException(status_code=503, detail="Extension has not started yet")
    return ctx


# --- helpers --------------------------------------------------------------

def _attr(obj: Any, *names: str) -> Any:
    """Read a field of a dataclass, object or dict, trying several names."""
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            return getattr(obj, name)
    return None


def _camel(kebab: str | None) -> str | None:
    """'application-component' -> 'ApplicationComponent'; 'association-directed' -> 'Association'.

    The values in the metamodel are kebab-case ids from the ArchiMate 4 library
    (``services/archimate.py``); the exchange format uses CamelCase ``xsi:type``
    names. The directed variant ``association-directed`` falls under
    ``Association`` in the exchange format.
    """
    if not kebab:
        return None
    value = str(kebab).strip()
    if value == "association-directed":
        return "Association"
    parts = [p for p in value.replace("_", "-").split("-") if p]
    if not parts:
        return None
    return "".join(p[0].upper() + p[1:] for p in parts)


def _type_element(t: dict[str, Any], subtype: str | None) -> str | None:
    """The ArchiMate element for a card type, with the subtype mapping first."""
    if subtype:
        for st in t.get("subtypes") or []:
            if isinstance(st, dict) and st.get("key") == subtype:
                if st.get("archimate_element"):
                    return _camel(st["archimate_element"])
                break
    return _camel(t.get("archimate_element"))


def _rel_relationship(r: dict[str, Any]) -> tuple[str | None, bool]:
    """(ArchiMate relationship, invert?) for a relation type."""
    return (
        _camel(r.get("archimate_relationship")),
        bool(r.get("archimate_inverse", False)),
    )


async def _all_cards(ctx: ExtensionContext, include_archived: bool) -> list[Any]:
    """All cards, fetched page by page (max 500 per page)."""
    cards: list[Any] = []
    page = 1
    page_size = 500
    while True:
        res = await ctx.data.search_cards(
            include_archived=include_archived, page=page, page_size=page_size
        )
        items = list(_attr(res, "items", "results", "cards", "data") or [])
        cards.extend(items)
        total = _attr(res, "total")
        if len(items) < page_size:
            break
        if total is not None and len(cards) >= total:
            break
        page += 1
        if page > 1000:  # safety net
            break
    return cards


async def _all_relations(ctx: ExtensionContext, card_ids: list[str]) -> list[Any]:
    """All relations of the given cards, in batches of 500 (the SDK limit)."""
    out: dict[str, Any] = {}
    for start in range(0, len(card_ids), 500):
        batch = card_ids[start : start + 500]
        for rel in await ctx.data.get_relations_for(batch):
            rid = _attr(rel, "id")
            if rid is not None:
                out[str(rid)] = rel
    return list(out.values())


# --- DrawIO -> ArchiMate views ----------------------------------------------
#
# Turbo EA stores a diagram as DrawIO XML in diagrams.data.xml; a card on the
# canvas is an <object cardId="<uuid>" cardType="..."> wrapping an <mxCell
# vertex="1">, a relation line an <object relationType="..."> wrapping an
# <mxCell edge="1" source="..." target="...">. The XML comes both as
# <mxfile><diagram><mxGraphModel>… and as a bare <mxGraphModel>.


def _ncname(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]", "_", raw)
    return s if re.match(r"[A-Za-z_]", s) else "_" + s


def _plain_text(raw: str | None) -> str:
    return re.sub(r"<[^>]+>", " ", raw or "").replace("&nbsp;", " ").strip()


def _geom(cell: ET.Element) -> tuple[float, float, float, float] | None:
    g = cell.find("mxGeometry")
    if g is None or g.get("relative") == "1":
        return None
    try:
        return (
            float(g.get("x") or 0),
            float(g.get("y") or 0),
            float(g.get("width") or 0),
            float(g.get("height") or 0),
        )
    except ValueError:
        return None


_XML_DECL = re.compile(r"^\s*(?:<\?xml[^>]*\?>\s*)?", re.IGNORECASE)


def _safe_parse(xml: str) -> ET.Element:
    """Parse diagram XML into an Element, without DTD or entity expansion.

    A diagram's XML comes from the repository, so it is parsed as data only.
    The document is fed to expat with a DOCTYPE handler that refuses any DTD
    and parameter-entity parsing switched off; internal entities therefore
    never expand and nothing external is ever fetched. Diagram XML written by
    Turbo EA never carries a DTD, so normal payloads are unaffected.
    """
    builder = ET.TreeBuilder()
    parser = expat.ParserCreate()

    def _no_doctype(*_args: Any) -> None:
        raise ET.ParseError("DTD declarations are not accepted in diagram XML")

    parser.StartDoctypeDeclHandler = _no_doctype
    parser.EntityDeclHandler = _no_doctype
    parser.UnparsedEntityDeclHandler = _no_doctype
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartElementHandler = builder.start
    parser.EndElementHandler = builder.end
    parser.CharacterDataHandler = builder.data
    try:
        parser.Parse(xml, True)
    except expat.ExpatError as exc:
        raise ET.ParseError(str(exc)) from exc
    root = builder.close()
    if root is None:
        raise ET.ParseError("empty document")
    return root


def _parse_pages(xml: str) -> list[tuple[str, ET.Element]]:
    """[(page name, <root>)] for every uncompressed page a diagram carries."""
    if not xml or not xml.strip():
        return []
    if "<mxfile" in xml:
        try:
            root = _safe_parse(xml)
        except ET.ParseError:
            return []
        out: list[tuple[str, ET.Element]] = []
        for d in root.iter("diagram"):
            gm = d.find("mxGraphModel")
            if gm is None:
                continue  # compressed page: not read here
            r = gm.find("root")
            if r is not None:
                out.append((d.get("name") or "Page", r))
        return out
    if "<mxGraphModel" in xml:
        try:
            gm = _safe_parse(xml)
        except ET.ParseError:
            return []
        r = gm.find("root")
        return [("Page", r)] if r is not None else []
    return []


def _collect_cells(root: ET.Element) -> list[dict[str, Any]]:
    """Every cell of a page: a plain mxCell or the mxCell inside an <object>."""
    cells: list[dict[str, Any]] = []
    for child in root:
        if child.tag == "mxCell":
            cells.append({"id": child.get("id"), "cell": child, "obj": None})
        elif child.tag == "object":
            cell = child.find("mxCell")
            if cell is not None and (child.get("id") or cell.get("id")):
                cells.append(
                    {"id": child.get("id") or cell.get("id"), "cell": cell, "obj": child}
                )
    return cells


def _abs_xy(cells: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    """Absolute top-left of every vertex cell (parent offsets summed)."""
    by_id = {c["id"]: c for c in cells}
    out: dict[str, tuple[float, float]] = {}

    def xy(cid: str, seen: frozenset[str]) -> tuple[float, float]:
        if cid in out:
            return out[cid]
        c = by_id.get(cid)
        if c is None or cid in seen:
            return 0.0, 0.0
        g = _geom(c["cell"])
        bx = by = 0.0
        parent = c["cell"].get("parent")
        if parent in by_id and by_id[parent]["cell"].get("vertex") == "1":
            bx, by = xy(parent, seen | {cid})
        x, y = (g[0], g[1]) if g else (0.0, 0.0)
        out[cid] = (bx + x, by + y)
        return out[cid]

    for c in cells:
        if c["cell"].get("vertex") == "1":
            xy(c["id"], frozenset())
    return out


def _build_view(
    diagram: dict[str, Any],
    page_name: str,
    root: ET.Element,
    exported: set[str],
    rel_by_pair: dict[tuple[str, str, str], str],
    inverse_types: set[str],
    counters: dict[str, int],
    page_index: int = 0,
    elements_el: ET.Element | None = None,
    loose_archimate: bool = False,
) -> ET.Element:
    """One <view xsi:type="Diagram"> for a single DrawIO page.

    Note: the exchange XSD has no ``name`` *attribute* on <view>; the name is
    a child element.
    """
    did = str(diagram.get("id") or "diagram")
    dname = str(diagram.get("name") or "")
    slug = _ncname(did)
    cells = _collect_cells(root)
    absxy = _abs_xy(cells)

    view_id = "view-" + slug + ("" if page_index == 0 else f"-p{page_index}")
    view = ET.SubElement(
        ET.Element("__views"),
        "view",
        {"xsi:type": "Diagram", "identifier": view_id},
    )
    display = dname if page_name in ("Page", "Page-1") else f"{dname} \u2013 {page_name}"
    ET.SubElement(view, "name").text = display

    node_by_cell: dict[str, str] = {}
    card_by_cell: dict[str, str] = {}

    for c in cells:
        cell, obj = c["cell"], c["obj"]
        # the two root cells 0 and 1 are the DrawIO layer scaffolding
        if cell.get("vertex") != "1" or cell.get("parent") == "0" or c["id"] in ("0", "1"):
            continue
        geo = _geom(cell)
        if geo is None:
            continue
        _, _, w, h = geo
        ax, ay = absxy.get(c["id"], (geo[0], geo[1]))
        card_id = obj.get("cardId") if obj is not None else None
        nid = "vn-" + _ncname(f"{slug}-p{page_index}-{c['id']}")
        common = {
            "identifier": nid,
            "x": str(max(0, round(ax))),
            "y": str(max(0, round(ay))),
            "w": str(max(1, round(w))),
            "h": str(max(1, round(h))),
        }
        if card_id and _CARD_RE.fullmatch(card_id):
            if card_id not in exported:
                # card of a hidden type or archived: a dangling elementRef
                # would make the XML invalid
                counters["skipped_nodes"] += 1
                continue
            ET.SubElement(
                view,
                "node",
                {"xsi:type": "Element", "elementRef": "id-" + card_id, **common},
            )
            card_by_cell[c["id"]] = card_id
        else:
            style = cell.get("style") or ""
            elem_type = _stencil_element(style) if loose_archimate else None
            if elem_type and elements_el is not None:
                # An ArchiMate stencil on the canvas without a Turbo EA card
                # behind it. With the extra option ticked it becomes a real
                # element of the model (synthetic identifier, name from the
                # shape) so the view shows the right ArchiMate symbol.
                label = _plain_text(
                    cell.get("value") or (obj.get("label") if obj is not None else "")
                )
                el_id = "shape-" + _ncname(f"{slug}-p{page_index}-{c['id']}")
                el = ET.SubElement(
                    elements_el,
                    "element",
                    {"identifier": el_id, f"{{{XSI_NS}}}type": elem_type},
                )
                ET.SubElement(el, "name").text = label or elem_type
                ET.SubElement(
                    view,
                    "node",
                    {"xsi:type": "Element", "elementRef": el_id, **common},
                )
                counters["loose_archimate"] += 1
            else:
                node = ET.SubElement(view, "node", {"xsi:type": "Container", **common})
                label = _plain_text(
                    cell.get("value") or (obj.get("label") if obj is not None else "")
                )
                if label:
                    ET.SubElement(node, "label").text = label
        node_by_cell[c["id"]] = nid
        counters["nodes"] += 1

    for c in cells:
        cell, obj = c["cell"], c["obj"]
        if cell.get("edge") != "1":
            continue
        src, tgt = cell.get("source"), cell.get("target")
        if src not in node_by_cell or tgt not in node_by_cell:
            counters["skipped_edges"] += 1
            continue
        cid = "vc-" + _ncname(f"{slug}-p{page_index}-{c['id']}")
        rel_type = obj.get("relationType") if obj is not None else None
        ref = None
        conn_src, conn_tgt = node_by_cell[src], node_by_cell[tgt]
        if rel_type:
            sc, tc = card_by_cell.get(src), card_by_cell.get(tgt)
            if sc and tc:
                # De opgeslagen relatie loopt source_id -> target_id zoals op de
                # tekening. archimate_inverse betekent dat de ArchiMate-richting
                # in <relationships> omgekeerd is; de connection volgt die
                # ArchiMate-richting.
                ref = rel_by_pair.get((rel_type, sc, tc))
                if ref and rel_type in inverse_types:
                    conn_src, conn_tgt = conn_tgt, conn_src
        common = {"identifier": cid, "source": conn_src, "target": conn_tgt}
        if ref:
            ET.SubElement(
                view,
                "connection",
                {"xsi:type": "Relationship", "relationshipRef": "rel-" + ref, **common},
            )
            counters["connections"] += 1
        else:
            conn = ET.SubElement(view, "connection", {"xsi:type": "Line", **common})
            label = _plain_text(obj.get("label") if obj is not None else "")
            if label:
                ET.SubElement(conn, "label").text = label
            counters["lines"] += 1
    counters["views"] += 1
    return view


def add_views(
    model: ET.Element,
    diagrams: list[dict[str, Any]],
    relationships: list[dict[str, Any]],
    relation_types: dict[str, dict[str, Any]],
    *,
    only_archimate_notation: bool = False,
    loose_archimate_as_elements: bool = False,
) -> dict[str, Any]:
    """Add <views><diagrams> to ``model`` for the given diagrams.

    ``diagrams`` are the payloads of GET /api/v1/diagrams/{id}: {id, name, data}.
    ``relationships`` the exported relations as dicts with id/type/source_id/
    target_id. Returns the counters for the report.

    With ``loose_archimate_as_elements`` a draw.io ArchiMate stencil that has
    no Turbo EA card behind it becomes an element of the model (synthetic
    identifier ``shape-...``) instead of a plain Container node. Off by default.
    """
    exported = {el.get("identifier", "")[3:] for el in model.iter("element")}
    in_model = {r.get("identifier", "") for r in model.iter("relationship")}
    elements_el = model.find("elements")
    if elements_el is None:
        elements_el = ET.SubElement(model, "elements")

    rel_by_pair: dict[tuple[str, str, str], str] = {}
    for r in relationships:
        rid = str(r.get("id"))
        if "rel-" + rid in in_model:
            rel_by_pair.setdefault(
                (str(r.get("type")), str(r.get("source_id")), str(r.get("target_id"))), rid
            )
    inverse = {
        str(k) for k, t in relation_types.items() if t.get("archimate_inverse") is True
    }

    counters = {
        "views": 0,
        "nodes": 0,
        "connections": 0,
        "lines": 0,
        "skipped_nodes": 0,
        "skipped_edges": 0,
        "skipped_diagrams": 0,
        "loose_archimate": 0,
    }

    views_el = model.find("views")
    if views_el is None:
        views_el = ET.SubElement(model, "views")
    diagrams_el = views_el.find("diagrams")
    if diagrams_el is None:
        diagrams_el = ET.SubElement(views_el, "diagrams")

    for dg in diagrams:
        data = dg.get("data") or {}
        if only_archimate_notation and data.get("notation") != "archimate":
            counters["skipped_diagrams"] += 1
            continue
        pages = _parse_pages(str(data.get("xml") or ""))
        for idx, (pname, pagina) in enumerate(pages):
            diagrams_el.append(
                _build_view(
                    dg, pname, pagina, exported, rel_by_pair, inverse, counters, idx,
                    elements_el=elements_el,
                    loose_archimate=loose_archimate_as_elements,
                )
            )
    return counters


# --- XML building ---------------------------------------------------------

def build_model(
    *,
    name: str,
    cards: list[Any],
    relations: list[Any],
    card_types: dict[str, dict[str, Any]],
    relation_types: dict[str, dict[str, Any]],
    diagrams: list[dict[str, Any]] | None = None,
    include_diagrams: bool = False,
    diagrams_archimate_only: bool = False,
    diagrams_loose_archimate: bool = False,
    base_url: str = "",
    card_link_property: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Build the XML. Returns (xml, report); the report counts and reports gaps.

    With ``card_link_property`` (default on since 0.6.0) every exported element
    gets a property ``prop-turboea-card`` holding the link to its card:
    ``<base_url>/cards/<card-id>``. ``base_url`` is the Turbo EA origin the
    frontend sends along (window.location.origin); empty gives the relative
    path ``/cards/<card-id>``.
    """
    model = ET.Element(
        "model",
        {
            "xmlns": ARCHIMATE_NS,
            f"{{{XSI_NS}}}schemaLocation": SCHEMA_LOCATION,
            "identifier": f"tea-{uuid.uuid4()}",
        },
    )
    ET.SubElement(model, "name").text = name or "Turbo EA export"

    elements = ET.SubElement(model, "elements")
    exported: set[str] = set()
    unmapped_types: set[str] = set()
    for card in cards:
        ctype = _attr(card, "type") or ""
        subtype = _attr(card, "subtype")
        type_name = _type_element(card_types.get(ctype, {}), subtype)
        if type_name is None:
            unmapped_types.add(ctype)
            continue
        card_id = str(_attr(card, "id"))
        el = ET.SubElement(
            elements,
            "element",
            {"identifier": f"id-{card_id}", f"{{{XSI_NS}}}type": type_name},
        )
        ET.SubElement(el, "name").text = str(_attr(card, "name") or "")
        if _attr(card, "description"):
            ET.SubElement(el, "documentation").text = str(_attr(card, "description"))
        if card_link_property:
            _add_card_link_property(el, base_url, card_id)
        exported.add(card_id)

    rels = ET.SubElement(model, "relationships")
    unmapped_relations: set[str] = set()
    count_rels = 0
    for rel in relations:
        rtype = _attr(rel, "type") or ""
        rel_name, inverse = _rel_relationship(relation_types.get(rtype, {}))
        source = str(_attr(rel, "source_id", "source", "from_id", "from") or "")
        target = str(_attr(rel, "target_id", "target", "to_id", "to") or "")
        if rel_name is None:
            unmapped_relations.add(rtype)
            continue
        if source not in exported or target not in exported:
            continue  # card not exported (e.g. hidden type or archived)
        if inverse:
            source, target = target, source
        rel_el = ET.SubElement(
            rels,
            "relationship",
            {
                "identifier": f"rel-{_attr(rel, 'id')}",
                "source": f"id-{source}",
                "target": f"id-{target}",
                f"{{{XSI_NS}}}type": rel_name,
            },
        )
        ET.SubElement(rel_el, "name").text = str(_attr(rel, "description") or "")
        count_rels += 1

    view_report: dict[str, Any] | None = None
    if card_link_property and exported:
        prop_defs = ET.SubElement(model, "propertyDefinitions")
        pd = ET.SubElement(
            prop_defs,
            "propertyDefinition",
            {"identifier": CARD_LINK_PROP_ID, "type": "string"},
        )
        ET.SubElement(pd, "name").text = CARD_LINK_PROP_NAME
    if include_diagrams:
        rel_dicts = [
            {
                "id": str(_attr(rel, "id")),
                "type": _attr(rel, "type") or "",
                "source_id": _attr(rel, "source_id", "source", "from_id", "from"),
                "target_id": _attr(rel, "target_id", "target", "to_id", "to"),
            }
            for rel in relations
        ]
        view_report = add_views(
            model,
            diagrams or [],
            rel_dicts,
            relation_types,
            only_archimate_notation=diagrams_archimate_only,
            loose_archimate_as_elements=diagrams_loose_archimate,
        )

    xml = ET.tostring(model, encoding="unicode")
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + xml
    report: dict[str, Any] = {
        "elements": len(exported),
        "relationships": count_rels,
        "skipped_cards": len(cards) - len(exported),
        "unmapped_card_types": sorted(unmapped_types),
        "unmapped_relation_types": sorted(unmapped_relations),
    }
    if view_report is not None:
        report["views"] = view_report
    return xml, report


# --- routes ---------------------------------------------------------------

class ExportRequest(BaseModel):
    include_archived: bool = False
    include_diagrams: bool = False
    diagrams_archimate_only: bool = False
    diagrams_loose_archimate: bool = False
    card_link_property: bool = True
    # The Turbo EA origin the frontend is loaded from (window.location.origin),
    # used to build the absolute card link in the property value.
    base_url: str = ""
    name: str = "Turbo EA repository"
    card_types: list[dict[str, Any]] = []
    relation_types: list[dict[str, Any]] = []
    # Diagram payloads as returned by GET /api/v1/diagrams/{id}: {id, name, data}.
    diagrams: list[dict[str, Any]] = []


@router.post("/export/archimate")
async def export_archimate(
    body: ExportRequest,
    dependencies=[Depends(require_permission(EXPORT))],
) -> dict[str, Any]:
    """Build the model and return XML plus a report as JSON.

    The frontend sends the metamodel answers from ``/metamodel/types`` and
    ``/metamodel/relation-types`` along: the SDK bridge does not return the
    ArchiMate mapping. Diagram payloads come along the same way when the user
    ticks "Export diagrams as views".
    """
    ctx = _ctx()
    card_types = {str(t.get("key")): t for t in body.card_types if t.get("key")}
    relation_types = {str(t.get("key")): t for t in body.relation_types if t.get("key")}

    cards = await _all_cards(ctx, body.include_archived)
    ids = [str(_attr(c, "id")) for c in cards if _attr(c, "id") is not None]
    relations = await _all_relations(ctx, ids)

    xml, report = build_model(
        name=body.name,
        cards=cards,
        relations=relations,
        card_types=card_types,
        relation_types=relation_types,
        diagrams=body.diagrams,
        include_diagrams=body.include_diagrams,
        diagrams_archimate_only=body.diagrams_archimate_only,
        diagrams_loose_archimate=body.diagrams_loose_archimate,
        base_url=body.base_url,
        card_link_property=body.card_link_property,
    )
    return {
        "filename": "turbo-ea-archimate-exchange.xml",
        "xml": xml,
        "report": report,
    }


@router.get("/export/archimate/status")
async def export_status(
    dependencies=[Depends(require_permission(EXPORT))],
) -> dict[str, Any]:
    """Small check: has the extension started and is there a context?"""
    ctx = _state.get("ctx")
    return {"started": ctx is not None, "key": getattr(ctx, "key", None)}


# --- extension object -----------------------------------------------------

class ArchimateExportExtension:
    key = KEY
    sdk_version = "1.23"

    def get_router(self) -> APIRouter:
        return router

    def get_permissions(self) -> dict[str, str]:
        return {EXPORT: "Export the repository to ArchiMate Exchange"}

    def get_migrations(self) -> list[ExtensionMigration]:
        return []

    def get_jobs(self) -> list[ExtensionJob]:
        return []

    async def on_startup(self, ctx: ExtensionContext) -> None:
        _state["ctx"] = ctx


extension = ArchimateExportExtension()
