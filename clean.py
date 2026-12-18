"""按条目号校订类型与简介，保留可回查的原短评编号。"""

import json
import re
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

from collect import CACHE, ROOT
from editions import EDITIONS


def parse(code):
    path = CACHE / f"{code}.html"
    doc = BeautifulSoup(path.read_bytes(), "html.parser")
    info = doc.select_one("#info").get_text(" ", strip=True)
    author = re.search(r"作者\s*:\s*(.+?)\s+(?:译者|出版社|绘者|出品方)\s*:", info)[1]
    published = re.search(r"出版(?:年|时间):\s*([\d-]+)", info)[1]
    publisher = re.search(r"出版社:\s*(\S+)", info)[1]
    tags, intro = EDITIONS[code]
    snippets = []
    for item in doc.select(".comment-item[data-cid]"):
        text = " ".join(item.select_one(".short").stripped_strings)
        text = " ".join(text.split())
        if text:
            snippets.append({"id": int(item["data-cid"]), "body": text})
    excerpts = sorted(snippets, key=lambda x: len(x["body"]))[:2]
    for item in excerpts:
        if len(item["body"]) > 38:
            item["body"] = item["body"][:37] + "…"
    if not doc.select_one(".intro") or len(excerpts) != 2:
        raise ValueError(f"源条目缺少简介或短评 {code}")
    return {
        "id": code,
        "title": doc.h1.get_text(strip=True),
        "author": author,
        "published": published,
        "publisher": publisher,
        "tags": tags.split(),
        "intro": intro,
        "source_score": float(doc.select_one(".rating_num").text),
        "collected_on": datetime.fromtimestamp(
            path.stat().st_mtime, timezone(timedelta(hours=8))
        )
        .date()
        .isoformat(),
        "excerpts": excerpts,
    }


if __name__ == "__main__":
    records = [parse(code) for code in EDITIONS]
    target = ROOT / "data/books.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
