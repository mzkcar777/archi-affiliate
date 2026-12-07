"""使い方:
  python -m aff.cli build              感想が書かれたものから下書きを作る（Claude API / テンプレート）
  python -m aff.cli build --force      作り直す
  python -m aff.cli export             会話中のClaudeに書かせる依頼を output/session_requests.json に出す
  python -m aff.cli ingest <file>      Claudeが書いた下書きJSONを取り込む（PR表記・リンクはここで付与）
  python -m aff.cli discover           ネタ探し（楽天APIで売れ筋・新刊の候補を出す）
  python -m aff.cli adopt <cid>...     候補をリストに追加（感想は空のまま）
  python -m aff.cli memos-import <f>   ページのメモ(JSON)を data/memos.yaml に取り込む
  python -m aff.cli status-sync <f>    ページの承認状態(JSON)をキューに反映
  python -m aff.cli queue-dump [--new] ページに送るキュー(JSON)を出力（--new: ページに未送信のものだけ）
  python -m aff.cli mark-sent <id>...  ページに送信済みとして記録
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

from .generate import compose, generate, session_request, validate_session_output
from . import discover as disc
from .links import lookup
from .render import render

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "queue"   # git管理する（毎週の自動実行が前回の状態を引き継ぐため）


def load_cfg() -> dict:
    p = ROOT / "config.yaml"
    if not p.exists():
        p = ROOT / "config.example.yaml"
        print("config.yaml が無いので config.example.yaml で動かします（オフラインモード）")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def book_id(book: dict) -> str:
    key = book.get("memo_id") or book.get("isbn") or f"{book['title']}|{book.get('author', '')}"
    return hashlib.sha1(key.encode()).hexdigest()[:8]


def load_items(paths: list[str] | None) -> list[dict]:
    """data/*.yaml（books: または items:）をまとめて読む。"""
    files = [ROOT / p for p in paths] if paths else sorted((ROOT / "data").glob("*.yaml"))
    out = []
    for f in files:
        d = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        out += d.get("books", []) + d.get("items", [])
    return out


def pending(args) -> tuple[list[dict], int]:
    """感想があり、まだキューに無いもの。"""
    todo, skipped = [], 0
    for b in load_items(args.books):
        if not (b.get("comment") or "").strip():
            skipped += 1
        elif args.force or not (QUEUE / f"{book_id(b)}.json").exists():
            todo.append(b)
    return todo, skipped


def save(bid: str, info, content: dict, engine: str) -> None:
    QUEUE.mkdir(parents=True, exist_ok=True)
    (QUEUE / f"{bid}.json").write_text(json.dumps({
        "id": bid, "status": "draft", "engine": engine,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "book": asdict(info), "content": content,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_build(args) -> None:
    cfg = load_cfg()
    todo, skipped = pending(args)
    for b in todo:
        print(f"- {b['title']}")
        info = lookup(b, cfg)
        content, engine = generate(info, b, cfg)
        save(book_id(b), info, content, engine)
    print(f"\n作成 {len(todo)}件 / 感想が空でスキップ {skipped}件")
    cmd_preview(args)


def cmd_export(args) -> None:
    cfg = load_cfg()
    todo, skipped = pending(args)
    reqs = [session_request(lookup(b, cfg), b, cfg, book_id(b)) for b in todo]
    out = ROOT / "output" / "session_requests.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "instructions": (ROOT / "prompts" / "style.md").read_text(encoding="utf-8"),
        "output_format": "[{id, target_reader, room_comment, threads_post, x_thread: [投稿, ...], blog_section}, ...] のJSON配列",
        "requests": reqs,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"依頼 {len(reqs)}件 / 感想が空でスキップ {skipped}件 → {out}")


def cmd_ingest(args) -> None:
    cfg = load_cfg()
    by_id = {book_id(b): b for b in load_items(args.books)}
    drafts = json.loads(Path(args.file).read_text(encoding="utf-8"))
    n = 0
    for d in drafts:
        b = by_id.get(d.get("id"))
        if b is None:
            print(f"対応する項目がありません: {d.get('id')}")
            continue
        if not (b.get("comment") or "").strip():
            print(f"感想が空なので取り込みません: {b['title']}")
            continue
        info = lookup(b, cfg)
        save(d["id"], info, compose(validate_session_output(d), info, cfg), "session")
        print(f"- {b['title']}")
        n += 1
    print(f"\n取り込み {n}件")
    cmd_preview(args)


def cmd_discover(args) -> None:
    cfg = load_cfg()
    titles = {b["title"] for b in load_items(None)}
    try:
        cands = disc.run(cfg, titles)
    except RuntimeError as e:
        print(e)
        return
    path = disc.write_report(cands, ROOT / "output" / "discover")
    print(f"候補 {len(cands)}件 → {path}")


def cmd_adopt(args) -> None:
    disc.adopt(args.cids, ROOT / "output" / "discover" / "latest.json", ROOT / "data")


MEMO_KIND = {"book": "book", "magazine": "magazine", "item": "item", "room": "room", "town": "town"}


def cmd_memos_import(args) -> None:
    path = ROOT / "data" / "memos.yaml"
    doc = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None) or {}
    items = doc.get("items", [])
    have = {i.get("memo_id") for i in items}
    added = []
    for m in json.loads(Path(args.file).read_text(encoding="utf-8")):
        if m["id"] in have or not (m.get("why") or "").strip():
            continue
        kind = MEMO_KIND.get(m.get("kind"), "item")
        lines = [f"{k}: {m[f].strip()}" for k, f in (("何を", "what"), ("気づき", "insight"), ("なぜ", "why")) if (m.get(f) or "").strip()]
        item = {"memo_id": m["id"], "kind": kind, "title": m["name"].strip(), "author": "", "audience": "general",
                "tags": [], "comment": "\n".join(lines)}
        sub = (m.get("sub") or "").strip()
        if kind in ("book", "magazine"):
            item["author"] = sub
        elif kind == "item" and sub:
            item["keyword"] = sub
        elif sub:
            item["place"] = sub
        items.append(item)
        added.append(m["id"])
    doc["items"] = items
    path.write_text("# ページ（建築ノート）から自動で取り込んだメモ。手で直してもよい\n"
                    + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(json.dumps({"imported": added}, ensure_ascii=False))


def _queue_items() -> list[dict]:
    QUEUE.mkdir(parents=True, exist_ok=True)
    return sorted((json.loads(p.read_text(encoding="utf-8")) for p in QUEUE.glob("*.json")), key=lambda d: d["created_at"])


def cmd_queue_dump(args) -> None:
    out = []
    for n, d in enumerate(_queue_items(), args.start):
        if args.new and d.get("sent_to_page"):
            continue
        out.append({"id": d["id"], "n": n, "title": d["book"]["title"], "author": d["book"].get("author", ""),
                    "kind": d["book"].get("kind", "book"), "status": d["status"], "created_at": d["created_at"],
                    "target_reader": d["content"].get("target_reader", ""),
                    "content": {k: d["content"].get(k, "") for k in ("threads_post", "x_thread", "room_comment", "blog_section")}})
    print(json.dumps(out, ensure_ascii=False, indent=1))


def cmd_mark_sent(args) -> None:
    for i in args.ids:
        p = QUEUE / f"{i}.json"
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            d["sent_to_page"] = True
            p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"送信済み {len(args.ids)}件")


def cmd_status_sync(args) -> None:
    changed = 0
    for r in json.loads(Path(args.file).read_text(encoding="utf-8")):
        p = QUEUE / f"{r['id']}.json"
        if not p.exists():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        if r.get("status") and r["status"] != d["status"]:
            d["status"] = r["status"]
            d[f"{r['status']}_at"] = datetime.now().isoformat(timespec="seconds")
            p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            changed += 1
    print(f"承認状態を更新 {changed}件")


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
    ap = argparse.ArgumentParser(description="建築系アフィリエイト 下書き→承認→投稿")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("build", cmd_build), ("export", cmd_export)):
        b = sub.add_parser(name)
        b.add_argument("--force", action="store_true")
        b.add_argument("--books", nargs="*", help="省略時は data/*.yaml すべて")
        b.set_defaults(func=fn)
    g = sub.add_parser("ingest")
    g.add_argument("file")
    g.add_argument("--books", nargs="*")
    g.set_defaults(func=cmd_ingest)
    for name, fn in (("memos-import", cmd_memos_import), ("status-sync", cmd_status_sync)):
        x = sub.add_parser(name)
        x.add_argument("file")
        x.set_defaults(func=fn)
    qd = sub.add_parser("queue-dump")
    qd.add_argument("--new", action="store_true")
    qd.add_argument("--start", type=int, default=1, help="通し番号の開始（ページに既にある件数+1）")
    qd.set_defaults(func=cmd_queue_dump)
    ms = sub.add_parser("mark-sent")
    ms.add_argument("ids", nargs="+")
    ms.set_defaults(func=cmd_mark_sent)
    sub.add_parser("discover").set_defaults(func=cmd_discover)
    a = sub.add_parser("adopt")
    a.add_argument("cids", nargs="+")
    a.set_defaults(func=cmd_adopt)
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
