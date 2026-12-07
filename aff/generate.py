"""紹介文の生成。Claude API（構造化出力）か、APIなしのテンプレート。

PR表記はここではなく compose() で必ず付ける。モデルの出力に頼らない。
"""
from __future__ import annotations

import json
from pathlib import Path

from .links import BookInfo

ROOT = Path(__file__).resolve().parent.parent

SCHEMA = {
    "type": "object",
    "properties": {
        "target_reader": {"type": "string"},
        "room_comment": {"type": "string"},
        "threads_post": {"type": "string"},
        "x_thread": {"type": "array", "items": {"type": "string"}},
        "blog_section": {"type": "string"},
    },
    "required": ["target_reader", "room_comment", "threads_post", "x_thread", "blog_section"],
    "additionalProperties": False,
}


KIND_LABEL = {"book": "本", "tool": "道具", "material": "材料", "gadget": "ガジェット", "interior": "インテリア（家具・照明・雑貨）",
              "magazine": "雑誌", "item": "モノ", "room": "部屋の観察（商品なし）", "town": "街の観察（商品なし）"}
AUDIENCE_LABEL = {"student": "建築学生", "general": "一般（家づくり・リノベ・インテリアに関心がある人）"}


def _user_prompt(info: BookInfo, book: dict, cfg: dict) -> str:
    is_book = info.kind in ("book", "magazine")
    return (
        f"## 書き手プロフィール\n{cfg.get('author', {}).get('persona', '建築学生')}\n\n"
        f"## 紹介するもの（種類: {KIND_LABEL.get(info.kind, info.kind)}）\n"
        f"名前: {info.title}\n"
        + (f"場所: {book.get('place') or '不明'}\n" if info.kind in ("room", "town")
           else f"{'著者' if is_book else 'メーカー'}: {info.author or '不明'}\n")
        + (f"出版社: {info.publisher or '不明'}\n" if is_book else "")
        + f"想定読者層: {AUDIENCE_LABEL.get(book.get('audience', 'student'), book.get('audience'))}\n"
        f"タグ: {', '.join(book.get('tags', []))}\n"
        f"販売ページの説明（参考。書き手の感想ではない）: {info.caption or 'なし'}\n\n"
        f"## 書き手自身の感想メモ（これが唯一の体験情報）\n{book['comment']}\n"
    )


def generate_claude(info: BookInfo, book: dict, cfg: dict) -> dict:
    import anthropic

    ccfg = cfg.get("claude", {})
    client = anthropic.Anthropic()
    response = client.messages.create(
        model=ccfg.get("model", "claude-opus-5-5"),
        max_tokens=16000,
        system=(ROOT / "prompts" / "style.md").read_text(encoding="utf-8"),
        messages=[{"role": "user", "content": _user_prompt(info, book, cfg)}],
        output_config={
            "effort": ccfg.get("effort", "medium"),
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
    )
    if response.stop_reason == "refusal":
        raise RuntimeError(f"生成が拒否されました: {info.title}")
    if response.stop_reason == "max_tokens":
        raise RuntimeError(f"出力が途中で切れました: {info.title}")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


def generate_template(info: BookInfo, book: dict, cfg: dict) -> dict:
    """APIなしの最低限テンプレート。感想メモをそのまま使う。"""
    c = book["comment"].strip()
    tags = " ".join(f"#{t}" for t in ["建築学生", *book.get("tags", [])[:3]])
    return {
        "target_reader": "（テンプレート生成のため未設定）",
        "room_comment": f"{info.title}（{info.author}）\n{c}\n{tags}",
        "threads_post": f"{info.title}／{info.author}\n\n{c}",
        "x_thread": [f"{info.title}／{info.author}", c[:120]],
        "blog_section": f"### {info.title}（{info.author}）\n\n{c}\n",
    }


X_LIMIT = 140   # 無料アカウントの日本語上限（全角140字相当）。URLは約12字ぶんとして数える


def _compose_x(posts: list[str], prefix: str, link: str) -> list[str]:
    posts = [p.strip() for p in posts if p.strip()]
    if not posts:
        return []
    posts[0] = prefix + posts[0]
    posts[-1] = f"{posts[-1]}\n{link}"
    for i, p in enumerate(posts, 1):
        n = len(p.replace(link, "")) + (12 if link in p else 0)
        if n > X_LIMIT:
            print(f"  [X] {i}投稿目が約{n}字で上限{X_LIMIT}字を超えています。承認前に削ってください")
    return posts


def compose(gen: dict, info: BookInfo, cfg: dict) -> dict:
    """PR表記とリンクを付けて投稿可能な形にする。"""
    d = cfg.get("disclosure", {})
    link = info.rakuten_url
    if not link:   # 商品リンクなし（部屋・街の観察）：広告ではないのでPR表記もリンクも付けない
        return {**gen, "room_comment": "", "x_thread": [p.strip() for p in gen["x_thread"] if p.strip()]}
    links_md = f"- [楽天で見る]({info.rakuten_url})"
    if info.amazon_url:
        links_md += f"\n- [Amazonで見る]({info.amazon_url})"
    return {
        **gen,
        "room_comment": f"{d.get('room', '#PR')}\n{gen['room_comment']}",
        "threads_post": f"{d.get('sns_prefix', '【PR】')}{gen['threads_post']}\n{link}",
        "x_thread": _compose_x(gen["x_thread"], d.get("sns_prefix", "【PR】"), link),
        "blog_section": f"{gen['blog_section'].rstrip()}\n\n{links_md}\n",
    }


def generate(info: BookInfo, book: dict, cfg: dict) -> tuple[dict, str]:
    engine = "template"
    if cfg.get("claude", {}).get("enabled", True):
        try:
            gen = generate_claude(info, book, cfg)
            engine = "claude"
        except Exception as e:  # 認証なし等はテンプレートに落とす
            print(f"  [Claude] {info.title}: {type(e).__name__}: {str(e).splitlines()[0][:80]} → テンプレートで生成")
            gen = generate_template(info, book, cfg)
    else:
        gen = generate_template(info, book, cfg)
    return compose(gen, info, cfg), engine


# --- セッション生成（APIキーなし。会話中のClaudeが直接書く） ---------------------

def session_request(info: BookInfo, book: dict, cfg: dict, item_id: str) -> dict:
    """会話中のClaudeに渡す依頼データ。"""
    return {"id": item_id, "prompt": _user_prompt(info, book, cfg)}


def validate_session_output(d: dict) -> dict:
    missing = [k for k in SCHEMA["required"] if k != "room_comment" and not d.get(k)]
    if missing:
        raise ValueError(f"{d.get('id')}: 項目が足りません {missing}")
    if not isinstance(d["x_thread"], list) or not 1 <= len(d["x_thread"]) <= 4:
        raise ValueError(f"{d.get('id')}: x_thread は1〜4投稿の配列にしてください")
    return {k: d.get(k, "") for k in SCHEMA["required"]}
