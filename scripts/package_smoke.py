"""Smoke-test the installed wheel, its console scripts, and packaged FastAPI UI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

import humanity_os
from humanity_os.app import create_app


def main() -> None:
    for command in ("humanity-os", "humanity-os-ocr-eval"):
        executable = Path(sys.executable).with_name(command)
        if not executable.is_file():
            raise SystemExit(f"Packaged console script is missing: {command}")
        subprocess.run(
            [str(executable), "--help"],
            check=True,
            capture_output=True,
            text=True,
        )

    package = Path(humanity_os.__file__).parent
    for asset in ("index.html", "app.js", "styles.css", "LICENSE"):
        if not (package / "static" / asset).is_file():
            raise SystemExit(f"Packaged UI/license asset is missing: {asset}")

    with TemporaryDirectory() as directory:
        app = create_app(str(Path(directory) / "package-smoke.sqlite3"))
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            page = client.get("/")
            if page.status_code != 200 or "HUMANITY" not in page.text:
                raise SystemExit("Packaged FastAPI home page smoke test failed.")
            for asset in ("app.js", "styles.css"):
                response = client.get(f"/static/{asset}")
                if response.status_code != 200:
                    raise SystemExit(f"Packaged static asset request failed: {asset}")

    print("PASS: installed wheel, both CLI scripts, packaged UI/license, FastAPI and static assets")


if __name__ == "__main__":
    main()
