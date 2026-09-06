"""Citation -> page link, taken from the cited chunk's own metadata.

The LLM never emits URLs. Once an answer is generated we know exactly which
passages it cited — the answer carries inline `[n]` markers, and `n` indexes the
passage list the prompt was built from — so the link under an answer is simply
the canonical URL of the source that passage came from.

## Why there is no longer a second map

There used to be one: `data/links.yaml`, a curated `filename.md -> [{label,
url}]` table consulted after generation. It had two faults, and the second is
the reason this module was rewritten.

  * **The join was broken.** The map is keyed by the document *filename* the old
    folder-scan ingestion wrote into `meta["source"]`. Manifest-based ingestion
    writes the record *id* there instead (`registration-instructions-ar`, not
    `admission_and_registration.md`), so every lookup missed and every answer
    from an approved record came back with no link at all.
  * **It was a second source of truth for the same fact.** A chunk already
    carries the canonical URL that the source policy validated, that the model
    was shown in its source header, and that the student sees in the sources
    list. A separate table of URLs can only ever agree with that or contradict
    it, and 26 of its 39 entries were marked `verified: false` — unconfirmed
    guesses that would have been rendered as citations.

So the map is gone (archived at `data/archive/links.yaml.withdrawn`) and the
link comes from the metadata. That makes the citation, the model's source
header, the sources panel and the clickable link the same string by
construction, rather than by four things being edited consistently.

Every URL is still re-validated here against the source policy — exact host
`ritaj.birzeit.edu`, https — because "it came from metadata" is an argument
about where a string was stored, not about what it says.
"""

import re

from . import source_policy

# At most one link per answer: the page of the best-ranked source the answer
# actually cited. Each source now contributes exactly one canonical URL (its
# own), so a longer list could only be built by adding pages the answer did not
# rest on — which is what the withdrawn map did.
MAX_LINKS = 1

# Matches inline citation markers like [1], [2] in the generated answer.
_CITE = re.compile(r"\[(\d+)\]")


def _cited_indices(answer: str, n_passages: int) -> list[int]:
    """0-based passage indices cited in `answer`, in first-seen order.

    Drops out-of-range markers (a `[9]` with only 6 passages) so a stray citation
    can't index past the list.
    """
    seen: list[int] = []
    for m in _CITE.finditer(answer or ""):
        i = int(m.group(1)) - 1
        if 0 <= i < n_passages and i not in seen:
            seen.append(i)
    return seen


def link_for_meta(meta: dict) -> dict | None:
    """The clickable page for one chunk's metadata, or None if it has no valid one.

    None is a normal outcome: a development chunk built by the folder scan has
    no URL, and a record whose URL fails the policy must not be rendered as a
    citation a student can click.
    """
    url = (meta or {}).get("url") or ""
    if source_policy.check_url(url) is not None:
        return None
    label = (meta.get("title") or "").strip() or url
    return {"label": label[:120], "url": url}


def links_for(passages: list[tuple[str, dict]], answer: str) -> list[dict]:
    """Return the page link for the doc the answer cited (at most MAX_LINKS).

    `passages` is the reranked (chunk, metadata) list used to build the prompt,
    so passage index i corresponds to the `[i+1]` marker. Passages are ranked
    best-first, so we walk the cited ones in rank order and use the first that
    has a valid canonical URL — a tangential citation to a lower-ranked doc does
    not surface an off-topic page. With no citation markers at all, the single
    best-retrieved doc stands in.
    """
    if not passages:
        return []

    indices = _cited_indices(answer, len(passages))
    if not indices:
        # No citation to key on — fall back to the single best-retrieved doc.
        indices = [0]

    out: list[dict] = []
    seen_urls: set[str] = set()
    for i in sorted(indices):
        link = link_for_meta(passages[i][1])
        if link is None or link["url"] in seen_urls:
            continue
        seen_urls.add(link["url"])
        out.append(link)
        if len(out) >= MAX_LINKS:
            break
    return out
