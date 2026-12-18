"""Run the web service locally: python -m recon.api (then open http://127.0.0.1:8000)."""

from __future__ import annotations

import argparse


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    parser = argparse.ArgumentParser(prog="python -m recon.api", description="Run the web service.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    uvicorn.run("recon.api.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
