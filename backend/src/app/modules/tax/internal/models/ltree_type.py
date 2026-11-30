"""A minimal ``ltree`` column type (no sqlalchemy-utils) and the node label encoding.

Values cross the driver as ``text`` (``CAST`` both ways), so asyncpg needs no ``ltree`` codec.
Labels are node ids as 32 hex characters, so a path is ``<root hex>.<child hex>…`` and is
rebuilt from ids alone. ``descendant_of`` is ``path <@ p`` (self included); ``ancestor_of`` is
``path @> p``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any, cast

from sqlalchemy import Boolean, Text, type_coerce
from sqlalchemy import cast as cast_
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import UserDefinedType


class Ltree(UserDefinedType[str]):
    cache_ok = True

    def get_col_spec(self, **_kw: Any) -> str:
        return "ltree"

    def bind_expression(self, bindvalue: Any) -> Any:  # the driver only ever sends text
        return cast_(type_coerce(bindvalue, Text), self)

    def column_expression(self, colexpr: Any) -> Any:  # …and only ever receives text
        return cast_(colexpr, Text)

    class comparator_factory(UserDefinedType.Comparator[str]):  # noqa: N801 - SQLAlchemy name
        def descendant_of(self, other: Any) -> ColumnElement[bool]:
            return cast(ColumnElement[bool], self.op("<@", return_type=Boolean)(other))

        def ancestor_of(self, other: Any) -> ColumnElement[bool]:
            return cast(ColumnElement[bool], self.op("@>", return_type=Boolean)(other))


ischema_names["ltree"] = Ltree  # reflection (Alembic autogenerate and check) knows the type


def label(node_id: uuid.UUID) -> str:
    return node_id.hex


def path_of(ids: Iterable[uuid.UUID]) -> str:
    """Root-first ids → ``ltree`` text."""
    return ".".join(label(i) for i in ids)


def ids_of(path: str) -> list[uuid.UUID]:
    return [uuid.UUID(hex=part) for part in path.split(".") if part]
