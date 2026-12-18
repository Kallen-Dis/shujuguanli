import json
from contextlib import closing
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor

from local import ROOT, dsn


def connect():
    conn = psycopg2.connect(dsn(), cursor_factory=RealDictCursor)
    conn.set_client_encoding("UTF8")
    return conn


def import_books(cur, source: Path):
    entries = json.loads(source.read_text(encoding="utf-8"))
    if not entries or len({b["id"] for b in entries}) != len(entries):
        raise ValueError("数据为空或出现重复图书")
    for book in entries:
        if not book["tags"] or not book["excerpts"]:
            raise ValueError("图书必须有标签和短评")
        cur.execute(
            """
            INSERT INTO books(id,title,author,published,publisher,intro,source_score,collected_on)
            VALUES (%(id)s,%(title)s,%(author)s,%(published)s,%(publisher)s,
                    %(intro)s,%(source_score)s,%(collected_on)s)
            ON CONFLICT(id) DO UPDATE SET title=excluded.title,author=excluded.author,
              published=excluded.published,publisher=excluded.publisher,intro=excluded.intro,
              source_score=excluded.source_score,collected_on=excluded.collected_on
        """,
            book,
        )
        cur.execute("DELETE FROM book_tags WHERE book_id=%s", (book["id"],))
        for tag in book["tags"]:
            cur.execute("INSERT INTO tags VALUES (%s) ON CONFLICT DO NOTHING", (tag,))
            cur.execute("INSERT INTO book_tags VALUES (%s,%s)", (book["id"], tag))
        cur.execute("DELETE FROM excerpts WHERE book_id=%s", (book["id"],))
        for item in book["excerpts"]:
            cur.execute(
                "INSERT INTO excerpts VALUES (%s,%s,%s)",
                (item["id"], book["id"], item["body"]),
            )
    return len(entries)


def setup():
    with closing(connect()) as conn, conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(2026121802)")
        cur.execute((ROOT / "schema.sql").read_text(encoding="utf-8"))
        count = import_books(cur, ROOT / "data/books.json")
    print(f"导入完成，共 {count} 本书")


if __name__ == "__main__":
    setup()
