"""Local, source-preserving text and Markdown document ingestion."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from humanity_os.document_parsers import MAX_SOURCE_BYTES
from humanity_os.isolated_document_parser import parse_document_isolated
from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
)

MAX_DOCUMENT_CHARS = 1_000_000
CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 150
ALLOWED_SUFFIXES = {".txt", ".md", ".markdown"}


def _record_required_resource_authorship(
    connection: sqlite3.Connection,
    *,
    resource_type: str,
    resource_id: str,
    workspace_id: str,
    actor_kind: str,
    actor_id: str | None,
    visibility: str = "personal_private",
    created_at: str | None = None,
) -> None:
    """Abort the surrounding write transaction if provenance cannot be recorded."""
    if not record_resource_authorship(
        connection,
        resource_type=resource_type,
        resource_id=resource_id,
        workspace_id=workspace_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        visibility=visibility,
        created_at=created_at,
    ):
        raise RuntimeError("Document resource authorship registry is required for writes")


class DocumentStore:
    """Persist bounded local documents and deterministic, attributable chunks."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    content_hash TEXT NOT NULL UNIQUE,
                    character_count INTEGER NOT NULL,
                    chunk_count INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    content TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS document_chunks (
                    id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    ordinal INTEGER NOT NULL,
                    start_offset INTEGER NOT NULL,
                    end_offset INTEGER NOT NULL,
                    content_hash TEXT NOT NULL,
                    content TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                    UNIQUE(document_id, ordinal)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_document_chunks_document "
                "ON document_chunks(document_id, ordinal)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS document_sources (
                    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
                    source_sha256 TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    parser TEXT NOT NULL,
                    parser_version TEXT NOT NULL,
                    page_count INTEGER,
                    source_bytes_base64 TEXT NOT NULL,
                    source_locators_json TEXT NOT NULL DEFAULT '[]',
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            source_columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(document_sources)"
                ).fetchall()
            }
            if "source_locators_json" not in source_columns:
                connection.execute(
                    "ALTER TABLE document_sources ADD COLUMN source_locators_json "
                    "TEXT NOT NULL DEFAULT '[]'"
                )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _normalize(filename: str, content: str) -> tuple[str, str, str]:
        safe_name = Path(filename.replace("\\", "/")).name.strip()
        suffix = Path(safe_name).suffix.lower()
        if not safe_name or suffix not in ALLOWED_SUFFIXES:
            raise ValueError("Only .txt, .md, and .markdown documents are supported")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Document content must be non-empty UTF-8 text")
        if "\x00" in content:
            raise ValueError("Document content cannot contain NUL characters")
        normalized = content.replace("\r\n", "\n").replace("\r", "\n")
        if len(normalized) > MAX_DOCUMENT_CHARS:
            raise ValueError("Document exceeds the 1,000,000 character limit")
        media_type = "text/markdown" if suffix in {".md", ".markdown"} else "text/plain"
        return safe_name, normalized, media_type

    @staticmethod
    def _chunk_ranges(content: str) -> list[tuple[int, int]]:
        ranges: list[tuple[int, int]] = []
        start = 0
        length = len(content)
        while start < length:
            end = min(start + CHUNK_SIZE, length)
            if end < length:
                boundary = content.rfind("\n", start + CHUNK_SIZE // 2, end)
                if boundary > start:
                    end = boundary + 1
            ranges.append((start, end))
            if end >= length:
                break
            start = max(end - CHUNK_OVERLAP, start + 1)
        return ranges

    def create(
        self, filename: str, content: str, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str = OWNER_PRINCIPAL_ID,
    ) -> dict:
        if not workspace_id or not actor_id:
            raise ValueError("Document creation requires non-empty workspace scope and actor identity")
        safe_name, normalized, media_type = self._normalize(filename, content)
        content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        document_id = str(uuid4())
        created_at = datetime.now(UTC).isoformat()
        ranges = self._chunk_ranges(normalized)
        chunks = []
        for ordinal, (start, end) in enumerate(ranges):
            chunk_text = normalized[start:end]
            chunk_hash = hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()
            chunk_id = hashlib.sha256(
                f"{document_id}:{ordinal}:{start}:{end}:{chunk_hash}".encode()
            ).hexdigest()
            chunks.append(
                {
                    "id": chunk_id,
                    "document_id": document_id,
                    "ordinal": ordinal,
                    "start_offset": start,
                    "end_offset": end,
                    "content_hash": chunk_hash,
                    "content": chunk_text,
                }
            )
        try:
            with self._connect() as connection:
                connection.execute(
                    """INSERT INTO documents(
                        id, filename, media_type, content_hash, character_count,
                        chunk_count, status, created_at, content, workspace_id
                    ) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?, ?, ?)""",
                    (
                        document_id, safe_name, media_type, content_hash, len(normalized),
                        len(chunks), created_at, normalized, workspace_id,
                    ),
                )
                connection.executemany(
                    """INSERT INTO document_chunks(
                        id, document_id, ordinal, start_offset, end_offset,
                        content_hash, content, workspace_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    [
                        (
                            item["id"], item["document_id"], item["ordinal"],
                            item["start_offset"], item["end_offset"],
                            item["content_hash"], item["content"], workspace_id,
                        )
                        for item in chunks
                    ],
                )
                _record_required_resource_authorship(
                    connection, resource_type="documents", resource_id=document_id,
                    workspace_id=workspace_id,
                    actor_kind="human" if actor_id is not None else "system",
                    actor_id=actor_id,
                    created_at=created_at,
                )
                for item in chunks:
                    _record_required_resource_authorship(
                        connection, resource_type="document_chunks",
                        resource_id=item["id"], workspace_id=workspace_id,
                        actor_kind="human" if actor_id is not None else "system",
                        actor_id=actor_id, created_at=created_at,
                    )
        except sqlite3.IntegrityError as exc:
            raise ValueError("A document with identical content already exists") from exc
        return self.get(
            document_id, workspace_id=workspace_id, principal_id=actor_id
        )

    def create_binary(
        self, filename: str, data: bytes, declared_media_type: str, *,
        ocr_enabled: bool = False,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str = OWNER_PRINCIPAL_ID,
    ) -> dict:
        """Atomically parse, persist, and retain a bounded original PDF/DOCX."""
        if not workspace_id or not actor_id:
            raise ValueError("Document creation requires non-empty workspace scope and actor identity")
        if not isinstance(data, bytes) or not data or len(data) > MAX_SOURCE_BYTES:
            raise ValueError("Source file must contain 1 byte to 10 MiB")
        parsed = parse_document_isolated(filename, data, ocr_enabled=ocr_enabled)
        if declared_media_type.split(";", 1)[0].strip().lower() != parsed.media_type:
            raise ValueError("Content-Type does not match the detected document format")

        _, normalized, _ = self._normalize(
            f"{Path(parsed.filename).stem}.txt", parsed.text
        )
        content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        document_id = str(uuid4())
        created_at = datetime.now(UTC).isoformat()
        chunks = []
        for ordinal, (start, end) in enumerate(self._chunk_ranges(normalized)):
            chunk_text = normalized[start:end]
            chunk_hash = hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()
            chunk_id = hashlib.sha256(
                f"{document_id}:{ordinal}:{start}:{end}:{chunk_hash}".encode()
            ).hexdigest()
            chunks.append((chunk_id, document_id, ordinal, start, end, chunk_hash, chunk_text))

        try:
            with self._connect() as connection:
                connection.execute(
                    """INSERT INTO documents(
                        id, filename, media_type, content_hash, character_count,
                        chunk_count, status, created_at, content, workspace_id
                    ) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?, ?, ?)""",
                    (document_id, parsed.filename, parsed.media_type, content_hash,
                     len(normalized), len(chunks), created_at, normalized, workspace_id),
                )
                connection.executemany(
                    """INSERT INTO document_chunks(
                        id, document_id, ordinal, start_offset, end_offset,
                        content_hash, content, workspace_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    [(*chunk, workspace_id) for chunk in chunks],
                )
                connection.execute(
                    """INSERT INTO document_sources(
                        document_id, source_sha256, media_type, parser,
                        parser_version, page_count, source_bytes_base64,
                        source_locators_json, workspace_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (document_id, parsed.source_sha256, parsed.media_type,
                     parsed.parser, parsed.parser_version, parsed.page_count,
                     base64.b64encode(data).decode("ascii"),
                     json.dumps(parsed.source_locators or [], ensure_ascii=False), workspace_id),
                )
                _record_required_resource_authorship(
                    connection, resource_type="documents", resource_id=document_id,
                    workspace_id=workspace_id,
                    actor_kind="human" if actor_id is not None else "system",
                    actor_id=actor_id,
                    created_at=created_at,
                )
                for chunk in chunks:
                    _record_required_resource_authorship(
                        connection, resource_type="document_chunks",
                        resource_id=chunk[0], workspace_id=workspace_id,
                        actor_kind="human" if actor_id is not None else "system",
                        actor_id=actor_id, created_at=created_at,
                    )
                _record_required_resource_authorship(
                    connection, resource_type="document_sources",
                    resource_id=document_id, workspace_id=workspace_id,
                    actor_kind="human" if actor_id is not None else "system",
                    actor_id=actor_id,
                    created_at=created_at,
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("A document with identical content already exists") from exc
        return self.get(
            document_id, workspace_id=workspace_id, principal_id=actor_id
        )

    def get(
        self,
        document_id: str,
        *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        if workspace_id is None:
            raise ValueError("Document reads require an explicit workspace scope")
        with self._connect() as connection:
            ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if ready is None:
                return None
            sql = """SELECT d.id, d.filename, d.media_type, d.content_hash, d.character_count,
                            d.chunk_count, d.status, d.created_at
                     FROM documents AS d
                     JOIN resource_authorship AS authorship
                       ON authorship.resource_type = 'documents'
                      AND authorship.resource_id = d.id
                      AND authorship.workspace_id = d.workspace_id
                     WHERE d.id = ? AND d.workspace_id = ?
                       AND (
                           authorship.visibility != 'personal_private'
                           OR (? IS NOT NULL AND authorship.actor_kind = 'human'
                               AND authorship.actor_id = ?)
                       )"""
            params: list[object] = [document_id, workspace_id, principal_id, principal_id]
            row = connection.execute(sql, params).fetchone()
            if row is None:
                return None
            chunk_sql = """SELECT c.id, c.ordinal, c.start_offset, c.end_offset,
                                  c.content_hash, c.content
                           FROM document_chunks AS c
                           JOIN resource_authorship AS authorship
                             ON authorship.resource_type = 'document_chunks'
                            AND authorship.resource_id = c.id
                            AND authorship.workspace_id = c.workspace_id
                           WHERE c.document_id = ? AND c.workspace_id = ?
                             AND (
                                 authorship.visibility != 'personal_private'
                                 OR (? IS NOT NULL AND authorship.actor_kind = 'human'
                                     AND authorship.actor_id = ?)
                             )"""
            chunk_params: list[object] = [
                document_id, workspace_id, principal_id, principal_id
            ]
            chunks = connection.execute(chunk_sql + " ORDER BY c.ordinal", chunk_params).fetchall()
        result = dict(row)
        result["chunks"] = [dict(item) for item in chunks]
        with self._connect() as connection:
            source_sql = """SELECT s.source_sha256, s.media_type AS source_media_type,
                                    s.parser, s.parser_version, s.page_count,
                                    s.source_locators_json
                             FROM document_sources AS s
                             JOIN resource_authorship AS authorship
                               ON authorship.resource_type = 'document_sources'
                              AND authorship.resource_id = s.document_id
                              AND authorship.workspace_id = s.workspace_id
                             WHERE s.document_id = ? AND s.workspace_id = ?
                               AND (
                                   authorship.visibility != 'personal_private'
                                   OR (? IS NOT NULL AND authorship.actor_kind = 'human'
                                       AND authorship.actor_id = ?)
                               )"""
            source_params: list[object] = [
                document_id, workspace_id, principal_id, principal_id
            ]
            source = connection.execute(source_sql, source_params).fetchone()
        if source is not None:
            result["source"] = dict(source)
            result["source"]["source_locators"] = json.loads(result["source"].pop("source_locators_json"))
        return result

    def get_source_file(
        self,
        document_id: str,
        *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        """Return verified original binary bytes for one PDF/DOCX document."""
        if workspace_id is None:
            raise ValueError("Document source reads require an explicit workspace scope")
        with self._connect() as connection:
            ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if ready is None:
                return None
        sql = """SELECT d.filename, s.media_type, s.source_sha256, s.source_bytes_base64
                 FROM documents AS d
                 JOIN document_sources AS s
                   ON s.document_id = d.id AND s.workspace_id = d.workspace_id
                 JOIN resource_authorship AS document_authorship
                   ON document_authorship.resource_type = 'documents'
                  AND document_authorship.resource_id = d.id
                  AND document_authorship.workspace_id = d.workspace_id
                 JOIN resource_authorship AS source_authorship
                   ON source_authorship.resource_type = 'document_sources'
                  AND source_authorship.resource_id = s.document_id
                  AND source_authorship.workspace_id = s.workspace_id
                 WHERE d.id = ? AND d.workspace_id = ?
                   AND (
                       document_authorship.visibility != 'personal_private'
                       OR (? IS NOT NULL AND document_authorship.actor_kind = 'human'
                           AND document_authorship.actor_id = ?)
                   )
                   AND (
                       source_authorship.visibility != 'personal_private'
                       OR (? IS NOT NULL AND source_authorship.actor_kind = 'human'
                           AND source_authorship.actor_id = ?)
                   )"""
        params: list[object] = [
            document_id, workspace_id, principal_id, principal_id, principal_id, principal_id
        ]
        with self._connect() as connection:
            row = connection.execute(sql, params).fetchone()
        if row is None:
            return None
        try:
            source_bytes = base64.b64decode(row["source_bytes_base64"], validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise RuntimeError("Stored document source has invalid binary encoding") from exc
        if (
            not source_bytes
            or len(source_bytes) > MAX_SOURCE_BYTES
            or hashlib.sha256(source_bytes).hexdigest() != row["source_sha256"]
        ):
            raise RuntimeError("Stored document source failed its integrity check")
        return {
            "filename": row["filename"],
            "media_type": row["media_type"],
            "content": source_bytes,
            "sha256": row["source_sha256"],
        }

    def delete(
        self, document_id: str, *, detach_memory_sources: bool = False,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        actor: str = "owner",
        actor_id: str | None = OWNER_PRINCIPAL_ID,
        actor_kind: str = "human",
    ) -> bool:
        """Delete one document and detach only provenance in its own workspace."""
        if workspace_id is None:
            raise ValueError("Document deletion requires an explicit workspace scope")
        if actor not in {"owner", "system"}:
            raise ValueError("Document deletion actor must be owner or system")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                return False
            exists_sql = """SELECT d.workspace_id, authorship.visibility,
                                   authorship.actor_kind, authorship.actor_id
                            FROM documents AS d
                            JOIN resource_authorship AS authorship
                              ON authorship.resource_type = 'documents'
                             AND authorship.resource_id = d.id
                             AND authorship.workspace_id = d.workspace_id
                            WHERE d.id = ? AND d.workspace_id = ?"""
            exists = connection.execute(exists_sql, (document_id, workspace_id)).fetchone()
            if exists is None:
                return False
            if exists["visibility"] == "personal_private" and not (
                actor_id is not None
                and exists["actor_kind"] == "human"
                and exists["actor_id"] == actor_id
            ):
                return False

            tables = {
                row["name"] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            if {"memory_proposals", "memory_items", "memory_events"}.issubset(tables):
                references = connection.execute(
                    """SELECT p.id AS proposal_id, m.id AS memory_id,
                              p.source_chunk_id AS proposal_chunk_id,
                              m.source_chunk_id AS memory_chunk_id
                       FROM memory_proposals p
                       LEFT JOIN memory_items m ON m.proposal_id = p.id
                       WHERE (p.source_document_id = ? OR m.source_document_id = ?)
                         AND p.workspace_id = ?
                       ORDER BY p.id""",
                    (document_id, document_id, exists["workspace_id"]),
                ).fetchall()
                if references and not detach_memory_sources:
                    raise ValueError(
                        "Document is cited by memory; repeat deletion with explicit source detachment"
                    )
                for reference in references:
                    connection.execute(
                        """UPDATE memory_proposals
                           SET source_document_id = NULL, source_chunk_id = NULL
                           WHERE id = ? AND source_document_id = ?""",
                        (reference["proposal_id"], document_id),
                    )
                    if reference["memory_id"] is not None:
                        connection.execute(
                            """UPDATE memory_items
                               SET source_document_id = NULL, source_chunk_id = NULL
                               WHERE id = ? AND source_document_id = ?""",
                            (reference["memory_id"], document_id),
                        )
                    occurred_at = datetime.now(UTC).isoformat()
                    event_id = str(uuid4())
                    connection.execute(
                        """INSERT INTO memory_events(
                            id, proposal_id, memory_id, event_type, actor, occurred_at, details,
                            workspace_id
                        ) VALUES (?, ?, ?, 'source_detached', ?, ?, ?, ?)""",
                        (
                            event_id,
                            reference["proposal_id"],
                            reference["memory_id"],
                            actor,
                            occurred_at,
                            json.dumps(
                                {
                                    "document_id": document_id,
                                    "source_chunk_ids": sorted({
                                        value for value in (
                                            reference["proposal_chunk_id"],
                                            reference["memory_chunk_id"],
                                        ) if value is not None
                                    }),
                                },
                                sort_keys=True,
                            ),
                            exists["workspace_id"],
                        ),
                    )
                    _record_required_resource_authorship(
                        connection,
                        resource_type="memory_events",
                        resource_id=event_id,
                        workspace_id=exists["workspace_id"],
                        actor_kind=actor_kind,
                        actor_id=actor_id,
                        created_at=occurred_at,
                    )
            result = connection.execute(
                "DELETE FROM documents WHERE id = ? AND workspace_id = ?",
                (document_id, exists["workspace_id"]),
            )
            return result.rowcount > 0

    def prepare_context(
        self,
        query: str,
        *,
        passage_limit: int = 5,
        max_context_chars: int = 8_000,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        """Build a bounded local context packet with exact source offsets."""
        if workspace_id is None:
            raise ValueError("Document context reads require an explicit workspace scope")
        if not 1 <= passage_limit <= 10:
            raise ValueError("Passage limit must be between 1 and 10")
        if not 512 <= max_context_chars <= 16_000:
            raise ValueError("Context character limit must be between 512 and 16,000")

        candidates = self.search(
            query, limit=50, workspace_id=workspace_id, principal_id=principal_id
        )
        passages: list[dict] = []
        context_parts: list[str] = []
        context_length = 0

        for item in candidates:
            if len(passages) >= passage_limit:
                break
            label = f"[S{len(passages) + 1}] "
            separator = "\n\n" if context_parts else ""
            available = max_context_chars - context_length - len(separator) - len(label)
            if available <= 0:
                break

            excerpt = item["excerpt"]
            truncated = len(excerpt) > available
            if truncated:
                excerpt = excerpt[:available]
            if not excerpt:
                break

            passage = {
                **item,
                "citation_id": f"S{len(passages) + 1}",
                "excerpt": excerpt,
                "end_offset": item["start_offset"] + len(excerpt),
                "truncated": truncated,
            }
            passages.append(passage)
            context_parts.append(label + excerpt)
            context_length += len(separator) + len(label) + len(excerpt)
            if truncated:
                break

        return {
            "query": query,
            "context": "\n\n".join(context_parts),
            "passages": passages,
            "processing": {
                "model_called": False,
                "external_processing": False,
                "retrieval": "local_lexical",
            },
        }

    def get_source_chunk(
        self,
        document_id: str,
        chunk_id: str,
        *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        """Fetch full current provenance only when both resource authorships allow it."""
        if workspace_id is None:
            raise ValueError("Document source reads require an explicit workspace scope")
        sql = """SELECT d.id AS document_id, d.filename, d.media_type,
                        d.content_hash AS document_hash, c.id AS chunk_id, c.ordinal,
                        c.start_offset, c.end_offset, c.content_hash AS chunk_hash,
                        c.content AS excerpt
                 FROM documents d
                 JOIN document_chunks c
                   ON c.document_id = d.id AND c.workspace_id = d.workspace_id
                 JOIN resource_authorship AS document_authorship
                   ON document_authorship.resource_type = 'documents'
                  AND document_authorship.resource_id = d.id
                  AND document_authorship.workspace_id = d.workspace_id
                 JOIN resource_authorship AS chunk_authorship
                   ON chunk_authorship.resource_type = 'document_chunks'
                  AND chunk_authorship.resource_id = c.id
                  AND chunk_authorship.workspace_id = c.workspace_id
                 WHERE d.id = ? AND c.id = ?
                   AND d.workspace_id = ? AND c.workspace_id = ?
                   AND (
                       document_authorship.visibility != 'personal_private'
                       OR (? IS NOT NULL AND document_authorship.actor_kind = 'human'
                           AND document_authorship.actor_id = ?)
                   )
                   AND (
                       chunk_authorship.visibility != 'personal_private'
                       OR (? IS NOT NULL AND chunk_authorship.actor_kind = 'human'
                           AND chunk_authorship.actor_id = ?)
                   )"""
        params: list[object] = [
            document_id, chunk_id, workspace_id, workspace_id,
            principal_id, principal_id, principal_id, principal_id,
        ]
        with self._connect() as connection:
            registry_ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'resource_authorship'"
            ).fetchone()
            if registry_ready is None:
                return None
            row = connection.execute(sql, params).fetchone()
        if row is None:
            return None
        source = dict(row)
        identity = ":".join(str(source[key]) for key in (
            "document_id", "chunk_id", "document_hash", "chunk_hash",
            "start_offset", "end_offset",
        ))
        source["citation_id"] = "src-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        return source

    def verify_source(
        self,
        source: dict,
        *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> bool:
        """Verify a context source against the current stored document and chunk."""
        if workspace_id is None:
            raise ValueError("Document source verification requires an explicit workspace scope")
        sql = """SELECT d.id AS document_id, d.filename, d.media_type,
                          d.content_hash AS document_hash, d.content AS document_content,
                          c.id AS chunk_id, c.ordinal, c.start_offset, c.end_offset,
                          c.content_hash AS chunk_hash, c.content AS excerpt
                   FROM documents d
                   JOIN document_chunks c
                     ON c.document_id = d.id AND c.workspace_id = d.workspace_id
                   JOIN resource_authorship AS document_authorship
                     ON document_authorship.resource_type = 'documents'
                    AND document_authorship.resource_id = d.id
                    AND document_authorship.workspace_id = d.workspace_id
                   JOIN resource_authorship AS chunk_authorship
                     ON chunk_authorship.resource_type = 'document_chunks'
                    AND chunk_authorship.resource_id = c.id
                    AND chunk_authorship.workspace_id = c.workspace_id
                   WHERE d.id = ? AND c.id = ?
                     AND (
                         document_authorship.visibility != 'personal_private'
                         OR (
                             ? IS NOT NULL
                             AND document_authorship.actor_kind = 'human'
                             AND document_authorship.actor_id = ?
                         )
                     )
                     AND (
                         chunk_authorship.visibility != 'personal_private'
                         OR (
                             ? IS NOT NULL
                             AND chunk_authorship.actor_kind = 'human'
                             AND chunk_authorship.actor_id = ?
                         )
                     )
                     AND d.workspace_id = ? AND c.workspace_id = ?"""
        params: list[object] = [
            source.get("document_id"), source.get("chunk_id"),
            principal_id, principal_id, principal_id, principal_id,
            workspace_id, workspace_id,
        ]
        with self._connect() as connection:
            registry_ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'resource_authorship'"
            ).fetchone()
            if registry_ready is None:
                return False
            row = connection.execute(sql, params).fetchone()
        if row is None:
            return False
        item = dict(row)
        start = item["start_offset"]
        end = item["end_offset"]
        if (
            source.get("filename") != item["filename"]
            or source.get("media_type") != item["media_type"]
            or source.get("document_hash") != item["document_hash"]
            or source.get("chunk_hash") != item["chunk_hash"]
            or source.get("start_offset") != start
            or source.get("end_offset") != end
            or source.get("ordinal") != item["ordinal"]
            or source.get("excerpt") != item["excerpt"]
            or hashlib.sha256(item["document_content"].encode("utf-8")).hexdigest() != item["document_hash"]
            or hashlib.sha256(item["excerpt"].encode("utf-8")).hexdigest() != item["chunk_hash"]
            or item["document_content"][start:end] != item["excerpt"]
        ):
            return False
        expected_chunk_id = hashlib.sha256(
            f"{item['document_id']}:{item['ordinal']}:{start}:{end}:{item['chunk_hash']}".encode()
        ).hexdigest()
        expected_citation_id = "src-" + hashlib.sha256(
            ":".join(str(source[key]) for key in (
                "document_id", "chunk_id", "document_hash", "chunk_hash",
                "start_offset", "end_offset",
            )).encode("utf-8")
        ).hexdigest()[:24]
        return (
            source.get("chunk_id") == item["chunk_id"]
            and source.get("citation_id") == expected_citation_id
            and expected_chunk_id == item["chunk_id"]
        )
    def list(
        self,
        limit: int = 50,
        *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if workspace_id is None:
            raise ValueError("Document reads require an explicit workspace scope")
        if not 1 <= limit <= 100:
            raise ValueError("Document limit must be between 1 and 100")
        sql = """SELECT d.id, d.filename, d.media_type, d.content_hash, d.character_count,
                        d.chunk_count, d.status, d.created_at
                 FROM documents AS d
                 JOIN resource_authorship AS authorship
                   ON authorship.resource_type = 'documents'
                  AND authorship.resource_id = d.id
                  AND authorship.workspace_id = d.workspace_id
                 WHERE d.workspace_id = ?
                   AND (
                       authorship.visibility != 'personal_private'
                       OR (? IS NOT NULL AND authorship.actor_kind = 'human'
                           AND authorship.actor_id = ?)
                   )
                 ORDER BY d.created_at DESC, d.id DESC LIMIT ?"""
        params: list[object] = [workspace_id, principal_id, principal_id, limit]
        with self._connect() as connection:
            ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if ready is None:
                return []
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def search(
        self,
        query: str,
        limit: int = 20,
        *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if workspace_id is None:
            raise ValueError("Document search requires an explicit workspace scope")
        if not 1 <= limit <= 50:
            raise ValueError("Search limit must be between 1 and 50")
        terms = [term for term in re.findall(r"[\w-]{2,}", query.casefold())][:12]
        if not terms:
            raise ValueError("Search query must contain at least one word")
        results = []
        with self._connect() as connection:
            registry_ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'resource_authorship'"
            ).fetchone()
            if registry_ready is None:
                return []
            sql = """SELECT d.id AS document_id, d.filename, d.media_type,
                             d.content_hash AS document_hash, d.created_at, c.id AS chunk_id,
                             c.ordinal, c.start_offset, c.end_offset, c.content_hash AS chunk_hash,
                             c.content AS excerpt
                      FROM document_chunks c
                      JOIN documents d ON d.id = c.document_id
                      JOIN resource_authorship AS document_authorship
                        ON document_authorship.resource_type = 'documents'
                       AND document_authorship.resource_id = d.id
                       AND document_authorship.workspace_id = d.workspace_id
                      JOIN resource_authorship AS chunk_authorship
                        ON chunk_authorship.resource_type = 'document_chunks'
                       AND chunk_authorship.resource_id = c.id
                       AND chunk_authorship.workspace_id = c.workspace_id"""
            clauses = [
                """(
                    document_authorship.visibility != 'personal_private'
                    OR (
                        ? IS NOT NULL
                        AND document_authorship.actor_kind = 'human'
                        AND document_authorship.actor_id = ?
                    )
                )""",
                """(
                    chunk_authorship.visibility != 'personal_private'
                    OR (
                        ? IS NOT NULL
                        AND chunk_authorship.actor_kind = 'human'
                        AND chunk_authorship.actor_id = ?
                    )
                )""",
            ]
            params: list[object] = [
                principal_id, principal_id, principal_id, principal_id
            ]
            if workspace_id is not None:
                clauses.extend(["d.workspace_id = ?", "c.workspace_id = ?"])
                params.extend((workspace_id, workspace_id))
            sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY d.created_at DESC, c.ordinal ASC"
            rows = connection.execute(sql, params)
            for row in rows:
                item = dict(row)
                normalized_excerpt = item["excerpt"].casefold()
                if all(term in normalized_excerpt for term in terms):
                    item.pop("created_at")
                    results.append(item)
                    if len(results) == limit:
                        break
        return results
