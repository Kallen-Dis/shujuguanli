import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import psycopg2
import pytest
from bs4 import BeautifulSoup

import database
from app import app

BOOK = "/books/1007305"


def row(statement, params=()):
    with closing(database.connect()) as db, db.cursor() as cur:
        cur.execute(statement, params)
        return cur.fetchone()


def post(c, path, expected=303, **data):
    with c.session_transaction() as s:
        token = s.get("csrf")
    if not token:
        c.get("/")
        with c.session_transaction() as s:
            token = s["csrf"]
    response = c.post(path, data=dict(csrf=token, **data))
    assert response.status_code == expected, response.text
    return response


def register(name):
    client = app.test_client()
    post(
        client,
        "/account/register",
        username=name,
        nickname=name + "同学",
        password="Password123",
    )
    return client


def stats():
    return row(
        "SELECT round(mean,2) AS mean,votes,distribution FROM book_stats WHERE book_id=1007305"
    )


def test_import_and_rerun():
    client = register("alice")
    post(client, BOOK + "/rating", value=5)
    database.setup()
    for table, count in [
        ("books", 18),
        ("tags", 18),
        ("book_tags", 54),
        ("excerpts", 36),
    ]:
        assert row(f"SELECT count(*) AS n FROM {table}")["n"] == count
    assert stats()["votes"] == 1
    assert row("SELECT count(*) AS n FROM catalog WHERE cardinality(tags)=3")["n"] == 18


def test_invalid_import_rolls_back(tmp_path):
    books = json.loads((database.ROOT / "data/books.json").read_text(encoding="utf8"))
    books[0]["title"] = "这个修改应回滚"
    books[1]["source_score"] = 11
    f = tmp_path / "bad.json"
    f.write_text(json.dumps(books), encoding="utf8")
    with (
        pytest.raises(psycopg2.errors.CheckViolation),
        closing(database.connect()) as db,
        db,
        db.cursor() as cur,
    ):
        database.import_books(cur, f)
    assert row("SELECT title FROM books WHERE id=1007305")["title"] == "红楼梦"


def test_auth():
    c = register("Alice")
    assert row("SELECT password_hash FROM readers")["password_hash"].startswith(
        "scrypt:"
    )
    post(c, "/logout")
    post(c, BOOK + "/rating", 401, value=4)
    post(c, "/account/login", 401, username="alice", password="Password999")
    post(c, "/account/login", username="ALICE", password="Password123")
    assert "alice" in c.get("/readers/1").text
    post(
        app.test_client(),
        "/account/register",
        409,
        username="ALICE",
        nickname="冲突",
        password="Password123",
    )
    assert c.post("/logout").status_code == 400


@pytest.mark.parametrize(
    "args,count",
    [
        ({}, 18),
        ({"q": "三体"}, 1),
        ({"tag": "科幻"}, 2),
        ({"tag": "科幻", "q": "梦"}, 0),
        ({"q": "%"}, 0),
        ({"q": "' OR 1=1--"}, 0),
    ],
)
def test_search(args, count):
    r = app.test_client().get("/", query_string=args)
    assert len(BeautifulSoup(r.data, "html.parser").select(".card")) == count


def test_public_detail():
    c = app.test_client()
    for record in json.loads(
        (database.ROOT / "data/books.json").read_text(encoding="utf8")
    ):
        r = c.get("/books/" + str(record["id"]))
        assert r.status_code == 200
        assert record["title"] in r.text and record["publisher"] in r.text
        assert "暂无评分" in r.text
        assert len(BeautifulSoup(r.data, "html.parser").select("blockquote")) == 2
    assert c.get("/books/999").status_code == 404
    assert c.get("/books/99999999999999999999").status_code == 404


def test_rating_changes():
    a, b = register("alice"), register("bob")
    assert stats() == {"mean": None, "votes": 0, "distribution": [0] * 5}
    post(a, BOOK + "/rating", value=5)
    post(b, BOOK + "/rating", value=3)
    assert stats() == {"mean": 4, "votes": 2, "distribution": [0, 0, 1, 0, 1]}
    post(b, BOOK + "/rating", value=4)
    assert stats() == {"mean": 4.5, "votes": 2, "distribution": [0, 0, 0, 1, 1]}
    post(a, "/books/4913064/rating", value=5)
    ranked = a.get("/ranking").text
    assert ranked.index("活着") < ranked.index("红楼梦")
    post(a, BOOK + "/rating", remove=1)
    assert stats() == {"mean": 4, "votes": 1, "distribution": [0, 0, 0, 1, 0]}
    post(b, BOOK + "/rating", remove=1)
    assert stats()["mean"] is None and "红楼梦" not in b.get("/ranking").text


