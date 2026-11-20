# Blackboard Content Extraction SOP

## Purpose

Extract Blackboard course pages, assignment descriptions, learning-unit text,
and section-scoped attachments into local artifacts that an Agent can summarize
or archive.

## Standard Inputs

- `course_query`: stable substring for the course name or Blackboard course id.
- `content_query`: assignment/page title keywords.
- `output_dir`: private local output directory.
- optional `session_state`: cookie cache path.

Attachment downloads additionally use:

- `section_query`: required course homepage section terms, unless
  `--all-sections` is explicitly selected.
- optional `file_query`: attachment name/source-page terms.
- optional repeated `extension`: file suffix filters such as `pdf` or `pptx`.

## Standard Command

```bash
python agent/skills/skd-blackboard-content/scripts/export_blackboard_content.py \
  --course-query "<course>" \
  --content-query "<assignment or page>" \
  --output-dir output/blackboard
```

## Attachment Download Command

Start with a dry run and direct files only:

```bash
python agent/skills/skd-blackboard-content/scripts/download_blackboard_attachments.py \
  --course-query "<course>" \
  --section-query "<section label>" \
  --extension pdf \
  --max-depth 0 \
  --dry-run \
  --output-dir output/blackboard
```

Remove `--dry-run` after reviewing `sections.json` and `manifest.json`. Increase
`--max-depth` only when the selected section links to nested content pages. Use
`--all-sections` only when the user explicitly wants every course section.

## Output Contract

For each extraction:

```text
output_dir/
  <course-slug>/
    <content-query-slug>/
      content.txt
      metadata.json
      candidates.json
```

`content.txt` is the extracted text. `metadata.json` records selected course,
candidate URL, query, and page count. `candidates.json` lists alternate matches
for review.

Attachment downloads use this contract:

```text
output_dir/
  <course-slug>/
    attachments-<section-query-slug>/
      sections.json
      manifest.json
      downloads/
```

`manifest.json` records the crawl bounds, selected sections, candidate
attachments, response content types, downloaded paths, sizes, and extension
filter skips.

## Retry Strategy

1. If course is not found, run with a broader course query or inspect the course
   list from the error message.
2. If content is wrong, open `candidates.json` and rerun with a more specific
   query.
3. If no content matches, increase `--max-depth` by one, but keep `--max-pages`
   bounded.
4. If the selected learning unit has empty text, use a browser-backed fallback
   or inspect the page manually; some Blackboard pages render content with
   JavaScript.
5. If no attachments are found, inspect `sections.json`; do not silently fall
   back from an unmatched section query to every section.
6. If filenames lack extensions in Blackboard URLs, rely on response
   `Content-Disposition` and `Content-Type`; the downloader resolves both.

## Safety

- Use one login session per run.
- Reuse session state for follow-up extractions.
- Do not commit extracted text, downloaded attachments, manifests, or session
  cookie state unless the user explicitly asks.
- Require explicit confirmation for write actions; this SOP is read-only.
