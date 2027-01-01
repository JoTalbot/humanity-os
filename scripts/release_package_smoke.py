"""Smoke-test a cleanly installed HUMANITY OS distribution.

The script is executed with the isolated wheel/sdist virtual environment's
Python interpreter, so imports resolve to the installed artifact.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from humanity_os.app import create_app


def run_smoke_test() -> None:
    package = Path(__import__("humanity_os").__file__).parent
    for asset in ("index.html", "app.js", "styles.css"):
        assert (package / "static" / asset).is_file(), asset

    with TemporaryDirectory() as directory:
        database = Path(directory) / "release-smoke.sqlite3"
        app = create_app(str(database))
        handler_calls: list[str] = []

        async def protected_probe() -> dict[str, bool]:
            handler_calls.append("called")
            return {"unexpected": True}

        app.add_api_route(
            "/v1/__release_package_smoke_probe",
            protected_probe,
            methods=["GET"],
        )

        with sqlite3.connect(database) as connection:
            connection.execute(
                """INSERT INTO principals(
                       id, kind, display_name, status, created_at
                   ) VALUES (
                       ?, 'human', ?, 'active', '2027-01-01T00:00:00+00:00'
                   )""",
                ("principal:release-smoke-nonmember", "Release smoke nonmember"),
            )

        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            page = client.get("/")
            assert page.status_code == 200, page.text
            assert "HUMANITY" in page.text
            for asset in ("app.js", "styles.css"):
                response = client.get(f"/static/{asset}")
                assert response.status_code == 200, asset

            token, _csrf = app.state.auth_store.create_session(
                "principal:release-smoke-nonmember"
            )
            client.cookies.set("humanity_session", token)
            denied = client.get("/v1/__release_package_smoke_probe")
            assert denied.status_code == 403, (
                "a packaged build must keep non-member /v1 access fail-closed: "
                f"{denied.status_code} {denied.text}"
            )
            assert handler_calls == [], (
                "the packaged API authorization gate must deny before route execution"
            )

    print(
        "Clean distribution smoke tests passed: CLI/assets, homepage, and "
        "non-member /v1 fail-closed boundary."
    )


if __name__ == "__main__":
    run_smoke_test()
