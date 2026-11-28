"""Allow-list sanitiser for rendered question HTML (06 §C.8), built on ``nh3`` (ammonia).

Everything that reaches ``rendered_*`` passes through :func:`clean`: authored text (which may
carry simple markup such as tables), KaTeX's HTML + MathML + SVG, and media placeholders.

- No ``script``/``style`` elements (their content is dropped too), no ``on*`` handlers, no
  ``href`` anywhere, and comments are stripped.
- ``style`` keeps only the CSS properties KaTeX writes (so no ``url(...)`` backgrounds).
- The only URL allowed is an image placeholder ``src="media:{uuid}"``; the read path swaps it
  for a 10-minute signed URL (step 10). Any other ``src`` (http, data, relative) is removed.
"""

from __future__ import annotations

import re

import nh3

MEDIA_SRC = re.compile(r"media:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

TEXT_TAGS = {
    "p", "br", "div", "span", "strong", "em", "b", "i", "u", "s", "sub", "sup", "small", "code",
    "pre", "blockquote", "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "th", "td",
    "caption", "colgroup", "col", "img", "hr",
}  # fmt: skip
MATHML_TAGS = {
    "math", "semantics", "annotation", "mrow", "mi", "mn", "mo", "ms", "mtext", "mspace", "msup",
    "msub", "msubsup", "mfrac", "msqrt", "mroot", "mover", "munder", "munderover", "mpadded",
    "mphantom", "mstyle", "mtable", "mtr", "mtd", "mlabeledtr", "menclose", "merror",
}  # fmt: skip
SVG_TAGS = {"svg", "path", "line", "g", "rect"}
TAGS = TEXT_TAGS | MATHML_TAGS | SVG_TAGS

_SIZE = {"width", "height", "depth", "lspace", "rspace", "voffset"}
ATTRIBUTES: dict[str, set[str]] = {
    "*": {"class", "style", "aria-hidden", "title"},
    "img": {"src", "alt", "width", "height"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan", "scope"},
    "col": {"span"},
    "math": {"xmlns", "display"},
    "annotation": {"encoding"},
    "mi": {"mathvariant"},
    "mn": {"mathvariant"},
    "mtext": {"mathvariant"},
    "mo": {"stretchy", "fence", "separator", "minsize", "maxsize", "mathvariant", "movablelimits",
           "lspace", "rspace", "accent"},
    "mspace": _SIZE | {"linebreak"},
    "mpadded": _SIZE,
    "mstyle": {"scriptlevel", "displaystyle", "mathcolor", "mathsize"},
    "mtable": {"columnalign", "rowspacing", "columnspacing", "columnlines", "rowlines", "frame",
               "width", "align"},
    "mtr": {"columnalign"},
    "mtd": {"columnalign"},
    "mfrac": {"linethickness"},
    "menclose": {"notation"},
    "mover": {"accent"},
    "munder": {"accentunder"},
    "munderover": {"accent", "accentunder"},
    "svg": {"xmlns", "width", "height", "viewBox", "viewbox", "preserveAspectRatio",
            "preserveaspectratio"},
    "path": {"d"},
    "line": {"x1", "y1", "x2", "y2", "stroke-width"},
    "rect": {"x", "y", "width", "height"},
}  # fmt: skip
STYLE_PROPERTIES = {
    "background-color", "border-bottom-width", "border-color", "border-right-style",
    "border-right-width", "border-top-width", "border-style", "border-width", "bottom", "color",
    "height", "left", "margin", "margin-left", "margin-right", "margin-top", "min-width",
    "padding-left", "position", "top", "width", "vertical-align",
}  # fmt: skip


def _attribute(tag: str, attr: str, value: str) -> str | None:
    if attr == "src":
        return value if tag == "img" and MEDIA_SRC.fullmatch(value) else None
    return value


def clean(html: str) -> str:
    return nh3.clean(
        html,
        tags=TAGS,
        clean_content_tags={"script", "style"},
        attributes=ATTRIBUTES,
        attribute_filter=_attribute,
        strip_comments=True,
        link_rel=None,
        url_schemes={"media"},
        filter_style_properties=STYLE_PROPERTIES,
    )
