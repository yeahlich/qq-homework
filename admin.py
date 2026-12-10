"""Local administration only: QR login and read-only connectivity check."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import time

from homework import HomeworkClient
from qq_http import start_login, poll_login


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["login", "check"])
    parser.add_argument("--state-dir", type=Path, default=Path(os.environ.get("QQ_STATE_DIR", "/data")))
    parser.add_argument("--group", default=os.environ.get("QQ_GROUP_ID"))
    args = parser.parse_args()
    args.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.action == "check":
        print(json.dumps(HomeworkClient(args.state_dir, args.group or "").list(), ensure_ascii=False))
        return
    with (args.state_dir / "login.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(start_login(args.state_dir)), flush=True)
        print("Open login-qr.png using your own device and scan with mobile QQ. Waiting up to 180 seconds.", flush=True)
        previous = None
        for _ in range(60):
            result = poll_login(args.state_dir)
            if result["code"] != previous:
                print(json.dumps(result), flush=True)
                previous = result["code"]
            if result["code"] == "0":
                return
            if result["code"] not in {"66", "67"}:
                raise SystemExit(1)
            time.sleep(3)
        raise SystemExit("Login timed out; run login again for a new QR.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(type(error).__name__ + ": admin operation failed; no credentials logged") from None
