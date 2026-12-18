"""页间 · 本地阅读社区。GET 渲染页面，每个写请求使用一个事务。"""

import hmac
import os
import re
import secrets
from urllib.parse import urlsplit

import psycopg2
from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

import database

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("BOOK_SECRET") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=65536,
)


def query(sql, args=()):
    with g.db.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall() if cur.description else cur.rowcount


def one(sql, args=(), required=False):
    rows = query(sql, args)
    if not rows and required:
        abort(404)
    return rows[0] if rows else {}


def field(name, limit, required=True):
    value = request.form.get(name, "").strip()
    if (required and not value) or len(value) > limit or "\0" in value:
        abort(400, "请检查必填项和文字长度")
    return value


def back(fallback="/"):
    ref = urlsplit(request.referrer or "")
    if (
        ref.netloc == request.host
        and ref.path.startswith("/")
        and not ref.path.startswith("//")
    ):
        return redirect(ref.path + ("?" + ref.query if ref.query else ""), 303)
    return redirect(fallback, 303)


@app.before_request
def begin():
    if any(
        isinstance(v, int) and v >= 2**63 for v in (request.view_args or {}).values()
    ):
        abort(404)
    if request.endpoint == "static":
        return
    if request.method == "POST":
        token = session.get("csrf")
        if not token or not hmac.compare_digest(
            token.encode(), request.form.get("csrf", "").encode()
        ):
            abort(400, "页面已过期，请刷新重试")
    session.setdefault("csrf", secrets.token_hex(24))
    g.db = database.connect()
    g.user = one(
        "SELECT id, username, nickname FROM readers WHERE id=%s", (session.get("uid"),)
    )
    g.uid = g.user.get("id")
    if request.method == "POST" and request.endpoint != "account" and not g.uid:
        abort(401, "请先登录")


@app.after_request
def finish(response):
    if "db" in g:
        if response.status_code < 400:
            g.db.commit()
        else:
            g.db.rollback()
        response.headers["Cache-Control"] = "no-store"
    return response


@app.teardown_request
def close_connection(error):
    if "db" in g:
        g.db.close()


@app.errorhandler(psycopg2.IntegrityError)
def conflict(error):
    g.db.rollback()
    message = {
        "readers_username_key": "该用户名已被注册",
        "shelf_books_pkey": "这本书已经在书单中",
    }.get(error.diag.constraint_name, "记录重复或关联内容已发生变化")
    return render_template("error.html", message=message), 409


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(404)
def invalid(error):
    message = {404: "没有找到这条记录", 403: "你没有权限修改这条记录"}.get(
        error.code, error.description
    )
    return render_template("error.html", message=message), error.code


@app.route("/account/<mode>", methods=["GET", "POST"])
def account(mode):
    if mode not in ("login", "register"):
        abort(404)
    if request.method == "GET":
        return render_template("account.html", mode=mode)
    username = field("username", 32).lower()
    password = request.form.get("password", "")
    if not re.fullmatch("[a-z0-9_]{3,32}", username) or not 8 <= len(password) <= 128:
        abort(400, "账号限 3–32 位字母、数字、下划线，密码限 8–128 位")
    if mode == "register":
        row = one(
            """INSERT INTO readers(username,nickname,password_hash)
                   VALUES (%s,%s,%s) RETURNING id""",
            (username, field("nickname", 40), generate_password_hash(password)),
        )
    else:
        row = one("SELECT id,password_hash FROM readers WHERE username=%s", (username,))
        if not row or not check_password_hash(row["password_hash"], password):
            abort(401, "账号或密码错误")
    session.clear()
    session["uid"] = row["id"]
    return redirect("/", 303)


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/", 303)


@app.get("/")
@app.get("/ranking")
def index():
    ranking = request.path == "/ranking"
    q = request.args.get("q", "").strip()
    tag = request.args.get("tag", "")
    if len(q) > 100 or len(tag) > 30 or "\0" in q + tag:
        abort(400, "检索条件过长或无效")
    pattern = "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"
    sql = """SELECT c.*, r.state FROM catalog c
             LEFT JOIN reading r ON r.book_id=c.id AND r.reader_id=%s
             WHERE c.title ILIKE %s AND (%s='' OR EXISTS (
                SELECT FROM book_tags bt WHERE bt.book_id=c.id AND bt.tag=%s))"""
    if ranking:
        sql += " AND votes>0 ORDER BY mean DESC, votes DESC, c.id"
    else:
        sql += " ORDER BY source_score DESC, c.id"
    books = query(sql, (g.uid, pattern, tag, tag))
    tags = query("SELECT tag FROM book_tags GROUP BY tag ORDER BY count(*) DESC,tag")
    return render_template(
        "index.html", books=books, tags=tags, q=q, tag=tag, ranking=ranking
    )


