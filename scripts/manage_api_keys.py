#!/usr/bin/env python3
"""Issue or revoke operator-managed CineSentiment API keys."""
from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.services.api_keys import generate_key, register_key, revoke_key
from backend.services.shared_state import require_shared_state


def _write_secret_once(path: Path, value: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(value + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    issue = commands.add_parser("issue", help="Create one operator-managed API key")
    issue.add_argument("--tier", choices=("developer", "pro"), default="developer")
    issue.add_argument("--email", default="", help="Optional customer contact metadata")
    issue.add_argument("--expires-in-days", type=int, default=365)
    issue.add_argument(
        "--output-file",
        type=Path,
        help="Write the new secret to a new file with owner-only permissions",
    )
    commands.add_parser("revoke", help="Revoke a key entered through a hidden prompt")
    args = parser.parse_args()

    try:
        require_shared_state()
        if args.command == "issue":
            prefix = "csk_live" if args.tier == "pro" else "csk_dev"
            api_key = generate_key(prefix)
            if args.output_file:
                _write_secret_once(args.output_file, api_key)
            try:
                record = register_key(
                    api_key,
                    tier=args.tier,
                    email=args.email,
                    expires_in_days=args.expires_in_days,
                )
            except Exception:
                if args.output_file:
                    args.output_file.unlink(missing_ok=True)
                raise
            if args.output_file:
                print(
                    f"Created {args.tier} key {record['key_id']}; "
                    f"expires {record['expires_at']}; secret written once to {args.output_file}"
                )
            else:
                print(f"Expires: {record['expires_at']}")
                print("Copy this API key now; it will not be shown again:")
                print(api_key)
            return 0

        api_key = getpass.getpass("API key to revoke (input hidden): ").strip()
        if not api_key:
            print("No key supplied.", file=sys.stderr)
            return 2
        if not revoke_key(api_key):
            print("No operator-managed key matched.", file=sys.stderr)
            return 1
        print("API key revoked.")
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"API key operation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
