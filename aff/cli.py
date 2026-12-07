"""使い方:
  python -m aff.cli build              感想が書かれた本から下書きを作る（作成済みはスキップ）
  python -m aff.cli build --force      作り直す
  python -m aff.cli list               キューの一覧
  python -m aff.cli approve <id>...    承認（投稿してよい状態にする）
  python -m aff.cli posted <id>...     投稿済みにする
  python -m aff.cli preview            output/preview.html を作り直す
"""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import yaml

from .generate import generate
from .links import lookup
from .render import render

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "output" / "queue"


def load_cfg() -> dict:
    p = ROOT / "config.yaml"
    if not p.exists():
        p = ROOT / "config.example.yaml"
        print("config.yaml が無いので config.example.yaml で動かします（オフラインモード）")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def book_id(book: dict) -> str:
    key = book.get("isbn") or f"{book['title']}|{book.get('author', '')}"
    return hashlib.sha1(key.encode()).hexdigest()[:8]


def cmd_build(args) -> None:
    cfg = load_cfg()
    books = yaml.safe_load((ROOT / args.books).read_text(encoding="utf-8"))["books"]
    QUEUE.mkdir(parents=True, exist_ok=True)
    made = skipped = 0
    for b in books:
        if not (b.get("comment") or "").strip():
            skipped += 1
            continue
        bid = book_id(b)
        path = QUEUE / f"{bid}.json"
        if path.exists() and not args.force:
            continue
        print(f"- {b['title']}")
        info = lookup(b, cfg)
        content, engine = generate(info, b, cfg)
        path.write_text(json.dumps({
            "id": bid, "status": "draft", "engine": engine,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "book": asdict(info), "content": content,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        made += 1
    print(f"\n作成 {made}件 / 感想が空でスキップ {skipped}件")
    cmd_preview(args)


def _set_status(ids: list[str], status: str) -> None:
    for i in ids:
        p = QUEUE / f"{i}.json"
        if not p.exists():
            print(f"見つかりません: {i}")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        d["status"] = status
        d[f"{status}_at"] = datetime.now().isoformat(timespec="seconds")
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{i} → {status}  ({d['book']['title']})")
    render(QUEUE, ROOT / "output" / "preview.html")


def cmd_list(args) -> None:
    for p in sorted(QUEUE.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        print(f"{d['id']}  {d['status']:<8} {d['engine']:<8} {d['book']['title']}")


def cmd_preview(args) -> None:
    QUEUE.mkdir(parents=True, exist_ok=True)
    out = ROOT / "output" / "preview.html"
    render(QUEUE, out)
    print(f"プレビュー: {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description="建築書アフィリエイト 下書き→承認→投稿")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--force", action="store_true")
    b.add_argument("--books", default="data/books.yaml")
    b.set_defaults(func=cmd_build)
    sub.add_parser("list").set_defaults(func=cmd_list)
    sub.add_parser("preview").set_defaults(func=cmd_preview)
    for name in ("approve", "posted"):
        s = sub.add_parser(name)
        s.add_argument("ids", nargs="+")
        s.set_defaults(func=lambda a, n="approved" if name == "approve" else "posted": _set_status(a.ids, n))
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
