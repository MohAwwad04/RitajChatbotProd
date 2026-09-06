"""Model-free tests for the deterministic page-link layer (links.py).

Rewritten 2026-08-25 (QA remediation, Phase 1). The link used to come from a
curated `data/links.yaml` map keyed by document *filename*, while
manifest-based ingestion writes the source *record id* into `meta["source"]` —
so the join never matched and an answer from an approved record carried no link
at all. These tests are therefore written against chunk metadata, which is where
the canonical URL has always lived.

What is under test: which cited passage the link is taken from, and the refusal
of any URL the source policy would not admit. There is no map to stub, which is
the point — there is no longer a second place a URL can come from.
"""

from ritaj import links

RITAJ = "https://ritaj.birzeit.edu"


def _p(*sources):
    """Passages (chunk, meta) for the given (id, url[, title]) tuples."""
    out = []
    for entry in sources:
        sid, url = entry[0], entry[1]
        title = entry[2] if len(entry) > 2 else sid.replace("-", " ")
        out.append((f"chunk for {sid}", {"source": sid, "title": title, "url": url}))
    return out


REGISTRATION = ("registration-instructions-ar", f"{RITAJ}/reg/instructions", "تعليمات التسجيل")
CALENDAR = ("academic-calendar-ar", f"{RITAJ}/academic-calendar", "التقويم الأكاديمي")
BOARDS = ("message-boards", f"{RITAJ}/bzu-msgs/boards", "Message boards")


def test_returns_the_cited_sources_own_page():
    passages = _p(CALENDAR, REGISTRATION)
    out = links.links_for(passages, "Follow the registration instructions [2].")
    assert out == [{"label": "تعليمات التسجيل", "url": f"{RITAJ}/reg/instructions"}]


def test_uses_best_ranked_cited_source_only():
    # Cited as [2] then [1]; passages are reranked best-first, so passage 0 wins
    # — not citation order, and not every cited doc.
    passages = _p(REGISTRATION, CALENDAR)
    out = links.links_for(passages, "See [2] and also [1].")
    assert out == [{"label": "تعليمات التسجيل", "url": f"{RITAJ}/reg/instructions"}]


def test_skips_a_cited_doc_with_no_usable_url():
    # A development chunk (folder scan) carries no URL. Fall through to the next
    # cited source rather than returning nothing.
    passages = _p(("dev-doc", ""), REGISTRATION)
    out = links.links_for(passages, "See [1] and [2].")
    assert out == [{"label": "تعليمات التسجيل", "url": f"{RITAJ}/reg/instructions"}]


def test_dedupes_the_same_page_cited_twice():
    passages = _p(REGISTRATION, REGISTRATION)
    out = links.links_for(passages, "Steps [1]. And again [1][2].")
    assert out == [{"label": "تعليمات التسجيل", "url": f"{RITAJ}/reg/instructions"}]


def test_only_the_primary_source_contributes():
    passages = _p(REGISTRATION, CALENDAR, BOARDS)
    out = links.links_for(passages, "[1][2][3]")
    assert [link["url"] for link in out] == [f"{RITAJ}/reg/instructions"]
    assert len(out) <= links.MAX_LINKS


def test_falls_back_to_top1_when_the_answer_cited_nothing():
    passages = _p(REGISTRATION, CALENDAR)
    out = links.links_for(passages, "An answer with no citation markers.")
    assert out == [{"label": "تعليمات التسجيل", "url": f"{RITAJ}/reg/instructions"}]


def test_out_of_range_citation_is_ignored_then_falls_back():
    passages = _p(REGISTRATION, CALENDAR)
    out = links.links_for(passages, "See [9].")
    assert out == [{"label": "تعليمات التسجيل", "url": f"{RITAJ}/reg/instructions"}]


def test_empty_passages_returns_empty():
    assert links.links_for([], "[1]") == []


# --- the policy, applied to the metadata itself ------------------------------
def test_an_off_host_url_in_metadata_is_never_rendered():
    """Metadata is where the URL is stored, not an argument that it is valid."""
    for url in (
        "https://www.birzeit.edu/en/admissions",
        "https://evil-ritaj.birzeit.edu/reg/",
        "https://ritaj.birzeit.edu.attacker.test/reg/",
        "http://ritaj.birzeit.edu/reg/",
        "javascript:alert(1)",
        "",
    ):
        assert links.links_for(_p(("x", url)), "[1]") == [], url


def test_every_returned_url_is_one_a_passage_carried():
    """Property: no link is produced that no cited chunk claimed."""
    passages = _p(REGISTRATION, CALENDAR, BOARDS)
    carried = {meta["url"] for _, meta in passages}
    out = links.links_for(passages, "Mix it up [3][1][2] and [2] again.")
    assert out
    assert all(link["url"] in carried for link in out)


def test_the_link_is_the_same_string_the_student_is_shown_as_the_source():
    """The citation, the source panel and the link cannot drift apart."""
    passages = _p(REGISTRATION)
    link = links.links_for(passages, "[1]")[0]
    assert link["url"] == passages[0][1]["url"]
    assert link["label"] == passages[0][1]["title"]


def test_a_missing_title_falls_back_to_the_url_not_to_nothing():
    passages = [("chunk", {"source": "x", "url": f"{RITAJ}/reg/", "title": ""})]
    assert links.links_for(passages, "[1]") == [
        {"label": f"{RITAJ}/reg/", "url": f"{RITAJ}/reg/"}
    ]


def test_an_over_long_title_is_truncated():
    passages = [("chunk", {"source": "x", "url": f"{RITAJ}/reg/", "title": "ت" * 400})]
    assert len(links.links_for(passages, "[1]")[0]["label"]) == 120
