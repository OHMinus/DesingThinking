(() => {
  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function loadDashboard() {
    const unitId = document.getElementById("filter-unit").value;
    const qs = unitId ? `?unit_id=${encodeURIComponent(unitId)}` : "";
    const res = await fetch(`/api/teacher/dashboard${qs}`);
    const data = await res.json();

    document.getElementById("kpi-sessions").textContent = data.stats.total_sessions;
    document.getElementById("kpi-evaluated").textContent = data.stats.evaluated_count;
    document.getElementById("kpi-alerts").textContent = data.stats.alert_count;
    document.getElementById("kpi-reports").textContent = data.stats.report_submitted_count;

    const alertsEl = document.getElementById("alerts-list");
    if (!data.discrepancy_alerts.length) {
      alertsEl.innerHTML = `<div class="muted">現在、答案採点(④-A)とログ監査(④-B)の大きな乖離アラートはありません。</div>`;
    } else {
      alertsEl.innerHTML = data.discrepancy_alerts
        .map(
          (a) => `
          <div class="banner banner-warn">
            <strong>[${escapeHtml(a.student_name)} / ${escapeHtml(a.unit_title)}]</strong>
            問 ${escapeHtml(a.question_id)} (Attempt #${a.attempt_no}) —
            答案採点: <strong>${a.score_grader_a}/${a.max_score}</strong> vs ログ監査: <strong>${a.score_auditor_b}/${a.max_score}</strong><br/>
            理由: ${escapeHtml(a.reason)}
          </div>`
        )
        .join("");
    }

    const tbody = document.getElementById("students-table-body");
    if (!data.students.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="muted">まだ生徒の学習セッションがありません。ホーム画面から生徒として入室して試してください。</td></tr>`;
      return;
    }

    tbody.innerHTML = data.students
      .map((s) => {
        const scoreStr = s.confirmed_score !== null ? `${s.confirmed_score} / ${s.max_score}` : "未受験";
        const reportStr =
          s.report_score !== null
            ? `${s.report_score}/100 (プロセス ${s.report_process_score}/50)`
            : "未提出";
        const missingHtml = (s.missing_concepts || [])
          .map((m) => `<span class="pill pill-pink">${escapeHtml(m)}</span>`)
          .join("");
        const misHtml = (s.misconceptions || [])
          .map((m) => `<span class="pill pill-warn">${escapeHtml(m)}</span>`)
          .join("");

        return `
          <tr>
            <td><strong>${escapeHtml(s.student_name)}</strong><br/><span class="muted">${escapeHtml(s.student_id)}</span></td>
            <td>${escapeHtml(s.unit_title)}</td>
            <td><span class="pill pill-purple">${escapeHtml(s.current_phase)}</span><br/><span class="muted">受験 ${s.attempt_count}回</span></td>
            <td>教え込み ${s.teach_turns}回 / 問答 ${s.socrates_turns}回<br/><span class="muted">RAG ${s.rag_chunk_count}件</span></td>
            <td><strong>${scoreStr}</strong>${s.discrepancy_count ? `<br/><span class="pill pill-warn">要確認 ${s.discrepancy_count}件</span>` : ""}</td>
            <td>${missingHtml}${misHtml || (missingHtml ? "" : '<span class="muted">-</span>')}</td>
            <td>${reportStr}</td>
            <td><button type="button" class="btn btn-outline btn-sm inspect-btn" data-student="${escapeHtml(s.student_id)}" data-unit="${escapeHtml(s.unit_id)}">ログ監査</button></td>
          </tr>`;
      })
      .join("");

    document.querySelectorAll(".inspect-btn").forEach((btn) => {
      btn.addEventListener("click", () => inspectStudent(btn.dataset.student, btn.dataset.unit));
    });
  }

  async function inspectStudent(studentId, unitId) {
    const modal = document.getElementById("inspect-modal");
    const body = document.getElementById("modal-body");
    document.getElementById("modal-title").textContent = `詳細監査: ${studentId} (${unitId})`;
    body.innerHTML = `<div class="muted">読み込み中...</div>`;
    modal.classList.add("open");

    const res = await fetch(`/api/teacher/students/${encodeURIComponent(studentId)}/units/${encodeURIComponent(unitId)}/inspect`);
    const data = await res.json();

    const logsHtml = (data.chat_logs || [])
      .map(
        (m) => `
        <div class="chunk-item">
          <span class="pill ${m.role === "student" ? "pill-green" : "pill-purple"}">${escapeHtml(m.phase)} / ${escapeHtml(m.role)}</span>
          <div>${escapeHtml(m.content)}</div>
        </div>`
      )
      .join("");

    const chunksHtml = (data.knowledge_chunks || [])
      .map(
        (c) => `
        <div class="chunk-item">
          <span class="pill pill-purple">${escapeHtml(c.concept_tag)}</span>
          <span class="muted">${escapeHtml(c.id)}</span>
          <div>${escapeHtml(c.fact_text)}</div>
        </div>`
      )
      .join("");

    const evalHtml = (data.evaluations || [])
      .map(
        (ev) => `
        <div class="chunk-item">
          <strong>Attempt #${ev.attempt_no}: 確定 ${ev.confirmed_score}/${ev.max_score}点</strong>
          <div class="muted">④-A 答案採点: ${ev.grader_result?.total_score ?? "-"}点 / ④-B ログ監査: ${ev.auditor_result?.total_score ?? "-"}点</div>
        </div>`
      )
      .join("");

    const reportTel = data.latest_report?.process_telemetry || {};
    const blockedCount = Number(reportTel.blocked_paste_attempts || 0);
    const reportHtml = data.latest_report
      ? `<div class="banner banner-success">
          <strong>提出レポート評価: ${data.latest_report.evaluation?.total_score ?? "-"}/100点</strong><br/>
          <span class="muted">テレメトリ: ${escapeHtml(JSON.stringify(reportTel))}</span>
          ${blockedCount > 0 ? `<br/><span class="pill pill-warn">貼り付けブロック試行: ${blockedCount}回</span>` : ""}
          <p style="white-space:pre-wrap;margin:0.5rem 0 0;">${escapeHtml(data.latest_report.content)}</p>
        </div>`
      : `<div class="muted">まだレポートは提出されていません。</div>`;

    body.innerHTML = `
      <h3>1. 評価履歴（④-A vs ④-B）</h3>
      ${evalHtml || '<div class="muted">受験履歴なし</div>'}
      <h3>2. この生徒の個人RAG知識ノート（抽出結果）</h3>
      ${chunksHtml || '<div class="muted">知識チャンクなし</div>'}
      <h3>3. 最終レポート &amp; プロセス計測</h3>
      ${reportHtml}
      <h3>4. 元の対話ログ（フェイルセーフ検証用）</h3>
      ${logsHtml || '<div class="muted">対話ログなし</div>'}
    `;
  }

  document.getElementById("modal-close-btn").addEventListener("click", () => {
    document.getElementById("inspect-modal").classList.remove("open");
  });

  document.getElementById("refresh-dashboard-btn").addEventListener("click", () => {
    loadDashboard();
    loadAiConfig();
  });
  document.getElementById("filter-unit").addEventListener("change", loadDashboard);

  // --- AI Model, Knowledge Level & Cost Optimization Console ---
  function renderUsage(usage) {
    if (!usage) return;
    document.getElementById("usage-cost").textContent =
      `¥${Number(usage.estimated_cost_jpy || 0).toFixed(3)} ($${Number(usage.estimated_cost_usd || 0).toFixed(5)})`;
    document.getElementById("usage-calls").textContent = `LLM呼出 ${usage.total_calls || 0}回`;
    document.getElementById("usage-tokens").textContent =
      `${usage.prompt_tokens || 0} / ${usage.output_tokens || 0}`;
    document.getElementById("usage-emb").textContent =
      `${usage.embedding_cache_hits || 0} Hit / ${usage.embedding_calls || 0} API`;
    document.getElementById("usage-saved").textContent =
      `${usage.auditor_skipped_count || 0}回 / ${usage.batch_exam_calls_saved || 0}回`;
  }

  function populateSelectOptions(selectEl, items) {
    selectEl.innerHTML = items
      .map((it) => `<option value="${escapeHtml(it.value)}">${escapeHtml(it.label)}</option>`)
      .join("");
  }

  function applyConfigToForm(cfg) {
    document.getElementById("cfg-student-knowledge").value = cfg.student_knowledge_level;
    document.getElementById("cfg-grader-knowledge").value = cfg.grader_knowledge_level;
    document.getElementById("cfg-model-student-persona").value = cfg.model_student_persona;
    document.getElementById("cfg-model-extractor").value = cfg.model_extractor;
    document.getElementById("cfg-model-proxy-exam").value = cfg.model_proxy_exam;
    document.getElementById("cfg-model-report-coach").value = cfg.model_report_coach;
    document.getElementById("cfg-model-grader").value = cfg.model_grader;
    document.getElementById("cfg-model-auditor").value = cfg.model_auditor;
    document.getElementById("cfg-model-socrates").value = cfg.model_socrates;
    document.getElementById("cfg-model-report-eval").value = cfg.model_report_eval;
    document.getElementById("cfg-failsafe-mode").value = cfg.failsafe_audit_mode;
    document.getElementById("cfg-max-history").value = cfg.max_history_turns;
    document.getElementById("cfg-disable-thinking").checked = Boolean(cfg.student_disable_thinking);
    document.getElementById("cfg-emb-cache").checked = Boolean(cfg.enable_embedding_cache);
    document.getElementById("cfg-batch-exam").checked = Boolean(cfg.batch_proxy_exam);
    document.getElementById("cfg-forbid-copy-paste").checked = Boolean(cfg.forbid_copy_paste);
  }

  async function loadAiConfig() {
    const res = await fetch("/api/teacher/ai-config");
    if (!res.ok) return;
    const data = await res.json();

    const modelOpts = (data.catalog || []).map((m) => ({
      value: m.id,
      label: `${m.label} ($${m.input_usd_per_1m}/$${m.output_usd_per_1m})`,
    }));
    document.querySelectorAll(".model-select").forEach((sel) => populateSelectOptions(sel, modelOpts));

    populateSelectOptions(
      document.getElementById("cfg-student-knowledge"),
      Object.entries(data.student_knowledge_levels || {}).map(([k, v]) => ({
        value: k,
        label: `${v.label} — ${v.description}`,
      }))
    );
    populateSelectOptions(
      document.getElementById("cfg-grader-knowledge"),
      Object.entries(data.grader_knowledge_levels || {}).map(([k, v]) => ({
        value: k,
        label: `${v.label} — ${v.description}`,
      }))
    );
    populateSelectOptions(
      document.getElementById("cfg-failsafe-mode"),
      Object.entries(data.failsafe_modes || {}).map(([k, v]) => ({
        value: k,
        label: `${v.label}`,
      }))
    );

    applyConfigToForm(data.config);
    renderUsage(data.usage);
  }

  function readFormConfig() {
    return {
      student_knowledge_level: document.getElementById("cfg-student-knowledge").value,
      grader_knowledge_level: document.getElementById("cfg-grader-knowledge").value,
      model_student_persona: document.getElementById("cfg-model-student-persona").value,
      model_extractor: document.getElementById("cfg-model-extractor").value,
      model_proxy_exam: document.getElementById("cfg-model-proxy-exam").value,
      model_report_coach: document.getElementById("cfg-model-report-coach").value,
      model_grader: document.getElementById("cfg-model-grader").value,
      model_auditor: document.getElementById("cfg-model-auditor").value,
      model_socrates: document.getElementById("cfg-model-socrates").value,
      model_report_eval: document.getElementById("cfg-model-report-eval").value,
      failsafe_audit_mode: document.getElementById("cfg-failsafe-mode").value,
      max_history_turns: Number(document.getElementById("cfg-max-history").value || 12),
      student_disable_thinking: document.getElementById("cfg-disable-thinking").checked,
      enable_embedding_cache: document.getElementById("cfg-emb-cache").checked,
      batch_proxy_exam: document.getElementById("cfg-batch-exam").checked,
      forbid_copy_paste: document.getElementById("cfg-forbid-copy-paste").checked,
    };
  }

  async function saveAiConfigPayload(payload, msg) {
    const status = document.getElementById("ai-config-status");
    const res = await fetch("/api/teacher/ai-config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      status.textContent = data.error || "保存に失敗しました";
      return;
    }
    applyConfigToForm(data.config);
    renderUsage(data.usage);
    status.textContent = msg || "設定を保存し即時反映しました";
  }

  document.getElementById("ai-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await saveAiConfigPayload(readFormConfig(), "AIモデル・知識レベル・コスト設定を保存しました");
  });

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const p = btn.dataset.preset;
      let payload;
      if (p === "eco") {
        payload = {
          model_student_persona: "gemini-3.5-flash-lite",
          model_extractor: "gemini-3.5-flash-lite",
          model_proxy_exam: "gemini-3.5-flash-lite",
          model_report_coach: "gemini-3.5-flash-lite",
          model_grader: "gemini-3.6-flash",
          model_auditor: "gemini-3.6-flash",
          model_socrates: "gemini-3.6-flash",
          model_report_eval: "gemini-3.6-flash",
          student_knowledge_level: "zero",
          grader_knowledge_level: "expert",
          student_disable_thinking: true,
          enable_embedding_cache: true,
          batch_proxy_exam: true,
          failsafe_audit_mode: "smart",
        };
      } else if (p === "strict") {
        payload = {
          model_student_persona: "gemini-3.5-flash-lite",
          model_extractor: "gemini-3.6-flash",
          model_proxy_exam: "gemini-3.5-flash-lite",
          model_report_coach: "gemini-3.6-flash",
          model_grader: "gemini-4-neon",
          model_auditor: "gemini-4-neon",
          model_socrates: "gemini-4-hydrogen",
          model_report_eval: "gemini-4-neon",
          student_knowledge_level: "zero",
          grader_knowledge_level: "university_research",
          student_disable_thinking: true,
          enable_embedding_cache: true,
          batch_proxy_exam: true,
          failsafe_audit_mode: "always",
        };
      } else {
        payload = {
          model_student_persona: "gemini-3.1-flash-lite",
          model_extractor: "gemini-3.1-flash-lite",
          model_proxy_exam: "gemini-3.1-flash-lite",
          model_report_coach: "gemini-3.1-flash-lite",
          model_grader: "gemini-3.5-flash-lite",
          model_auditor: "gemini-3.5-flash-lite",
          model_socrates: "gemini-3.5-flash-lite",
          model_report_eval: "gemini-3.5-flash-lite",
          student_knowledge_level: "zero",
          grader_knowledge_level: "strict_rubric",
          student_disable_thinking: true,
          enable_embedding_cache: true,
          batch_proxy_exam: true,
          failsafe_audit_mode: "off",
        };
      }
      await saveAiConfigPayload(payload, `プリセット（${btn.textContent}）を適用・保存しました`);
    });
  });

  document.getElementById("ai-config-reset-btn").addEventListener("click", async () => {
    const status = document.getElementById("ai-config-status");
    const res = await fetch("/api/teacher/ai-config/reset", { method: "POST" });
    const data = await res.json();
    if (res.ok) {
      applyConfigToForm(data.config);
      renderUsage(data.usage);
      status.textContent = ".env デフォルト設定に戻しました";
    }
  });

  document.getElementById("ai-usage-reset-btn").addEventListener("click", async () => {
    const res = await fetch("/api/teacher/ai-config/usage/reset", { method: "POST" });
    const data = await res.json();
    if (res.ok) renderUsage(data.usage);
  });

  document.getElementById("unit-create-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const status = document.getElementById("unit-create-status");
    const payload = {
      title: document.getElementById("new-unit-title").value.trim(),
      theme: document.getElementById("new-unit-theme").value.trim(),
      description: document.getElementById("new-unit-desc").value.trim(),
      questions: [
        {
          id: "q1",
          prompt: document.getElementById("new-q1-prompt").value.trim(),
          key_concepts: document.getElementById("new-q1-concepts").value.trim(),
          rubric: document.getElementById("new-q1-rubric").value.trim(),
          max_score: 10,
        },
      ],
      report_prompt: document.getElementById("new-report-prompt").value.trim(),
      report_rubric: document.getElementById("new-report-rubric").value.trim(),
    };
    const res = await fetch("/api/teacher/units", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      status.textContent = data.error || "登録失敗";
      return;
    }
    status.textContent = `登録完了: ${data.unit.title}`;
    e.target.reset();
    const opt = document.createElement("option");
    opt.value = data.unit.id;
    opt.textContent = data.unit.title;
    document.getElementById("filter-unit").appendChild(opt);
  });

  loadDashboard();
  loadAiConfig();
})();
