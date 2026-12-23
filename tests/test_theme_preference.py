from fastapi.testclient import TestClient

from humanity_os.app import create_app


def test_theme_preference_is_persisted_without_storing_session_data(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    app_script = client.get("/static/app.js").text
    inline_script = html.split("<script>", 1)[1].split("</script>", 1)[0]

    assert 'const storageKey = "humanity-one-theme"' in inline_script
    assert '["system", "light", "dark"].includes(savedTheme)' in inline_script
    assert "window.localStorage.getItem(storageKey)" in inline_script
    assert "window.localStorage.setItem(storageKey, themeMode.value)" in inline_script
    assert "catch {" in inline_script
    assert "csrfToken" not in inline_script
    assert "password" not in inline_script
    assert "localStorage" not in app_script
    assert "sessionStorage" not in app_script
