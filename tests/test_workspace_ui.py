from fastapi.testclient import TestClient

from humanity_os.app import create_app


def test_workspace_ui_and_assets_are_served_without_unlocking_api(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    home = client.get("/")
    assert home.status_code == 200
    assert home.headers["cache-control"] == "no-store"
    assert "HUMANITY ONE" in home.text
    assert 'id="theme-mode"' in home.text
    assert '<option value="system" selected>System</option>' in home.text
    assert '<option value="light">Light</option>' in home.text
    assert '<option value="dark">Dark</option>' in home.text
    assert 'id="memory-proposal-form"' in home.text
    assert 'id="provider-consent"' in home.text
    assert 'id="agent-form"' in home.text
    assert 'id="notes-prev"' in home.text
    assert 'id="notes-next"' in home.text
    assert 'id="note-edit-form"' in home.text
    assert 'id="note-edit-id" type="hidden"' in home.text
    assert 'id="proposal-status-filter"' in home.text
    assert 'id="memory-status-filter"' in home.text
    assert 'id="note-history-panel"' in home.text
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/v1/knowledge").status_code == 401


def test_workspace_ui_and_static_assets_keep_loopback_boundary(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("192.0.2.20", 50000),
    )
    assert client.get("/").status_code == 403
    assert client.get("/static/app.js").status_code == 403
    assert client.get("/health").status_code == 403


def test_workspace_ui_contains_no_remote_assets_or_persistent_auth_storage(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    script = client.get("/static/app.js").text
    assert "https://" not in html
    assert 'const themeStorageKey = "humanity-one-theme"' in script
    assert "window.localStorage.getItem(themeStorageKey)" in script
    assert "window.localStorage.setItem(themeStorageKey, themeMode.value)" in script
    assert "csrfToken" in script
    assert "catch {" in script
    assert 'if (["system", "light", "dark"].includes(savedTheme))' in script
    assert 'const workspaceTabStorageKey = "humanity-one-active-tab"' in script
    assert "window.sessionStorage.getItem(workspaceTabStorageKey)" in script
    assert "window.sessionStorage.setItem(workspaceTabStorageKey,tab)" in script
    assert 'new Set(["overview", "notes", "documents", "memory", "agents", "security"])' in script
    assert "csrfToken" in script
    assert 'sessionStorage.setItem("csrfToken"' not in script
    assert 'localStorage.setItem("csrfToken"' not in script
    assert "credentials:" in script and "\"same-origin\"" in script
    assert "X-CSRF-Token" in script
    assert 'api("/v1/memory/proposals"' in script
    assert '$("#proposal-status-filter").addEventListener("change"' in script
    assert '$("#memory-status-filter").addEventListener("change"' in script
    assert 'allow_provider_processing:true' in script
    assert 'api("/v1/models/capabilities")' in script
    assert 'api("/v1/agents/"+encodeURIComponent' in script
    assert "/approve" in script and "/reject" in script


def test_notes_ui_uses_server_cursor_pagination_without_client_side_record_accumulation(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    script = client.get("/static/app.js").text
    assert "notesCursorStack" in script
    assert 'params.set("cursor",cursor)' in script
    assert '$("#notes-next").disabled=!notesNextCursor' in script
    assert 'api("/v1/knowledge/"+encodeURIComponent(id),{method:"PUT"' in script
    assert '/revisions?limit=100' in script


def test_theme_preference_persists_without_persisting_auth_state(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    css = client.get("/static/styles.css").text
    script = client.get("/static/app.js").text
    assert 'option[value="light"]:checked' in css
    assert 'option[value="dark"]:checked' in css
    assert "color-scheme:light" in css
    assert "color-scheme:dark" in css
    assert '@media(max-width:420px)' in css
    assert '.connection-state{display:none}' in css
    assert 'const themeStorageKey = "humanity-one-theme"' in script
    assert "window.localStorage.getItem(themeStorageKey)" in script
    assert "window.localStorage.setItem(themeStorageKey, themeMode.value)" in script
    assert "csrfToken" in script
    assert "workspaceTabStorageKey" in script
    assert 'sessionStorage.setItem("csrfToken"' not in script
