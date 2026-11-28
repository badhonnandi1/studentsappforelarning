# Build 2 decisions and deviations: steps 5–11

Companion to [`BUILD_02_REPORT.md`](BUILD_02_REPORT.md). Steps 1–4 are in
[`BUILD_02_DECISIONS_1.md`](BUILD_02_DECISIONS_1.md).

### Step 5 (rendering)

- **Pins:** `katex 0.19.1` (released 2026-10-23) and `nh3 0.3.7` (2026-08-23), both at least
  two weeks old. `nh3 0.3.8` was skipped because it is too new.
- **`tools/katex-render` deviates from the 06 file table on `throwOnError`.**
  - The 06 file table says `throwOnError: false`. The CLI first renders with `true` so it can
    *detect* the error, then re-renders with `false`. The editor still sees KaTeX's red
    fallback, and the error message goes to `rendering_failures`.
  - Limits: `maxExpand: 1000`, `maxSize: 20`, TeX ≤ 5,000 characters, `trust: false`,
    `strict: "warn"`, and `output: "htmlAndMathml"` (MathML for screen readers).
  - A bad input line gives an error object, not a crash.
- **Authoring syntax:**
  - `$…$` is inline math, `$$…$$` is display math, and `\$` is a literal dollar. An
    unmatched `$` stays as text.
  - `![alt](media:{uuid})` is an image. Everything else is markup that the sanitiser filters,
    which keeps simple tables (QB-02).
  - Line breaks are kept as text; clients use `white-space: pre-line`.
  - 06 does not define this syntax, so it is recorded here for the importers (step 8).
- **Sanitiser (`nh3`, the Rust ammonia library):**
  - Tags: text and table tags, KaTeX's MathML, and the SVG subset KaTeX draws (`svg`, `path`,
    `line`, `g`, `rect`).
  - `script` and `style` are dropped together with their content. There are no `on*`
    attributes, no `href` anywhere, and no comments.
  - `style` keeps only the CSS properties KaTeX writes, so no `url()` can get through.
  - The only `src` allowed is `img src="media:{uuid}"`. The read path swaps it for a 10-minute
    signed URL in step 10; any other `src` (http, protocol-relative, data or relative) is
    removed.
- **Rendered shape:**
  - `rendered_html` holds the whole question face: `qb-stimulus`, `qb-body`, and for written
    types the `qb-parts` list of part prompts with their labels.
  - `rendered_options` is `[{label, html, column?}]`, and `rendered_explanation` is HTML.
  - Model answers and rubric text are not rendered (they are not shown to learners).
- **`content_sha256` now covers the part prompts as well as the content fields.** This is
  what one language renders into. Part and rubric text is NFC-normalised like the rest.
  - The text helpers moved from `authoring.py` to `services/text.py` (200-line rule).
- **The `qb.render` consumer** (job kind `consumer.qb.render`, queue `imports`):
  - It is the outbox consumer the 06 jobs table describes, registered through `@nfr.consumer`
    when the `qb` package is imported.
  - `registry.all_job_handlers` now imports every module before collecting handlers. Without
    that, NFR (listed first) would turn consumers into handlers before QB had registered its
    consumer.
  - **Idempotent:**
    - A version already `done` with every language rendered is skipped.
    - A language whose `(lang, content_sha256)` matches a finished render of another version
      (a copy-forward) reuses that HTML without calling Node.
    - `processed_events` deduplicates redelivered batches.
  - **Failures:**
    - A TeX error writes one `rendering_failures` row per field and sets
      `render_status = failed`, so the version is never selectable.
    - A re-render first resolves the version's open failures.
    - A renderer outage (Node missing, crash, timeout, garbage output) raises, so the worker
      retries the job.
  - The version's `qv:` cache entries are dropped after a render.
- **Concept notes (added; not in 06 §C.5):** `concept_notes.rendered_html` needs a writer.
  - Creating a note, or changing its text, emits `concept_note.ready_for_render`, an extra
    event type alongside `question.version_ready_for_render`. The same consumer renders the
    note.
  - A note has one text, so it renders as `bn`. Note TeX errors are logged only, because
    `rendering_failures` is keyed by question version.
- **Events:** `qb/contracts/events.py` registers the two render events.
  - `qb.request_render(session, question_id, version_id, now=)` is the public call CMS makes at
    submit and publish (step 6).
  - `question.published`, `question.corrected` and `question.retired` come with step 6.
- **Preview:** `qb.preview(session, lang, payload= | version_id=)` uses the same renderer under
  the `KATEX_TIMEOUT_MS` budget.
  - An outage is 503 `unavailable`; TeX errors come back as `warnings`.
  - The `:preview` route ships with the CMS question routes in step 6, as recorded for step 4.
- **Configuration:** a new settings part, `ContentSettings`, holds `KATEX_CLI_PATH` (relative
  to `backend/` unless absolute), `KATEX_NODE_BIN` (added, so tests can stand in a fake
  binary) and `KATEX_TIMEOUT_MS`. Step 5 changes `.env.example` as follows:
  - placeholders for these three settings;
  - nothing else.
- **Images and CI:**
  - `Dockerfile`:
    - `ARG WITH_NODE=0` selects `runtime-0` or `runtime-1`.
    - `runtime-1` apt-installs Debian's `nodejs` (20.19 on trixie) and copies
      `tools/katex-render` from a `node:20-slim` stage that runs `npm ci --omit=dev
      --ignore-scripts`.
    - It sets `KATEX_CLI_PATH` to the absolute path.
  - Verified locally with the classic builder: the image builds, `node --version` reports
    v20.19.2 running as uid 10001, and `\frac{1}{2}` renders inside the container.
  - `docker-compose.yml` adds `worker-node` (profile `workers`, `WITH_NODE: "1"`).
    - It could not be run here: this machine's `docker compose` plugin links to a removed
      Docker Desktop.
  - CI's test job and `scripts/check.sh` install Node 20 deps and run the CLI's `node --test`
    suite before pytest.
