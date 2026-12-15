``` mermaid
flowchart TD
    %% スタイル定義
    classDef user fill:#e1f5fe,stroke:#0288d1,stroke-width:2px,color:#01579b
    classDef solution fill:#f3e5f5,stroke:#7b1fa2,stroke-width:2px,color:#4a148c
    classDef failsafe fill:#fff8e1,stroke:#ffa000,stroke-width:2px,color:#e65100
    classDef socrates fill:#fce4ec,stroke:#c2185b,stroke-width:2px,color:#880e4f
    classDef outcome fill:#e8f5e9,stroke:#388e3c,stroke-width:2px,color:#1b5e20
    classDef db fill:#eceff1,stroke:#546e7a,stroke-width:2px,color:#263238

    %% 0. 事前準備
    subgraph Prep [0. 事前準備（教師）]
        T_In[/"教師のIn:<br/>・単元テーマ<br/>・AI受験用テスト問題＆正解ルーブリック"/]:::user
        T_DB[("テストDB")]:::db
        T_In --> T_DB
    end

    %% 1. 教え込みフェーズ
    subgraph Phase1 [1. 対話・教え込みフェーズ]
        U_Teach[/"生徒のIn:<br/>知識ゼロのAIに単元を教える"/]:::user
        S_Student["Solution ①: 生徒役AI<br/>・知識ゼロの初学者ペルソナ<br/>・素朴な疑問で説明を引き出す"]:::solution
        Chat_Log[("対話ログ")]:::db

        U_Teach <-->|"チャット往復"| S_Student
        S_Student --> Chat_Log
    end

    %% 2. 知識抽出＆AI受験フェーズ
    subgraph Phase2 [2. 知識固定化 ＆ AI代理受験フェーズ]
        U_Done[/"生徒のIn:<br/>「教え終わった（AIにテストを受けさせる）」"/]:::user
        S_Extractor["Solution ②: 知識抽出AI<br/>・対話ログから生徒が教えた事実のみ抽出"]:::solution
        KB_Doc[("生徒専用 知識ノート")]:::db
        S_Tester["Solution ③: 受験AI（生徒は受けない）<br/>・『知識ノート』のみを参照してテスト解答"]:::solution

        Chat_Log --> U_Done
        U_Done --> S_Extractor
        S_Extractor --> KB_Doc
        KB_Doc --> S_Tester
        T_DB --> S_Tester
    end

    %% 3. フェイルセーフ（ダブルチェック）
    subgraph Phase3 [3. 採点 ＆ フェイルセーフ（ログダブルチェック）]
        S_Grader["Solution ④-A: 答案採点処理<br/>・受験AIの答案を正解ルーブリックと照合"]:::solution
        S_Auditor["Solution ④-B: フェイルセーフ（ログ監査AI）<br/>・元の『対話ログ』を直接ルーブリックと照合<br/>・AIの勘違い・抽出漏れ・偽陽性を検知"]:::failsafe
        S_Merge["Solution ⑤: 総合評価統合<br/>・答案結果＋ログ監査結果を突合して確定"]:::solution

        S_Tester --> S_Grader
        T_DB --> S_Grader
        Chat_Log --> S_Auditor
        T_DB --> S_Auditor

        S_Grader --> S_Merge
        S_Auditor --> S_Merge
    end

    %% 4. Outcome（一次評価出力）
    subgraph Out1 [4. Outcome ①（評価結果の出力）]
        O_Teacher[/"教師へのOutcome:<br/>・確定理解度スコア＆誤概念レポート<br/>・ダブルチェック差異アラート（要確認ログ）"/]:::outcome
        O_Student[/"生徒へのOutcome:<br/>・自分のAIが受けたテストの答案と結果<br/>・AIが解けなかった問題（＝不足していた知識）"/]:::outcome

        S_Merge --> O_Teacher
        S_Merge --> O_Student
    end

    %% 5. ソクラテス式フォローアップ
    subgraph Phase5 [5. テスト後のソクラテス式問答（補完ループ）]
        S_Socrates["Solution ⑥: ソクラテス質問AI<br/>・AIが落とした問題の『不足概念』を特定<br/>・答えを教えずに気づきを促す質問を提示"]:::socrates
        U_Reflect[/"生徒のIn（再考・言語化）:<br/>質問に答えて不足していた視点を補う"/]:::user
        O_Final[/"最終Outcome（理解の定着）:<br/>・補完された知識の記録<br/>・任意でAIの再受験（再テスト）へ"/]:::outcome

        S_Merge -->|"欠落概念を連携"| S_Socrates
        O_Student --> S_Socrates
        S_Socrates <-->|"ソクラテス式対話"| U_Reflect
        U_Reflect --> O_Final
        O_Final -.->|"希望すれば再テスト"| S_Extractor
    end

    subgraph Phase6["6.最後のレポート"]
        direction TB
        env["制御された環境を作成"]
        U_Teach_Final[/"生徒のIn:<br/>レポートを作成する途中で AI をつかいながら作成する"/]:::user
        S_Student_Final["対話ログなどをもとに、今までの内容とで生徒と対話できる"]:::solution

        U_Teach_Final <-->|"チャット往復"| S_Student_Final
        S_Student_Final <--> |"参照"|  KB_Doc
        T_DB <--> eval["自動採点"]
        Chat_Log <--> eval
        feedbackFinal["採点結果をフィードバック"]
        env --> U_Teach_Final
        U_Teach_Final --> eval
        eval --> feedbackFinal
    end
```
