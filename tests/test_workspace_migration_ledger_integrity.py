def test_domain_store_can_initialize_before_auth_store(tmp_path):
    from humanity_os.auth import AuthStore
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "domain-before-auth.sqlite3"

    # KnowledgeStore owns only its domain tables. Coordinated identity/workspace
    # migrations must wait for the application startup sequence to initialize all
    # dependent stores; running them here would publish a partial authorship schema.
    KnowledgeStore(database)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'auth_sessions'"
        ).fetchone() is None
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone() is None

    # AuthStore may initialize identity primitives later, but migration 3 remains
    # deferred until the full domain table catalog is present.
    AuthStore(database)
    with sqlite3.connect(database) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(auth_sessions)")
        }
        assert "principal_id" in columns
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 1"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None
        assert connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall() == []
