"""Entry point for running the Get Verified Flask application."""

from __future__ import annotations

import argparse
import os

from get_verified import create_app

app = create_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Get Verified web server.")
    parser.add_argument(
        "--host",
        default=os.getenv("FLASK_HOST", "127.0.0.1"),
        help="Host interface to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("FLASK_PORT", "5000")),
        help="Port to listen on (default: 5000)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=bool(app.config.get("DEBUG", False)),
        help="Enable Flask debug mode",
    )
    args = parser.parse_args()
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
