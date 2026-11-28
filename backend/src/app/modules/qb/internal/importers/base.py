"""Row → ``QuestionIn`` for the tabular formats (xlsx, csv, docx tables), 06 §C.3, QB-07.

A row is a flat ``{column: text}``. ``mapping.columns`` renames file headers to the canonical
fields below; headers are otherwise matched case-insensitively with spaces as ``_``.

- ``type``, ``node_ids`` (``;``-separated, else the job's default node), ``primary_node_id``
- ``body_bn``/``_en``, ``stimulus_bn``/``_en``, ``explanation_bn``/``_en``
- ``option_1`` … ``option_8`` (and ``option_N_en``) with ``labels`` (default ka, kha, ga, gha…)
- ``answer``: an option label, its number or ক/খ/গ/ঘ; true/false (সত্য/মিথ্যা); fill-in blanks
  ``||`` with alternatives ``|``; numeric ``3.5±0.1`` or ``3.5±2%``; the model answer for
  short and essay
- ``part_N_bn``/``_en``, ``part_N_marks``, ``part_N_answer_bn`` for CQ (marks 1, 2, 3, 4)
- ``marks``, ``time_estimate_s``, ``difficulty``, ``bloom``, ``tags`` (``,``),
  ``source_board``, ``source_year``, ``source_kind``, ``exam_name``

Matching questions need JSON (the full ``QuestionIn``), since pairs do not fit one row.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError

from app.modules.qb.contracts.authoring import QuestionIn
from app.modules.qb.contracts.imports import ImportDefaults, ParsedRow
from app.modules.qb.internal.services import validation

LABELS = ("ka", "kha", "ga", "gha", "uo", "cha", "chha", "ja")
BANGLA_LETTERS = "কখগঘঙচছজ"
TRUE, FALSE = {"true", "t", "yes", "1", "সত্য", "ঠিক"}, {"false", "f", "no", "0", "মিথ্যা", "ভুল"}
CQ_MARKS = (1, 2, 3, 4)
NUMERIC = re.compile(r"^\s*(-?[\d.]+)\s*(?:(?:±|\+-|\+/-)\s*([\d.]+)\s*(%)?)?\s*$")
WRITTEN = {"cq", "short", "essay"}
OPTIONS = {"mcq_single", "mcq_multi_statement", "mcq_stimulus"}


class RowError(ValueError):
    def __init__(self, loc: str, msg: str) -> None:
        super().__init__(msg)
        self.loc, self.msg = loc, msg


def canonical(raw: dict[Any, Any], mapping: dict[str, Any]) -> dict[str, str]:
    columns = {str(k).strip().lower(): v for k, v in (mapping.get("columns") or {}).items()}
    out: dict[str, str] = {}
    for key, value in raw.items():
        if key is None or value is None or str(value).strip() == "":
            continue
        name = str(key).strip().lower()
        out[columns.get(name, name.replace(" ", "_"))] = str(value).strip()
    return out


def _labels(row: dict[str, str]) -> list[str]:
    given = [x.strip().lower() for x in row.get("labels", "").split(",") if x.strip()]
    return given or list(LABELS)


def _choice(answer: str, labels: list[str]) -> str:
    a = answer.strip().lower()
    if a in labels:
        return a
    if a.isdigit() and 1 <= int(a) <= len(labels):
        return labels[int(a) - 1]
    if len(a) == 1 and a in BANGLA_LETTERS and BANGLA_LETTERS.index(a) < len(labels):
        return labels[BANGLA_LETTERS.index(a)]
    raise RowError("answer", f"{answer!r} is not one of the options")


def _key(qtype: str, row: dict[str, str], labels: list[str]) -> dict[str, Any]:
    if qtype in WRITTEN:
        return {"type": qtype}
    if qtype == "matching":
        raise RowError("type", f"{qtype} questions can be imported from JSON only")
    answer = row.get("answer")
    if answer is None:
        raise RowError("answer", "The answer is required")
    if qtype in OPTIONS:  # resolve against the options the row has (৫ is a digit too)
        present = [label for i, label in enumerate(labels, start=1) if f"option_{i}" in row]
        return {"type": qtype, "correct": [_choice(answer, present)]}
    if qtype == "true_false":
        a = answer.strip().lower()
        if a not in TRUE | FALSE:
            raise RowError("answer", "Use true or false")
        return {"type": qtype, "correct": a in TRUE}
    if qtype == "fill_in":
        blanks = [[x.strip() for x in b.split("|") if x.strip()] for b in answer.split("||")]
        return {"type": qtype, "blanks": blanks}
    if qtype == "numeric":
        m = NUMERIC.match(answer)
        if m is None:
            raise RowError("answer", "Use a number, optionally with ±tolerance or ±percent")
        tol = m.group(2) or "0"
        rel = str(float(tol) / 100) if m.group(3) else None
        return {"type": qtype, "value": m.group(1), **({"tolerance_rel": rel} if rel else
                                                       {"tolerance_abs": tol})}  # fmt: skip
    raise RowError("type", f"Unknown question type {qtype}")


def _content(row: dict[str, str], lang: str, qtype: str, labels: list[str]) -> dict[str, Any]:
    sfx = "" if lang == "bn" else "_en"
    out: dict[str, Any] = {"body": row.get(f"body_{lang}")}
    for name in ("stimulus", "explanation"):
        if f"{name}_{lang}" in row:
            out[name] = row[f"{name}_{lang}"]
    if qtype in OPTIONS:
        out["options"] = [{"label": label, "text": row[f"option_{i}{sfx}"]}
                          for i, label in enumerate(labels, start=1) if f"option_{i}{sfx}" in row]  # fmt: skip
    return out


def _parts(qtype: str, row: dict[str, str], labels: list[str]) -> list[dict[str, Any]]:
    if qtype not in WRITTEN:
        return []
    if qtype != "cq":
        return [{"label": labels[0], "ordinal": 1, "marks": row.get("marks", "1"),
                 "prompt_bn": row.get("part_1_bn") or row.get("body_bn"),
                 "prompt_en": row.get("part_1_en"), "model_answer_bn": row.get("answer")}]  # fmt: skip
    return [{"label": labels[n - 1], "ordinal": n,
             "marks": row.get(f"part_{n}_marks", str(CQ_MARKS[n - 1])),
             "prompt_bn": row[f"part_{n}_bn"], "prompt_en": row.get(f"part_{n}_en"),
             "model_answer_bn": row.get(f"part_{n}_answer_bn")}
            for n in range(1, 5) if f"part_{n}_bn" in row]  # fmt: skip


def _marks(qtype: str, row: dict[str, str], parts: list[dict[str, Any]]) -> str:
    if "marks" in row or qtype != "cq":
        return row.get("marks", "1")
    return str(sum(int(p["marks"]) for p in parts if str(p["marks"]).isdigit()))


def to_payload(row: dict[str, str], defaults: ImportDefaults) -> dict[str, Any]:
    qtype = row.get("type", "").strip().lower()
    labels = _labels(row)
    nodes = [n.strip() for n in re.split(r"[;,]", row.get("node_ids", "")) if n.strip()]
    if not nodes and defaults.default_node_id is not None:
        nodes = [str(defaults.default_node_id)]
    parts = _parts(qtype, row, labels)
    content = {"bn": _content(row, "bn", qtype, labels)}
    if "body_en" in row:
        content["en"] = _content(row, "en", qtype, labels)
    source = {"board": row.get("source_board"), "year": row.get("source_year"),
              "kind": row.get("source_kind"), "exam_name": row.get("exam_name")}  # fmt: skip
    version: dict[str, Any] = {"answer_key": _key(qtype, row, labels), "marks": _marks(qtype, row, parts),
               "content": content, "subparts": parts,
               "source": {k: v for k, v in source.items() if v is not None},
               "tags": [t.strip() for t in row.get("tags", "").split(",") if t.strip()],
               **{k: row[k] for k in ("time_estimate_s", "bloom_level") if k in row},
               **({"difficulty_author": row["difficulty"]} if "difficulty" in row else {}),
               **({"bloom_level": row["bloom"]} if "bloom" in row else {})}  # fmt: skip
    return {"type": qtype, "source_rights": defaults.source_rights,
            "rights_note": defaults.rights_note, "node_ids": nodes,
            "primary_node_id": row.get("primary_node_id") or (nodes[0] if nodes else None),
            "version": version}  # fmt: skip


def check(row_no: int, raw: dict[str, Any], payload: dict[str, Any] | None,
          defaults: ImportDefaults) -> ParsedRow:  # fmt: skip
    """Validate with the same models and checks as the editor; errors are ``[{loc, msg}]``."""
    try:
        if payload is None:
            payload = to_payload(canonical(raw, defaults.mapping), defaults)
        question = QuestionIn.model_validate(payload)
    except RowError as exc:
        return ParsedRow(row_no, raw, None, [{"loc": [exc.loc], "msg": exc.msg}])
    except ValidationError as exc:
        errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        return ParsedRow(row_no, raw, None, errors)
    report = validation.check(question.type, question.version)
    return ParsedRow(row_no, raw, None if report.errors else question, report.errors)
