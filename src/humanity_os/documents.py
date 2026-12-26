"""Local, source-preserving text and Markdown document ingestion."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from humanity_os.document_parsers import MAX_SOURCE_BYTES
from humanity_os.isolated_document_parser import parse_document_isolated
from humanity_os.memory import MemoryStore
from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
)

MAX_DOCUMENT_CHARS = 1_000_000
CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 150
ALLOWED_SUFFIXES = {".txt", ".md", ".markdown"}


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
            chunk_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(document_chunks)")
            }
            if "workspace_id" in chunk_columns:
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_document_chunks_workspace_document "
                    "ON document_chunks(workspace_id, document_id, ordinal)"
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
    def _has_authorship_registry(
        connection: sqlite3.Connection, principal_id: str | None,
    ) -> bool:
        """Return registry availability, denying unsafe current-schema fallback."""
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone() is not None
        if exists:
            return True
        has_schema_migrations = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone() is not None
        if has_schema_migrations or principal_id != OWNER_PRINCIPAL_ID:
            raise PermissionError(
                "Resource authorship registry is required for document access"
            )
        # Compatibility is limited to pre-migration, local-owner databases.
        return False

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
                self._has_authorship_registry(connection, actor_id)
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
                record_resource_authorship(
                    connection, resource_type="documents", resource_id=document_id,
                    workspace_id=workspace_id,
                    actor_kind="human" if actor_id is not None else "system",
                    actor_id=actor_id,
                    created_at=created_at,
                )
                for item in chunks:
                    record_resource_authorship(
                        connection, resource_type="document_chunks",
                        resource_id=item["id"], workspace_id=workspace_id,
                        actor_kind="human" if actor_id is not None else "system",
                        actor_id=actor_id, created_at=created_at,
                    )
        except sqlite3.IntegrityError as exc:
            raise ValueError("A document with identical content already exists") from exc
        return self.get(document_id, workspace_id=workspace_id, principal_id=actor_id)

    def create_binary(
        self, filename: str, data: bytes, declared_media_type: str, *,
        ocr_enabled: bool = False,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str = OWNER_PRINCIPAL_ID,
    ) -> dict:
        """Atomically parse, persist, and retain a bounded original PDF/DOCX."""
        if not isinstance(data, bytes) or not data or len(data) > MAX_SOURCE_BYTES:
            raise ValueError("Source file must contain 1 byte to 10 MiB")

        # Reject a missing authorization registry before invoking the isolated
        # parser. Parsing is expensive and may allocate substantial resources;
        # a request that cannot be attributed must not reach that boundary.
        with self._connect() as connection:
            self._has_authorship_registry(connection, actor_id)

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
                self._has_authorship_registry(connection, actor_id)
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
                record_resource_authorship(
                    connection, resource_type="documents", resource_id=document_id,
                    workspace_id=workspace_id,
                    actor_kind="human" if actor_id is not None else "system",
                    actor_id=actor_id,
                    created_at=created_at,
                )
                for chunk in chunks:
                    record_resource_authorship(
                        connection, resource_type="document_chunks",
                        resource_id=chunk[0], workspace_id=workspace_id,
                        actor_kind="human" if actor_id is not None else "system",
                        actor_id=actor_id, created_at=created_at,
                    )
                record_resource_authorship(
                    connection, resource_type="document_sources",
                    resource_id=document_id, workspace_id=workspace_id,
                    actor_kind="human" if actor_id is not None else "system",
                    actor_id=actor_id,
                    created_at=created_at,
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("A document with identical content already exists") from exc
        return self.get(document_id, workspace_id=workspace_id, principal_id=actor_id)

    def get(
        self, document_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        if workspace_id is None:
            return None
        with self._connect() as connection:
            sql = """SELECT id, filename, media_type, content_hash, character_count,
                            chunk_count, status, created_at FROM documents WHERE id = ?"""
            params: list[object] = [document_id]
            sql += " AND workspace_id = ?"
            params.append(workspace_id)
            has_authorship = self._has_authorship_registry(connection, principal_id)
            if has_authorship:
                sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'documents'
                      AND a.resource_id = documents.id
                      AND a.workspace_id = documents.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                params.append(principal_id)
            row = connection.execute(sql, params).fetchone()
            if row is None:
                return None
            chunk_sql = """SELECT c.id, c.ordinal, c.start_offset, c.end_offset,
                                  c.content_hash, c.content
                           FROM document_chunks c WHERE c.document_id = ?"""
            chunk_params: list[object] = [document_id]
            chunk_sql += " AND c.workspace_id = ?"
            chunk_params.append(workspace_id)
            if has_authorship:
                chunk_sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'document_chunks' AND a.resource_id = c.id
                      AND a.workspace_id = c.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                chunk_params.append(principal_id)
            chunks = connection.execute(
                chunk_sql + " ORDER BY c.ordinal", chunk_params
            ).fetchall()
        result = dict(row)
        result["chunks"] = [dict(item) for item in chunks]
        with self._connect() as connection:
            source_sql = """SELECT source_sha256, media_type AS source_media_type, parser,
                                 parser_version, page_count, source_locators_json
                          FROM document_sources WHERE document_id = ?"""
            source_params: list[object] = [document_id]
            source_sql += " AND workspace_id = ?"
            source_params.append(workspace_id)
            if has_authorship:
                source_sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'document_sources' AND a.resource_id = document_sources.document_id
                      AND a.workspace_id = document_sources.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                source_params.append(principal_id)
            source = connection.execute(source_sql, source_params).fetchone()
        if source is not None:
            result["source"] = dict(source)
            result["source"]["source_locators"] = json.loads(result["source"].pop("source_locators_json"))
        return result

    def get_source_file(
        self, document_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        """Return verified original binary bytes for one PDF/DOCX document."""
        if workspace_id is None:
            return None
        sql = """SELECT d.filename, s.media_type, s.source_sha256, s.source_bytes_base64
                 FROM documents d JOIN document_sources s
                   ON s.document_id = d.id AND s.workspace_id = d.workspace_id
                 WHERE d.id = ?"""
        params: list[object] = [document_id]
        sql += " AND d.workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            has_authorship = self._has_authorship_registry(connection, principal_id)
            if has_authorship:
                sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'documents' AND a.resource_id = d.id
                      AND a.workspace_id = d.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                ) AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'document_sources' AND a.resource_id = d.id
                      AND a.workspace_id = d.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                params.extend((principal_id, principal_id))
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
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor: str = "owner",
        actor_id: str | None = OWNER_PRINCIPAL_ID,
        actor_kind: str = "human",
    ) -> bool:
        """Delete one document and detach only provenance in its own workspace."""
        if workspace_id is None:
            return False
        if actor not in {"owner", "system"}:
            raise ValueError("Document deletion actor must be owner or system")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            exists_sql = "SELECT workspace_id FROM documents WHERE id = ?"
            exists_params: list[object] = [document_id]
            exists_sql += " AND workspace_id = ?"
            exists_params.append(workspace_id)
            has_authorship = self._has_authorship_registry(connection, actor_id)
            if has_authorship:
                exists_sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'documents' AND a.resource_id = documents.id
                      AND a.workspace_id = documents.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                exists_params.append(actor_id)
            exists = connection.execute(exists_sql, exists_params).fetchone()
            if exists is None:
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
                if references:
                    # This producer writes memory_events directly rather than
                    # through MemoryStore._event(); enforce the same migration
                    # integrity boundary before detaching any source fields.
                    MemoryStore._require_event_authorship_registry(connection)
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
                            id, proposal_id, memory_id, event_type, actor, occurred_at, details, workspace_id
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
                    record_resource_authorship(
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
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        """Build a bounded local context packet with exact source offsets."""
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
        self, document_id: str, chunk_id: str, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict | None:
        """Fetch full current provenance for one exact stored source chunk."""
        if workspace_id is None:
            return None
        sql = """SELECT d.id AS document_id, d.filename, d.media_type,
                        d.content_hash AS document_hash, c.id AS chunk_id, c.ordinal,
                        c.start_offset, c.end_offset, c.content_hash AS chunk_hash,
                        c.content AS excerpt
                 FROM documents d JOIN document_chunks c
                   ON c.document_id = d.id AND c.workspace_id = d.workspace_id
                 WHERE d.id = ? AND c.id = ?"""
        params: list[object] = [document_id, chunk_id]
        sql += " AND d.workspace_id = ? AND c.workspace_id = ?"
        params.extend((workspace_id, workspace_id))
        with self._connect() as connection:
            has_authorship = self._has_authorship_registry(connection, principal_id)
            if has_authorship:
                sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'documents' AND a.resource_id = d.id
                      AND a.workspace_id = d.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                ) AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'document_chunks' AND a.resource_id = c.id
                      AND a.workspace_id = c.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                params.extend((principal_id, principal_id))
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
        self, source: dict, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> bool:
        """Verify a context source against the current stored document and chunk."""
        if workspace_id is None:
            return False
        sql = """SELECT d.id AS document_id, d.filename, d.media_type,
                          d.content_hash AS document_hash, d.content AS document_content,
                          c.id AS chunk_id, c.ordinal, c.start_offset, c.end_offset,
                          c.content_hash AS chunk_hash, c.content AS excerpt
                   FROM documents d
                   JOIN document_chunks c
                     ON c.document_id = d.id AND c.workspace_id = d.workspace_id
                   WHERE d.id = ? AND c.id = ?"""
        params: list[object] = [source.get("document_id"), source.get("chunk_id")]
        sql += " AND d.workspace_id = ? AND c.workspace_id = ?"
        params.extend((workspace_id, workspace_id))
        with self._connect() as connection:
            has_authorship = self._has_authorship_registry(connection, principal_id)
            if has_authorship:
                sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'documents' AND a.resource_id = d.id
                      AND a.workspace_id = d.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                ) AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'document_chunks' AND a.resource_id = c.id
                      AND a.workspace_id = c.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                params.extend((principal_id, principal_id))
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
    @staticmethod
    def _encode_list_cursor(
        created_at: str, record_id: str, *, workspace_id: str,
        principal_id: str | None,
    ) -> str:
        payload = json.dumps(
            {"v": 1, "created_at": created_at, "record_id": record_id,
             "workspace_id": workspace_id, "principal_id": principal_id},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_list_cursor(
        cursor: str, *, workspace_id: str, principal_id: str | None,
    ) -> tuple[str, str]:
        try:
            if not cursor or len(cursor) > 1024:
                raise ValueError
            padded = cursor + "=" * (-len(cursor) % 4)
            payload = json.loads(
                base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
            )
            if (
                not isinstance(payload, dict) or payload.get("v") != 1
                or payload.get("workspace_id") != workspace_id
                or payload.get("principal_id") != principal_id
                or not isinstance(payload.get("created_at"), str)
                or not payload["created_at"]
                or not isinstance(payload.get("record_id"), str)
                or not payload["record_id"]
            ):
                raise ValueError
            return payload["created_at"], payload["record_id"]
        except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
            raise ValueError("Invalid document pagination cursor") from exc

    def list_page(
        self, limit: int = 30, cursor: str | None = None, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        if workspace_id is None:
            return {"items": [], "next_cursor": None}
        if not 1 <= limit <= 100:
            raise ValueError("Document limit must be between 1 and 100")
        sql = """SELECT id, filename, media_type, content_hash, character_count,
                        chunk_count, status, created_at FROM documents"""
        clauses = ["workspace_id = ?"]
        params: list[object] = [workspace_id]
        if cursor is not None:
            created_at, record_id = self._decode_list_cursor(
                cursor, workspace_id=workspace_id, principal_id=principal_id,
            )
            clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
            params.extend((created_at, created_at, record_id))
        sql += " WHERE " + " AND ".join(clauses)
        with self._connect() as connection:
            has_authorship = self._has_authorship_registry(connection, principal_id)
            if has_authorship:
                sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'documents' AND a.resource_id = documents.id
                      AND a.workspace_id = documents.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                params.append(principal_id)
            sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
            params.append(limit + 1)
            rows = connection.execute(sql, params).fetchall()
        has_more = len(rows) > limit
        items = [dict(row) for row in rows[:limit]]
        next_cursor = (
            self._encode_list_cursor(
                items[-1]["created_at"], items[-1]["id"],
                workspace_id=workspace_id, principal_id=principal_id,
            ) if has_more and items else None
        )
        return {"items": items, "next_cursor": next_cursor}

    def list(
        self, limit: int = 50, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        return self.list_page(
            limit=limit, workspace_id=workspace_id, principal_id=principal_id,
        )["items"]

    def search(
        self, query: str, limit: int = 20, *, workspace_id: str = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[dict]:
        if workspace_id is None:
            return []
        if not 1 <= limit <= 50:
            raise ValueError("Search limit must be between 1 and 50")
        terms = [term for term in re.findall(r"[\w-]{2,}", query.casefold())][:12]
        if not terms:
            raise ValueError("Search query must contain at least one word")
        results = []
        with self._connect() as connection:
            sql = """SELECT d.id AS document_id, d.filename, d.media_type,
                             d.content_hash AS document_hash, d.created_at, c.id AS chunk_id,
                             c.ordinal, c.start_offset, c.end_offset, c.content_hash AS chunk_hash,
                             c.content AS excerpt
                      FROM document_chunks c JOIN documents d ON d.id = c.document_id"""
            params: list[object] = []
            sql += " WHERE d.workspace_id = ? AND c.workspace_id = ?"
            params.extend((workspace_id, workspace_id))
            has_authorship = self._has_authorship_registry(connection, principal_id)
            if has_authorship:
                sql += """ AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'documents' AND a.resource_id = d.id
                      AND a.workspace_id = d.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                ) AND EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'document_chunks' AND a.resource_id = c.id
                      AND a.workspace_id = c.workspace_id
                      AND (a.visibility != 'personal_private'
                           OR (a.actor_kind = 'human' AND a.actor_id = ?))
                )"""
                params.extend((principal_id, principal_id))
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
