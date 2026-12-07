"""使い方:
  python -m aff.cli build              感想が書かれたものから下書きを作る（Claude API / テンプレート）
  python -m aff.cli build --force      作り直す
  python -m aff.cli export             会話中のClaudeに書かせる依頼を output/session_requests.json に出す
  python -m aff.cli ingest <file>      Claudeが書いた下書きJSONを取り込む（PR表記・リンクはここで付与）
  python -m aff.cli discover           ネタ探し（楽天APIで売れ筋・新刊の候補を出す）
  python -m aff.cli adopt <cid>...     候補をリストに追加（感想は空のまま）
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
