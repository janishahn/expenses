"""Screenshot every authenticated web route against a throwaway demo backend.

Usage:
    uv run ui-shots [--out DIR] [--routes SUBSTR ...] [--layout desktop|mobile]
                    [--scheme light|dark] [--language en|de] [--build] [--worst-case]
"""

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
# Market data comes from an offline fake, so screenshots never reach the network.
SERVER = """
import runpy
runpy.run_path("tests/e2e_market_provider.py")["install"]()
import uvicorn
uvicorn.run("expenses.app:app", port={port})
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(ROOT / "test-results" / "ui-shots"))
    parser.add_argument("--routes", nargs="+", default=[], metavar="SUBSTR")
    parser.add_argument("--layout", choices=["desktop", "mobile"])
    parser.add_argument("--scheme", choices=["light", "dark"])
    parser.add_argument("--language", choices=["en", "de"])
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--worst-case", action="store_true")
    args = parser.parse_args()

    if args.build:
        subprocess.run(
            ["npm", "--prefix", str(ROOT / "ui"), "run", "build"], check=True
        )
    elif not (ROOT / "ui" / "dist" / "index.html").exists():
        print("ui/dist is missing: run `npm --prefix ui run build` or pass --build")
        return 1

    with tempfile.TemporaryDirectory(prefix="expenses-ui-shots-") as tmp:
        # The log dir defaults to a sibling of the data dir, so keep both inside tmp.
        os.environ.update(
            EXPENSES_DATA_DIR=str(Path(tmp) / "data"),
            EXPENSES_ENV="test",
            EXPENSES_AUTH_PASSWORD_HASH_ITERATIONS="1000",
        )
        os.environ.pop("EXPENSES_DATABASE_URL", None)
        from expenses.cli.mock_db import seed

        if seed(yes=True, worst_case=args.worst_case) != 0:
            return 1

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        server = subprocess.Popen(
            [sys.executable, "-c", SERVER.format(port=port)],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
        )
        try:
            for _ in range(200):
                if server.poll() is not None:
                    print("backend exited during startup")
                    return 1
                try:
                    urllib.request.urlopen(f"{url}/api/csrf")
                    break
                except OSError:
                    time.sleep(0.15)
            else:
                print("backend not ready after 30s")
                return 1
            shots = subprocess.run(
                ["node", str(ROOT / "ui" / "scripts" / "ui-shots.mjs")],
                cwd=ROOT / "ui",
                env={
                    **os.environ,
                    "SHOTS_URL": url,
                    "SHOTS_OUT": str(Path(args.out).resolve()),
                    "SHOTS_ROUTES": "\n".join(args.routes),
                    "SHOTS_LAYOUT": args.layout or "",
                    "SHOTS_SCHEME": args.scheme or "",
                    "SHOTS_LANGUAGE": args.language or "",
                },
            )
            return shots.returncode
        finally:
            server.terminate()
            server.wait()


if __name__ == "__main__":
    raise SystemExit(main())
