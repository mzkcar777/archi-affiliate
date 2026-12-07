"""楽天ブックス検索APIとリンク生成。

application_id が無ければ API は呼ばず、検索リンク（オフラインモード）を返す。
"""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass

import requests


@dataclass
class BookInfo:
    title: str
    author: str
    isbn: str = ""
    publisher: str = ""
    price: int | None = None
    image_url: str = ""
    caption: str = ""          # 楽天の商品説明（AIへの参考情報。感想ではない）
    rakuten_url: str = ""
    amazon_url: str = ""
    source: str = "offline"    # "rakuten_api" or "offline"
    kind: str = "book"         # book / tool / material / gadget など


BOOK_KINDS = {"book", "magazine"}
NO_LINK_KINDS = {"room", "town"}   # 部屋・街の観察：商品リンクを付けない（信用を作る投稿）


def _rakuten_search_url(keyword: str) -> str:
    return "https://search.rakuten.co.jp/search/mall/" + urllib.parse.quote(keyword) + "/"


def _amazon_url(book: dict, tag: str) -> str:
    if not tag:
        return ""
    q = book.get("isbn") or f"{book['title']} {book.get('author', '')}".strip()
    return "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": q, "tag": tag})


def lookup(book: dict, cfg: dict) -> BookInfo:
    rcfg = cfg.get("rakuten", {})
    info = BookInfo(title=book["title"], author=book.get("author", ""), isbn=book.get("isbn", ""),
                    kind=book.get("kind", "book"))
    info.amazon_url = _amazon_url(book, cfg.get("amazon", {}).get("associate_tag", ""))
    if info.kind in NO_LINK_KINDS:
        info.amazon_url, info.source = "", "none"
        return info
    if info.kind not in BOOK_KINDS:
        return _lookup_ichiba(info, book, rcfg)

    if not rcfg.get("application_id"):
        info.rakuten_url = _rakuten_search_url(f"{info.title} {info.author}")
        return info

    params = {"applicationId": rcfg["application_id"], "format": "json", "hits": 1}
    if rcfg.get("access_key"):
        params["accessKey"] = rcfg["access_key"]
    if rcfg.get("affiliate_id"):
        params["affiliateId"] = rcfg["affiliate_id"]
    if info.isbn:
        params["isbn"] = info.isbn
    else:
        params["title"] = info.title
        if info.author:
            params["author"] = info.author
    headers = {"Referer": rcfg["referer"]} if rcfg.get("referer") else {}

    try:
        r = requests.get(rcfg["endpoint"], params=params, headers=headers, timeout=15)
        r.raise_for_status()
        items = r.json().get("Items", [])
    except (requests.RequestException, ValueError) as e:
        print(f"  [楽天API] {info.title}: 取得失敗 ({e}) → 検索リンクで代用")
        info.rakuten_url = _rakuten_search_url(f"{info.title} {info.author}")
        return info

    if not items:
        print(f"  [楽天API] {info.title}: 該当なし → 検索リンクで代用")
        info.rakuten_url = _rakuten_search_url(f"{info.title} {info.author}")
        return info

    it = items[0].get("Item", items[0])
    info.title = it.get("title") or info.title
    info.author = it.get("author") or info.author
    info.isbn = it.get("isbn") or info.isbn
    info.publisher = it.get("publisherName", "")
    info.price = it.get("itemPrice")
    info.image_url = it.get("largeImageUrl", "")
    info.caption = (it.get("itemCaption") or "")[:600]
    info.rakuten_url = it.get("affiliateUrl") or it.get("itemUrl") or _rakuten_search_url(info.title)
    info.source = "rakuten_api"
    return info


def _lookup_ichiba(info: BookInfo, item: dict, rcfg: dict) -> BookInfo:
    """本以外（道具・材料など）は楽天市場の商品検索。keyword があればそれで検索する。"""
    keyword = item.get("keyword") or f"{info.title} {info.author}".strip()
    info.rakuten_url = _rakuten_search_url(keyword)
    if not (rcfg.get("application_id") and rcfg.get("ichiba_endpoint")):
        return info
    params = {"applicationId": rcfg["application_id"], "format": "json", "hits": 1, "keyword": keyword}
    if rcfg.get("access_key"):
        params["accessKey"] = rcfg["access_key"]
    if rcfg.get("affiliate_id"):
        params["affiliateId"] = rcfg["affiliate_id"]
    headers = {"Referer": rcfg["referer"]} if rcfg.get("referer") else {}
    try:
        r = requests.get(rcfg["ichiba_endpoint"], params=params, headers=headers, timeout=15)
        r.raise_for_status()
        items = r.json().get("Items", [])
    except (requests.RequestException, ValueError) as e:
        print(f"  [楽天API] {info.title}: 取得失敗 ({e}) → 検索リンクで代用")
        return info
    if not items:
        return info
    it = items[0].get("Item", items[0])
    imgs = it.get("mediumImageUrls") or []
    info.price = it.get("itemPrice")
    info.image_url = (imgs[0].get("imageUrl", "") if imgs and isinstance(imgs[0], dict) else "")
    info.caption = (it.get("itemCaption") or "")[:600]
    info.rakuten_url = it.get("affiliateUrl") or it.get("itemUrl") or info.rakuten_url
    info.source = "rakuten_api"
    return info
