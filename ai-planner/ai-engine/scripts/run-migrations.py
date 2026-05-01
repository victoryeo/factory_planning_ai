import os
import sys
from pathlib import Path

import psycopg2
from dotenv import load_dotenv


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)

    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    db_url = os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL")

    print("URL:", os.getenv("SUPABASE_DB_URL"))

    if not db_url:
        print("Missing SUPABASE_DB_URL or DATABASE_URL in environment.", file=sys.stderr)
        return 1

    conn = psycopg2.connect(db_url)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                create table if not exists public.schema_migrations (
                  filename text primary key,
                  applied_at timestamptz not null default now()
                );
                """
            )
            conn.commit()

            files = sorted(
                p.name
                for p in migrations_dir.iterdir()
                if p.is_file() and p.suffix == ".sql"
            )

            for filename in files:
                cur.execute(
                    "select 1 from public.schema_migrations where filename = %s",
                    (filename,),
                )
                if cur.fetchone() is not None:
                    print(f"Skipping {filename} (already applied).")
                    continue

                sql = (migrations_dir / filename).read_text(encoding="utf-8")
                print(f"Applying {filename}...")
                cur.execute("begin")
                try:
                    cur.execute(sql)
                    cur.execute(
                        "insert into public.schema_migrations (filename) values (%s)",
                        (filename,),
                    )
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

        print("Migrations complete.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
