# archi-affiliate

建築・住宅・リノベーション・インテリアに特化した（建築学生の視点で読み解く）アフィリエイト発信の仕組み。
**感想（一次情報）は人間が書き、AIは整形・展開・リンク付与を担当し、承認は人間が行う。**

```
data/books.yaml（本）・data/goods.yaml（道具・材料）に一言感想を書く
   ↓  python -m aff.cli build
楽天APIで書誌・画像・アフィリエイトリンクを取得（未設定なら検索リンク）
   ↓
Claudeが ROOM用 / Threads用 / X連投用 / ブログ用 の文章を生成
   ↓  PR表記はコードで必ず付与
output/preview.html（スマホで確認・コピー）
   ↓  python -m aff.cli approve <id>
投稿（ROOMは手で貼る。ブログ・Threadsは今後自動化）
```

## セットアップ

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml     # IDを書き込む（任意。空でもオフラインで動く）
ant auth login                          # または ANTHROPIC_API_KEY を設定
```

## 使い方

```bash
python -m aff.cli build            # 感想がある本だけ下書きを作る
python -m aff.cli list             # 一覧
python -m aff.cli approve 8cd7471c # 承認
python -m aff.cli posted 8cd7471c  # 投稿済みにする
```

## 週1時間の運用（自動化）

```
平日     : ページ「建築ノート」の「書く」タブにメモ（1件5分。「なぜ」が必須）
日曜の夜 : 定期タスクでClaudeが起動 → メモ取り込み → 下書き → ページの「承認」タブへ
月曜     : ページで「承認」か「見送り」を押す（15分）
```

ページ: automation.yaml の artifact.url ／ 手順: docs/WEEKLY.md

## ネタ探し

```bash
python -m aff.cli discover        # 楽天APIで住宅・間取り・リノベ・インテリア・建築の売れ筋／新刊を集める
                                  # → output/discover/<日付>.md（価格・報酬目安・レビュー・発売日）
python -m aff.cli adopt 1a2b3c    # 気になった候補をリストに追加（感想は空のまま）
```

検索条件は `config.yaml` の `discover.queries` で変える。楽天のアプリIDが必要。

## 文章を誰が書くか（2通り）

| 方法 | 使う場面 | 手順 |
|---|---|---|
| **会話中のClaude** | APIキー不要。今はこちら | `export` → Claudeが下書きJSONを書く → `ingest <file>` |
| **Claude API** | 無人で定期実行する段階 | `ant auth login` か `ANTHROPIC_API_KEY` を設定して `build` |

どちらの場合も、PR表記とリンクは `ingest` / `build` の段階でコードが付ける。

## 文体の見本

`examples/` にダミー感想と、それをもとに書いた下書きがある（SNSは短い論考として書く方針）。

```bash
python -m aff.cli ingest examples/sample_drafts.json --books examples/sample_items.yaml
```

## ルール（仕組みで強制していること）

| ルール | 実装 |
|---|---|
| 感想が空の本は生成しない | `cli.py` で comment が空ならスキップ |
| 感想にない体験を作らない／誇大表現をしない | `prompts/style.md` |
| PR表記を必ず付ける | `generate.compose()` でモデル出力の外側から付与 |
| プロとして振る舞わない／施工・費用・法規・構造の断定をしない | `prompts/style.md` |
| 勝手に投稿しない | status: draft → approved → posted |

## 未確認・TODO

- 楽天ウェブサービスは2026年に接続先・認証方式が変わったという報告がある。`config.yaml` の endpoint / access_key / referer は公式ドキュメントで確認すること。
- オフラインモードのリンクは楽天市場の検索URLで、**アフィリエイトリンクではない**（報酬は発生しない）。本番では楽天APIの affiliateUrl か、楽天アフィリエイト管理画面で作ったリンクを使う。
- 次の段階: WordPress REST API への自動投稿、Threads API への自動投稿、テーマ別まとめ記事（例: 住宅課題で読む本5選）の生成。
