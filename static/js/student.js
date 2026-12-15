(() => {
  const header = document.getElementById("student-header");
  if (!header) return;

  const studentId = header.dataset.studentId;
  const studentName = header.dataset.studentName;
  let unitId = header.dataset.unitId;

  let state = {
    unit: null,
    session: null,
    chatLogs: [],
    chunks: [],
    evaluations: [],
    latestReport: null,
    policy: {
      forbid_copy_paste: true,
    },
  };

  // Telemetry for Phase 6
  const telemetry = {
    startedAt: Date.now(),
    elapsed_seconds: 0,
    edit_count: 0,
    paste_count: 0,
    pasted_chars: 0,
    blocked_paste_attempts: 0,
  };

  setInterval(() => {
    if (document.getElementById("tab-report").classList.contains("active")) {
      telemetry.elapsed_seconds += 1;
      updateTelemetryUI();
    }
  }, 1000);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function switchTab(tabId) {
    document.querySelectorAll(".step-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabId);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === tabId);
    });
    if (tabId === "tab-socrates") {
      ensureSocratesStarted();
    }
  }

  document.querySelectorAll(".step-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.getElementById("unit-switcher").addEventListener("change", (e) => {
    const newUnit = e.target.value;
    const params = new URLSearchParams({
      student_id: studentId,
      student_name: studentName,
      unit_id: newUnit,
    });
    window.location.href = `/student?${params.toString()}`;
  });

  function updateTelemetryUI() {
    const el = document.getElementById("telemetry-text");
    if (!el) return;
    const base = `経過時間 ${telemetry.elapsed_seconds}秒 / 編集回数 ${telemetry.edit_count}回 / 貼り付け ${telemetry.paste_count}回 (${telemetry.pasted_chars}文字)`;
    if (state.policy.forbid_copy_paste) {
      el.textContent = `${base} / ブロック回数 ${telemetry.blocked_paste_attempts}回`;
    } else {
      el.textContent = base;
    }
  }

  function applyCopyPastePolicyUI() {
    const forbid = Boolean(state.policy.forbid_copy_paste);
    const badge = document.getElementById("copy-paste-badge");
    if (badge) {
      badge.textContent = forbid ? "コピペ禁止: ON" : "コピペ禁止: OFF";
      badge.className = `pill ${forbid ? "pill-warn" : "pill-green"}`;
    }
    const protectedIds = [
      "teach-chat-box",
      "socrates-chat-box",
      "report-chat-box",
      "report-prompt-banner",
      "unit-desc-text",
    ];
    protectedIds.forEach((id) => {
      const node = document.getElementById(id);
      if (node) node.classList.toggle("no-copy-select", forbid);
    });
    updateTelemetryUI();
  }

  let blockedBannerTimer = null;
  function showCopyPasteBlockedNotice() {
    const banner = document.getElementById("copy-paste-blocked-banner");
    if (!banner) return;
    banner.style.display = "block";
    if (blockedBannerTimer) clearTimeout(blockedBannerTimer);
    blockedBannerTimer = setTimeout(() => {
      banner.style.display = "none";
    }, 5000);
  }

  function renderChatList(containerId, messages, extraAiClass = "") {
    const box = document.getElementById(containerId);
    box.innerHTML = "";
    if (!messages.length) {
      box.innerHTML = `<div class="muted">まだメッセージはありません。最初の説明を入力してみてください。</div>`;
      return;
    }
    for (const m of messages) {
      const div = document.createElement("div");
      const isStudent = m.role === "student";
      div.className = `chat-msg ${isStudent ? "student" : "ai " + extraAiClass}`;
      const label = isStudent ? `${studentName}（あなた）` : "AI";
      div.innerHTML = `<div class="chat-meta">${escapeHtml(label)}</div><div>${escapeHtml(m.content)}</div>`;
      box.appendChild(div);
    }
    box.scrollTop = box.scrollHeight;
  }

  function renderChunks() {
    const list = document.getElementById("rag-chunks-list");
    const countPill = document.getElementById("rag-count-pill");
    countPill.textContent = `${state.chunks.length} チャンク`;

    if (!state.chunks.length) {
      list.innerHTML = `<div class="muted">まだ知識ノート（個人RAG）は構築されていません。Phase 1で教えてからテストを実行してください。</div>`;
      return;
    }

    list.innerHTML = state.chunks
      .map(
        (c) => `
        <div class="chunk-item">
          <span class="pill pill-purple">${escapeHtml(c.concept_tag)}</span>
          <span class="muted" style="font-size:0.75rem;">ID: ${escapeHtml(c.id)} (Attempt #${c.attempt_no})</span>
          <div style="margin-top:0.25rem;">${escapeHtml(c.fact_text)}</div>
        </div>`
      )
      .join("");
  }

  function renderEvaluation() {
    const container = document.getElementById("exam-outcome-container");
    const scorePill = document.getElementById("exam-score-pill");
    const gapsBox = document.getElementById("socrates-gaps-box");

    if (!state.evaluations.length) {
      scorePill.textContent = "未受験";
      gapsBox.innerHTML = `<div class="muted">まだ代理受験結果がありません。先にPhase 1→2を実行してください。</div>`;
      return;
    }

    const latest = state.evaluations[state.evaluations.length - 1];
    scorePill.textContent = `確定スコア: ${latest.confirmed_score}/${latest.max_score}点 (#${latest.attempt_no})`;

    const qMap = {};
    if (state.unit && state.unit.questions) {
      state.unit.questions.forEach((q) => (qMap[q.id] = q));
    }
    const pqMap = {};
    (latest.merged_result?.per_question || []).forEach((p) => (pqMap[p.question_id] = p));

    let alertsHtml = "";
    if (latest.discrepancy_alerts && latest.discrepancy_alerts.length) {
      alertsHtml = `
        <div class="banner banner-warn">
          <strong>Solution ④-B フェイルセーフ差異検知 (${latest.discrepancy_alerts.length}件):</strong><br/>
          ${latest.discrepancy_alerts
            .map((a) => `・[${escapeHtml(a.question_id)}] 答案採点(${a.score_grader_a}) vs ログ監査(${a.score_auditor_b}): ${escapeHtml(a.reason)}`)
            .join("<br/>")}
        </div>`;
    }

    const answersHtml = (latest.exam_answers || [])
      .map((ans) => {
        const q = qMap[ans.question_id] || { prompt: ans.question_id };
        const pq = pqMap[ans.question_id] || {};
        return `
          <div class="chunk-item">
            <div style="display:flex;justify-content:space-between;gap:0.5rem;">
              <strong>${escapeHtml(ans.question_id)}: ${escapeHtml(q.prompt)}</strong>
              <span class="pill ${ans.knew_answer ? "pill-green" : "pill-warn"}">
                確定 ${pq.confirmed_score ?? "-"} / ${pq.max_score ?? "-"}点
              </span>
            </div>
            <div style="margin-top:0.35rem;"><strong>受験AIの解答:</strong> ${escapeHtml(ans.answer_text)}</div>
            <div class="muted" style="margin-top:0.25rem;">
              引用チャンク: ${ans.cited_chunk_ids?.length ? escapeHtml(ans.cited_chunk_ids.join(", ")) : "なし（知識不足）"}
              ｜ 採点(④-A): ${pq.score_grader_a ?? "-"}点 / ログ監査(④-B): ${pq.score_auditor_b ?? "-"}点
            </div>
          </div>`;
      })
      .join("");

    const missingPills = (latest.missing_concepts || [])
      .map((m) => `<span class="pill pill-pink">${escapeHtml(m)}</span>`)
      .join("");

    container.innerHTML = `
      ${alertsHtml}
      <div class="banner banner-success">
        <strong>${escapeHtml(latest.merged_result?.summary || "")}</strong><br/>
        不足していた概念: ${missingPills || '<span class="pill pill-green">なし</span>'}
      </div>
      ${answersHtml}
    `;

    gapsBox.innerHTML = `
      <div><strong>最新の不足概念（Attempt #${latest.attempt_no}）:</strong> ${missingPills || '<span class="pill pill-green">すべて網羅済み</span>'}</div>
    `;
  }

  function renderReportFeedback(report) {
    const box = document.getElementById("report-feedback-box");
    const pill = document.getElementById("report-score-pill");
    if (!report) {
      pill.textContent = "未提出";
      box.innerHTML = "";
      return;
    }
    const ev = report.evaluation || {};
    pill.textContent = `評価: ${ev.total_score ?? "-"}/100点`;
    box.innerHTML = `
      <div class="banner banner-success">
        <strong>${escapeHtml(ev.overall_feedback || "")}</strong><br/>
        <span class="muted">${escapeHtml(ev.authenticity_note || "")}</span>
        <ul style="margin:0.4rem 0 0;padding-left:1.2rem;">
          ${(ev.strengths || []).map((s) => `<li><strong>強み:</strong> ${escapeHtml(s)}</li>`).join("")}
          ${(ev.improvements || []).map((s) => `<li><strong>改善案:</strong> ${escapeHtml(s)}</li>`).join("")}
        </ul>
      </div>`;
  }

  function renderAll() {
    if (state.unit) {
      document.getElementById("unit-title-heading").textContent = state.unit.title;
      document.getElementById("unit-desc-text").textContent = state.unit.description;
      document.getElementById("report-prompt-banner").innerHTML =
        `<strong>レポート課題:</strong> ${escapeHtml(state.unit.report_prompt || "単元について考察をまとめてください。")}`;
    }
    if (state.session) {
      document.getElementById("attempt-badge").textContent = `受験回数: ${state.session.attempt_count}回`;
      document.getElementById("phase-badge").textContent = `フェーズ: ${state.session.current_phase}`;
      const editor = document.getElementById("report-editor");
      if (state.session.report_draft && !editor.value) {
        editor.value = state.session.report_draft;
      }
      if (state.session.report_telemetry) {
        Object.assign(telemetry, state.session.report_telemetry);
        updateTelemetryUI();
      }
    }

    const teachMsgs = state.chatLogs.filter((m) => m.phase === "teach");
    const socMsgs = state.chatLogs.filter((m) => m.phase === "socrates");
    const repMsgs = state.chatLogs.filter((m) => m.phase === "report");

    renderChatList("teach-chat-box", teachMsgs);
    renderChatList("socrates-chat-box", socMsgs, "socrates");
    renderChatList("report-chat-box", repMsgs);
    renderChunks();
    renderEvaluation();
    renderReportFeedback(state.latestReport);
  }

  async function loadSession() {
    const res = await fetch("/api/student/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        student_id: studentId,
        student_name: studentName,
        unit_id: unitId,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.error || "セッション読み込みエラー");
      return;
    }
    state.unit = data.unit;
    state.session = data.session;
    state.chatLogs = data.chat_logs || [];
    state.chunks = data.knowledge_chunks || [];
    state.evaluations = data.evaluations || [];
    state.latestReport = data.latest_report || null;
    state.policy = data.policy || { forbid_copy_paste: true };
    applyCopyPastePolicyUI();
    renderAll();
  }

  // Phase 1 Send
  document.getElementById("teach-send-btn").addEventListener("click", async () => {
    const input = document.getElementById("teach-input");
    const status = document.getElementById("teach-status");
    const msg = input.value.trim();
    if (!msg) return;

    input.value = "";
    status.textContent = "生徒役AIが考えています...";
    const res = await fetch("/api/student/teach", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        student_id: studentId,
        student_name: studentName,
        unit_id: unitId,
        message: msg,
      }),
    });
    const data = await res.json();
    status.textContent = "";
    if (!res.ok) {
      alert(data.error || "送信エラー");
      return;
    }
    state.chatLogs.push(data.student_message, data.ai_message);
    renderChatList("teach-chat-box", state.chatLogs.filter((m) => m.phase === "teach"));
  });

  // Phase 2+3 Trigger Exam
  async function executeProxyExam(statusElId) {
    const statusEl = document.getElementById(statusElId);
    statusEl.textContent = "知識抽出 → 生徒別RAG構築 → 代理受験 → ダブルチェック監査を実行中...";
    const res = await fetch("/api/student/exam", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        student_id: studentId,
        student_name: studentName,
        unit_id: unitId,
      }),
    });
    const data = await res.json();
    statusEl.textContent = "";
    if (!res.ok) {
      alert(data.error || "代理受験エラー");
      return;
    }
    await loadSession();
    switchTab("tab-exam");
  }

  document.getElementById("run-exam-btn").addEventListener("click", () => executeProxyExam("teach-status"));
  document.getElementById("retest-btn").addEventListener("click", () => executeProxyExam("socrates-status"));

  // RAG live search
  document.getElementById("rag-search-btn").addEventListener("click", async () => {
    const q = document.getElementById("rag-search-input").value.trim();
    const box = document.getElementById("rag-search-results");
    if (!q) return;
    const params = new URLSearchParams({ student_id: studentId, unit_id: unitId, q, top_k: "3" });
    const res = await fetch(`/api/student/rag/search?${params.toString()}`);
    const data = await res.json();
    if (!res.ok) {
      box.innerHTML = `<div class="banner banner-warn">${escapeHtml(data.error)}</div>`;
      return;
    }
    if (!data.results.length) {
      box.innerHTML = `<div class="muted">該当する知識チャンクが見つかりませんでした。</div>`;
      return;
    }
    box.innerHTML = `
      <div class="banner banner-info">
        <strong>ベクトル検索ヒット（Top ${data.results.length}）:</strong><br/>
        ${data.results
          .map((r) => `・[類似度 ${r.similarity}] (${escapeHtml(r.concept_tag)}) ${escapeHtml(r.fact_text)}`)
          .join("<br/>")}
      </div>`;
  });

  document.getElementById("go-socrates-btn").addEventListener("click", () => switchTab("tab-socrates"));
  document.getElementById("go-report-btn").addEventListener("click", () => switchTab("tab-report"));

  async function ensureSocratesStarted() {
    const socMsgs = state.chatLogs.filter((m) => m.phase === "socrates");
    if (socMsgs.length > 0 || !state.evaluations.length) return;
    const status = document.getElementById("socrates-status");
    status.textContent = "ソクラテス質問AIが最初の問いかけを準備中...";
    const res = await fetch("/api/student/socrates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ student_id: studentId, unit_id: unitId, start: true }),
    });
    const data = await res.json();
    status.textContent = "";
    if (res.ok && data.ai_message) {
      state.chatLogs.push(data.ai_message);
      renderChatList("socrates-chat-box", state.chatLogs.filter((m) => m.phase === "socrates"), "socrates");
    }
  }

  document.getElementById("socrates-send-btn").addEventListener("click", async () => {
    const input = document.getElementById("socrates-input");
    const status = document.getElementById("socrates-status");
    const msg = input.value.trim();
    if (!msg) return;
    input.value = "";
    status.textContent = "ソクラテスAIが応答を生成中...";
    const res = await fetch("/api/student/socrates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ student_id: studentId, unit_id: unitId, message: msg }),
    });
    const data = await res.json();
    status.textContent = "";
    if (!res.ok) {
      alert(data.error || "送信エラー");
      return;
    }
    if (data.student_message) state.chatLogs.push(data.student_message);
    if (data.ai_message) state.chatLogs.push(data.ai_message);
    renderChatList("socrates-chat-box", state.chatLogs.filter((m) => m.phase === "socrates"), "socrates");
  });

  // Phase 1, 5, 6 Copy-Paste Prohibition & Telemetry
  const editor = document.getElementById("report-editor");
  editor.addEventListener("input", () => {
    telemetry.edit_count += 1;
    updateTelemetryUI();
  });

  function installCopyPasteGuard(el, isReportEditor = false) {
    if (!el) return;
    el.addEventListener("paste", (e) => {
      if (state.policy.forbid_copy_paste) {
        e.preventDefault();
        telemetry.blocked_paste_attempts += 1;
        updateTelemetryUI();
        showCopyPasteBlockedNotice();
        return;
      }
      if (isReportEditor) {
        const pasted = (e.clipboardData || window.clipboardData)?.getData("text") || "";
        telemetry.paste_count += 1;
        telemetry.pasted_chars += pasted.length;
        updateTelemetryUI();
        if (pasted.length >= 40) {
          document.getElementById("paste-nudge").style.display = "block";
        }
      }
    });
    el.addEventListener("drop", (e) => {
      if (state.policy.forbid_copy_paste) {
        e.preventDefault();
        telemetry.blocked_paste_attempts += 1;
        updateTelemetryUI();
        showCopyPasteBlockedNotice();
      }
    });
    el.addEventListener("beforeinput", (e) => {
      if (
        state.policy.forbid_copy_paste &&
        (e.inputType === "insertFromPaste" || e.inputType === "insertFromDrop")
      ) {
        e.preventDefault();
      }
    });
  }

  installCopyPasteGuard(document.getElementById("teach-input"), false);
  installCopyPasteGuard(document.getElementById("socrates-input"), false);
  installCopyPasteGuard(document.getElementById("report-chat-input"), false);
  installCopyPasteGuard(editor, true);

  ["teach-chat-box", "socrates-chat-box", "report-chat-box", "report-prompt-banner", "unit-desc-text", "report-editor"].forEach(
    (id) => {
      const node = document.getElementById(id);
      if (!node) return;
      ["copy", "cut"].forEach((evt) => {
        node.addEventListener(evt, (e) => {
          if (state.policy.forbid_copy_paste) {
            e.preventDefault();
            showCopyPasteBlockedNotice();
          }
        });
      });
    }
  );

  document.getElementById("report-chat-send-btn").addEventListener("click", async () => {
    const input = document.getElementById("report-chat-input");
    const msg = input.value.trim();
    if (!msg) return;
    input.value = "";
    const res = await fetch("/api/student/report/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        student_id: studentId,
        unit_id: unitId,
        message: msg,
        draft: editor.value,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.error || "相談エラー");
      return;
    }
    state.chatLogs.push(data.student_message, data.ai_message);
    renderChatList("report-chat-box", state.chatLogs.filter((m) => m.phase === "report"));
  });

  document.getElementById("save-draft-btn").addEventListener("click", async () => {
    const res = await fetch("/api/student/report/draft", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        student_id: studentId,
        unit_id: unitId,
        content: editor.value,
        process_telemetry: telemetry,
      }),
    });
    if (res.ok) {
      alert("下書きとプロセステレメトリを保存しました。");
    }
  });

  document.getElementById("submit-report-btn").addEventListener("click", async () => {
    const content = editor.value.trim();
    if (!content) {
      alert("レポート本文を入力してください。");
      return;
    }
    const res = await fetch("/api/student/report/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        student_id: studentId,
        unit_id: unitId,
        content,
        process_telemetry: telemetry,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.error || "提出エラー");
      return;
    }
    state.latestReport = data.report;
    renderReportFeedback(state.latestReport);
  });

  loadSession();
})();
