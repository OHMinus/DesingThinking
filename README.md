# Teach-to-Learn AI Lab — 思考プロセス可視化・生徒別RAG学習プロトタイプ

`Project.md` の問題意識（「結果のみを評価する教育構造」と「AIによる認知的オフローディング／思考プロセスのブラックボックス化」）を解決するために、`Proto type.md` で設計された **7フェーズの学習パイプライン** を **Python + Flask + Firebase (Firestore) + GCP + Google Gemini** で実装したプロトタイプです。

---

## 1. システム構成と生徒別RAGの分離設計

本プロトタイプでは、**生徒1人1人（さらに単元ごと）に独立した「生徒専用 知識ノート（RAG）」** を構築します。

- **Firestore ドキュメント階層（生徒別完全分離）**
  - `units/{unit_id}` — Phase 0: 教師が登録する単元・テスト問題・ルーブリック
  - `sessions/{student_id}__{unit_id}` — 生徒ごとの学習セッション
  - `sessions/{student_id}__{unit_id}/chat_logs/{msg_id}` — Phase 1 / 5 / 6 の対話ログ
  - `sessions/{student_id}__{unit_id}/knowledge_chunks/{chunk_id}` — **生徒別の抽出知識＋768次元ベクトル（`Vector` 型）**
  - `sessions/{student_id}__{unit_id}/evaluations/{attempt_no}` — Solution ③〜⑤の採点＆監査結果
  - `sessions/{student_id}__{unit_id}/reports/{report_id}` — Phase 6 最終レポート＋プロセス計測

`StudentRAGManager.retrieve()` は必ず `sessions/{student_id}__{unit_id}/knowledge_chunks` のサブコレクション（ローカルモードでは `WHERE student_id = ? AND unit_id = ?`）のみを検索するため、他の生徒が教えた知識が混入することはありません。

---

## 2. 実装済みフロー（Proto type.md 準拠）

1. **Phase 0（事前準備：教師）**: 単元テーマ・テスト問題・正解ルーブリック・重要概念を登録
2. **Phase 1（対話・教え込み）**: `Solution ① 生徒役AI`（知識ゼロペルソナ）が素朴な疑問で説明を引き出す
3. **Phase 2（知識固定化 & AI代理受験）**:
   - `Solution ② 知識抽出AI` が対話ログから生徒が教えた事実のみを抽出 → 生徒専用RAGへベクトル保存
   - `Solution ③ 受験AI` が**その生徒のRAGのみ**を参照して代理テストに解答（未学習なら「分かりません」と回答）
4. **Phase 3（採点 & フェイルセーフ二重監査）**:
   - `Solution ④-A 答案採点処理`: 受験AIの答案をルーブリックと照合
   - `Solution ④-B ログ監査AI`: 元の対話ログを直接ルーブリックと照合し、抽出漏れ・偽陽性を検知
   - `Solution ⑤ 総合評価統合`: ④-A と ④-B を突合し、乖離が大きい場合は差異アラートを生成
5. **Phase 4（一次評価出力）**: 教師ダッシュボード・生徒フィードバックへ出力
6. **Phase 5（ソクラテス式補完ループ）**: `Solution ⑥` が答えを教えずに不足概念の気づきを促し、再テストへ接続
7. **Phase 6（制御された最終レポート）**: 生徒専用RAG＋対話ログ参照の壁打ちAIと、編集・貼り付けテレメトリを用いた思考プロセス真正性自動評価

---

## 3. クイックスタート（ローカル動作確認）

認証情報がない環境でもすぐ動作確認できるよう、未設定時は自動で `Local SQLite + Mock AI`（768次元ベクトル検索対応）にフォールバックします。

```bash
# 仮想環境の有効化
source .venv/bin/activate

# Flask アプリ起動
python app.py
```

ブラウザで `http://localhost:8080` を開きます。

---

## 4. Firebase / GCP Firestore + Google Gemini の接続設定

`.env.example` を `.env` にコピーして設定します。

