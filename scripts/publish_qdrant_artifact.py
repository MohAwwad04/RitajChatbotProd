#!/usr/bin/env python3
"""Copy the release-approved embedded vectors to remote Qdrant, then swap alias.

Use after build_index.py --publish and check_corpus_policy.py --release.
Requires QDRANT_MODE=remote, QDRANT_URL, QDRANT_API_KEY and
QDRANT_COLLECTION_ALIAS in the environment. Credentials are never printed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main() -> None:
    from qdrant_client import QdrantClient
    from ritaj import corpus, source_policy, vectorstore
    from ritaj.config import settings

    if os.getenv("QDRANT_MODE") != "remote" or not settings.qdrant_alias:
        sys.exit("Remote Qdrant mode and a read alias are required")
    if not settings.qdrant_url.startswith("https://") or not settings.qdrant_api_key:
        sys.exit("Remote Qdrant URL and API key are required")

    version = corpus.current_version()
    directory = corpus.artifact_dir(version)
    manifest = corpus.manifest(version)
    if not directory or not manifest or manifest.get("verified") is not True:
        sys.exit("No verified corpus artifact is published")
    report = source_policy.load_and_validate()
    if not report.ok or not report.approved:
        sys.exit("Source manifest failed approval policy")
    approved = {source.id: source for source in report.approved}
    frozen = {record.get("id"): record for record in manifest.get("sources", [])}
    if set(frozen) != set(approved):
        sys.exit("Artifact source set differs from current approvals")
    for sid, source in approved.items():
        if (frozen[sid].get("sha256"), frozen[sid].get("canonical_url")) != (
            source.sha256, source.canonical_url
        ):
            sys.exit(f"Artifact source {sid} differs from current approval")

    rows = [json.loads(line) for line in (directory / "chunks.jsonl").read_text().splitlines()
            if line.strip()]
    if len(rows) != manifest.get("chunks") or not rows:
        sys.exit("Artifact chunk count is invalid")
    for row in rows:
        meta = row.get("metadata") or {}
        source = approved.get(meta.get("source"))
        if not source or not meta.get("approved") or meta.get("url") != source.canonical_url:
            sys.exit("Artifact contains a chunk outside current approvals")

    embedded_path = directory / "qdrant"
    if not embedded_path.is_dir():
        sys.exit("Artifact has no embedded Qdrant vectors")
    local = QdrantClient(path=str(embedded_path))
    local_rows = []
    offset = None
    try:
        while True:
            page, offset = local.scroll(settings.collection, limit=100, offset=offset,
                                        with_payload=True, with_vectors=True)
            local_rows.extend(page)
            if offset is None:
                break
    finally:
        local.close()
    if len(local_rows) != len(rows):
        sys.exit("Embedded vector count differs from artifact chunks")
    chunk_ids = {row["id"] for row in rows}
    if {point.payload.get("chunk_id") for point in local_rows} != chunk_ids:
        sys.exit("Embedded vector IDs differ from artifact chunks")

    target = vectorstore.versioned_name(version)
    current = vectorstore.current_alias_target()
    if current == target:
        vectorstore.verify_count(target, len(rows))
        print(f"Already published: {target}, {len(rows)} verified points")
        return
    from qdrant_client.models import Distance, PointStruct, VectorParams

    dim = len(local_rows[0].vector)
    remote = vectorstore.client()
    if remote.collection_exists(target):
        remote.delete_collection(target)
    remote.create_collection(target, vectors_config=VectorParams(size=dim,
                                                                  distance=Distance.COSINE))
    for start in range(0, len(local_rows), 32):
        remote.upsert(
            target,
            points=[PointStruct(id=point.id, vector=point.vector, payload=point.payload)
                    for point in local_rows[start:start + 32]],
            wait=True,
        )
    vectorstore.verify_count(target, len(rows))
    previous = vectorstore.publish(target)
    if vectorstore.current_alias_target() != target:
        sys.exit("Alias switch did not verify")
    print(f"Published {target}: {len(rows)} approved route vectors; previous={previous or 'none'}")


if __name__ == "__main__":
    main()
