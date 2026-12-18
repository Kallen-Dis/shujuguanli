"""保存少量豆瓣读书公开页面供离线清洗。遇到验证页停止。"""

import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from editions import EDITIONS

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".local" / "raw"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; BookCourse/1.0; academic sample)"}


def fetch(url):
    time.sleep(3)
    response = requests.get(url, headers=HEADERS, timeout=20)
    response.raise_for_status()
    if urlsplit(response.url).hostname != urlsplit(url).hostname:
        raise RuntimeError("页面发生跨站跳转，已停止采集")
    return response.content


def collect():
    CACHE.mkdir(exist_ok=True, parents=True)
    # 首次从榜单选出 18 个条目，复采时固定其编号，以免榜单变动造成标签错配。
    for code in EDITIONS:
        url = f"https://book.douban.com/subject/{code}/"
        html = CACHE / f"{code}.html"
        raw = html.read_bytes() if html.exists() else fetch(url)
        book = BeautifulSoup(raw, "html.parser")
        if not book.select_one("#info"):
            raise ValueError(f"{url} 缺少条目信息，停止采集")
        if not html.exists():
            html.write_bytes(raw)
        print(
            code,
            book.h1.get_text(strip=True),
            len(book.select(".comment-item .short")),
            flush=True,
        )


if __name__ == "__main__":
    collect()
