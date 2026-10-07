"""Print the latest visitor feedback.

On the server:  docker compose exec -T api python /app/scripts/read_feedback.py [limit]
Text is printed as plain text with control characters already removed.
"""

import os
import sys

from lol_intel.db.stores import connect
from lol_intel.feedback import PgFeedbackStore


def main() -> int:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    store = PgFeedbackStore(connect(os.environ["DATABASE_URL"]))
    rows = store.recent(limit)
    if not rows:
        print("No feedback yet.")
        return 0
    for id_, created, path, context, message, contact in rows:
        print(f"#{id_}  {created:%Y-%m-%d %H:%M} UTC  {path}" + (f"  [{context}]" if context else ""))
        print("  " + message.replace("\n", "\n  "))
        if contact:
            print(f"  contact: {contact}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
