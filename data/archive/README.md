# Archive — withdrawn artifacts, kept so a decision can be re-read

Nothing here is loaded by the running service. Files are moved here rather than
deleted so that "why was this removed?" has an answer that is not a git
archaeology exercise.

## `links.yaml.withdrawn`

The curated citation map (`filename.md -> [{label, url}]`), withdrawn
2026-08-25 by the QA remediation plan, Phase 1.

Two reasons, both fatal:

1. **The join was broken.** The map is keyed by the document filename that the
   old folder-scan ingestion wrote into `meta["source"]`. Manifest-based
   ingestion writes the source *record id* there instead, so every lookup
   missed. Answers built from approved records rendered no link at all.
2. **It was a second source of truth for a fact the chunk already carries.**
   Every chunk stores the canonical URL that `source_policy` validated and that
   the model was shown in its source header. A separate table can only agree
   with that or contradict it — and 26 of its 39 entries carried
   `verified: false`, i.e. URLs nobody had confirmed, which would have been
   rendered to students as citations.

`src/ritaj/links.py` now builds the link from the cited chunk's own metadata and
re-validates it against the source policy (https, host exactly
`ritaj.birzeit.edu`). The citation, the model's source header, the sources panel
and the clickable link are the same string by construction.

Do not restore this file. If a source needs a second reviewed page, that belongs
in `data/navigation.yaml` as a reviewed destination, or as another record in
`data/sources.yaml` with its own canonical URL.
