"""Seed FICTIONAL sample company configuration + customers into an existing workspace.

    python scripts/seed_sample_data.py --email you@example.com [--reset]

WARNING: overwrites the workspace's products, subscription plans, ICP and sales strategy.
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import close_mongo, connect_to_mongo, get_db  # noqa: E402
from app.utils.sample_data import seed_workspace  # noqa: E402


async def main(email: str, reset: bool) -> int:
    await connect_to_mongo()
    try:
        db = get_db()
        user = await db.users.find_one({"email": email.lower()})
        if user is None:
            print(f"No user with email {email}. Register in the app first.")
            return 1
        summary = await seed_workspace(db, user["workspace_id"], reset=reset)
        print("Sample company configuration written (products, 3 plans, ICP).")
        customers = summary["customers_created"]
        if not customers:
            print("Sample customers already exist (use --reset to recreate them).")
        for c in customers:
            print(f"  {c['reference']}  {c['name']}  ->  http://127.0.0.1:8000/customers/{c['id']}")
        return 0
    finally:
        await close_mongo()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--reset", action="store_true", help="delete existing sample customers and their reports first")
    args = ap.parse_args()
    sys.exit(asyncio.run(main(args.email, args.reset)))
