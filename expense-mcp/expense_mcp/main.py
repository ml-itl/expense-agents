"""Start the server: read the settings, and listen to the agents."""

import logging

import uvicorn

from expense_mcp.app import build_app
from expense_mcp.config import Settings


def main() -> None:
    """Run the server until it is stopped."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    app = build_app(Settings.from_env())
    uvicorn.run(app, host="0.0.0.0", port=8000, access_log=False, log_config=None)


if __name__ == "__main__":
    main()
