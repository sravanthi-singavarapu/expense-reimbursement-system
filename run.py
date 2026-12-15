"""Entry point to initialize/seed the database and start the ExpenseFlow web server."""

from __future__ import annotations

import argparse

from app import config, seed, server



def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Employee Expense Reimbursement System.")
    parser.add_argument(
        "--host",
        default=config.DEFAULT_HOST,
        help=f"Host interface to bind (default: {config.DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=config.DEFAULT_PORT,
        help=f"Port to listen on (default: {config.DEFAULT_PORT})",
    )
    args = parser.parse_args()

    result = seed.seed_database()
    print(
        f"Database ready ({result['employees']} employees, {result['claims']} claims). "
        f"Starting server at http://{args.host}:{args.port}"
    )
    httpd = server.create_server(host=args.host, port=args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        httpd.shutdown()


if __name__ == "__main__":
    main()
