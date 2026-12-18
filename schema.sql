-- PostgreSQL 14+，由调用端将建表与导入放入同一事务。
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

CREATE TABLE IF NOT EXISTS readers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username varchar(32) NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9_]{3,32}$'),
    nickname varchar(40) NOT NULL CHECK (btrim(nickname) <> ''),
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 一个豆瓣条目对应一个具体版本，外部编号可作为稳定的自然键。
CREATE TABLE IF NOT EXISTS books (
    id bigint PRIMARY KEY CHECK (id > 0),
    title text NOT NULL CHECK (btrim(title) <> ''),
    author text NOT NULL CHECK (btrim(author) <> ''),
    published varchar(10) NOT NULL CHECK (published ~ '^[0-9]{4}(-[0-9]{1,2}){0,2}$'),
    publisher text NOT NULL,
    intro text NOT NULL CHECK (btrim(intro) <> ''),
    source_score numeric(3,1) NOT NULL CHECK (source_score BETWEEN 0 AND 10),
    collected_on date NOT NULL
);
CREATE INDEX IF NOT EXISTS books_title_idx ON books USING gin(title gin_trgm_ops);

CREATE TABLE IF NOT EXISTS tags (
    name varchar(30) PRIMARY KEY CHECK (name = btrim(name) AND name <> '')
);
CREATE TABLE IF NOT EXISTS book_tags (
    book_id bigint REFERENCES books ON DELETE CASCADE,
    tag varchar(30) REFERENCES tags ON UPDATE CASCADE,
    PRIMARY KEY(book_id, tag)
);
CREATE INDEX IF NOT EXISTS tag_books_idx ON book_tags(tag, book_id);

-- 采集的摘录无站内账号，不参与本站评分和互动。
CREATE TABLE IF NOT EXISTS excerpts (
    id bigint PRIMARY KEY,
    book_id bigint NOT NULL REFERENCES books ON DELETE CASCADE,
    body varchar(100) NOT NULL CHECK (btrim(body) <> '')
);
CREATE INDEX IF NOT EXISTS excerpt_book_idx ON excerpts(book_id);

CREATE TABLE IF NOT EXISTS reading (
    reader_id bigint REFERENCES readers ON DELETE CASCADE,
    book_id bigint REFERENCES books ON DELETE CASCADE,
    state varchar(8) NOT NULL CHECK (state IN ('想读','在读','读过')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(reader_id, book_id)
);

CREATE TABLE IF NOT EXISTS ratings (
    reader_id bigint REFERENCES readers ON DELETE CASCADE,
    book_id bigint REFERENCES books ON DELETE CASCADE,
    stars smallint NOT NULL CHECK (stars BETWEEN 1 AND 5),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(reader_id, book_id)
);
CREATE INDEX IF NOT EXISTS rating_book_idx ON ratings(book_id, stars);

CREATE TABLE IF NOT EXISTS reviews (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reader_id bigint NOT NULL REFERENCES readers ON DELETE CASCADE,
    book_id bigint NOT NULL REFERENCES books ON DELETE CASCADE,
    body varchar(500) NOT NULL CHECK (body ~ '[^[:space:]　]'),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(reader_id, book_id)
);
CREATE INDEX IF NOT EXISTS review_book_idx ON reviews(book_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS likes (
    review_id bigint REFERENCES reviews ON DELETE CASCADE,
    reader_id bigint REFERENCES readers ON DELETE CASCADE,
    PRIMARY KEY(review_id, reader_id)
);
CREATE INDEX IF NOT EXISTS liker_idx ON likes(reader_id);

CREATE TABLE IF NOT EXISTS follows (
    follower_id bigint REFERENCES readers ON DELETE CASCADE,
    target_id bigint REFERENCES readers ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(follower_id, target_id),
    CHECK (follower_id <> target_id)
);
CREATE INDEX IF NOT EXISTS followers_idx ON follows(target_id, follower_id);

CREATE TABLE IF NOT EXISTS shelves (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id bigint NOT NULL REFERENCES readers ON DELETE CASCADE,
    name varchar(60) NOT NULL CHECK (btrim(name) <> ''),
    description varchar(300) NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS owner_shelves_idx ON shelves(owner_id, created_at DESC);
CREATE TABLE IF NOT EXISTS shelf_books (
    shelf_id bigint REFERENCES shelves ON DELETE CASCADE,
    book_id bigint REFERENCES books ON DELETE CASCADE,
    note varchar(300) NOT NULL DEFAULT '',
    added_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(shelf_id, book_id)
);
CREATE INDEX IF NOT EXISTS listed_book_idx ON shelf_books(book_id);

-- 先按书聚合，再关联标签、评论，避免多对多连接放大计数。
CREATE OR REPLACE VIEW book_stats AS
SELECT b.id AS book_id, avg(r.stars) AS mean, count(r.stars) AS votes,
       ARRAY[count(*) FILTER (WHERE stars=1), count(*) FILTER (WHERE stars=2),
             count(*) FILTER (WHERE stars=3), count(*) FILTER (WHERE stars=4),
             count(*) FILTER (WHERE stars=5)] AS distribution
FROM books b LEFT JOIN ratings r ON r.book_id=b.id
GROUP BY b.id;

CREATE OR REPLACE VIEW catalog AS
SELECT b.*, s.mean, s.votes, s.distribution,
       ARRAY(SELECT tag FROM book_tags WHERE book_id=b.id ORDER BY tag) AS tags
FROM books b JOIN book_stats s ON s.book_id=b.id;

CREATE OR REPLACE VIEW activity AS
SELECT reader_id, book_id, stars, NULL::text AS body, updated_at FROM ratings
UNION ALL
SELECT reader_id, book_id, NULL::smallint, body, updated_at FROM reviews;
