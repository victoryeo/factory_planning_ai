import os
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "")


def get_connection():
    return psycopg2.connect(DATABASE_URL)


def get_user_by_email(email: str) -> dict | None:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT id, email, password_hash, name, picture FROM public.users WHERE email = %s LIMIT 1",
                (email,),
            )
            row = cur.fetchone()
            return dict(row) if row else None


def create_user(email: str, password_hash: str, name: str, picture: str | None) -> dict | None:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """INSERT INTO public.users (email, password_hash, name, picture)
                   VALUES (%s, %s, %s, %s)
                   RETURNING id, email, name, picture, created_at""",
                (email, password_hash, name, picture),
            )
            row = cur.fetchone()
            conn.commit()
            return dict(row) if row else None


def user_exists(email: str) -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM public.users WHERE email = %s LIMIT 1", (email,))
            return cur.fetchone() is not None
