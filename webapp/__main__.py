"""Start the interface:  python -m webapp   then open http://127.0.0.1:5000"""

from __future__ import annotations

import argparse
import sys

from .app import create_app


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # team names can contain emoji; never let the console crash the app
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()
    print(f"TF Evaluation is running at http://127.0.0.1:{args.port}  (press Ctrl+C to stop)")
    create_app().run(host="127.0.0.1", port=args.port, threaded=True, debug=False)


main()
