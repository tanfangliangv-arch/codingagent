(() => {
  "use strict";

  const state = {
    app: null,
    currentDir: ".",
    showingMap: false,
    busy: false,
    pendingApprovalId: null,
  };

  const $ = (id) => document.getElementById(id);

  // ------------------------------------------------------------------
  // Utilities & Safe Markdown Renderer
  // ------------------------------------------------------------------

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdown(mdText) {
    const raw = String(mdText || "");
    const codeBlocks = [];
    const placeholderText = raw.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push({ lang: lang || "text", code });
      return `@@CODEBLOCK_${idx}@@`;
    });

    const lines = placeholderText.split("\n");
    const htmlParts = [];
    let inList = false;

    const inlineFormat = (line) =>
      escapeHtml(line)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

    for (const line of lines) {
      const cbMatch = line.trim().match(/^@@CODEBLOCK_(\d+)@@$/);
      if (cbMatch) {
        if (inList) {
          htmlParts.push("</ul>");
          inList = false;
        }
        const blk = codeBlocks[Number(cbMatch[1])];
        htmlParts.push(
          `<div class="code-block">` +
            `<div class="code-block-header"><span>${escapeHtml(blk.lang)}</span>` +
            `<button class="btn btn-xs btn-ghost copy-code-btn" data-code="${encodeURIComponent(blk.code)}">复制代码</button></div>` +
            `<pre><code>${escapeHtml(blk.code)}</code></pre></div>`
        );
        continue;
      }

      if (/^###\s+/.test(line)) {
        if (inList) { htmlParts.push("</ul>"); inList = false; }
        htmlParts.push(`<h3>${inlineFormat(line.replace(/^###\s+/, ""))}</h3>`);
      } else if (/^##\s+/.test(line)) {
        if (inList) { htmlParts.push("</ul>"); inList = false; }
        htmlParts.push(`<h2>${inlineFormat(line.replace(/^##\s+/, ""))}</h2>`);
      } else if (/^#\s+/.test(line)) {
        if (inList) { htmlParts.push("</ul>"); inList = false; }
        htmlParts.push(`<h1>${inlineFormat(line.replace(/^#\s+/, ""))}</h1>`);
      } else if (/^\s*[-*]\s+/.test(line)) {
        if (!inList) { htmlParts.push("<ul>"); inList = true; }
        htmlParts.push(`<li>${inlineFormat(line.replace(/^\s*[-*]\s+/, ""))}</li>`);
      } else if (line.trim() === "---") {
        if (inList) { htmlParts.push("</ul>"); inList = false; }
        htmlParts.push("<hr style='border:0;border-top:1px solid #243047;margin:10px 0;'/>");
      } else if (line.trim() === "") {
        if (inList) { htmlParts.push("</ul>"); inList = false; }
      } else {
        if (inList) { htmlParts.push("</ul>"); inList = false; }
        htmlParts.push(`<p>${inlineFormat(line)}</p>`);
      }
    }
    if (inList) htmlParts.push("</ul>");
    return `<div class="md">${htmlParts.join("")}</div>`;
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  async function apiGet(url) {
    const res = await fetch(url);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  // ------------------------------------------------------------------
  // State & Rendering
  // ------------------------------------------------------------------

  function applyState(appState) {
    state.app = appState;
    $("workspaceBadge").textContent = `📂 ${appState.workspace_name}`;
    $("workspaceBadge").title = appState.workspace;
    $("modelBadge").textContent = `${appState.provider} / ${appState.model}`;
    $("modeBadge").textContent = `mode: ${appState.approval_mode}`;

    $("statTokens").textContent = appState.usage.total_tokens;
    $("statTools").textContent = appState.tools_count;
    $("statEdits").textContent = appState.edits_count;

    const diffBadge = $("diffBadge");
    if (appState.edits_count > 0) {
      diffBadge.textContent = appState.edits_count;
      diffBadge.classList.remove("hidden");
    } else {
      diffBadge.classList.add("hidden");
    }

    if (appState.fallback_notice) {
      $("fallbackText").textContent = `💡 ${appState.fallback_notice}`;
      $("fallbackBanner").classList.remove("hidden");
    } else {
      $("fallbackBanner").classList.add("hidden");
    }

    renderMcpPanel(appState.mcp_servers, appState.trace_file);
    renderHistoryMessages(appState.messages || []);
  }

  function renderWelcome() {
    const container = $("chatMessages");
    container.innerHTML = `
      <div class="welcome-card">
        <h1>👋 欢迎使用 CodingAgent Studio</h1>
        <p>
          无需记忆命令行参数，直接用自然语言指挥 AI 帮你读懂代码、修复 Bug、做 Code Review。<br/>
          所有文件修改都有 <strong>安全确认弹窗</strong> 与 <strong>一键撤销（Undo）</strong> 兜底，放心上手！
        </p>
        <div class="starter-grid">
          <button class="starter-card" data-workflow="explain">
            <strong>🔍 带我快速看懂这个项目</strong>
            <span>自动扫描目录树和 AST 代码骨架，输出清晰架构说明</span>
          </button>
          <button class="starter-card" data-workflow="review">
            <strong>🛡️ 帮我做一次 Code Review</strong>
            <span>自动检查当前 Git 改动中的潜在 Bug 与安全风险</span>
          </button>
          <button class="starter-card" data-workflow="commit">
            <strong>✍️ 自动生成规范 Commit 信息</strong>
            <span>读取 git diff 起草符合 Conventional Commits 的提交说明</span>
          </button>
          <button class="starter-card" data-prompt="请扫描当前项目文件，列出核心入口文件，并告诉我如何运行测试。">
            <strong>🚀 新人上手：如何运行与测试？</strong>
            <span>让 Agent 帮你定位入口文件、依赖配置与测试命令</span>
          </button>
        </div>
      </div>
    `;
    container.querySelectorAll(".starter-card").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.workflow) {
          sendMessage("", btn.dataset.workflow);
        } else if (btn.dataset.prompt) {
          sendMessage(btn.dataset.prompt);
        }
      });
    });
  }

  function renderHistoryMessages(messages) {
    const container = $("chatMessages");
    if (!messages.length) {
      renderWelcome();
      return;
    }
    container.innerHTML = "";
    let pendingToolMap = {};

    for (const msg of messages) {
      if (msg.role === "user") {
        appendUserBubble(msg.content);
      } else if (msg.role === "assistant") {
        const el = appendAssistantBubble(msg.content || "");
        if (msg.tool_calls && msg.tool_calls.length) {
          for (const tc of msg.tool_calls) {
            const card = addToolCard(el, tc.id, tc.name, tc.arguments);
            pendingToolMap[tc.id] = card;
          }
        }
      } else if (msg.role === "tool") {
        const card = pendingToolMap[msg.tool_call_id];
        if (card) {
          const isErr = String(msg.content || "").startsWith("[ERROR]");
          updateToolCard(card, !isErr, msg.content, isErr ? msg.content : "", 0);
        }
      }
    }
    scrollToBottom();
  }

  function appendUserBubble(text) {
    const container = $("chatMessages");
    const welcome = container.querySelector(".welcome-card");
    if (welcome) welcome.remove();

    const wrap = document.createElement("div");
    wrap.className = "msg msg-user";
    wrap.innerHTML = `<div class="bubble">${escapeHtml(text)}</div>`;
    container.appendChild(wrap);
    scrollToBottom();
    return wrap;
  }

  function appendAssistantBubble(initialText = "") {
    const container = $("chatMessages");
    const welcome = container.querySelector(".welcome-card");
    if (welcome) welcome.remove();

    const wrap = document.createElement("div");
    wrap.className = "msg msg-assistant";
    wrap.innerHTML = `
      <div class="tool-cards"></div>
      <div class="bubble"></div>
      <div class="msg-meta hidden"></div>
    `;
    const bubble = wrap.querySelector(".bubble");
    if (initialText) {
      bubble.innerHTML = renderMarkdown(initialText);
    } else {
      bubble.classList.add("hidden");
    }
    container.appendChild(wrap);
    scrollToBottom();
    return wrap;
  }

  function addToolCard(assistantWrap, id, name, args) {
    const list = assistantWrap.querySelector(".tool-cards");
    const details = document.createElement("details");
    details.className = "tool-card";
    details.dataset.toolId = id;
    const argsStr = JSON.stringify(args || {});
    details.innerHTML = `
      <summary>
        <span class="tool-card-left">
          <span>⚙</span>
          <span class="tool-name">${escapeHtml(name)}</span>
          <span class="tool-args">${escapeHtml(argsStr)}</span>
        </span>
        <span class="tool-status-running">执行中...</span>
      </summary>
      <div class="tool-card-body">等待工具返回...</div>
    `;
    list.appendChild(details);
    scrollToBottom();
    return details;
  }

  function updateToolCard(card, success, output, error, elapsedMs) {
    if (!card) return;
    const statusEl = card.querySelector("summary > span:last-child");
    const bodyEl = card.querySelector(".tool-card-body");
    if (success) {
      statusEl.className = "tool-status-ok";
      statusEl.textContent = elapsedMs ? `✓ OK (${elapsedMs}ms)` : "✓ OK";
      bodyEl.textContent = output || "(empty output)";
    } else {
      statusEl.className = "tool-status-err";
      statusEl.textContent = "✗ ERR";
      bodyEl.textContent = error || output || "Tool execution failed";
    }
  }

  function scrollToBottom() {
    const el = $("chatMessages");
    el.scrollTop = el.scrollHeight;
  }

  // ------------------------------------------------------------------
  // SSE Streaming Chat
  // ------------------------------------------------------------------

  async function sendMessage(promptText, workflow = "") {
    if (state.busy) return;
    const text = (promptText || "").trim();
    if (!text && !workflow) return;

    const workflowLabels = {
      explain: "🔍 [一键工作流] 分析当前项目架构与核心模块",
      review: "🛡️ [一键工作流] 对当前 Git 改动执行 Code Review",
      commit: "✍️ [一键工作流] 根据暂存改动生成规范 Commit Message",
    };

    appendUserBubble(workflow ? workflowLabels[workflow] || workflow : text);
    $("promptInput").value = "";
    setBusy(true, "CodingAgent 正在思考...");

    const assistantWrap = appendAssistantBubble("");
    const bubble = assistantWrap.querySelector(".bubble");
    const meta = assistantWrap.querySelector(".msg-meta");
    const toolCards = {};
    let streamedMarkdown = "";

    try {
      const response = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: text, workflow }),
      });

      if (!response.ok || !response.body) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.error || `HTTP ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const frames = buffer.split("\n\n");
        buffer = frames.pop() || "";

        for (const frame of frames) {
          if (!frame.trim() || frame.trim().startsWith(":")) continue;
          let eventName = "message";
          const dataLines = [];
          for (const line of frame.split("\n")) {
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
          }
          if (!dataLines.length) continue;
          let payload = {};
          try {
            payload = JSON.parse(dataLines.join("\n"));
          } catch {
            continue;
          }

          if (eventName === "step") {
            setBusy(true, `推理中（第 ${payload.step}/${payload.max_steps} 步）...`);
          } else if (eventName === "stream_start") {
            bubble.classList.remove("hidden");
          } else if (eventName === "delta") {
            bubble.classList.remove("hidden");
            streamedMarkdown += payload.text || "";
            bubble.innerHTML = renderMarkdown(streamedMarkdown);
            scrollToBottom();
          } else if (eventName === "stream_end" && payload.has_tool_calls) {
            if (streamedMarkdown) streamedMarkdown += "\n\n";
          } else if (eventName === "thought" && payload.text) {
            bubble.classList.remove("hidden");
            streamedMarkdown += (streamedMarkdown ? "\n\n" : "") + payload.text;
            bubble.innerHTML = renderMarkdown(streamedMarkdown);
            scrollToBottom();
          } else if (eventName === "tool_start") {
            setBusy(true, `正在调用工具: ${payload.name} ...`);
            toolCards[payload.id] = addToolCard(
              assistantWrap,
              payload.id,
              payload.name,
              payload.arguments
            );
          } else if (eventName === "tool_end") {
            updateToolCard(
              toolCards[payload.id],
              payload.success,
              payload.output,
              payload.error,
              payload.elapsed_ms
            );
          } else if (eventName === "approval_required") {
            openApprovalModal(payload);
          } else if (eventName === "notice") {
            showToast(payload.message);
          } else if (eventName === "error") {
            bubble.classList.remove("hidden");
            bubble.innerHTML = `<div class="form-error">❌ ${escapeHtml(payload.message || "请求失败")}</div>`;
          } else if (eventName === "done") {
            if (!payload.streamed && payload.final_answer) {
              bubble.classList.remove("hidden");
              bubble.innerHTML = renderMarkdown(payload.final_answer);
            }
            meta.textContent =
              `步数 ${payload.steps_taken} · 工具 ${payload.tool_calls_count} · Tokens ${payload.usage.total_tokens}`;
            meta.classList.remove("hidden");
            await refreshAllPanels();
          }
        }
      }
    } catch (err) {
      bubble.classList.remove("hidden");
      bubble.innerHTML = `<div class="form-error">❌ ${escapeHtml(err.message)}</div>`;
    } finally {
      setBusy(false);
      scrollToBottom();
    }
  }

  function setBusy(isBusy, label = "") {
    state.busy = isBusy;
    $("sendBtn").disabled = isBusy;
    if (isBusy) {
      $("statusLabel").textContent = label || "处理中...";
      $("composerStatus").classList.remove("hidden");
    } else {
      $("composerStatus").classList.add("hidden");
    }
  }

  // ------------------------------------------------------------------
  // Interactive Approval Modal
  // ------------------------------------------------------------------

  function openApprovalModal(payload) {
    state.pendingApprovalId = payload.approval_id;
    $("approvalToolName").textContent = `工具: ${payload.tool_name}`;
    $("approvalSummary").textContent = payload.summary;
    const riskEl = $("approvalRisk");
    if (payload.risk_note) {
      riskEl.textContent = `🚨 高危提醒: ${payload.risk_note}`;
      riskEl.classList.remove("hidden");
    } else {
      riskEl.classList.add("hidden");
    }
    $("approvalModal").classList.remove("hidden");
  }

  async function resolveApproval(approved) {
    const aid = state.pendingApprovalId;
    if (!aid) return;
    state.pendingApprovalId = null;
    $("approvalModal").classList.add("hidden");
    try {
      await apiPost("/api/approval", { approval_id: aid, approved });
      showToast(approved ? "已放行操作" : "已拒绝该操作");
    } catch (err) {
      showToast(`审批通信失败: ${err.message}`);
    }
  }

  // ------------------------------------------------------------------
  // Right Workbench: Files, RepoMap, Diff/Undo, MCP & Sessions
  // ------------------------------------------------------------------

  async function loadFiles(dir = ".") {
    state.currentDir = dir;
    state.showingMap = false;
    $("codeViewer").classList.add("hidden");
    $("fileList").classList.remove("hidden");
    $("fileBreadcrumb").textContent = dir === "." ? "./" : `./${dir}`;

    try {
      const data = await apiGet(`/api/files?path=${encodeURIComponent(dir)}`);
      const list = $("fileList");
      list.innerHTML = "";

      if (dir !== ".") {
        const parentDir = dir.includes("/") ? dir.split("/").slice(0, -1).join("/") : ".";
        const upRow = document.createElement("div");
        upRow.className = "file-row";
        upRow.innerHTML = `<span>↩️ ..（返回上一级）</span>`;
        upRow.addEventListener("click", () => loadFiles(parentDir || "."));
        list.appendChild(upRow);
      }

      for (const item of data.items) {
        const row = document.createElement("div");
        row.className = "file-row";
        const icon = item.is_dir ? "📁" : "📄";
        const sizeText = item.is_dir ? "" : `${(item.size / 1024).toFixed(1)}KB`;
        row.innerHTML = `<span>${icon} ${escapeHtml(item.name)}</span><span class="file-size">${sizeText}</span>`;
        row.addEventListener("click", () => {
          if (item.is_dir) loadFiles(item.path);
          else openCodePreview(item.path);
        });
        list.appendChild(row);
      }
    } catch (err) {
      $("fileList").innerHTML = `<div class="empty-hint">读取目录失败: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function openCodePreview(relPath) {
    try {
      const data = await apiGet(`/api/file?path=${encodeURIComponent(relPath)}`);
      $("fileList").classList.add("hidden");
      $("codeViewer").classList.remove("hidden");
      $("codeViewerTitle").textContent = `${data.path} (${data.total_lines} 行)`;
      const numbered = data.content
        .split("\n")
        .map((line, i) => `${String(i + 1).padStart(4, " ")} | ${line}`)
        .join("\n");
      $("codeViewerBody").textContent = numbered + (data.truncated ? "\n\n... (已截断)" : "");
    } catch (err) {
      showToast(err.message);
    }
  }

  async function showRepoMap() {
    try {
      const data = await apiGet("/api/map");
      $("fileList").classList.add("hidden");
      $("codeViewer").classList.remove("hidden");
      $("codeViewerTitle").textContent = "🗺️ AST RepoMap（本地 0 Token 骨架索引）";
      $("codeViewerBody").textContent = data.map;
      state.showingMap = true;
    } catch (err) {
      showToast(err.message);
    }
  }

  async function loadDiff() {
    try {
      const data = await apiGet("/api/diff");
      const viewer = $("diffViewer");
      if (!data.count) {
        viewer.innerHTML = `<div class="empty-hint">暂无文件修改记录。Agent 修改代码后会在此处显示红绿高亮 Diff，支持一键安全回滚。</div>`;
        return;
      }
      const html = data.combined_diff
        .split("\n")
        .map((line) => {
          let cls = "diff-line";
          if (line.startsWith("# ") || line.startsWith("+++") || line.startsWith("---")) cls += " diff-file";
          else if (line.startsWith("@@")) cls += " diff-hunk";
          else if (line.startsWith("+")) cls += " diff-add";
          else if (line.startsWith("-")) cls += " diff-del";
          return `<div class="${cls}">${escapeHtml(line)}</div>`;
        })
        .join("");
      viewer.innerHTML = html;
    } catch (err) {
      $("diffViewer").innerHTML = `<div class="empty-hint">${escapeHtml(err.message)}</div>`;
    }
  }

  function renderMcpPanel(servers, traceFile) {
    const body = $("mcpPanelBody");
    if (!servers || !servers.length) {
      body.innerHTML = `
        <div class="empty-hint">
          尚未配置 MCP Server。<br/><br/>
          在工作区创建 <code>.codingagent/mcp.json</code>（可参考 <code>examples/mcp.example.json</code>）即可接入本地或远程 MCP 工具生态。
        </div>
        ${traceFile ? `<div class="mcp-card"><strong>Trace 日志：</strong><br/><code>${escapeHtml(traceFile)}</code></div>` : ""}
      `;
      return;
    }

    const cards = servers
      .map((s) => {
        const badge = s.disabled
          ? `<span style="color:#94a3b8">DISABLED</span>`
          : s.connected
          ? `<span style="color:#4ade80;font-weight:700">CONNECTED</span>`
          : `<span style="color:#f87171;font-weight:700">FAILED</span>`;
        const toolsHtml = (s.tools || [])
          .map((t) => `<span class="mcp-tool-pill">${escapeHtml(t)}</span>`)
          .join("");
        const errHtml = s.error ? `<div style="color:#fca5a5;margin-top:4px">${escapeHtml(s.error)}</div>` : "";
        return `
          <div class="mcp-card">
            <div class="mcp-card-head">
              <strong>${escapeHtml(s.name)} <small style="color:#94a3b8">[${escapeHtml(s.transport)}]</small></strong>
              ${badge}
            </div>
            <div>${toolsHtml || "<span style='color:#64748b'>无已挂载工具</span>"}</div>
            ${errHtml}
          </div>
        `;
      })
      .join("");

    body.innerHTML =
      cards +
      (traceFile ? `<div class="mcp-card"><strong>Trace 日志：</strong><br/><code style="word-break:break-all">${escapeHtml(traceFile)}</code></div>` : "");
  }

  async function loadSessions() {
    try {
      const data = await apiGet("/api/sessions");
      const list = $("sessionList");
      list.innerHTML = "";
      for (const s of data.sessions) {
        const btn = document.createElement("button");
        btn.className = `session-item ${s.active ? "active" : ""}`;
        btn.textContent = `💬 ${s.title || s.session_id}`;
        btn.title = `${s.session_id} (${s.message_count} 条消息)`;
        btn.addEventListener("click", async () => {
          if (state.busy) return;
          const nextState = await apiPost("/api/sessions/switch", { session_id: s.session_id });
          applyState(nextState);
          await loadSessions();
          await loadDiff();
        });
        list.appendChild(btn);
      }
    } catch {
      // ignore
    }
  }

  async function refreshAllPanels() {
    const appState = await apiGet("/api/state");
    // Preserve current rendered chat messages unless switching sessions
    state.app = appState;
    $("statTokens").textContent = appState.usage.total_tokens;
    $("statTools").textContent = appState.tools_count;
    $("statEdits").textContent = appState.edits_count;
    const diffBadge = $("diffBadge");
    if (appState.edits_count > 0) {
      diffBadge.textContent = appState.edits_count;
      diffBadge.classList.remove("hidden");
    } else {
      diffBadge.classList.add("hidden");
    }
    renderMcpPanel(appState.mcp_servers, appState.trace_file);
    await Promise.all([loadSessions(), loadDiff()]);
  }

  // ------------------------------------------------------------------
  // Settings Modal
  // ------------------------------------------------------------------

  function openSettings() {
    if (!state.app) return;
    $("cfgProvider").value = state.app.provider;
    $("cfgModel").value = state.app.model;
    $("cfgBaseUrl").value = state.app.base_url;
    $("cfgMode").value = state.app.approval_mode;
    $("cfgStream").checked = !!state.app.stream;
    $("cfgApiKey").value = "";
    $("cfgSaveEnv").checked = false;
    $("settingsError").classList.add("hidden");
    $("keyStatusHint").textContent = state.app.has_api_key ? "（✓ 已配置）" : "";
    $("settingsModal").classList.remove("hidden");
  }

  function closeSettings() {
    $("settingsModal").classList.add("hidden");
  }

  // ------------------------------------------------------------------
  // Event Binding & Boot
  // ------------------------------------------------------------------

  function bindEvents() {
    $("sendBtn").addEventListener("click", () => sendMessage($("promptInput").value));
    $("promptInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendMessage($("promptInput").value);
      }
    });

    // Copy code button delegation
    $("chatMessages").addEventListener("click", (e) => {
      const btn = e.target.closest(".copy-code-btn");
      if (!btn) return;
      const code = decodeURIComponent(btn.dataset.code || "");
      navigator.clipboard?.writeText(code).then(() => showToast("代码已复制到剪贴板"));
    });

    // Left workflows
    document.querySelectorAll(".workflow-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.workflow) sendMessage("", btn.dataset.workflow);
        else if (btn.dataset.template) {
          $("promptInput").value = btn.dataset.template;
          $("promptInput").focus();
        }
      });
    });

    // New session
    $("newSessionBtn").addEventListener("click", async () => {
      if (state.busy) return;
      const nextState = await apiPost("/api/sessions/new", {});
      applyState(nextState);
      await Promise.all([loadSessions(), loadDiff()]);
      showToast("已创建新会话");
    });

    // Right inspector tabs
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`tab-${btn.dataset.tab}`).classList.add("active");
        if (btn.dataset.tab === "diff") loadDiff();
      });
    });

    $("toggleRightBtn").addEventListener("click", () => {
      $("workspaceGrid").classList.toggle("hide-right");
    });

    $("refreshFilesBtn").addEventListener("click", () => loadFiles(state.currentDir));
    $("toggleMapBtn").addEventListener("click", showRepoMap);
    $("closeCodeBtn").addEventListener("click", () => loadFiles(state.currentDir));
    $("refreshMcpBtn").addEventListener("click", refreshAllPanels);

    // Undo
    $("undoBtn").addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/undo", {});
        showToast(res.message);
        await refreshAllPanels();
      } catch (err) {
        showToast(err.message);
      }
    });

    // Settings modal
    $("openSettingsBtn").addEventListener("click", openSettings);
    $("bannerConfigBtn").addEventListener("click", openSettings);
    $("closeSettingsBtn").addEventListener("click", closeSettings);
    $("cancelSettingsBtn").addEventListener("click", closeSettings);

    $("cfgProvider").addEventListener("change", () => {
      const p = $("cfgProvider").value;
      const preset = state.app?.providers?.[p];
      if (preset) {
        $("cfgModel").value = preset.default_model;
        $("cfgBaseUrl").value = preset.base_url;
      }
    });

    $("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("settingsError").classList.add("hidden");
      try {
        const updated = await apiPost("/api/config", {
          provider: $("cfgProvider").value,
          model: $("cfgModel").value.trim(),
          base_url: $("cfgBaseUrl").value.trim(),
          api_key: $("cfgApiKey").value.trim(),
          approval_mode: $("cfgMode").value,
          stream: $("cfgStream").checked,
          save_to_env: $("cfgSaveEnv").checked,
        });
        applyState(updated);
        closeSettings();
        showToast(`已切换至 ${updated.provider} (${updated.model})`);
      } catch (err) {
        $("settingsError").textContent = err.message;
        $("settingsError").classList.remove("hidden");
      }
    });

    // Approval buttons
    $("acceptApprovalBtn").addEventListener("click", () => resolveApproval(true));
    $("rejectApprovalBtn").addEventListener("click", () => resolveApproval(false));
  }

  async function init() {
    bindEvents();
    try {
      const appState = await apiGet("/api/state");
      applyState(appState);
      await Promise.all([loadSessions(), loadFiles("."), loadDiff()]);
    } catch (err) {
      showToast(`初始化失败: ${err.message}`);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