@app.get("/books/<int:bid>")
def detail(bid):
    book = one("SELECT * FROM catalog WHERE id=%s", (bid,), True)
    mine = one(
        """SELECT (SELECT state FROM reading WHERE reader_id=%s AND book_id=%s) state,
              (SELECT stars FROM ratings WHERE reader_id=%s AND book_id=%s) stars,
              (SELECT body FROM reviews WHERE reader_id=%s AND book_id=%s) body""",
        (g.uid, bid) * 3,
    )
    comments = query(
        """SELECT v.*, u.nickname, r.stars, count(l.reader_id) AS total,
                  bool_or(l.reader_id=%s) AS liked
               FROM reviews v JOIN readers u ON u.id=v.reader_id
               LEFT JOIN ratings r USING(reader_id,book_id)
               LEFT JOIN likes l ON l.review_id=v.id WHERE v.book_id=%s
               GROUP BY v.id,u.nickname,r.stars ORDER BY v.updated_at DESC""",
        (g.uid, bid),
    )
    excerpts = query("SELECT * FROM excerpts WHERE book_id=%s ORDER BY id", (bid,))
    choices = query(
        """SELECT id,name FROM shelves s WHERE owner_id=%s AND NOT EXISTS
                    (SELECT FROM shelf_books WHERE shelf_id=s.id AND book_id=%s) ORDER BY id DESC""",
        (g.uid, bid),
    )
    return render_template(
        "book.html",
        book=book,
        mine=mine,
        comments=comments,
        excerpts=excerpts,
        choices=choices,
    )


@app.post("/books/<int:bid>/<action>")
def record(bid, action):
    one("SELECT id FROM books WHERE id=%s", (bid,), True)
    fields = {
        "state": ("reading", "state"),
        "rating": ("ratings", "stars"),
        "review": ("reviews", "body"),
    }
    if action not in fields:
        abort(404)
    table, column = fields[action]  # SQL 标识符仅来自上方固定映射
    if request.form.get("remove") == "1":
        query(f"DELETE FROM {table} WHERE reader_id=%s AND book_id=%s", (g.uid, bid))
        flash("已移除记录")
    else:
        value = field("value", 500)
        if action == "rating" and value not in ("1", "2", "3", "4", "5"):
            abort(400, "评分须为 1–5 星整数")
        if action == "state" and value not in ("想读", "在读", "读过"):
            abort(400, "无效的阅读状态")
        query(
            f"""INSERT INTO {table}(reader_id,book_id,{column}) VALUES (%s,%s,%s)
                  ON CONFLICT(reader_id,book_id) DO UPDATE
                  SET {column}=excluded.{column}, updated_at=now()
                  WHERE {table}.{column} IS DISTINCT FROM excluded.{column}""",
            (g.uid, bid, value),
        )
        flash("已保存" if action != "rating" else f"已评 {value} 星")
    return redirect(url_for("detail", bid=bid), 303)


@app.post("/reviews/<int:rid>/like")
def like(rid):
    item = one(
        "SELECT reader_id,book_id FROM reviews WHERE id=%s FOR KEY SHARE", (rid,), True
    )
    if item["reader_id"] == g.uid:
        abort(400, "只能为其他读者的短评点赞")
    if request.form.get("remove"):
        query("DELETE FROM likes WHERE review_id=%s AND reader_id=%s", (rid, g.uid))
    else:
        query("INSERT INTO likes VALUES (%s,%s) ON CONFLICT DO NOTHING", (rid, g.uid))
    return redirect(url_for("detail", bid=item["book_id"], _anchor="reviews"), 303)


@app.route("/shelves", methods=["GET", "POST"])
def shelves():
    if request.method == "POST":
        row = one(
            """INSERT INTO shelves(owner_id,name,description) VALUES (%s,%s,%s)
                     RETURNING id""",
            (g.uid, field("name", 60), field("description", 300, False)),
        )
        return redirect(url_for("shelf", sid=row["id"]), 303)
    lists = query("""SELECT s.*, nickname, count(b.book_id) AS total
                   FROM shelves s JOIN readers u ON u.id=s.owner_id
                   LEFT JOIN shelf_books b ON b.shelf_id=s.id GROUP BY s.id,u.nickname
                   ORDER BY s.created_at DESC""")
    return render_template("shelves.html", lists=lists)


