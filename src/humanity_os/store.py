"""SQLite persistence for the local single-user prototype."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from humanity_os.document_parsers import MAX_SOURCE_BYTES
from humanity_os.models import (
    ClaimNode,
    ClaimRelation,
    DecisionRecord,
    EvidenceAssessment,
    KnowledgeConflict,
    KnowledgeRecord,
    KnowledgeRevision,
)
from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    _validate_schema_migration_ledger,
    backfill_resource_authorship,
    record_resource_authorship,
    run_schema_migrations,
)


class KnowledgeStore:
    def __init__(self, database_path: str | Path) -> None:
        raw_path = str(database_path)
        self.database_path = str(Path(raw_path).expanduser()) if raw_path != ":memory:" else raw_path
        if self.database_path != ":memory:":
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialise()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _attribution_recorded(
        connection: sqlite3.Connection, resource_type: str, resource_id: str,
    ) -> bool:
        """Is this resource already attributed in the authorship registry?"""
        registry = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' "
            "AND name = 'resource_authorship'"
        ).fetchone()
        if registry is None:
            return False
        return connection.execute(
            "SELECT 1 FROM resource_authorship "
            "WHERE resource_type = ? AND resource_id = ?",
            (resource_type, resource_id),
        ).fetchone() is not None

    @staticmethod
    def _require_authorship_history(connection: sqlite3.Connection) -> None:
        """Reject damaged workspace authorship history before aggregate export."""
        from humanity_os.memory import MemoryStore

        try:
            MemoryStore._require_event_authorship_registry(connection)
        except (sqlite3.Error, ValueError, TypeError, KeyError, OverflowError) as exc:
            raise PermissionError(
                "Workspace export requires an intact resource authorship migration marker"
            ) from exc

    def _initialise(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS knowledge (
                    id TEXT PRIMARY KEY, visibility TEXT NOT NULL,
                    created_at TEXT NOT NULL, payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner')"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_knowledge_created_id "
                "ON knowledge(created_at DESC, id DESC)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS knowledge_revisions (
                    record_id TEXT NOT NULL,
                    revision INTEGER NOT NULL CHECK(revision >= 1),
                    actor TEXT NOT NULL CHECK(actor IN ('owner', 'system')),
                    change_reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                    PRIMARY KEY(record_id, revision)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_knowledge_revisions_created "
                "ON knowledge_revisions(record_id, revision DESC)"
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS knowledge_revisions_no_update
                   BEFORE UPDATE ON knowledge_revisions
                   BEGIN SELECT RAISE(ABORT, 'knowledge revisions are immutable'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS knowledge_revisions_no_delete
                   BEFORE DELETE ON knowledge_revisions
                   BEGIN SELECT RAISE(ABORT, 'knowledge revisions are immutable'); END"""
            )
            # Seed one baseline snapshot for records created before revision history existed.
            knowledge_columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(knowledge)"
                )
            }
            workspace_column = (
                ", workspace_id" if "workspace_id" in knowledge_columns else ""
            )
            existing_rows = connection.execute(
                f"SELECT id, payload{workspace_column} FROM knowledge"
            ).fetchall()
            for existing_row in existing_rows:
                record = KnowledgeRecord.model_validate_json(existing_row["payload"])
                record_workspace = (
                    existing_row["workspace_id"]
                    if "workspace_id" in knowledge_columns
                    else OWNER_WORKSPACE_ID
                )
                has_history = connection.execute(
                    "SELECT 1 FROM knowledge_revisions WHERE record_id = ? LIMIT 1",
                    (record.id,),
                ).fetchone()
                if has_history is None:
                    migrated_at = datetime.now(UTC)
                    baseline = KnowledgeRevision(
                        record_id=record.id,
                        revision=record.revision,
                        actor="system",
                        change_reason="history initialized during migration",
                        created_at=migrated_at,
                        snapshot=record,
                    )
                    connection.execute(
                        """INSERT INTO knowledge_revisions(
                            record_id, revision, actor, change_reason, created_at, payload
                        ) VALUES (?, ?, ?, ?, ?, ?)""",
                        (record.id, record.revision, "system",
                         "history initialized during migration", migrated_at.isoformat(),
                         baseline.model_dump_json()),
                    )
                    # The seeded baseline is a domain resource like any other
                    # revision, so it is attributed to the system that wrote
                    # it. A revision that already carries an attribution keeps
                    # it: re-materialising the history must not rewrite who
                    # the record belongs to.
                    if not self._attribution_recorded(
                        connection, "knowledge_revisions",
                        f"{record.id}:{record.revision}",
                    ):
                        record_resource_authorship(
                            connection,
                            resource_type="knowledge_revisions",
                            resource_id=f"{record.id}:{record.revision}",
                            workspace_id=record_workspace,
                            actor_kind="system",
                            actor_id=None,
                            visibility=(
                                "personal_private"
                                if record.visibility == "private"
                                else "workspace"
                            ),
                            created_at=migrated_at.isoformat(),
                        )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_decisions_created "
                "ON decisions(created_at DESC, id DESC)"
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS decisions_no_update
                   BEFORE UPDATE ON decisions
                   BEGIN SELECT RAISE(ABORT, 'decision ledger is append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS decisions_no_delete
                   BEFORE DELETE ON decisions
                   BEGIN SELECT RAISE(ABORT, 'decision ledger is append-only'); END"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS knowledge_conflicts (
                    id TEXT PRIMARY KEY,
                    record_a_id TEXT NOT NULL REFERENCES knowledge(id),
                    record_b_id TEXT NOT NULL REFERENCES knowledge(id),
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner',
                    UNIQUE(record_a_id, record_b_id),
                    CHECK(record_a_id < record_b_id)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_knowledge_conflicts_status "
                "ON knowledge_conflicts(status, created_at DESC)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS evidence_assessments (
                    id TEXT PRIMARY KEY,
                    knowledge_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    assessed_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_evidence_assessments_source_time
                   ON evidence_assessments(knowledge_id, source_id, assessed_at DESC, id DESC)"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS evidence_assessments_no_update
                   BEFORE UPDATE ON evidence_assessments
                   BEGIN SELECT RAISE(ABORT, 'evidence assessments are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS evidence_assessments_no_delete
                   BEFORE DELETE ON evidence_assessments
                   BEGIN SELECT RAISE(ABORT, 'evidence assessments are append-only'); END"""
            )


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
                    content TEXT NOT NULL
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
                    UNIQUE(document_id, ordinal)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_document_chunks_document "
                "ON document_chunks(document_id, ordinal)"
            )


    @staticmethod
    def checkpoint_database(database_path: str | Path) -> None:
        """Checkpoint committed WAL pages before offline replacement or deletion."""
        path = Path(database_path).expanduser()
        with closing(sqlite3.connect(str(path), timeout=10)) as connection:
            result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if result is not None and result[0] != 0:
                raise sqlite3.DatabaseError(
                    "SQLite WAL checkpoint is busy; stop all workspace processes and retry"
                )

    def backup(self, destination: str | Path) -> Path:
        """Create a consistent SQLite snapshot without overwriting an existing file."""
        target_path = Path(destination).expanduser()
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if self.database_path != ":memory:":
            database = Path(self.database_path).expanduser()
            protected_paths = {
                database.resolve(),
                Path(str(database) + "-wal").resolve(),
                Path(str(database) + "-shm").resolve(),
                Path(str(database) + "-journal").resolve(),
            }
            if target_path.resolve() in protected_paths:
                raise ValueError(
                    "Backup destination must differ from the active database and SQLite sidecars"
                )

        # O_EXCL prevents clobbering existing files and symlinks; 0600 protects personal data.
        descriptor = os.open(target_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        try:
            with closing(self._connect()) as source, closing(
                sqlite3.connect(str(target_path))
            ) as target:
                source.backup(target)
                result = target.execute("PRAGMA integrity_check").fetchone()[0]
                if result != "ok":
                    raise sqlite3.DatabaseError(f"Backup integrity check failed: {result}")
                if target.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise sqlite3.DatabaseError("Backup foreign key check failed")
                tables = {
                    row[0]
                    for row in target.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }
                if "knowledge" not in tables:
                    raise sqlite3.DatabaseError("Backup is missing the knowledge table")
            return target_path
        except Exception:
            target_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def verify_backup(backup_path: str | Path) -> int:
        """Verify SQLite integrity and every stored record; return record count.

        Every payload table is streamed one row at a time, so verifying a
        backup does not retain every serialized payload of the backup at once.
        The knowledge table stays mandatory: a backup without it is not a
        valid backup and is rejected, while the payload tables that older
        backups may not carry are optional.
        """
        path = Path(backup_path).expanduser()
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            result = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise sqlite3.DatabaseError(f"Backup integrity check failed: {result}")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.DatabaseError("Backup foreign key check failed")

            # Workspace ownership is enforced by triggers rather than SQL foreign
            # keys. A damaged/legacy backup can therefore contain a syntactically
            # valid workspace_id that does not resolve to any workspace.
            workspace_tables = (
                "knowledge",
                "knowledge_revisions",
                "decisions",
                "knowledge_conflicts",
                "evidence_assessments",
                "documents",
                "document_chunks",
                "document_sources",
                "memory_proposals",
                "memory_items",
                "memory_events",
                "agent_runs",
                "agent_events",
                "claims",
                "claim_relations",
                "claim_assessments",
                "reasoning_runs",
                "auth_audit_events",
                "resource_authorship",
            )
            existing_tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if "schema_migrations" in existing_tables:
                # A backup is not restorable merely because its pages and payloads
                # are readable. Validate durable migration markers and the schema
                # postconditions they claim before restore can replace live data.
                # Migration 3's domain-table inventory grew after historical stores were created.
                # Validate actual workspace references below while retaining strict checks
                # for later, version-specific security guards.
                _validate_schema_migration_ledger(
                    connection, skip_postcondition_versions=frozenset({3})
                )
            has_workspace_registry = "workspaces" in existing_tables
            if has_workspace_registry:
                # A registry row with a NULL/blank primary key can satisfy a
                # LEFT JOIN for equally malformed domain references in SQLite
                # schemas that do not enforce NOT NULL on TEXT PRIMARY KEY.
                invalid_workspace = connection.execute(
                    """SELECT 1 FROM workspaces
                       WHERE id IS NULL OR TRIM(id) = ''
                       LIMIT 1"""
                ).fetchone()
                if invalid_workspace is not None:
                    raise sqlite3.DatabaseError(
                        "Backup contains an invalid workspace registry entry"
                    )
            for table in workspace_tables:
                if table not in existing_tables:
                    continue
                columns = {
                    row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')
                }
                if "workspace_id" not in columns:
                    continue
                if not has_workspace_registry:
                    # Historical single-user stores can have workspace_id columns
                    # without the collaborative workspace registry. Accept only
                    # the canonical local-owner scope; arbitrary, blank, or NULL
                    # values remain untrusted and must fail closed.
                    invalid_workspace = connection.execute(
                        f'''SELECT 1
                            FROM "{table}"
                            WHERE workspace_id IS NULL
                               OR TRIM(workspace_id) = ''
                               OR workspace_id != ?
                            LIMIT 1''',
                        (OWNER_WORKSPACE_ID,),
                    ).fetchone()
                else:
                    invalid_workspace = connection.execute(
                        f'''SELECT 1
                            FROM "{table}" AS scoped
                            LEFT JOIN workspaces AS workspace
                              ON workspace.id = scoped.workspace_id
                            WHERE scoped.workspace_id IS NULL
                               OR TRIM(scoped.workspace_id) = ''
                               OR workspace.id IS NULL
                            LIMIT 1'''
                    ).fetchone()
                if invalid_workspace is not None:
                    raise sqlite3.DatabaseError(
                        f"Backup contains records referencing an unknown workspace in {table}"
                    )

            def validate_optional(
                table: str, select: str, model: type[BaseModel]
            ) -> None:
                """Validate every payload of an optional table, if it exists."""
                present = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (table,),
                ).fetchone()
                if present is None:
                    return
                for row in connection.execute(select):
                    model.model_validate_json(row[0])

            record_count = 0
            for row in connection.execute('SELECT payload FROM "knowledge"'):
                KnowledgeRecord.model_validate_json(row[0])
                record_count += 1

            source_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'document_sources'"
            ).fetchone()
            if source_table is not None:
                for source_row in connection.execute(
                    """SELECT ds.document_id, ds.source_sha256, ds.source_bytes_base64,
                              ds.source_locators_json, ds.media_type, ds.page_count,
                              d.content
                       FROM document_sources AS ds
                       LEFT JOIN documents AS d ON d.id = ds.document_id"""
                ):
                    encoded_source = source_row[2]
                    max_encoded_bytes = 4 * ((MAX_SOURCE_BYTES + 2) // 3)
                    if (
                        not isinstance(encoded_source, str)
                        or len(encoded_source) > max_encoded_bytes
                        or not isinstance(source_row[1], str)
                    ):
                        raise sqlite3.DatabaseError(
                            "Backup contains an oversized or invalid document source encoding"
                        )
                    try:
                        source_bytes = base64.b64decode(
                            encoded_source, validate=True
                        )
                    except (ValueError, binascii.Error, TypeError) as exc:
                        raise sqlite3.DatabaseError(
                            "Backup contains an invalid document source encoding"
                        ) from exc
                    if (
                        not source_bytes
                        or len(source_bytes) > MAX_SOURCE_BYTES
                        or not hmac.compare_digest(
                            hashlib.sha256(source_bytes).hexdigest(),
                            source_row[1],
                        )
                    ):
                        raise sqlite3.DatabaseError(
                            "Backup contains an invalid document source payload"
                        )

                    try:
                        source_locators = json.loads(source_row[3])
                    except (TypeError, json.JSONDecodeError) as exc:
                        raise sqlite3.DatabaseError(
                            "Backup contains invalid document source locators"
                        ) from exc
                    if not isinstance(source_row[6], str):
                        raise sqlite3.DatabaseError(
                            "Backup contains a document source without a matching document"
                        )
                    if not isinstance(source_locators, list):
                        raise sqlite3.DatabaseError(
                            "Backup contains invalid document source locators"
                        )
                    content_length = len(source_row[6])
                    docx_media_type = (
                        "application/vnd.openxmlformats-officedocument."
                        "wordprocessingml.document"
                    )
                    for locator in source_locators:
                        if (
                            not isinstance(locator, dict)
                            or type(locator.get("start_offset")) is not int
                            or type(locator.get("end_offset")) is not int
                            or locator["start_offset"] < 0
                            or locator["end_offset"] < locator["start_offset"]
                            or locator["end_offset"] > content_length
                            or locator.get("kind")
                            not in {"pdf_page", "docx_paragraph", "docx_table_row"}
                        ):
                            raise sqlite3.DatabaseError(
                                "Backup contains invalid document source locators"
                            )
                        kind = locator["kind"]
                        if kind == "pdf_page":
                            page = locator.get("page")
                            page_count = source_row[5]
                            if (
                                type(page) is not int
                                or page < 1
                                or type(page_count) is not int
                                or page > page_count
                                or source_row[4] != "application/pdf"
                            ):
                                raise sqlite3.DatabaseError(
                                    "Backup contains invalid document source locators"
                                )
                        elif kind == "docx_paragraph":
                            paragraph = locator.get("paragraph")
                            if (
                                type(paragraph) is not int
                                or paragraph < 0
                                or source_row[4]
                                != docx_media_type
                            ):
                                raise sqlite3.DatabaseError(
                                    "Backup contains invalid document source locators"
                                )
                        elif kind == "docx_table_row":
                            table = locator.get("table")
                            row = locator.get("row")
                            cells = locator.get("cells")
                            if (
                                type(table) is not int
                                or table < 0
                                or type(row) is not int
                                or row < 0
                                or not isinstance(cells, list)
                                or source_row[4]
                                != docx_media_type
                                or any(
                                    not isinstance(cell, dict)
                                    or type(cell.get("cell")) is not int
                                    or cell["cell"] < 0
                                    or not isinstance(cell.get("text"), str)
                                    for cell in cells
                                )
                            ):
                                raise sqlite3.DatabaseError(
                                    "Backup contains invalid document source locators"
                                )
            validate_optional(
                "knowledge_conflicts",
                'SELECT payload FROM "knowledge_conflicts"',
                KnowledgeConflict,
            )
            validate_optional(
                "knowledge_revisions",
                'SELECT payload FROM "knowledge_revisions"',
                KnowledgeRevision,
            )
            validate_optional(
                "decisions", 'SELECT payload FROM "decisions"', DecisionRecord
            )
            validate_optional(
                "evidence_assessments",
                'SELECT payload FROM "evidence_assessments"',
                EvidenceAssessment,
            )
            validate_optional("claims", 'SELECT payload FROM "claims"', ClaimNode)
            validate_optional(
                "claim_relations",
                'SELECT payload FROM "claim_relations"',
                ClaimRelation,
            )
            from humanity_os.models import ClaimAssessment
            from humanity_os.reasoning import ReasoningRun

            validate_optional(
                "reasoning_runs", 'SELECT payload FROM "reasoning_runs"', ReasoningRun
            )
            validate_optional(
                "claim_assessments",
                'SELECT payload FROM "claim_assessments"',
                ClaimAssessment,
            )
            return record_count


    def restore(self, backup_path: str | Path, safety_backup_path: str | Path) -> int:
        """Restore a verified snapshot after making a separate pre-restore backup.

        The caller must stop the application before invoking this operation.
        The active database is replaced atomically only after staging and validation.
        """
        if self.database_path == ":memory:":
            raise ValueError("Restore requires a file-backed database")
        database = Path(self.database_path)
        if database.is_symlink():
            raise ValueError("Refusing to replace a database symlink")
        source = Path(backup_path).expanduser()
        safety = Path(safety_backup_path).expanduser()
        if source.is_symlink() or not source.is_file():
            raise ValueError("Restore source must be a regular file, not a symlink")
        protected_files = (
            database,
            Path(str(database) + "-wal"),
            Path(str(database) + "-shm"),
            Path(str(database) + "-journal"),
        )
        if any(
            protected_file.exists() and os.path.samefile(source, protected_file)
            for protected_file in protected_files
        ):
            raise ValueError("Restore source must differ from the active database and SQLite sidecars")
        protected_paths = {path.resolve() for path in protected_files}
        if source.resolve() in protected_paths:
            raise ValueError("Restore source must differ from the active database and SQLite sidecars")
        if safety.resolve() in protected_paths:
            raise ValueError("Safety backup must differ from the active database and SQLite sidecars")
        if safety.resolve() == source.resolve():
            raise ValueError("Safety backup must be a separate file")
        record_count = self.verify_backup(source)

        # Preserve the current state before preparing any replacement.
        self.backup(safety)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{database.name}.restore-",
            suffix=".sqlite3",
            dir=str(database.parent),
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            source_uri = f"{source.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(source_uri, uri=True)) as source_connection, closing(
                sqlite3.connect(str(temporary))
            ) as staged_connection:
                source_connection.backup(staged_connection)
            staged_count = self.verify_backup(temporary)
            if staged_count != record_count:
                raise sqlite3.DatabaseError("Staged restore record count changed")

            # Run the same startup/migration sequence against the staged copy.
            # Any schema or dependent-store initialization failure must happen
            # before the active database is replaced.
            staged_store = KnowledgeStore(temporary)
            from humanity_os.claim_graph import ClaimGraphStore
            from humanity_os.reasoning import ReasoningEngine

            graph = ClaimGraphStore(str(temporary))
            from humanity_os.claim_assessments import ClaimAssessmentStore

            ClaimAssessmentStore(str(temporary))
            ReasoningEngine(str(temporary), staged_store, graph)

            # Dependent stores may recreate optional legacy tables after the
            # backup snapshot is copied. Re-apply the idempotent ownership
            # migration now that every domain table exists, before accepting
            # the restored database with its durable migration marker.
            from humanity_os.schema import _migration_003_domain_workspace_ownership

            with closing(sqlite3.connect(str(temporary))) as migration_connection:
                migration_connection.row_factory = sqlite3.Row
                _migration_003_domain_workspace_ownership(migration_connection)
                migration_connection.commit()
                # Migration 3 deliberately defers when any independently-owned
                # domain store has not initialized its tables yet. Restore only
                # initializes the stores needed to validate the database; normal
                # application startup can complete the migration after all stores
                # exist. A False result is not a successful marker and must not
                # turn an otherwise valid legacy restore into a failure.

            if self.verify_backup(temporary) != record_count:
                raise sqlite3.DatabaseError("Initialized restore record count changed")

            self.checkpoint_database(database)
            for suffix in ("-wal", "-shm", "-journal"):
                Path(str(database) + suffix).unlink(missing_ok=True)
            os.replace(temporary, database)
            return record_count
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def encode_cursor(
        record: KnowledgeRecord, *, workspace_id: str, principal_id: str | None,
        query: str | None = None,
    ) -> str:
        payload = json.dumps(
            {
                "v": 3,
                "created_at": record.created_at.isoformat(),
                "record_id": record.id,
                "workspace_id": workspace_id,
                "principal_id": principal_id,
                "query": query,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")

    @staticmethod
    def decode_cursor(
        cursor: str, *, workspace_id: str, principal_id: str | None,
        query: str | None = None,
    ) -> tuple[str, str]:
        try:
            if not cursor or len(cursor) > 1024:
                raise ValueError
            padded = cursor + "=" * (-len(cursor) % 4)
            payload = json.loads(
                base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
            )
            if (
                not isinstance(payload, dict)
                or payload.get("v") != 3
                or payload.get("workspace_id") != workspace_id
                or payload.get("principal_id") != principal_id
                or payload.get("query") != query
                or not isinstance(payload.get("created_at"), str)
                or not payload["created_at"]
                or not isinstance(payload.get("record_id"), str)
                or not payload["record_id"]
            ):
                raise ValueError
            return payload["created_at"], payload["record_id"]
        except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
            raise ValueError("Invalid pagination cursor") from exc

    def create(
        self, record: KnowledgeRecord, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str = OWNER_PRINCIPAL_ID,
        actor_kind: str = "human",
    ) -> KnowledgeRecord:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO knowledge(
                    id, visibility, created_at, payload, workspace_id
                ) VALUES (?, ?, ?, ?, ?)""",
                (record.id, record.visibility, record.created_at.isoformat(),
                 record.model_dump_json(), workspace_id),
            )
            revision = KnowledgeRevision(
                record_id=record.id, revision=1, actor="system",
                change_reason="record created", created_at=record.created_at, snapshot=record,
            )
            connection.execute(
                """INSERT INTO knowledge_revisions(
                    record_id, revision, actor, change_reason, created_at, payload, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (record.id, 1, "system", "record created",
                 record.created_at.isoformat(), revision.model_dump_json(), workspace_id),
            )
            record_resource_authorship(
                connection, resource_type="knowledge", resource_id=record.id,
                workspace_id=workspace_id, actor_kind=actor_kind, actor_id=actor_id,
                visibility="personal_private" if record.visibility == "private" else "workspace",
                created_at=record.created_at.isoformat(),
            )
            record_resource_authorship(
                connection, resource_type="knowledge_revisions",
                resource_id=f"{record.id}:1", workspace_id=workspace_id,
                actor_kind="system", actor_id=None,
                visibility="personal_private" if record.visibility == "private" else "workspace",
                created_at=record.created_at.isoformat(),
            )
        return record

    def get(
        self, record_id: str, *, workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> KnowledgeRecord | None:
        with self._connect() as connection:
            clauses = ["id = ?"]
            params: list[object] = [record_id]
            clauses.append("workspace_id = ?")
            params.append(workspace_id)
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                clauses.append("""(visibility != 'private' OR EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'knowledge' AND a.resource_id = knowledge.id
                      AND a.actor_kind = 'human' AND a.actor_id = ?))""")
                params.append(principal_id)
            else:
                has_schema_migrations = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
                ).fetchone() is not None
                if has_schema_migrations or principal_id != OWNER_PRINCIPAL_ID:
                    clauses.append("visibility != 'private'")
            row = connection.execute(
                "SELECT payload FROM knowledge WHERE " + " AND ".join(clauses), params
            ).fetchone()
        return KnowledgeRecord.model_validate_json(row["payload"]) if row else None

    def list(
        self, limit: int = 50, cursor: str | None = None, query: str | None = None,
        *, workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[KnowledgeRecord]:
        sql = "SELECT payload FROM knowledge"
        clauses: list[str] = []
        params: list[object] = []
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            clauses.append("workspace_id = ?")
            params.append(workspace_id)
            if has_authorship and principal_id is not None:
                clauses.append("""(visibility != 'private' OR EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'knowledge' AND a.resource_id = knowledge.id
                      AND a.actor_kind = 'human' AND a.actor_id = ?))""")
                params.append(principal_id)
            else:
                has_schema_migrations = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
                ).fetchone() is not None
                if has_schema_migrations or principal_id != OWNER_PRINCIPAL_ID:
                    clauses.append("visibility != 'private'")
            if query:
                escaped = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
                clauses.append("(payload LIKE ? ESCAPE '!')")
                params.append(f"%{escaped}%")
            if cursor:
                created_at, record_id = self.decode_cursor(
                    cursor, workspace_id=workspace_id, principal_id=principal_id,
                    query=query,
                )
                clauses.append("(created_at < ? OR (created_at = ? AND id < ?))")
                params.extend((created_at, created_at, record_id))
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [KnowledgeRecord.model_validate_json(row["payload"]) for row in rows]

    def update(
        self, record: KnowledgeRecord, change_reason: str = "updated via API",
        actor: str = "system",
        *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> KnowledgeRecord | None:
        if actor not in {"owner", "system"}:
            raise ValueError("Revision actor must be owner or system")
        reason = change_reason.strip()
        if not reason or len(reason) > 2_000:
            raise ValueError("Revision change reason must contain 1 to 2000 characters")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            clauses = ["id = ?"]
            params: list[object] = [record.id]
            clauses.append("workspace_id = ?")
            params.append(workspace_id)
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                clauses.append("""(visibility != 'private' OR EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'knowledge' AND a.resource_id = knowledge.id
                      AND a.actor_kind = 'human' AND a.actor_id = ?))""")
                params.append(principal_id)
            else:
                has_schema_migrations = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
                ).fetchone() is not None
                if has_schema_migrations or principal_id != OWNER_PRINCIPAL_ID:
                    clauses.append("visibility != 'private'")
            row = connection.execute(
                "SELECT payload, workspace_id FROM knowledge WHERE " + " AND ".join(clauses), params
            ).fetchone()
            if row is None:
                return None
            current = KnowledgeRecord.model_validate_json(row["payload"])
            updated = record.model_copy(update={
                "revision": current.revision + 1,
                "created_at": current.created_at,
                "updated_at": datetime.now(UTC),
            })
            now = updated.updated_at.isoformat()
            update_sql = "UPDATE knowledge SET visibility = ?, payload = ? WHERE id = ?"
            update_params: list[object] = [updated.visibility, updated.model_dump_json(), updated.id]
            update_sql += " AND workspace_id = ?"
            update_params.append(workspace_id)
            connection.execute(update_sql, update_params)
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is not None:
                revision_visibility = (
                    "personal_private" if updated.visibility == "private" else "workspace"
                )
                connection.execute(
                    """UPDATE resource_authorship SET visibility = ?
                       WHERE resource_type = 'knowledge' AND resource_id = ?""",
                    (revision_visibility, updated.id),
                )
                connection.execute(
                    """UPDATE resource_authorship SET visibility = ?
                       WHERE resource_type = 'knowledge_revisions'
                         AND resource_id IN (
                             SELECT record_id || ':' || CAST(revision AS TEXT)
                             FROM knowledge_revisions WHERE record_id = ?
                         )""",
                    (revision_visibility, updated.id),
                )
            revision_workspace = workspace_id or row["workspace_id"]
            revision = KnowledgeRevision(
                record_id=updated.id, revision=updated.revision, actor=actor,
                change_reason=reason, created_at=updated.updated_at, snapshot=updated,
            )
            connection.execute(
                """INSERT INTO knowledge_revisions(
                    record_id, revision, actor, change_reason, created_at, payload, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (updated.id, updated.revision, actor, reason, now, revision.model_dump_json(), revision_workspace),
            )
            record_resource_authorship(
                connection, resource_type="knowledge_revisions",
                resource_id=f"{updated.id}:{updated.revision}",
                workspace_id=revision_workspace,
                actor_kind="human" if actor == "owner" else "system",
                actor_id=actor_id if actor == "owner" else None,
                visibility="personal_private" if updated.visibility == "private" else "workspace",
                created_at=now,
            )
        return updated

    def list_revisions(
        self, record_id: str, limit: int = 100, *,
        workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[KnowledgeRevision]:
        if not 1 <= limit <= 100:
            raise ValueError("Revision limit must be between 1 and 100")
        sql = """SELECT r.payload FROM knowledge_revisions r
                  LEFT JOIN knowledge k ON k.id = r.record_id
                  WHERE r.record_id = ?"""
        params: list[object] = [record_id]
        sql += " AND r.workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                sql += """ AND (
                    (
                        k.id IS NOT NULL
                        AND (
                            k.visibility != 'private'
                            OR EXISTS (
                                SELECT 1 FROM resource_authorship a
                                WHERE a.resource_type = 'knowledge'
                                  AND a.resource_id = r.record_id
                                  AND a.actor_kind = 'human' AND a.actor_id = ?
                            )
                        )
                    )
                    OR (
                        k.id IS NULL
                        AND (
                            EXISTS (
                                SELECT 1 FROM resource_authorship a
                                WHERE a.resource_type = 'knowledge'
                                  AND a.resource_id = r.record_id
                                  AND a.actor_kind = 'human' AND a.actor_id = ?
                            )
                            OR EXISTS (
                                SELECT 1 FROM resource_authorship a
                                WHERE a.resource_type = 'knowledge_revisions'
                                  AND a.resource_id = r.record_id || ':' || CAST(r.revision AS TEXT)
                                  AND (
                                      a.visibility != 'personal_private'
                                      OR (a.actor_kind = 'human' AND a.actor_id = ?)
                                  )
                            )
                        )
                    )
                )"""
                params.extend((principal_id, principal_id, principal_id))
            else:
                sql += " AND 0 = 1"
            sql += " ORDER BY r.revision DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [KnowledgeRevision.model_validate_json(row["payload"]) for row in rows]

    def delete(
        self, record_id: str, *, workspace_id: str | None = OWNER_WORKSPACE_ID,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> bool:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            clauses = ["id = ?"]
            params: list[object] = [record_id]
            clauses.append("workspace_id = ?")
            params.append(workspace_id)
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                clauses.append("""(visibility != 'private' OR EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'knowledge' AND a.resource_id = knowledge.id
                      AND a.actor_kind = 'human' AND a.actor_id = ?))""")
                params.append(principal_id)
            else:
                has_schema_migrations = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
                ).fetchone() is not None
                if has_schema_migrations or principal_id != OWNER_PRINCIPAL_ID:
                    clauses.append("visibility != 'private'")
            row = connection.execute(
                "SELECT visibility FROM knowledge WHERE " + " AND ".join(clauses),
                params,
            ).fetchone()
            if row is None:
                return False
            if has_authorship:
                revision_visibility = (
                    "personal_private" if row["visibility"] == "private" else "workspace"
                )
                connection.execute(
                    """UPDATE resource_authorship SET visibility = ?
                       WHERE resource_type = 'knowledge_revisions'
                         AND resource_id IN (
                             SELECT record_id || ':' || CAST(revision AS TEXT)
                             FROM knowledge_revisions WHERE record_id = ?
                         )""",
                    (revision_visibility, record_id),
                )
            result = connection.execute(
                "DELETE FROM knowledge WHERE " + " AND ".join(clauses), params
            )
        return result.rowcount > 0

    def create_conflict(
        self, conflict: KnowledgeConflict, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> KnowledgeConflict:
        if not self._derived_knowledge_visible(
            [conflict.record_a_id, conflict.record_b_id],
            workspace_id=workspace_id, principal_id=actor_id,
        ):
            raise PermissionError("Conflict endpoints must be visible to the creating principal")
        if conflict.record_a_id >= conflict.record_b_id:
            raise ValueError("Conflict record IDs must be stored in canonical order")
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO knowledge_conflicts(
                       id, record_a_id, record_b_id, status, created_at, payload, workspace_id
                   ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    conflict.id,
                    conflict.record_a_id,
                    conflict.record_b_id,
                    conflict.status,
                    conflict.created_at.isoformat(),
                    conflict.model_dump_json(),
                    workspace_id,
                ),
            )
            record_resource_authorship(
                connection, resource_type="knowledge_conflicts", resource_id=conflict.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="workspace", created_at=conflict.created_at.isoformat(),
            )
        return conflict

    def _derived_knowledge_visible(
        self, knowledge_ids: list[str], *, workspace_id: str, principal_id: str | None
    ) -> bool:
        # Derived records must not disclose the existence or identifiers of private sources.
        if not knowledge_ids:
            return True
        if principal_id is None:
            return False
        return all(
            self.get(item_id, workspace_id=workspace_id, principal_id=principal_id) is not None
            for item_id in knowledge_ids
        )

    def get_conflict(
        self, conflict_id: str, *, workspace_id: str | None = None,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> KnowledgeConflict | None:
        if workspace_id is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM knowledge_conflicts WHERE id = ? AND workspace_id = ?",
                (conflict_id, workspace_id),
            ).fetchone()
        if row is None:
            return None
        conflict = KnowledgeConflict.model_validate_json(row["payload"])
        return conflict if self._derived_knowledge_visible(
            [conflict.record_a_id, conflict.record_b_id],
            workspace_id=workspace_id, principal_id=principal_id,
        ) else None

    def list_conflicts(
        self, status: str | None = None, limit: int = 50, *,
        workspace_id: str | None = None,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[KnowledgeConflict]:
        if not 1 <= limit <= 100:
            raise ValueError("Conflict limit must be between 1 and 100")
        if workspace_id is None:
            return []
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        clauses.append("workspace_id = ?")
        params.append(workspace_id)
        sql = "SELECT payload FROM knowledge_conflicts"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, id DESC"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        conflicts = [KnowledgeConflict.model_validate_json(row["payload"]) for row in rows]
        return [item for item in conflicts if self._derived_knowledge_visible(
            [item.record_a_id, item.record_b_id],
            workspace_id=workspace_id, principal_id=principal_id,
        )][:limit]

    def decide_conflict(
        self, conflict_id: str, status: str, resolution_note: str, *,
        workspace_id: str | None = None,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> KnowledgeConflict | None:
        if workspace_id is None:
            return None
        existing = self.get_conflict(
            conflict_id, workspace_id=workspace_id, principal_id=principal_id
        )
        if existing is None or existing.status != "pending_review":
            return None
        updated = existing.model_copy(
            update={
                "status": status,
                "resolution_note": resolution_note,
                "updated_at": datetime.now(UTC),
            }
        )
        sql = """UPDATE knowledge_conflicts
                 SET status = ?, payload = ?
                 WHERE id = ? AND status = 'pending_review'"""
        params: list[object] = [updated.status, updated.model_dump_json(), conflict_id]
        sql += " AND workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            result = connection.execute(sql, params)
        return updated if result.rowcount else None

    @staticmethod
    def _has_workspace_identity(connection: sqlite3.Connection) -> bool:
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        identity_tables = {
            "principals", "workspaces", "workspace_memberships",
            "service_identities", "principal_credentials",
            "workspace_capability_grants", "workspace_invitations",
            "resource_authorship",
        }
        if tables & identity_tables:
            return True
        if "knowledge" in tables:
            return "workspace_id" in {
                row["name"] for row in connection.execute("PRAGMA table_info(knowledge)")
            }
        return False

    @staticmethod
    def _require_decision_authorship_registry(connection: sqlite3.Connection) -> None:
        """Reject damaged workspace identity history while retaining true legacy support."""
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        migration_rows = (
            connection.execute("SELECT version, name FROM schema_migrations").fetchall()
            if "schema_migrations" in tables else []
        )
        marker = next(
            (row for row in migration_rows if int(row["version"]) == 5),
            None,
        )
        workspace_migration_reached = any(
            int(row["version"]) >= 5 for row in migration_rows
        )
        identity_tables = {
            "principals", "workspaces", "workspace_memberships",
            "service_identities", "principal_credentials",
            "workspace_capability_grants", "workspace_invitations",
            "resource_authorship",
        }
        has_identity_marker = bool(tables & identity_tables)
        if "knowledge" in tables:
            knowledge_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(knowledge)")
            }
            has_identity_marker = has_identity_marker or "workspace_id" in knowledge_columns

        if not workspace_migration_reached and has_identity_marker:
            raise PermissionError(
                "Decisions require a valid resource authorship migration marker"
            )
        if not workspace_migration_reached:
            return
        if marker is None or marker["name"] != "resource_authorship_registry":
            raise PermissionError(
                "Decisions require a valid resource authorship migration marker"
            )
        registry = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone()
        if registry is None:
            raise PermissionError("Decisions require the resource authorship registry")

    def create_decision(
        self, decision: DecisionRecord, *,
        workspace_id: str = OWNER_WORKSPACE_ID,
        actor_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> DecisionRecord:
        # Check before resolving source IDs so damaged metadata cannot be hidden
        # behind a visibility result, then recheck under the write transaction.
        with self._connect() as connection:
            self._require_decision_authorship_registry(connection)
        if not self._derived_knowledge_visible(
            decision.related_knowledge_ids,
            workspace_id=workspace_id, principal_id=actor_id,
        ):
            raise PermissionError("Decision sources must be visible to the creating principal")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_decision_authorship_registry(connection)
            connection.execute(
                "INSERT INTO decisions(id, created_at, payload, workspace_id) VALUES (?, ?, ?, ?)",
                (decision.id, decision.created_at.isoformat(), decision.model_dump_json(), workspace_id),
            )
            recorded = record_resource_authorship(
                connection, resource_type="decisions", resource_id=decision.id,
                workspace_id=workspace_id,
                actor_kind="human" if actor_id is not None else "system",
                actor_id=actor_id,
                visibility="workspace", created_at=decision.created_at.isoformat(),
            )
            if not recorded and self._has_workspace_identity(connection):
                raise PermissionError("Decision authorship metadata is unavailable")
        return decision

    def get_decision(
        self, decision_id: str, *, workspace_id: str | None = None,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> DecisionRecord | None:
        if workspace_id is None:
            return None
        sql = "SELECT payload FROM decisions WHERE id = ?"
        params: list[object] = [decision_id]
        sql += " AND workspace_id = ?"
        params.append(workspace_id)
        with self._connect() as connection:
            row = connection.execute(sql, params).fetchone()
        if row is None:
            return None
        decision = DecisionRecord.model_validate_json(row["payload"])
        return decision if self._derived_knowledge_visible(
            decision.related_knowledge_ids,
            workspace_id=workspace_id, principal_id=principal_id,
        ) else None

    def list_decisions(
        self, limit: int = 50, *, workspace_id: str | None = None,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> list[DecisionRecord]:
        if not 1 <= limit <= 100:
            raise ValueError("Decision limit must be between 1 and 100")
        if workspace_id is None:
            return []
        sql = "SELECT payload FROM decisions"
        params: list[object] = []
        sql += " WHERE workspace_id = ?"
        params.append(workspace_id)
        sql += " ORDER BY created_at DESC, id DESC"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        decisions = [DecisionRecord.model_validate_json(row["payload"]) for row in rows]
        return [item for item in decisions if self._derived_knowledge_visible(
            item.related_knowledge_ids,
            workspace_id=workspace_id, principal_id=principal_id,
        )][:limit]


    def export_workspace(
        self,
        workspace_id: str | None = None,
        *,
        principal_id: str | None = OWNER_PRINCIPAL_ID,
    ) -> dict:
        """Return a versioned portable export of one workspace.

        Omitting ``workspace_id`` preserves the legacy owner-only export guard;
        authenticated callers pass their resolved workspace explicitly.
        """
        if principal_id is None:
            raise PermissionError(
                "Workspace export requires an explicit requester; "
                "personal-private resources not visible to the requester "
                "cannot be exported anonymously"
            )
        selected_workspace = workspace_id or OWNER_WORKSPACE_ID
        selected_principal = principal_id
        legacy_owner_only = workspace_id is None
        table_columns = {
            "knowledge": ("id", "visibility", "created_at", "payload"),
            "knowledge_revisions": ("record_id", "revision", "actor", "change_reason", "created_at", "payload"),
            "decisions": ("id", "created_at", "payload"),
            "knowledge_conflicts": ("id", "record_a_id", "record_b_id", "status", "created_at", "payload"),
            "evidence_assessments": ("id", "knowledge_id", "source_id", "assessed_at", "payload"),
            "claims": ("id", "knowledge_id", "created_at", "payload"),
            "claim_relations": ("id", "source_claim_id", "target_claim_id", "relation", "created_at", "payload"),
            "reasoning_runs": ("id", "created_at", "payload"),
            "claim_assessments": ("id", "claim_id", "assessed_at", "payload"),
            "auth_audit_events": ("id", "occurred_at", "event_type", "subject"),
            "documents": ("id", "filename", "media_type", "content_hash", "character_count", "chunk_count", "status", "created_at", "content"),
            "document_chunks": ("id", "document_id", "ordinal", "start_offset", "end_offset", "content_hash", "content"),
            "document_sources": ("document_id", "source_sha256", "media_type", "parser", "parser_version", "page_count", "source_bytes_base64", "source_locators_json"),
            "memory_proposals": ("id", "title", "content", "rationale", "source_document_id", "source_chunk_id", "status", "created_at", "reviewed_at", "approved_memory_id"),
            "memory_items": ("id", "proposal_id", "title", "content", "content_hash", "rationale", "source_document_id", "source_chunk_id", "status", "created_at", "updated_at"),
            "memory_events": ("id", "proposal_id", "memory_id", "event_type", "actor", "occurred_at", "details"),
            "agent_runs": ("id", "agent_id", "tool_name", "status", "started_at", "finished_at", "input_digest", "result_digest", "error_code"),
            "agent_events": ("id", "run_id", "event_type", "occurred_at", "details"),
        }
        exported: dict[str, list[dict]] = {}
        with self._connect() as connection:
            # Keep all table reads on one SQLite snapshot while writers may be active.
            connection.execute("BEGIN")
            available = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            # Validate the export table schemas first.  This pass reads column
            # metadata only -- never a row -- so a database whose shape drifted
            # is reported with its own actionable error ("Unsupported ...
            # schema") instead of being blamed on the identity ledger.  The
            # authorship history check below still runs before any domain
            # content is read, so the fail-closed guarantee is unchanged.
            for table, columns in table_columns.items():
                if table not in available:
                    continue
                actual_columns = {
                    row["name"]
                    for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
                }
                operational_columns = (
                    {"worker_id", "lease_expires_at", "initiating_principal_id"}
                    if table == "agent_runs"
                    else {"initiating_principal_id"} if table == "agent_events" else set()
                )
                allowed_columns = set(columns) | operational_columns | {"workspace_id"}
                if (
                    not set(columns).issubset(actual_columns)
                    or not actual_columns.issubset(allowed_columns)
                ):
                    raise ValueError(
                        f"Unsupported {table} schema; update the workspace export version"
                    )

            # Current-schema databases must retain the authorship registry
            # AND a valid v5 migration marker: a retained table is not proof
            # that the migration ledger is intact.  Without them the aggregate
            # export cannot prove which private resources belong to the
            # requester, so fail closed before reading any domain table.
            # Legacy single-owner databases without migration markers retain
            # their owner-only compatibility path.
            if "schema_migrations" in available:
                self._require_authorship_history(connection)

            # A workspace export is an aggregate read. Do not let an Owner/Admin
            # export another human's personal-private material merely because
            # they can manage the workspace itself. Until per-resource export
            # filtering is implemented, reject the whole export fail-closed.
            if "resource_authorship" in available:
                foreign_private = connection.execute(
                    """SELECT 1
                       FROM resource_authorship AS resource
                       WHERE resource.workspace_id = ?
                         AND (
                             (
                                 resource.visibility = 'personal_private'
                                 AND NOT (
                             (resource.actor_kind = 'human'
                              AND resource.actor_id = ?)
                             OR (
                                 resource.actor_kind = 'system'
                                 AND resource.resource_type = 'knowledge_revisions'
                                 AND EXISTS (
                                     SELECT 1
                                     FROM knowledge_revisions AS revision
                                     JOIN resource_authorship AS parent
                                       ON parent.resource_type = 'knowledge'
                                      AND parent.resource_id = revision.record_id
                                      AND parent.workspace_id = resource.workspace_id
                                     WHERE resource.resource_id =
                                           revision.record_id || ':' ||
                                           CAST(revision.revision AS TEXT)
                                       AND parent.actor_kind = 'human'
                                       AND parent.actor_id = ?
                                       AND parent.visibility = 'personal_private'
                                 )
                             )
                             OR (
                                 resource.actor_kind = 'system'
                                 AND resource.resource_type = 'agent_events'
                                 AND EXISTS (
                                     SELECT 1
                                     FROM agent_events AS event
                                     JOIN agent_runs AS run
                                       ON run.id = event.run_id
                                      AND run.workspace_id = event.workspace_id
                                     JOIN resource_authorship AS parent
                                       ON parent.resource_type = 'agent_runs'
                                      AND parent.resource_id = run.id
                                      AND parent.workspace_id = run.workspace_id
                                     WHERE event.id = resource.resource_id
                                       AND event.workspace_id = resource.workspace_id
                                       AND parent.actor_kind = 'human'
                                       AND parent.actor_id = ?
                                       AND parent.visibility = 'personal_private'
                                 )
                             )
                             OR (
                                 resource.actor_kind = 'system'
                                 AND resource.resource_type = 'memory_events'
                                 AND EXISTS (
                                     SELECT 1
                                     FROM memory_events AS event
                                     JOIN resource_authorship AS parent
                                       ON parent.workspace_id = event.workspace_id
                                      AND parent.actor_kind = 'human'
                                      AND parent.actor_id = ?
                                      AND parent.visibility = 'personal_private'
                                      AND (
                                          (parent.resource_type = 'memory_items'
                                           AND parent.resource_id = event.memory_id)
                                          OR
                                          (parent.resource_type = 'memory_proposals'
                                           AND parent.resource_id = event.proposal_id)
                                      )
                                     WHERE event.id = resource.resource_id
                                       AND event.workspace_id = resource.workspace_id
                                 )
                             )
                         )
                             )
                             OR (
                                 resource.actor_kind = 'system'
                                 AND resource.visibility != 'personal_private'
                                 AND resource.resource_type NOT IN (
                                     'knowledge_revisions', 'memory_events', 'agent_events'
                                 )
                             )
                         )
                       LIMIT 1""",
                    (
                        selected_workspace,
                        selected_principal,
                        selected_principal,
                        selected_principal,
                        selected_principal,
                    ),
                ).fetchone()
                if foreign_private is not None:
                    raise PermissionError(
                        "Workspace export contains personal-private resources "
                        "authored by another principal; personal-private resources "
                        "not visible to the requester"
                    )
            for table, columns in table_columns.items():
                if table not in available:
                    exported[table] = []
                    continue
                actual_columns = {
                    row["name"]
                    for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
                }
                if "workspace_id" in actual_columns and legacy_owner_only:
                    workspace_ids = {
                        row["workspace_id"]
                        for row in connection.execute(
                            f'SELECT DISTINCT workspace_id FROM "{table}"'
                        ).fetchall()
                    }
                    if workspace_ids - {OWNER_WORKSPACE_ID}:
                        raise ValueError(
                            "This export endpoint currently supports only the local "
                            "owner workspace; select a workspace-specific export after "
                            "collaborative authorization is enabled"
                        )
                primary_key_info = connection.execute(
                    f'PRAGMA table_info("{table}")'
                ).fetchall()
                primary_key = [
                    row["name"]
                    for row in sorted(primary_key_info, key=lambda item: item["pk"])
                    if row["pk"]
                ]
                order = ", ".join(f'"{name}"' for name in primary_key) or "rowid"
                column_sql = ", ".join(f'"{name}"' for name in columns)
                select_sql = f'SELECT {column_sql} FROM "{table}"'
                select_params: tuple[object, ...] = ()
                if "workspace_id" in actual_columns:
                    select_sql += " WHERE workspace_id = ?"
                    select_params = (selected_workspace,)
                select_sql += f" ORDER BY {order}"
                rows = connection.execute(select_sql, select_params).fetchall()
                exported[table] = [dict(row) for row in rows]

        document = {
            "format": "humanity-os-workspace",
            "schema_version": "1.5.0",
            "exported_at": datetime.now(UTC).isoformat(),
            "data_policy": {
                "included": "workspace domain records, document provenance, explicit memory lifecycle, immutable history, and security audit metadata",
                "excluded": [
                    "owner password hashes",
                    "live session and CSRF token hashes",
                    "login throttling buckets",
                    "environment bearer tokens",
                    "derived search indexes and SQLite implementation metadata",
                ],
                "backup_note": "This export does not erase or supersede existing backups.",
            },
            "tables": exported,
        }
        canonical = json.dumps(
            document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        document["integrity"] = {
            "algorithm": "sha256",
            "canonical_document_sha256": hashlib.sha256(canonical).hexdigest(),
        }
        return document


    def import_workspace(
        self, source_path: str | Path, safety_backup_path: str | Path
    ) -> int:
        """Validate a portable export, stage it, back up the active DB, then replace it."""
        if self.database_path == ":memory:":
            raise ValueError("Workspace import requires a file-backed database")
        database = Path(self.database_path).expanduser()
        if database.is_symlink():
            raise ValueError("Refusing to replace a database symlink")
        source = Path(source_path).expanduser()
        safety = Path(safety_backup_path).expanduser()
        if source.is_symlink() or not source.is_file():
            raise ValueError("Workspace export must be a regular file, not a symlink")
        protected_paths = {
            database.resolve(),
            Path(str(database) + "-wal").resolve(),
            Path(str(database) + "-shm").resolve(),
            Path(str(database) + "-journal").resolve(),
        }
        if source.resolve() in protected_paths:
            raise ValueError("Workspace export must differ from the active database and SQLite sidecars")
        if safety.resolve() in protected_paths:
            raise ValueError("Safety backup must differ from the active database and SQLite sidecars")
        if source.resolve() == safety.resolve():
            raise ValueError("Workspace export and safety backup must be separate files")

        document = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or document.get("format") != "humanity-os-workspace":
            raise ValueError("Unsupported workspace export format")
        schema_version = document.get("schema_version")
        if schema_version not in {"1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"}:
            raise ValueError("Unsupported workspace export schema version")
        integrity = document.get("integrity")
        if not isinstance(integrity, dict) or integrity.get("algorithm") != "sha256":
            raise ValueError("Workspace export has no supported integrity metadata")
        unsigned = {key: value for key, value in document.items() if key != "integrity"}
        canonical = json.dumps(
            unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        actual_digest = hashlib.sha256(canonical).hexdigest()
        expected_digest = integrity.get("canonical_document_sha256")
        if not isinstance(expected_digest, str) or not hmac.compare_digest(
            actual_digest, expected_digest
        ):
            raise ValueError("Workspace export integrity check failed")

        tables = document.get("tables")
        table_names = (
            "knowledge",
            "knowledge_revisions",
            "decisions",
            "knowledge_conflicts",
            "evidence_assessments",
            "claims",
            "claim_relations",
            "reasoning_runs",
            "claim_assessments",
            "auth_audit_events",
        )
        if schema_version in {"1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"}:
            table_names = (*table_names, "documents", "document_chunks")
        if schema_version in {"1.2.0", "1.3.0", "1.4.0", "1.5.0"}:
            table_names = (*table_names, "memory_proposals", "memory_items", "memory_events")
        if schema_version in {"1.3.0", "1.4.0", "1.5.0"}:
            table_names = (*table_names, "agent_runs", "agent_events")
        if schema_version in {"1.4.0", "1.5.0"}:
            table_names = (*table_names, "document_sources")
        if not isinstance(tables, dict) or set(tables) != set(table_names):
            raise ValueError(f"Workspace export table set does not match schema {schema_version}")
        if schema_version == "1.0.0":
            tables = {**tables, "documents": [], "document_chunks": []}
        if schema_version in {"1.0.0", "1.1.0"}:
            tables = {**tables, "memory_proposals": [], "memory_items": [], "memory_events": []}
        if schema_version in {"1.0.0", "1.1.0", "1.2.0"}:
            tables = {**tables, "agent_runs": [], "agent_events": []}
        if schema_version in {"1.0.0", "1.1.0", "1.2.0", "1.3.0"}:
            tables = {**tables, "document_sources": []}
        if schema_version == "1.4.0":
            tables = {**tables, "document_sources": [
                {**row, "source_locators_json": "[]"} for row in tables["document_sources"]
            ]}
        if any(not isinstance(tables[name], list) for name in table_names):
            raise ValueError("Every exported table must contain a list of rows")

        # Validate document domain invariants independently of the outer export digest.
        document_rows = {row.get("id"): row for row in tables["documents"] if isinstance(row, dict)}
        if len(document_rows) != len(tables["documents"]):
            raise ValueError("Invalid document row in workspace export")
        for document in document_rows.values():
            content = document.get("content")
            if (
                not isinstance(content, str)
                or hashlib.sha256(content.encode("utf-8")).hexdigest() != document.get("content_hash")
                or type(document.get("character_count")) is not int
                or document["character_count"] != len(content)
                or type(document.get("chunk_count")) is not int
                or document["chunk_count"] < 0
            ):
                raise ValueError("Document content hash or character count is invalid")
        sources_by_document = {
            row.get("document_id"): row for row in tables["document_sources"] if isinstance(row, dict)
        }
        if len(sources_by_document) != len(tables["document_sources"]):
            raise ValueError("Invalid document source row in workspace export")
        for document_id, source in sources_by_document.items():
            try:
                source_bytes = base64.b64decode(source.get("source_bytes_base64", ""), validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("Document source binary encoding is invalid") from exc
            if (
                document_id not in document_rows
                or len(source_bytes) > 10 * 1024 * 1024
                or hashlib.sha256(source_bytes).hexdigest() != source.get("source_sha256")
            ):
                raise ValueError("Document source provenance or binary hash is invalid")
            try:
                locators = json.loads(source.get("source_locators_json", "[]"))
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Document source locators are invalid JSON") from exc
            if not isinstance(locators, list):
                raise TypeError("Document source locators must be a list")
            content_length = len(document_rows[document_id]["content"])
            for locator in locators:
                if (
                    not isinstance(locator, dict)
                    or type(locator.get("start_offset")) is not int
                    or type(locator.get("end_offset")) is not int
                    or locator["start_offset"] < 0
                    or locator["end_offset"] < locator["start_offset"]
                    or locator["end_offset"] > content_length
                    or locator.get("kind") not in {"pdf_page", "docx_paragraph", "docx_table_row"}
                ):
                    raise ValueError("Document source locator is outside extracted text bounds")
                kind = locator["kind"]
                if kind == "pdf_page":
                    page = locator.get("page")
                    page_count = source.get("page_count")
                    if (
                        type(page) is not int
                        or page < 1
                        or type(page_count) is not int
                        or page > page_count
                        or source.get("media_type") != "application/pdf"
                    ):
                        raise ValueError("Document source locator page is invalid")
                elif kind == "docx_paragraph":
                    paragraph = locator.get("paragraph")
                    if (
                        type(paragraph) is not int
                        or paragraph < 0
                        or source.get("media_type")
                        != "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    ):
                        raise ValueError("Document source locator paragraph is invalid")
                elif kind == "docx_table_row":
                    table = locator.get("table")
                    row = locator.get("row")
                    cells = locator.get("cells")
                    if (
                        type(table) is not int
                        or table < 0
                        or type(row) is not int
                        or row < 0
                        or not isinstance(cells, list)
                        or source.get("media_type")
                        != "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                        or any(
                            not isinstance(cell, dict)
                            or type(cell.get("cell")) is not int
                            or cell["cell"] < 0
                            or not isinstance(cell.get("text"), str)
                            for cell in cells
                        )
                    ):
                        raise ValueError("Document source locator table row is invalid")
        chunks_by_document: dict[str, list[dict]] = {}
        for chunk in tables["document_chunks"]:
            if not isinstance(chunk, dict):
                raise TypeError("Invalid document chunk row in workspace export")
            document_id = chunk.get("document_id")
            document = document_rows.get(document_id)
            content = chunk.get("content")
            start = chunk.get("start_offset")
            end = chunk.get("end_offset")
            if (
                document is None
                or not isinstance(content, str)
                or type(chunk.get("ordinal")) is not int
                or chunk["ordinal"] < 0
                or type(start) is not int
                or type(end) is not int
                or start < 0
                or end < start
                or document["content"][start:end] != content
                or hashlib.sha256(content.encode("utf-8")).hexdigest() != chunk.get("content_hash")
            ):
                raise ValueError("Document chunk provenance or content hash is invalid")
            expected_id = hashlib.sha256(
                f"{document_id}:{chunk.get('ordinal')}:{start}:{end}:{chunk.get('content_hash')}".encode()
            ).hexdigest()
            if chunk.get("id") != expected_id:
                raise ValueError("Document chunk identity is invalid")
            chunks_by_document.setdefault(document_id, []).append(chunk)
        for document_id, document in document_rows.items():
            chunks = sorted(chunks_by_document.get(document_id, []), key=lambda item: item["ordinal"])
            if len(chunks) != document["chunk_count"]:
                raise ValueError("Document chunk count does not match document metadata")
            for index, chunk in enumerate(chunks):
                if chunk["ordinal"] != index:
                    raise ValueError("Document chunk ordinals are not contiguous")
            if chunks and (chunks[0]["start_offset"] != 0 or chunks[-1]["end_offset"] != len(document["content"])):
                raise ValueError("Document chunk offsets do not cover the source document")
            for index, chunk in enumerate(chunks):
                if index:
                    previous = chunks[index - 1]
                    if (
                        chunk["start_offset"] <= previous["start_offset"]
                        or chunk["start_offset"] > previous["end_offset"]
                        or chunk["end_offset"] <= previous["end_offset"]
                    ):
                        raise ValueError("Document chunk sequence has a gap or invalid overlap")

        proposals = {
            row.get("id"): row for row in tables["memory_proposals"] if isinstance(row, dict)
        }
        if len(proposals) != len(tables["memory_proposals"]):
            raise ValueError("Invalid memory proposal row in workspace export")
        memory_items = {
            row.get("id"): row for row in tables["memory_items"] if isinstance(row, dict)
        }
        if len(memory_items) != len(tables["memory_items"]):
            raise ValueError("Invalid memory item row in workspace export")
        chunks_by_id = {row["id"]: row for row in tables["document_chunks"]}
        for proposal in proposals.values():
            if proposal.get("status") not in {"pending_review", "approved", "rejected"}:
                raise ValueError("Memory proposal has an invalid lifecycle status")
            if proposal.get("status") != "approved" and proposal.get("approved_memory_id") is not None:
                raise ValueError("Unapproved memory proposal cannot reference durable memory")
            source_document_id = proposal.get("source_document_id")
            source_chunk_id = proposal.get("source_chunk_id")
            if (source_document_id is None) != (source_chunk_id is None):
                raise ValueError("Memory proposal source references are incomplete")
            if source_document_id is not None:
                chunk = chunks_by_id.get(source_chunk_id)
                if chunk is None or chunk.get("document_id") != source_document_id:
                    raise ValueError("Memory proposal references an unknown document chunk")
        for memory in memory_items.values():
            proposal = proposals.get(memory.get("proposal_id"))
            content = memory.get("content")
            if (
                proposal is None
                or proposal.get("status") != "approved"
                or proposal.get("approved_memory_id") != memory.get("id")
                or not isinstance(content, str)
                or hashlib.sha256(content.encode("utf-8")).hexdigest() != memory.get("content_hash")
                or content != proposal.get("content")
                or memory.get("status") not in {"active", "archived"}
            ):
                raise ValueError("Memory item does not match its explicitly approved proposal")
            source_document_id = memory.get("source_document_id")
            source_chunk_id = memory.get("source_chunk_id")
            if (source_document_id is None) != (source_chunk_id is None):
                raise ValueError("Memory item source references are incomplete")
            if source_document_id is not None:
                chunk = chunks_by_id.get(source_chunk_id)
                if chunk is None or chunk.get("document_id") != source_document_id:
                    raise ValueError("Memory item references an unknown document chunk")
        for proposal in proposals.values():
            if proposal.get("status") == "approved" and proposal.get("approved_memory_id") not in memory_items:
                raise ValueError("Approved memory proposal is missing its durable memory item")
        for event in tables["memory_events"]:
            if not isinstance(event, dict):
                raise TypeError("Invalid memory event row in workspace export")
            if event.get("proposal_id") is not None and event["proposal_id"] not in proposals:
                raise ValueError("Memory event references an unknown proposal")
            if event.get("memory_id") is not None and event["memory_id"] not in memory_items:
                raise ValueError("Memory event references an unknown memory item")
            if event.get("proposal_id") is None and event.get("memory_id") is None:
                raise ValueError("Memory event has no subject")
            allowed_event_types = {
                "proposal_created",
                "proposal_approved",
                "proposal_rejected",
                "memory_archived",
                "memory_restored",
                "source_detached",
            }
            actor = event.get("actor")
            valid_actor = (
                isinstance(actor, str)
                and bool(actor.strip())
                and len(actor) <= 128
                and (actor != "system" or event.get("event_type") == "source_detached")
            )
            if event.get("event_type") not in allowed_event_types or not valid_actor:
                raise ValueError("Memory event has an unsupported type or actor")
            try:
                details = json.loads(event.get("details", ""))
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Memory event details are invalid JSON") from exc
            if not isinstance(details, dict):
                raise TypeError("Memory event details must be an object")

        from humanity_os.agent_runtime import AGENT_PROFILES, TOOL_CATALOG

        runs = {row.get("id"): row for row in tables["agent_runs"] if isinstance(row, dict)}
        if len(runs) != len(tables["agent_runs"]):
            raise ValueError("Invalid agent run row in workspace export")
        events_by_run: dict[str, list[dict]] = {}
        for run in runs.values():
            if (
                run.get("status") not in {"running", "completed", "failed"}
                or not isinstance(run.get("input_digest"), str)
                or len(run["input_digest"]) != 64
                or any(character not in "0123456789abcdef" for character in run["input_digest"])
                or not isinstance(run.get("agent_id"), str)
                or not isinstance(run.get("tool_name"), str)
            ):
                raise ValueError("Agent run metadata is invalid")
            if (
                run["agent_id"] not in AGENT_PROFILES
                or run["tool_name"] not in TOOL_CATALOG
                or run["tool_name"] not in AGENT_PROFILES[run["agent_id"]]["tools"]
            ):
                raise ValueError("Agent run references an unregistered capability")
            if run.get("status") == "completed":
                digest = run.get("result_digest")
                if (
                    not isinstance(digest, str)
                    or len(digest) != 64
                    or any(character not in "0123456789abcdef" for character in digest)
                    or run.get("error_code") is not None
                    or run.get("finished_at") is None
                ):
                    raise ValueError("Completed agent run metadata is invalid")
            if run.get("status") == "failed" and (
                not run.get("error_code")
                or run.get("result_digest") is not None
                or run.get("finished_at") is None
            ):
                raise ValueError("Failed agent run metadata is invalid")
            if run.get("status") == "running" and (
                run.get("finished_at") is not None or run.get("result_digest") is not None
            ):
                raise ValueError("Running agent run cannot have terminal metadata")
        for event in tables["agent_events"]:
            if not isinstance(event, dict) or event.get("run_id") not in runs:
                raise ValueError("Agent event references an unknown run")
            if event.get("event_type") not in {
                "tool_invocation_started",
                "tool_invocation_completed",
                "tool_invocation_failed",
            }:
                raise ValueError("Agent event type is invalid")
            try:
                details = json.loads(event.get("details", ""))
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Agent event details are invalid JSON") from exc
            if not isinstance(details, dict):
                raise TypeError("Agent event details must be an object")
            allowed_details = (
                {"agent_id", "tool_name"}
                if event["event_type"] == "tool_invocation_started"
                else {"status", "error_code"}
            )
            if set(details) != allowed_details:
                raise ValueError("Agent event contains unsupported or raw detail fields")
            events_by_run.setdefault(event["run_id"], []).append(event)
        for run_id, run in runs.items():
            run_events = events_by_run.get(run_id, [])
            types = {event["event_type"] for event in run_events}
            if "tool_invocation_started" not in types:
                raise ValueError("Agent run is missing its start event")
            if run["status"] == "running":
                if len(run_events) != 1:
                    raise ValueError("Running agent run cannot have terminal audit events")
            else:
                terminal_type = (
                    "tool_invocation_failed"
                    if run["status"] == "failed"
                    else "tool_invocation_completed"
                )
                if len(run_events) != 2 or terminal_type not in types:
                    raise ValueError("Agent run status does not match its audit events")
                terminal = next(
                    event for event in run_events if event["event_type"] == terminal_type
                )
                terminal_details = json.loads(terminal["details"])
                if (
                    terminal_details.get("status") != run["status"]
                    or terminal_details.get("error_code") != run.get("error_code")
                ):
                    raise ValueError("Agent terminal event does not match its run metadata")
            started = next(event for event in run_events if event["event_type"] == "tool_invocation_started")
            start_details = json.loads(started["details"])
            if start_details != {"agent_id": run["agent_id"], "tool_name": run["tool_name"]}:
                raise ValueError("Agent start event does not match its run metadata")

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{database.name}.import-",
            suffix=".sqlite3",
            dir=str(database.parent),
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        temporary.unlink()
        try:
            # Build every supported schema before inserting records. Authentication
            # identities and sessions are intentionally initialized empty.
            KnowledgeStore(temporary)
            from humanity_os.agent_runtime import AgentRuntimeStore
            from humanity_os.documents import DocumentStore
            from humanity_os.memory import MemoryStore

            DocumentStore(temporary)
            MemoryStore(temporary)
            AgentRuntimeStore(temporary)
            from humanity_os.auth import AuthStore
            from humanity_os.claim_assessments import ClaimAssessmentStore
            from humanity_os.claim_graph import ClaimGraphStore
            from humanity_os.evidence import EvidenceAssessmentStore
            from humanity_os.reasoning import ReasoningEngine

            AuthStore(temporary)
            DocumentStore(temporary)
            EvidenceAssessmentStore(temporary)
            graph = ClaimGraphStore(temporary)
            ClaimAssessmentStore(temporary)
            knowledge = KnowledgeStore(temporary)
            ReasoningEngine(temporary, knowledge, graph)

            with closing(sqlite3.connect(str(temporary))) as migration_connection:
                migration_connection.row_factory = sqlite3.Row
                run_schema_migrations(migration_connection)

            with closing(sqlite3.connect(str(temporary))) as connection:
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys = ON")
                for table in table_names:
                    columns = [
                        row[1]
                        for row in connection.execute(
                            f'PRAGMA table_info("{table}")'
                        ).fetchall()
                    ]
                    columns = [
                        column for column in columns
                        if column not in {
                            "workspace_id", "worker_id", "lease_expires_at",
                            "initiating_principal_id",
                        }
                    ]
                    if not columns:
                        raise ValueError(f"Workspace schema is missing table: {table}")
                    placeholders = ", ".join("?" for _ in columns)
                    column_sql = ", ".join(f'"{column}"' for column in columns)
                    for row in tables[table]:
                        if not isinstance(row, dict) or set(row) != set(columns):
                            raise ValueError(f"Invalid row shape in workspace table: {table}")
                        values = tuple(row[column] for column in columns)
                        connection.execute(
                            f'INSERT INTO "{table}" ({column_sql}) VALUES ({placeholders})',
                            values,
                        )
                violations = connection.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise ValueError("Workspace export contains broken foreign-key references")
                # Portable exports intentionally omit local identity metadata. The
                # destination owner is the only valid author for imported personal
                # workspace resources, so regenerate the registry after rows exist.
                backfill_resource_authorship(connection)
                connection.commit()

            record_count = self.verify_backup(temporary)
            self.backup(safety)
            self.checkpoint_database(database)
            for suffix in ("-wal", "-shm", "-journal"):
                Path(str(database) + suffix).unlink(missing_ok=True)
            os.replace(temporary, database)
            return record_count
        finally:
            temporary.unlink(missing_ok=True)

    def export_all(
        self, *, workspace_id: str | None = OWNER_WORKSPACE_ID, principal_id: str | None = OWNER_PRINCIPAL_ID
    ) -> list[KnowledgeRecord]:
        sql = "SELECT payload FROM knowledge"
        clauses: list[str] = []
        params: list[object] = []
        clauses.append("workspace_id = ?")
        params.append(workspace_id)
        with self._connect() as connection:
            has_authorship = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone() is not None
            if has_authorship and principal_id is not None:
                clauses.append("""(visibility != 'private' OR EXISTS (
                    SELECT 1 FROM resource_authorship a
                    WHERE a.resource_type = 'knowledge' AND a.resource_id = knowledge.id
                      AND a.actor_kind = 'human' AND a.actor_id = ?))""")
                params.append(principal_id)
            else:
                has_schema_migrations = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
                ).fetchone() is not None
                if has_schema_migrations or principal_id != OWNER_PRINCIPAL_ID:
                    clauses.append("visibility != 'private'")
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY created_at DESC, id DESC"
            rows = connection.execute(sql, params).fetchall()
        return [KnowledgeRecord.model_validate_json(row["payload"]) for row in rows]
