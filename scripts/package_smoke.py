"""Smoke-test the installed wheel, its console scripts, and packaged FastAPI UI."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import humanity_os
from fastapi.testclient import TestClient

from humanity_os.app import create_app


def main() -> None:
    for command in ("humanity-os", "humanity-os-ocr-eval"):
        executable = shutil.which(command)
        if executable is None:
            raise SystemExit(f"Packaged console script is missing: {command}")
        subprocess.run(
            [executable, "--help"],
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
