"""Internal probes; never print credentials or response bodies."""
import json
import os
import socket
import sys
from pathlib import Path
from urllib.request import urlopen


def read_url(port, path):
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
        return response.read().decode("utf-8")


def main():
    mode = sys.argv[1]
    if mode == "api":
        result = json.loads(read_url(8000, "/api/v1/health"))
        return result.get("status") == "ok" and result.get("database") == "ok"
    if mode == "worker":
        import redis

        password = Path("/run/secrets/redis_password").read_text().strip()
        client = redis.Redis(
            host="redis", password=password, socket_connect_timeout=3,
            socket_timeout=3, decode_responses=True,
        )
        try:
            prefix = os.environ.get("QUEUE_NAME", "radar:runs")
            return any(client.scan_iter(
                match=f"{prefix}:worker:{socket.gethostname()}:*"
            ))
        finally:
            client.close()
    if mode == "reconciler":
        return "radar_reconcile_ok 1.0" in read_url(9103, "/metrics").splitlines()
    return False


if __name__ == "__main__":
    try:
        raise SystemExit(0 if main() else 1)
    except Exception:
        raise SystemExit(1) from None
