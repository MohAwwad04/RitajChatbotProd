"""Project the embedding space down to something you can look at.

The stored e5 vectors are 1024-dimensional, which is invisible. We fit a PCA
basis on the corpus once (the 3 directions of greatest variance) and reuse that
same basis to place both the stored chunks and any live query into 3 axes. So
"close together in the plot" approximates "close together in the 1024-D space
the retriever actually searches".

The basis is cached: a query must be projected with the exact same axes the
chunks were drawn with, or the picture would be meaningless.
"""

import hashlib
import re
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import runtime_config, vectorstore
from .embeddings import embed_query
from .ingest import _split_sections, chunk_markdown, chunk_text, read_document, SUPPORTED

_DATA_DIR = Path("data/raw")


@lru_cache(maxsize=1)
def _fit():
    """Pull every stored vector and fit a 3-component PCA basis."""
    rows = sorted(vectorstore.get_all(), key=lambda row: row["id"])
    if not rows:
        return np.zeros(0), np.zeros((3, 0)), [], [0.0] * 3, "empty"

    X = np.asarray([r["embedding"] for r in rows], dtype=float)  # (n, 1024)
    if X.ndim != 2 or not np.isfinite(X).all():
        raise ValueError("stored embeddings must be finite vectors of equal length")

    # Embedded Qdrant's cosine search can re-normalize stored float32 vectors
    # by ~1e-8. Stable plotting uses four decimal places; the corpus fingerprint
    # below uses three so a search does not look like a new corpus.
    fingerprint_vectors = np.round(X, decimals=3)
    X = np.round(X, decimals=4)

    # A plot and its query projection must use the same corpus and PCA axes.
    # Sorting rows and fixing each axis sign make this identity stable across
    # workers even when Qdrant returns points in a different scroll order.
    digest = hashlib.sha256()
    for row in rows:
        digest.update(row["id"].encode("utf-8"))
        digest.update(b"\0")
    digest.update(fingerprint_vectors.tobytes())
    basis_id = digest.hexdigest()[:16]

    mean = X.mean(axis=0)
    # Right singular vectors of the centered matrix == principal axes.
    _, sing, Vt = np.linalg.svd(X - mean, full_matrices=False)
    components = np.zeros((3, X.shape[1]))
    components[:min(3, len(Vt))] = Vt[:3]
    for axis in components:
        if axis.any() and axis[np.argmax(np.abs(axis))] < 0:
            axis *= -1
    coords = (X - mean) @ components.T  # (n, 3)

    total = var_sum if (var_sum := (sing**2).sum()) else 1.0
    explained = [float(s * s / total) for s in sing[:3]]
    explained.extend([0.0] * (3 - len(explained)))

    points = [
        {
            "id": r["id"],
            "x": float(coords[i, 0]),
            "y": float(coords[i, 1]),
            "z": float(coords[i, 2]),
            "title": r["metadata"].get("title"),
            "source": r["metadata"].get("source"),
            "text": r["document"][:300],
        }
        for i, r in enumerate(rows)
    ]
    return mean, components, points, explained, basis_id


def points(*, refresh: bool = False) -> dict:
    """The stored chunks as 3D points, plus how much variance the axes keep."""
    if refresh:
        _fit.cache_clear()
    _, _, pts, explained, basis_id = _fit()
    return {"points": pts, "explained_variance": explained, "basis_id": basis_id}


def project_query(text: str, k: int = 3, *, expected_basis: str = "") -> dict:
    """Embed a query the same way retrieval does, then place it in the plot.

    `neighbors` are the chunks the store returns for this query in the real
    1024-D space (cosine), so you can compare what's *actually* nearest against
    what merely looks nearest after the lossy projection to 3D.
    """
    mean, components, points, _, basis_id = _fit()
    if expected_basis and expected_basis != basis_id:
        _fit.cache_clear()
        mean, components, points, _, basis_id = _fit()
    if not points:
        raise ValueError("no indexed chunks to project against")
    q = np.asarray(embed_query(text), dtype=float)
    if q.shape != mean.shape or not np.isfinite(q).all():
        raise ValueError("query embedding does not match the indexed corpus")
    coord = (q - mean) @ components.T

    neighbors = [
        {"id": cid, "distance": dist}
        for cid, dist in vectorstore.query(q.tolist(), k)
    ]
    return {
        "x": float(coord[0]),
        "y": float(coord[1]),
        "z": float(coord[2]),
        "basis_id": basis_id,
        "text": text,
        "neighbors": neighbors,
    }


_LIST_RE = re.compile(r"(\d+[.)]|[-*+])\s")


def chunking() -> dict:
    """Show how each raw document is split into structure-aware chunks.

    Re-runs the exact chunker used at index time (chunk_markdown) over data/raw,
    so this view matches what's actually stored. For each chunk we surface its
    "Title > Section" header, word count, and whether it kept a table or list
    whole -- the things structure-aware chunking does differently from a blind
    word window.
    """
    target = runtime_config.get("chunk_target")
    overlap = runtime_config.get("chunk_overlap")
    chunker = chunk_markdown if runtime_config.get("chunk_strategy") == "structure" else chunk_text

    documents = []
    for path in sorted(_DATA_DIR.rglob("*")):
        if path.suffix.lower() not in SUPPORTED:
            continue
        text = read_document(path)
        title, sections = _split_sections(text)

        chunks = []
        for c in chunker(text, target=target, overlap=overlap):
            header, _, body = c.partition("\n\n")
            if not body:
                header, body = "", c
            lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
            chunks.append({
                "header": header,
                "words": len(c.split()),
                "has_table": sum(ln.startswith("|") for ln in lines) >= 2,
                "has_list": sum(bool(_LIST_RE.match(ln)) for ln in lines) >= 2,
                "text": body[:700],
            })

        documents.append({
            "source": path.name,
            "title": title,
            "words": len(text.split()),
            "sections": len(sections),
            "chunks": chunks,
        })

    return {
        "documents": documents,
        "total_docs": len(documents),
        "total_chunks": sum(len(d["chunks"]) for d in documents),
    }
