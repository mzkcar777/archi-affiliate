# archi-affiliate

建築・住宅・リノベ・インテリア・街を、建築学生の視点で読み解く発信の仕組み。
一次情報（持ち主のメモ）→ Claudeが下書き → 持ち主がページで承認 → 投稿。

- 週次の自動実行を頼まれたら `docs/WEEKLY.md` の手順どおりに行う。
- 文章のルールは `prompts/style.md`、文体の基準は `examples/sample_drafts.json`。
- 一次情報のルール：持ち主のメモにない体験・理由を書かない。PR表記はコードが付ける。
- ページ（メモ入力・承認）は `app/index.html`。artifact の slug は `automation.yaml`。
