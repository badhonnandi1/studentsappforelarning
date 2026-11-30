"""SVG sanitising for ``question_media`` (06 §C.1 step 10, §C.9): an allow-list, not a filter.

- Parsed with ``defusedxml``: DTDs, entities and external references are refused outright.
  Comments and processing instructions are dropped by the parser.
- The root must be ``<svg>`` in the SVG namespace. Elements outside the allow-list are removed
  with their children (``script``, ``foreignObject``, ``image``, ``a``, ``style``, animation,
  and editor metadata in other namespaces).
- Attributes outside the allow-list are removed, so every ``on*`` handler goes. ``href`` and
  ``xlink:href`` are kept only as in-document references (``#id``), and any ``url(...)`` in a
  value must be ``url(#id)``: nothing can load from outside the file.
- The output is re-serialised from the tree, so what is stored is what was checked.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # serialising only; parsing goes through defusedxml
from typing import Final

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from app.core.errors import ValidationAppError

SVG_NS: Final = "http://www.w3.org/2000/svg"
XLINK_NS: Final = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

ELEMENTS: Final = frozenset({
    "svg", "g", "defs", "symbol", "use", "title", "desc", "path", "rect", "circle", "ellipse",
    "line", "polyline", "polygon", "text", "tspan", "textPath", "linearGradient",
    "radialGradient", "stop", "clipPath", "mask", "pattern", "marker",
})  # fmt: skip
ATTRIBUTES: Final = frozenset({
    "id", "class", "viewBox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy",
    "r", "rx", "ry", "d", "points", "transform", "fill", "fill-opacity", "fill-rule", "stroke",
    "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-dasharray",
    "stroke-dashoffset", "stroke-miterlimit", "opacity", "clip-path", "clip-rule", "mask",
    "font-family", "font-size", "font-weight", "font-style", "text-anchor", "dominant-baseline",
    "letter-spacing", "dx", "dy", "offset", "stop-color", "stop-opacity", "gradientUnits",
    "gradientTransform", "fx", "fy", "spreadMethod", "patternUnits", "patternTransform",
    "clipPathUnits", "maskUnits", "markerWidth", "markerHeight", "refX", "refY", "orient",
    "marker-start", "marker-mid", "marker-end", "preserveAspectRatio", "version", "visibility",
    "display", "color", "vector-effect", "startOffset", "lengthAdjust", "textLength",
})  # fmt: skip
HREFS: Final = frozenset({"href", f"{{{XLINK_NS}}}href"})
URL_REF = re.compile(r"url\(\s*(['\"]?)(?P<target>[^)'\"]*)\1\s*\)", re.IGNORECASE)
LOCAL = re.compile(r"#[A-Za-z_][\w.\-]*")


def _invalid(reason: str) -> ValidationAppError:
    return ValidationAppError("The SVG cannot be used", code="invalid_upload",
                              details={"reason": reason})  # fmt: skip


def _local_name(tag: str) -> str | None:
    """The SVG element name, or ``None`` for anything in another namespace."""
    if not tag.startswith(f"{{{SVG_NS}}}"):
        return None
    return tag.split("}", 1)[1]


def _safe_value(value: str) -> bool:
    if "javascript:" in value.lower().replace(" ", ""):
        return False
    return all(LOCAL.fullmatch(m["target"].strip()) for m in URL_REF.finditer(value))


def _clean(element: ET.Element) -> None:
    for name in list(element.attrib):
        value = element.attrib[name]
        if name in HREFS:
            keep = LOCAL.fullmatch(value.strip()) is not None
        else:
            keep = name in ATTRIBUTES and _safe_value(value)
        if not keep:
            del element.attrib[name]
    for child in list(element):
        if _local_name(str(child.tag)) not in ELEMENTS:
            element.remove(child)
        else:
            _clean(child)


def sanitize_svg(data: bytes) -> bytes:
    """The cleaned SVG as UTF-8 bytes; 422 ``invalid_upload`` when it is not a usable SVG."""
    try:
        root = fromstring(data)
    except (DefusedXmlException, ET.ParseError, ValueError) as exc:
        raise _invalid("not well-formed or uses a DTD or entities") from exc
    if root.tag != f"{{{SVG_NS}}}svg":
        raise _invalid("the root element must be <svg>")
    _clean(root)
    out: bytes = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    return out