def test_review_like_and_cascade():
    a, b = register("alice"), register("bob")
    post(a, BOOK + "/review", value="第一版")
    post(a, "/reviews/1/like", 400)
    for _ in range(2):
        post(b, "/reviews/1/like")
    assert "取消有用 · 1" in b.get(BOOK).text
    post(b, "/reviews/1/like", remove=1)
    assert "有用 · 0" in b.get(BOOK).text
    post(b, "/reviews/1/like")
    post(a, BOOK + "/review", value="<script>第二版</script>")
    assert "&lt;script&gt;第二版" in b.get(BOOK).text
    assert "第一版" not in b.get(BOOK).text
    post(a, BOOK + "/review", remove=1)
    assert row("SELECT count(*) AS n FROM likes")["n"] == 0


def test_reading_profile():
    c = register("alice")
    for state in ["想读", "在读", "读过"]:
        post(c, BOOK + "/state", value=state)
        assert state in c.get("/readers/1").text
    post(c, BOOK + "/state", remove=1)
    assert "红楼梦" not in c.get("/readers/1").text
    post(c, BOOK + "/review", value="独立短评")
    post(c, BOOK + "/rating", value=2)
    post(c, BOOK + "/rating", remove=1)
    assert "独立短评" in c.get("/readers/1").text


def test_shelves():
    a, b = register("alice"), register("bob")
    post(a, "/shelves", name="周末", description="一起读")
    assert "周末" in a.get(BOOK).text
    post(a, "/shelves/1", book_id=1007305, note="推荐语测试")
    post(a, "/shelves/1", book_id=4913064)
    assert "推荐语测试" in b.get("/shelves/1").text
    post(a, "/shelves/1", 409, book_id=4913064)
    post(b, "/shelves/1", 403, delete=1)
    post(b, "/shelves/1", 403, remove=1, book_id=4913064)
    post(a, "/shelves/1", book_id=4913064, remove=1)
    assert "推荐语测试" in a.get("/shelves/1").text
    post(a, "/shelves/1", delete=1)
    assert row("SELECT count(*) AS n FROM shelf_books")["n"] == 0


def test_follow_and_feed():
    a, b = register("alice"), register("bob")
    post(a, "/readers/1/follow", 400)
    post(b, BOOK + "/rating", value=4)
    post(b, BOOK + "/review", value="今夜重读")
    assert "今夜重读" not in a.get("/feed").text
    for _ in range(2):
        post(a, "/readers/2/follow")
    assert (
        "关注 · 1" in a.get("/readers/1").text
        and "粉丝 · 1" in b.get("/readers/2").text
    )
    assert "今夜重读" in a.get("/feed").text and "★★★★" in a.get("/feed").text
    post(a, "/readers/2/follow", remove=1)
    assert "今夜重读" not in a.get("/feed").text


@pytest.mark.parametrize(
    "action,value",
    [
        ("rating", 0),
        ("rating", 6),
        ("rating", 1.5),
        ("state", "未知"),
        ("review", "  "),
        ("review", "字" * 501),
    ],
)
def test_validation(action, value):
    post(register("alice"), BOOK + "/" + action, 400, value=value)


@pytest.mark.parametrize(
    "statement,code",
    [
        ("INSERT INTO ratings VALUES(1,1007305,5)", "23505"),
        ("INSERT INTO ratings VALUES(2,1007305,0)", "23514"),
        ("INSERT INTO ratings VALUES(2,1007305,6)", "23514"),
        ("INSERT INTO ratings VALUES(2,1007305,NULL)", "23502"),
        ("INSERT INTO ratings VALUES(2,999,3)", "23503"),
        ("INSERT INTO follows VALUES(1,1)", "23514"),
        ("INSERT INTO follows VALUES(1,2)", "23505"),
        ("INSERT INTO likes VALUES(1,2)", "23505"),
        ("INSERT INTO reading VALUES(1,1007305,'无效')", "23514"),
        ("INSERT INTO reviews(reader_id,book_id,body) VALUES(2,1007305,'  ')", "23514"),
    ],
)
def test_database_constraints(statement, code):
    with closing(database.connect()) as db, db.cursor() as cur:
        cur.execute("""INSERT INTO readers(username,nickname,password_hash) VALUES
                    ('foo','甲','x'),('bar','乙','x');
                    INSERT INTO ratings VALUES(1,1007305,3);
                    INSERT INTO reviews(reader_id,book_id,body) VALUES(1,1007305,'测');
                    INSERT INTO follows VALUES(1,2);
                    INSERT INTO likes VALUES(1,2)""")
        with pytest.raises(psycopg2.IntegrityError) as failure:
            cur.execute(statement)
        assert failure.value.pgcode == code


def test_concurrent_upsert():
    c = register("alice")
    cookie = c.get_cookie("session").value

    def worker(i):
        other = app.test_client()
        other.set_cookie("session", cookie)
        post(other, BOOK + "/rating", value=i % 5 + 1)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, range(18)))
    assert stats()["votes"] == 1 and sum(stats()["distribution"]) == 1
