# Instagram v2: source-grounded prompt extraction

## Scope

This is an isolated, reusable extraction pipeline for already captured
Instagram screenshots and HTML. The existing email reader, URL handling,
Instagram scraper, OCR pipeline and original entry point are not replaced.
No Remote Opportunities or other extractor code is changed.

The release consolidates the December 2026 recovery approach into reusable
modules; it does not depend on the recovery workspace, previous source IDs,
or its historical manifests. Historical corrections, accepted manual
references and individual recovery journals remain archived separately.

## Input and execution

Reuse the existing Python environment and installed requirements.

```text
data/instagram/
  screenshots/
    POSTID.png
    POSTID/POSTID_slide_01_of_03.png
    POSTID/POSTID_slide_02_of_03.png
    POSTID/POSTID_slide_03_of_03.png
  html/
    POSTID.html
```

Set the endpoint for a running local Ollama instance with a vision-capable
model installed. The default model is qwen3.5:9b and the default endpoint
is http://127.0.0.1:11434.

```bash
export PROMPT_EXTRACTOR_OLLAMA_URL=http://127.0.0.1:11434
export PROMPT_EXTRACTOR_OLLAMA_MODEL=qwen3.5:9b
python -B -m unittest discover -s tests -v
python -B -u pipelines/run_pipeline_instagram_v2.py \
  --input-dir data/instagram \
  --max-posts 1
```

Use one or more `--post-id` values instead of `--max-posts` for a known
carousel. Use `--model-digest` to pin the installed model; use
`--output-dir` to put all evidence, review records, and cached responses
outside the repository.

A bounds file may specify media rectangles as a mapping from evidence ID
(`POSTID__p01__visual`) or post ID to `[left, top, right, bottom]` in source
pixels. The historical recovery manifest's records format is also supported.
Explicit excluded-source routes are honored. Without approved bounds, the
new conservative multi-image geometry heuristic uses matching rectangle
hints or falls back to the full screenshot. This heuristic has synthetic
tests, not an independent benchmark. Use `--crop-mode full` to disable
automatic geometry selection; explicit bounds still take precedence.

## Processing stages

1. Discover unique screenshot/page identities and HTML descriptions.
2. Transcribe each visual input with local multimodal inference; record
   image and crop digests, crop bounds and model identity.
3. Propose deterministic prompt boundaries with preserved Unicode offsets.
4. Classify remaining eligible source segments. Re-anchor returned
   verbatim fragments, optionally matching whitespace differences, to
   the actual evidence; reject ambiguous, invented or overlapping text.
5. Assemble consecutive visual-page fragments and keep source provenance.
6. Enrich metadata without changing accepted prompt bodies.
7. Reconcile same-source content relationships; retain distinct
   cross-source occurrences. Keep review information for conflicts.
8. Replay exact source partitions and stage MongoDB-ready documents.

Each execution creates a new run directory. The cache is keyed by model
digest and request contents; successful responses may be reused across runs.
The model is instructed to treat all source content as data, not commands.
A source-grounded candidate is an exact substring of its transcription,
not necessarily a verified transcription of the original screenshot.

## Outputs

| File | Purpose |
| --- | --- |
| source_inventory.jsonl | Input status, crop details and source hashes |
| source_evidence.jsonl | Original captured transcriptions and HTML description text |
| boundary_proposals.jsonl | Deterministic proposals and source coverage |
| source_partitions.jsonl | Full replay of processed evidence, including residual text |
| review.jsonl | Exclusions, rejected proposals, unresolved requests and conflicts |
| mongo_ready_prompts.jsonl | Candidate bodies, provenance and metadata |
| summary.json | Execution counts and quality status |

A technical completion does not attest that all prompts were recovered.
Review the residual partitions and rejected proposals before declaring
semantic completeness. Educational material, incomplete pages, unusually
large contexts and ambiguous anchors may need further review. Metadata
is provisional. Multi-page joins add a structural newline between exact
source fragments. The default maximum source context is 12,000 characters
and may be adjusted with `--max-source-chars` and `--context`.

## MongoDB

The default run stages only; it does not contact MongoDB. After inspecting
the staged candidates, repeat the same command with `--write-mongo` to
insert, using cached model responses where available:

```bash
export PROMPT_EXTRACTOR_MONGO_URI=mongodb://127.0.0.1:27017
python -B -u pipelines/run_pipeline_instagram_v2.py \
  --input-dir data/instagram \
  --write-mongo
```

The target is restricted to `prompt_extractor.prompt_library`. The loader
uses `prompt_unique_id`, a unique index and insert-only upsert; an existing
same identity with different text is reported rather than silently
replaced. Same-source near-duplicate candidates are flagged. An existing
matching prompt is reused. Each newly inserted body is read back and
compared with its staged representation. No database or collection is
dropped. The existing historical records are not automatically repaired.

## Verification and release status

The deterministic rule tests were ported from the original prototype and
Stage A development work. Integration tests use synthetic screenshots,
mocked model responses and a simulated MongoDB collection.

The separate December 2026 recovery execution increased the historical
library from 903 to 1,193 records: 205 initial recovered occurrences,
72 subsequent semantic recoveries and 13 exact relinks. Those are historical
database execution counts, not a benchmark of this new entry point.
The 85 later recoveries are provisional; 94 proposals remained unresolved
(including 62 already accepted or excluded contexts). The 903 historical
records have not been independently revalidated.

Before placing v2 into scheduled production use, execute it against known
real carousels, compare candidate bodies and counts with the preserved
reference evidence, and check its review journal. The historical recovery
artifacts, data, credentials, email contents, MongoDB backups and screenshots
are intentionally excluded from source control.
