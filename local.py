"""独立的本地 PostgreSQL 实例。也可用 BOOK_DSN 接入预先创建的专用库。"""

import argparse
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / ".local"
PASSWORD = RUNTIME / "db.password"
PORT = 55482


def dsn():
    if os.getenv("BOOK_DSN"):
        return os.environ["BOOK_DSN"]
    return psycopg2.extensions.make_dsn(
        host="127.0.0.1",
        port=PORT,
        dbname="books",
        user="shelf",
        password=PASSWORD.read_text().strip(),
        connect_timeout=5,
    )


def pg(program, *args, check=True):
    folder = os.getenv("PG_BIN")
    executable = str(Path(folder) / program) if folder else shutil.which(program)
    if not executable and os.name == "nt":
        executable = str(
            Path("C:/Program Files/PostgreSQL/14/bin") / (program + ".exe")
        )
    if not executable:
        raise RuntimeError("请设置 PG_BIN 指向 PostgreSQL bin 目录")
    return subprocess.run([executable, *args], cwd=RUNTIME, check=check).returncode


def start_database():
    RUNTIME.mkdir(exist_ok=True)
    if os.getenv("BOOK_DSN"):
        return
    if not (RUNTIME / "pg" / "PG_VERSION").exists():
        if not PASSWORD.exists():
            PASSWORD.write_text(secrets.token_hex(28) + "\n", encoding="ascii")
        pg(
            "initdb",
            "-D",
            "pg",
            "-U",
            "shelf",
            "-E",
            "UTF8",
            "--locale=C",
            "--auth=scram-sha-256",
            "--pwfile=db.password",
        )
    if pg("pg_ctl", "-D", "pg", "status", check=False) != 0:
        pg(
            "pg_ctl",
            "-D",
            "pg",
            "-l",
            "postgres.log",
            "-o",
            f"-h 127.0.0.1 -p {PORT}",
            "-w",
            "start",
        )
    conn = psycopg2.connect(dsn(), dbname="postgres")
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname='books'")
            if not cur.fetchone():
                cur.execute("CREATE DATABASE books")
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", nargs="?", default="run", choices=["init", "run", "stop", "test"]
    )
    parser.add_argument("--port", type=int, default=8072)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.action == "stop":
        if not os.getenv("BOOK_DSN"):
            pg("pg_ctl", "-D", "pg", "-m", "fast", "-w", "stop")
        return
    start_database()
    if args.action == "test":
        raise SystemExit(subprocess.call([sys.executable, "-m", "pytest", "-q"]))
    from database import setup

    setup()
    if args.action == "run":
        from app import app

        app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
