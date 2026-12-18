"""每次测试使用随机模式，结束只删除本轮创建的模式。"""

from contextlib import closing
from uuid import uuid4

import pytest
from psycopg2 import sql

import database
from app import app


@pytest.fixture(scope="session", autouse=True)
def isolated():
    name = "qa_" + uuid4().hex
    connect = database.connect
    with closing(connect()) as admin:
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public")
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))

        def scoped():
            db = connect()
            with db, db.cursor() as cur:
                cur.execute(
                    sql.SQL("SET search_path TO {}, public").format(
                        sql.Identifier(name)
                    )
                )
            return db

        database.connect = scoped
        try:
            database.setup()
            app.config["TESTING"] = True
            yield name
        finally:
            database.connect = connect
            with admin.cursor() as cur:
                cur.execute(
                    sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name))
                )


@pytest.fixture(autouse=True)
def reset(isolated):
    with closing(database.connect()) as db, db, db.cursor() as cur:
        cur.execute(
            "SELECT current_schema() AS name, to_regclass('readers')::oid = "
            "(quote_ident(current_schema())||'.readers')::regclass::oid AS ok"
        )
        assert cur.fetchone() == {"name": isolated, "ok": True}
        cur.execute(
            sql.SQL("TRUNCATE {}.readers RESTART IDENTITY CASCADE").format(
                sql.Identifier(isolated)
            )
        )
