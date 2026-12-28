from __future__ import annotations

import os

from humanity_os.app import create_app


def main() -> None:
    import uvicorn

    password = os.environ["HUMANITY_OS_A11Y_PASSWORD"]
    database = os.environ["HUMANITY_OS_DB"]
    app = create_app(database)
    app.state.auth_store.set_owner_password(password)
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
