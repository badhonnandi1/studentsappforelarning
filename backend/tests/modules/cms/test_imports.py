"""Question and tree imports through their jobs (06 §E, QB-07): files in MinIO, rows with their
line numbers and field errors, valid rows become drafts with a workflow event, scope applies
per row, and the job refuses what it should."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.security import actor as actor_mod
from app.core.security.actor import Actor, Grant
from app.core.storage import Storage
from app.modules import qb
from app.modules.cms.internal.jobs import imports as jobs
from app.modules.cms.internal.models import WorkflowEvent
from app.modules.cms.internal.schemas.imports import ImportIn, TreeImportIn
from app.modules.cms.internal.services import imports
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.models.queue import Job
from tests.modules.auth.conftest import uploads_storage
from tests.modules.cms.conftest import AUTHOR, actor, staff_user
from tests.modules.qb.conftest import Tree
from tests.modules.tax.conftest import NOW, add, no_key
from tests.support.import_files import BUILDERS, HEADER, INVALID, VALID, csv_bytes, with_macros

pytestmark = [pytest.mark.db, pytest.mark.integration]
Grants = dict[uuid.UUID, tuple[Grant, ...]]
TREE_CSV = b"""stable_key,parent_key,level_code,name_bn,name_en,sort,is_free
phy.motion.speed,phy.motion,topic,speed,Speed,10,true
phy.heat,phy,chapter,heat,Heat,20,
"""


@pytest.fixture
async def store(monkeypatch: pytest.MonkeyPatch) -> Storage:
    storage = uploads_storage()
    await storage.ensure_bucket(storage.settings.s3_bucket_uploads)
    monkeypatch.setattr(jobs, "get_storage", lambda: storage)
    return storage


@pytest.fixture
def grants() -> Iterator[Grants]:
    table: Grants = {}

    async def loader(user_id: uuid.UUID) -> tuple[Grant, ...]:
        return table.get(user_id, ())

    actor_mod.set_grants_loader(loader)
    yield table
    actor_mod.set_grants_loader(None)


async def person(session: AsyncSession, grants: Grants,
                 perms: tuple[str, ...], scope: tuple[str, uuid.UUID | None] = ("global", None),
                 ) -> Actor:  # fmt: skip
    who = actor(await staff_user(session, "content_author"), perms, scope)
    grants[who.user_id] = who.grants
    return who


async def upload(store: Storage, who: Actor, data: bytes, ext: str, purpose: str = "import_file",
                 ) -> str:  # fmt: skip
    key = f"{purpose}/{NOW:%Y/%m}/{who.user_id}/{uuid.uuid4()}.{ext}"
    await store.put_object(store.settings.s3_bucket_uploads, key, data, "application/octet-stream")
    return key


async def drain(session: AsyncSession) -> int:
    """Run queued import jobs (and the batches they enqueue) the way the worker would."""
    ran = 0
    while True:
        async with session.begin():
            job = (await session.scalars(select(Job).where(
                Job.kind.in_(jobs.HANDLERS), Job.status == "queued").order_by(Job.id).limit(1)
            )).first()  # fmt: skip
            if job is None:
                return ran
            job.status = "done"
            ctx = JobContext(job.id, job.kind, job.queue, 1, session, NOW)
            await jobs.HANDLERS[job.kind](ctx, dict(job.payload))
            ran += 1


async def start(
    session: AsyncSession, who: Actor, key: str, kind: str, **over: object
) -> uuid.UUID:
    body = ImportIn.model_validate(
        {"kind": kind, "upload_key": key, "source_rights": "own", **over}
    )
    out = await imports.create(session, who, body, NOW, no_key(session, who))
    return uuid.UUID(out["import_id"])


async def show(session: AsyncSession, who: Actor, job_id: uuid.UUID, store: Storage) -> Any:
    return await imports.detail(session, who, job_id, store, None, 100)


@pytest.mark.parametrize("kind", sorted(BUILDERS))
async def test_validate_then_commit_every_format(
    session: AsyncSession, store: Storage, grants: Grants, tree: Tree, kind: str
) -> None:
    who = await person(session, grants, AUTHOR)
    job_id = await start(session, who, await upload(store, who, BUILDERS[kind](), kind), kind,
                         default_node_id=str(tree.chapter))  # fmt: skip
    assert await drain(session) == 1
    seen = await show(session, who, job_id, store)
    shift = 1 if kind == "json" else 0
    assert (seen["status"], seen["totals"]) == ("validated", {"rows": 4, "valid": 2, "invalid": 2})
    assert [r["row_no"] + shift for r in seen["rows"]["items"] if r["errors"]] == INVALID
    assert seen["rows"]["items"][2]["errors"][0]["loc"] == ["answer"]
    assert seen["report_url"].startswith("http")
    await imports.commit(session, who, job_id, NOW, no_key(session, who))
    with pytest.raises(ConflictError, match="cannot be committed"):
        await imports.commit(session, who, job_id, NOW, no_key(session, who))
    await drain(session)
    seen = await show(session, who, job_id, store)
    assert seen["status"] == "committed"
    assert (seen["totals"]["imported"], seen["totals"]["invalid"]) == (2, 2)
    async with session.begin():
        made = [r.question_id for r in await qb.import_rows(session, job_id, status="imported")]
        events = await session.scalar(select(func.count()).select_from(WorkflowEvent).where(
            WorkflowEvent.question_id.in_(made), WorkflowEvent.to_status == "draft"))  # fmt: skip
    assert [r.row_no + shift for r in await _rows(session, job_id, "imported")] == VALID
    assert events == 2


async def _rows(session: AsyncSession, job_id: uuid.UUID, status: str) -> list[qb.ImportRowView]:
    async with session.begin():
        return await qb.import_rows(session, job_id, status=status)


async def test_rows_outside_the_authors_scope_are_invalid(
    session: AsyncSession, store: Storage, grants: Grants, tree: Tree, curator: Actor
) -> None:
    other = await add(session, curator, tree.version_id, "chem", "subject")
    who = await person(session, grants, AUTHOR, ("subject", tree.subject))
    rows = [["true_false", "ক", "", "", "", "", "true", "", "", str(node)]
            for node in (tree.chapter, other)]  # fmt: skip
    data = csv_bytes([*HEADER, "node_ids"], rows)
    job_id = await start(session, who, await upload(store, who, data, "csv"), "csv")
    await drain(session)
    items = (await show(session, who, job_id, store))["rows"]["items"]
    assert [r["status"] for r in items] == ["valid", "invalid"]
    assert items[1]["errors"][0]["msg"] == "Outside your authoring scope"


async def test_refusals(session: AsyncSession, store: Storage, grants: Grants, tree: Tree) -> None:
    who = await person(session, grants, AUTHOR)
    someone = await person(session, grants, AUTHOR)
    theirs = await upload(store, someone, csv_bytes(), "csv")
    with pytest.raises(ValidationAppError, match="not one of your uploads"):
        await start(session, who, theirs, "csv")
    with pytest.raises(ValidationAppError, match="not one of your uploads"):
        await start(session, someone, theirs, "xlsx")  # the extension must match the kind
    docm = await upload(store, who, with_macros(BUILDERS["docx"]()), "docx")
    job_id = await start(session, who, docm, "docx", default_node_id=str(tree.chapter))
    with pytest.raises(ConflictError, match="cannot be committed"):
        await imports.commit(session, who, job_id, NOW, no_key(session, who))
    await drain(session)
    seen = await show(session, who, job_id, store)
    assert (seen["status"], seen["totals"]["error"]) == ("failed", "macro_enabled")
    with pytest.raises(NotFoundError):
        await show(session, someone, job_id, store)


async def test_tree_import_job(
    session: AsyncSession, store: Storage, grants: Grants, tree: Tree
) -> None:
    who = await person(session, grants, ("curriculum",))
    key = await upload(store, who, TREE_CSV, "csv", "tree_import")
    body = TreeImportIn(syllabus_version_id=tree.version_id, upload_key=key)
    out = await imports.create_tree(session, who, body, NOW, no_key(session, who))
    await drain(session)
    seen = await show(session, who, uuid.UUID(out["job_id"]), store)
    assert seen["status"] == "committed"
    assert (seen["totals"]["created"], seen["totals"]["invalid"]) == (2, 0)
    broken = TREE_CSV + b"phy.lost.x,phy.lost,topic,x,X,10,\n"
    key = await upload(store, who, broken, "csv", "tree_import")
    out = await imports.create_tree(session, who, TreeImportIn(
        syllabus_version_id=tree.version_id, upload_key=key), NOW, no_key(session, who))  # fmt: skip
    await drain(session)
    seen = await show(session, who, uuid.UUID(out["job_id"]), store)
    assert (seen["status"], [r["row_no"] for r in seen["rows"]["items"]]) == ("failed", [4])
    with pytest.raises(NotFoundError, match="Syllabus"):
        await imports.create_tree(session, who, TreeImportIn(
            syllabus_version_id=uuid.uuid4(), upload_key=key), NOW, no_key(session, who))  # fmt: skip