@app.route("/shelves/<int:sid>", methods=["GET", "POST"])
def shelf(sid):
    row = one(
        """SELECT s.*,nickname FROM shelves s JOIN readers u ON u.id=s.owner_id
               WHERE s.id=%s""",
        (sid,),
        True,
    )
    if request.method == "POST":
        if g.uid != row["owner_id"]:
            abort(403)
        if request.form.get("delete"):
            query("DELETE FROM shelves WHERE id=%s", (sid,))
            return redirect("/shelves", 303)
        bid = request.form.get("book_id", type=int)
        if not bid or not 0 < bid < 2**63:
            abort(400, "无效的图书编号")
        if request.form.get("remove"):
            query(
                "DELETE FROM shelf_books WHERE shelf_id=%s AND book_id=%s", (sid, bid)
            )
        else:
            query(
                "INSERT INTO shelf_books(shelf_id,book_id,note) VALUES (%s,%s,%s)",
                (sid, bid, field("note", 300, False)),
            )
        return redirect(url_for("shelf", sid=sid), 303)
    books = query(
        """SELECT b.*,i.note FROM shelf_books i JOIN catalog b ON b.id=i.book_id
                     WHERE shelf_id=%s ORDER BY added_at DESC""",
        (sid,),
    )
    choices = query(
        """SELECT id,title FROM books WHERE NOT EXISTS
                     (SELECT FROM shelf_books WHERE shelf_id=%s AND book_id=books.id) ORDER BY title""",
        (sid,),
    )
    return render_template("shelf.html", shelf=row, books=books, choices=choices)


@app.get("/readers")
def readers():
    people = query(
        """SELECT id,nickname,username, EXISTS
                    (SELECT FROM follows WHERE follower_id=%s AND target_id=u.id) AS following
                    FROM readers u ORDER BY created_at DESC""",
        (g.uid,),
    )
    return render_template("readers.html", people=people)


@app.post("/readers/<int:uid>/follow")
def follow(uid):
    if uid == g.uid:
        abort(400, "不能关注自己")
    if request.form.get("remove"):
        query("DELETE FROM follows WHERE follower_id=%s AND target_id=%s", (g.uid, uid))
    else:
        query(
            "INSERT INTO follows(follower_id,target_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (g.uid, uid),
        )
    return back("/readers")


@app.get("/readers/<int:uid>")
def profile(uid):
    user = one(
        """SELECT id,nickname,username,created_at, EXISTS
               (SELECT FROM follows WHERE follower_id=%s AND target_id=u.id) AS following
               FROM readers u WHERE id=%s""",
        (g.uid, uid),
        True,
    )
    following = query(
        """SELECT id,nickname FROM follows JOIN readers ON id=target_id
                       WHERE follower_id=%s ORDER BY follows.created_at DESC""",
        (uid,),
    )
    fans = query(
        """SELECT id,nickname FROM follows JOIN readers ON id=follower_id
                  WHERE target_id=%s ORDER BY follows.created_at DESC""",
        (uid,),
    )
    books = (
        query(
            """SELECT b.id,b.title,m.state,r.stars,v.body FROM books b
                 LEFT JOIN reading m ON m.book_id=b.id AND m.reader_id=%s
                 LEFT JOIN ratings r ON r.book_id=b.id AND r.reader_id=%s
                 LEFT JOIN reviews v ON v.book_id=b.id AND v.reader_id=%s
                 WHERE m.state IS NOT NULL OR r.stars IS NOT NULL OR v.id IS NOT NULL
                 ORDER BY greatest(m.updated_at,r.updated_at,v.updated_at) DESC""",
            (uid,) * 3,
        )
        if uid == g.uid
        else []
    )
    lists = query(
        "SELECT id,name FROM shelves WHERE owner_id=%s ORDER BY created_at DESC", (uid,)
    )
    return render_template(
        "profile.html",
        user=user,
        following=following,
        fans=fans,
        books=books,
        lists=lists,
    )


@app.get("/feed")
def feed():
    if not g.uid:
        return redirect("/account/login")
    items = query(
        """SELECT a.*,b.title,u.nickname FROM follows f
                  JOIN activity a ON a.reader_id=f.target_id
                  JOIN books b ON b.id=a.book_id JOIN readers u ON u.id=a.reader_id
                  WHERE f.follower_id=%s ORDER BY a.updated_at DESC,a.book_id,a.reader_id,a.stars
                  LIMIT 50""",
        (g.uid,),
    )
    return render_template("feed.html", items=items)
