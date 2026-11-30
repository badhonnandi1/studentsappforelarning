"""Published and retired versions never change (06 §B.2, QB-06); unknown rights never publish.

Revision ID: b02_09
Revises: b02_08

``qbank.forbid_published_update()`` guards ``question_versions``, ``qv_content``, ``cq_subparts``
and ``rubric_points``. Once a version is ``published`` or ``retired``, a DELETE is rejected, and
an UPDATE may change only the columns passed as trigger arguments. A version may also go
``published → retired`` and no other way. The child tables also reject an INSERT into such a
version, so no language, part or rubric point can be added after publish. This is the one place
a trigger is justified: the service checks first and answers 409; the trigger is defence in
depth for any other path, including raw SQL as ``app_rw``.
"""

from __future__ import annotations

from alembic import op

revision = "b02_09"
down_revision = "b02_08"
branch_labels = None
depends_on = None

FUNCTION = r"""
CREATE FUNCTION qbank.forbid_published_update() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    new_row jsonb := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE to_jsonb(NEW) END;
    old_row jsonb := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE to_jsonb(OLD) END;
    exempt text[] := COALESCE(TG_ARGV, '{}'::text[]);
    frozen boolean;
BEGIN
    IF TG_TABLE_NAME = 'question_versions' THEN
        frozen := TG_OP <> 'INSERT' AND old_row->>'status' IN ('published', 'retired');
        IF frozen AND TG_OP = 'UPDATE' AND new_row->>'status' <> old_row->>'status'
           AND NOT (old_row->>'status' = 'published' AND new_row->>'status' = 'retired') THEN
            RAISE EXCEPTION 'qbank: version % is %; its status can only go to retired',
                old_row->>'id', old_row->>'status' USING ERRCODE = 'restrict_violation';
        END IF;
    ELSIF TG_TABLE_NAME = 'rubric_points' THEN
        SELECT bool_or(v.status IN ('published', 'retired')) INTO frozen
        FROM qbank.cq_subparts s JOIN qbank.question_versions v ON v.id = s.question_version_id
        WHERE s.id IN ((old_row->>'subpart_id')::uuid, (new_row->>'subpart_id')::uuid);
    ELSE
        SELECT bool_or(v.status IN ('published', 'retired')) INTO frozen
        FROM qbank.question_versions v
        WHERE v.id IN ((old_row->>'question_version_id')::uuid,
                       (new_row->>'question_version_id')::uuid);
    END IF;
    IF COALESCE(frozen, false) AND (TG_OP <> 'UPDATE' OR (new_row - exempt) <> (old_row - exempt))
    THEN
        RAISE EXCEPTION 'qbank: % on %: the question version is published or retired and is '
            'immutable', TG_OP, TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$
"""
TRIGGERS = {
    "question_versions": (
        "UPDATE OR DELETE",
        "'status', 'retired_at', 'render_status', 'index_status', 'difficulty_computed'",
    ),
    "qv_content": (
        "INSERT OR UPDATE OR DELETE",
        "'rendered_html', 'rendered_options', 'rendered_explanation'",
    ),
    "cq_subparts": ("INSERT OR UPDATE OR DELETE", ""),
    "rubric_points": ("INSERT OR UPDATE OR DELETE", ""),
}
RIGHTS = "ck_questions_rights"


def upgrade() -> None:
    op.execute(FUNCTION)
    for table, (events, exempt) in TRIGGERS.items():
        op.execute(
            f"CREATE TRIGGER forbid_published_update BEFORE {events} ON qbank.{table} "
            f"FOR EACH ROW EXECUTE FUNCTION qbank.forbid_published_update({exempt})"
        )
    op.execute(
        f"ALTER TABLE qbank.questions ADD CONSTRAINT {RIGHTS} "
        "CHECK (status <> 'published' OR source_rights <> 'unknown')"
    )


def downgrade() -> None:
    op.execute(f"ALTER TABLE qbank.questions DROP CONSTRAINT {RIGHTS}")
    for table in TRIGGERS:
        op.execute(f"DROP TRIGGER forbid_published_update ON qbank.{table}")
    op.execute("DROP FUNCTION qbank.forbid_published_update()")