```bash
cp .env.example .env
```

### A. Google Gemini（`google-genai`）＆ 役割別モデル・背景知識分離
`.env` で初期設定し、さらに**教師ダッシュボードの「AIモデル・背景知識レベル・コスト最適化コンソール」**から運用中でも即時切り替えできます。

- **生徒側AI（デフォルト: `gemini-3.5-flash-lite` + 背景知識レベル `zero` 完全無知）**:
  - `MODEL_STUDENT_PERSONA`, `MODEL_EXTRACTOR`, `MODEL_PROXY_EXAM`, `MODEL_REPORT_COACH`
  - `STUDENT_KNOWLEDGE_LEVEL=zero`（`zero` / `novice` / `basic`）
  - `STUDENT_DISABLE_THINKING=true` により生徒側モデルの思考トークン（`thinking_budget=0`）を止め、APIコスト削減と同時に事前学習知識の勝手な補完を抑止します。
- **採点・監査・指導AI（デフォルト: `gemini-3.6-flash` + 背景知識レベル `expert` 専門教員）**:
  - `MODEL_GRADER`, `MODEL_AUDITOR`, `MODEL_SOCRATES`, `MODEL_REPORT_EVAL`
  - `GRADER_KNOWLEDGE_LEVEL=expert`（`expert` / `strict_rubric` / `university_research`）
- **コスト最適化オプション**:
  - `BATCH_PROXY_EXAM=true`: 代理受験の全設問を1回のLLM呼び出しへバッチ化（各問のRAGチャンクは独立のまま）
  - `ENABLE_EMBEDDING_CACHE=true`: SHA-256 による Embedding キャッシュとクエリの一括埋め込み
  - `FAILSAFE_AUDIT_MODE=smart`: 通常時は④-Aのみ実行し、発言量と点数の乖離や誤概念検知時のみ④-B（ログ監査）を発動
  - `MAX_HISTORY_TURNS=12`: スライディングウィンドウによる会話履歴トークン圧縮
  - `FORBID_COPY_PASTE=true`: 生徒ワークスペースでの貼り付け・D&D・問題文/対話コピーを禁止し、サーバー側でも提出を検証（教師コンソールからON/OFF切替可能）

```env
AI_BACKEND=gemini
GEMINI_API_KEY=your-gemini-api-key
MODEL_STUDENT_PERSONA=gemini-3.5-flash-lite
MODEL_PROXY_EXAM=gemini-3.5-flash-lite
MODEL_GRADER=gemini-3.6-flash
STUDENT_KNOWLEDGE_LEVEL=zero
GRADER_KNOWLEDGE_LEVEL=expert
FAILSAFE_AUDIT_MODE=smart
```
- **GCP Vertex AI を使う場合**:
  ```env
  AI_BACKEND=gemini
  GOOGLE_GENAI_USE_VERTEXAI=true
  GOOGLE_CLOUD_PROJECT=your-gcp-project-id
  GOOGLE_CLOUD_LOCATION=asia-northeast1
  ```

### B. Firebase / GCP Firestore（生徒別ベクトルRAG）
1. Firebase コンソール（または GCP IAM）からサービスアカウント JSON を取得し、`.env` に設定:
   ```env
   DATA_BACKEND=firestore
   FIREBASE_CREDENTIALS_PATH=/path/to/serviceAccountKey.json
   FIREBASE_PROJECT_ID=your-firebase-project-id
   ```
2. Firestore ネイティブベクトル検索（`find_nearest`）用のインデックスを作成します（`firestore.indexes.json` を同梱済み）:
   ```bash
   firebase deploy --only firestore:indexes
   ```
   ※ インデックス作成前でも、アプリは自動的に同一生徒内のコサイン類似度フォールバックで動作します。

### C. Cloud Run へのデプロイ例
```bash
gcloud run deploy teach-to-learn-rag \
  --source . \
  --region asia-northeast1 \
  --allow-unauthenticated
```

---

## 5. テストの実行

```bash
.venv/bin/pytest -v
```
