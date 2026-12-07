"""承認待ちキューをスマホで見やすいHTMLにする（コピー用ボタン付き）。"""
from __future__ import annotations

import html
import json
from pathlib import Path

CSS = """
body{font-family:-apple-system,"Hiragino Sans",sans-serif;max-width:720px;margin:0 auto;padding:16px;background:#f6f5f2;color:#222}
h1{font-size:20px}.card{background:#fff;border-radius:10px;padding:16px;margin:16px 0;box-shadow:0 1px 3px #0001}
.meta{font-size:12px;color:#777}.st{display:inline-block;padding:2px 8px;border-radius:99px;font-size:12px}
.draft{background:#fff3cd}.approved{background:#d1e7dd}.posted{background:#e2e3e5}
h3{font-size:14px;margin:14px 0 4px}pre{white-space:pre-wrap;background:#faf9f7;border:1px solid #eee;padding:10px;border-radius:6px;font-size:13px;font-family:inherit;word-break:break-all}
button{font-size:12px;padding:4px 10px;border:1px solid #ccc;background:#fff;border-radius:6px}
img{max-height:120px;float:right;margin-left:12px}
"""

JS = """
function cp(id){navigator.clipboard.writeText(document.getElementById(id).innerText);
event.target.textContent='コピーしました';setTimeout(()=>event.target.textContent='コピー',1200)}
"""


def render(queue_dir: Path, out: Path) -> None:
    items = sorted((json.loads(p.read_text(encoding="utf-8")) for p in queue_dir.glob("*.json")), key=lambda d: d["created_at"])
    cards = []
    for i, it in enumerate(items):
        e = html.escape
        img = f'<img src="{e(it["book"]["image_url"])}">' if it["book"].get("image_url") else ""
        blocks = ""
        sections = [("room_comment", "楽天ROOM", it["content"]["room_comment"]),
                    ("threads_post", "Threads", it["content"]["threads_post"])]
        xs = it["content"].get("x_thread") or []
        sections += [(f"x{j}", f"X（{j + 1}/{len(xs)}）", t) for j, t in enumerate(xs)]
        sections.append(("blog_section", "ブログ", it["content"]["blog_section"]))
        for key, label, text in sections:
            bid = f"b{i}{key}"
            blocks += (f'<h3>{label} <button onclick="cp(\'{bid}\')">コピー</button></h3>'
                       f'<pre id="{bid}">{e(text)}</pre>')
        cards.append(
            f'<div class="card">{img}<b>{e(it["book"]["title"])}</b>'
            f'{(" / " + e(it["book"]["author"])) if it["book"].get("author") else ""}<br>'
            f'<span class="st {it["status"]}">{it["status"]}</span> '
            f'<span class="meta">id: {it["id"]} ・ 生成: {it["engine"]} ・ リンク: {it["book"]["source"]}</span>'
            f'<p class="meta">想定読者: {e(it["content"]["target_reader"])}</p>{blocks}</div>'
        )
    out.write_text(
        f'<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>投稿キュー</title>'
        f'<style>{CSS}</style></head><body><h1>投稿キュー（{len(items)}件）</h1>'
        f'{"".join(cards) or "<p>キューは空です</p>"}<script>{JS}</script></body></html>',
        encoding="utf-8",
    )
