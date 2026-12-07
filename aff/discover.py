"""ネタ探し: 楽天APIで「売れている」「新しい」候補を集めて、読む本・使う物を選びやすくする。

ここで出るのは候補だけ。採用（adopt）しても comment は空のまま入るので、
読んで（使って）感想を書くまで下書きは作られない。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path

import requests

DEFAULT_RATE = 0.03  # 1件あたり報酬の目安に使う料率（実際はジャンル・時期で変わる）


def _get(endpoint: str, params: dict, rcfg: dict) -> list[dict]:
    p = {"applicationId": rcfg["application_id"], "format": "json", **params}
    if rcfg.get("access_key"):
        p["accessKey"] = rcfg["access_key"]
    if rcfg.get("affiliate_id"):
        p["affiliateId"] = rcfg["affiliate_id"]
    p = {k: v for k, v in p.items() if v not in ("", None)}
    headers = {"Referer": rcfg["referer"]} if rcfg.get("referer") else {}
    r = requests.get(endpoint, params=p, headers=headers, timeout=15)
    r.raise_for_status()
    return [it.get("Item", it) for it in r.json().get("Items", [])]


def parse_sales_date(s: str) -> date | None:
    """楽天ブックスの発売日表記（例: 2026年05月20日 / 2026年05月 / 2026年05月下旬）を日付にする。"""
    m = re.search(r"(\d{4})年(\d{1,2})月(?:(\d{1,2})日)?", s or "")
    if not m:
        return None
    return date(int(m[1]), int(m[2]), int(m[3] or 1))


def _cid(kind: str, title: str, author: str) -> str:
    return hashlib.sha1(f"{kind}|{title}|{author}".encode()).hexdigest()[:6]


def normalize(raw: dict, api: str, kind: str, query: str) -> dict:
    if api == "books":
        title, author = raw.get("title", ""), raw.get("author", "")
        released = parse_sales_date(raw.get("salesDate", ""))
        extra = {"publisher": raw.get("publisherName", ""), "isbn": raw.get("isbn", ""),
                 "sales_date": raw.get("salesDate", "")}
    else:
        title, author = raw.get("itemName", "")[:80], raw.get("shopName", "")
        released, extra = None, {}
    price = raw.get("itemPrice") or 0
    return {
        "cid": _cid(kind, title, author), "query": query, "kind": kind, "title": title,
        "author": author, "price": price, "released": released.isoformat() if released else "",
        "review_count": int(raw.get("reviewCount") or 0),
        "review_average": float(raw.get("reviewAverage") or 0),
        "url": raw.get("affiliateUrl") or raw.get("itemUrl", ""), **extra,
    }


def run(cfg: dict, existing_titles: set[str], today: date | None = None) -> list[dict]:
    rcfg, dcfg = cfg.get("rakuten", {}), cfg.get("discover", {})
    if not rcfg.get("application_id"):
        raise RuntimeError("config.yaml に rakuten.application_id が必要です（ネタ探しは楽天APIを使います）")
    today = today or date.today()
    new_days = dcfg.get("new_within_days", 90)
    rate = dcfg.get("assumed_rate", DEFAULT_RATE)
    out, seen = [], set()
    for q in dcfg.get("queries", []):
        api = q.get("api", "books")
        endpoint = rcfg.get("endpoint") if api == "books" else rcfg.get("ichiba_endpoint")
        if not endpoint:
            print(f"  [{q['name']}] {api} の endpoint が未設定なのでスキップ")
            continue
        try:
            raws = _get(endpoint, {"hits": dcfg.get("hits", 10), **q.get("params", {})}, rcfg)
        except (requests.RequestException, ValueError) as e:
            print(f"  [{q['name']}] 取得失敗: {e}")
            continue
        for raw in raws:
            c = normalize(raw, api, q.get("kind", "book" if api == "books" else "interior"), q["name"])
            if c["cid"] in seen:
                continue
            seen.add(c["cid"])
            c["already_listed"] = c["title"] in existing_titles
            c["is_new"] = bool(c["released"]) and (today - date.fromisoformat(c["released"])).days <= new_days
            c["est_commission"] = round(c["price"] * rate)
            out.append(c)
    return out


def write_report(cands: list[dict], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    (out_dir / "latest.json").write_text(json.dumps(cands, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"# ネタ候補 {stamp}", "",
             "報酬目安 = 価格 × 想定料率（実際の料率はジャンル・時期で変わる）。",
             "採用するもの: `python -m aff.cli adopt <cid> ...`（読んで／使って感想を書くまで下書きは作られない）", ""]
    by_q: dict[str, list[dict]] = {}
    for c in cands:
        by_q.setdefault(c["query"], []).append(c)
    for q, cs in by_q.items():
        lines += [f"## {q}", "", "| cid | | タイトル | 著者/店 | 価格 | 報酬目安 | レビュー | 発売 |", "|---|---|---|---|---|---|---|---|"]
        for c in cs:
            flag = ("🆕" if c["is_new"] else "") + ("✅" if c["already_listed"] else "")
            rv = f"{c['review_average']:.1f}（{c['review_count']}）" if c["review_count"] else "-"
            lines.append(f"| {c['cid']} | {flag} | {c['title']} | {c['author']} | {c['price']:,}円 | "
                         f"{c['est_commission']}円 | {rv} | {c.get('sales_date', '')} |")
        lines.append("")
    lines.append("🆕 = 発売から一定期間内　✅ = すでにリストにある")
    path = out_dir / f"{stamp}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def adopt(cids: list[str], cands_path: Path, data_dir: Path) -> list[str]:
    """候補を data/books.yaml（本）か data/goods.yaml（それ以外）の末尾に追記する。コメントは保持。"""
    cands = {c["cid"]: c for c in json.loads(cands_path.read_text(encoding="utf-8"))}
    done = []
    for cid in cids:
        c = cands.get(cid)
        if not c:
            print(f"候補にありません: {cid}")
            continue
        target = data_dir / ("books.yaml" if c["kind"] == "book" else "goods.yaml")
        block = (f"\n  - title: {json.dumps(c['title'], ensure_ascii=False)}\n"
                 + (f"    kind: {c['kind']}\n" if c["kind"] != "book" else "")
                 + f"    author: {json.dumps(c['author'], ensure_ascii=False)}\n"
                 + (f"    isbn: \"{c.get('isbn', '')}\"\n" if c["kind"] == "book" else
                    f"    keyword: {json.dumps(c['title'][:40], ensure_ascii=False)}\n")
                 + f"    audience: general\n    tags: []\n"
                 + f"    comment: \"\"   # ネタ探し {c['query']} から採用\n")
        with target.open("a", encoding="utf-8") as f:
            f.write(block)
        done.append(c["title"])
        print(f"{cid} → {target.name}: {c['title']}")
    return done
