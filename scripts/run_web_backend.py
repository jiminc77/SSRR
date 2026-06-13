#!/usr/bin/env python3
"""Run the SSRR demo web backend.

This starts the operator-console HTTP server only. It does not launch PX4,
Gazebo, MAVROS2, or the live camera/telemetry bridges.
"""

from __future__ import annotations

import argparse
from sar_copilot.web_backend import create_server


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the SSRR demo web backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8014)
    args = parser.parse_args()
    server = create_server(host=args.host, port=args.port)
    print(f"Serving SSRR demo UI on http://{args.host}:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
