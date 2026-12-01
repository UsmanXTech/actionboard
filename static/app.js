(() => {
  "use strict";

  const STATUSES = ["To Do", "Doing", "Done"];

  const state = {
    tasks: [],
    samples: [],
    editingTaskId: null,
    selectedFile: null,
    latestMarkdown: "",
    draggedTaskId: null,
  };

  const els = {
    modeBadge: document.getElementById("modeBadge"),
    modeBadgeText: document.getElementById("modeBadgeText"),
    sampleSelect: document.getElementById("sampleSelect"),
    fileInput: document.getElementById("fileInput"),
    attachedFileBar: document.getElementById("attachedFileBar"),
    attachedFileName: document.getElementById("attachedFileName"),
    clearFileBtn: document.getElementById("clearFileBtn"),
    meetingTitle: document.getElementById("meetingTitle"),
    notesInput: document.getElementById("notesInput"),
    errorBanner: document.getElementById("errorBanner"),
    statusBanner: document.getElementById("statusBanner"),
    extractBtn: document.getElementById("extractBtn"),
    extractSpinner: document.getElementById("extractSpinner"),
    extractBtnLabel: document.getElementById("extractBtnLabel"),
    clearNotesBtn: document.getElementById("clearNotesBtn"),
    toggleAddTaskBtn: document.getElementById("toggleAddTaskBtn"),
    manualTaskForm: document.getElementById("manualTaskForm"),
    manualTitle: document.getElementById("manualTitle"),
    manualOwner: document.getElementById("manualOwner"),
    manualDue: document.getElementById("manualDue"),
    manualPriority: document.getElementById("manualPriority"),
    cancelManualBtn: document.getElementById("cancelManualBtn"),
    summaryPreview: document.getElementById("summaryPreview"),
    copySummaryBtn: document.getElementById("copySummaryBtn"),
    downloadSummaryBtn: document.getElementById("downloadSummaryBtn"),
    activityPanel: document.getElementById("activityPanel"),
    activityModePill: document.getElementById("activityModePill"),
    activityEmpty: document.getElementById("activityEmpty"),
    activityList: document.getElementById("activityList"),
  };

  function showError(message) {
    els.errorBanner.textContent = message;
    els.errorBanner.classList.remove("hidden");
  }

  function clearError() {
    els.errorBanner.textContent = "";
    els.errorBanner.classList.add("hidden");
  }

  function showStatus(message) {
    els.statusBanner.textContent = message;
    els.statusBanner.classList.remove("hidden");
  }

  function clearStatus() {
    els.statusBanner.textContent = "";
    els.statusBanner.classList.add("hidden");
  }

  function setExtracting(isLoading) {
    els.extractBtn.disabled = isLoading;
    els.sampleSelect.disabled = isLoading;
    els.fileInput.disabled = isLoading;
    els.extractSpinner.classList.toggle("hidden", !isLoading);
    els.extractBtnLabel.textContent = isLoading ? "Extracting tasks…" : "Extract tasks";
    const inputCard = els.extractBtn.closest(".input-card");
    if (inputCard) inputCard.classList.toggle("is-extracting", isLoading);
  }

  async function apiFetch(url, options = {}) {
    const response = await fetch(url, options);
    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await response.json()
      : await response.text();
    if (!response.ok) {
      const detail =
        data && typeof data === "object" && data.detail
          ? data.detail
          : `Request failed (${response.status})`;
      throw new Error(detail);
    }
    return data;
  }

  function updateModeBadge(mode) {
    const isGemini = mode === "gemini";
    els.modeBadge.classList.toggle("mode-gemini", isGemini);
    els.modeBadge.classList.toggle("mode-heuristic", !isGemini);
    els.modeBadgeText.textContent = isGemini ? "AI mode" : "Local mode";
  }

  function renderActivity(activity, mode) {
    if (!els.activityList || !els.activityEmpty || !els.activityModePill) return;
    const entries = Array.isArray(activity) ? activity : [];
    if (entries.length === 0) {
      els.activityModePill.textContent = "";
      els.activityModePill.classList.add("hidden");
      els.activityList.innerHTML = "";
      els.activityList.classList.add("hidden");
      els.activityEmpty.classList.remove("hidden");
      return;
    }
    const isGemini = mode === "gemini";
    els.activityModePill.textContent = isGemini ? "AI mode" : "Local mode";
    els.activityModePill.classList.remove("hidden");
    els.activityEmpty.classList.add("hidden");
    els.activityList.innerHTML = "";
    els.activityList.classList.remove("hidden");
    for (const entry of entries) {
      const item = document.createElement("li");
      item.className = "activity-step";
      item.dataset.step = String(entry.step);

      const badge = document.createElement("span");
      badge.className = "activity-step-badge";
      badge.textContent = String(entry.step);
      badge.setAttribute("aria-hidden", "true");

      const body = document.createElement("div");
      body.className = "activity-step-body";

      const head = document.createElement("div");
      head.className = "activity-step-head";

      const agent = document.createElement("span");
      agent.className = "activity-step-agent";
      agent.textContent = entry.agent;

      const chip = document.createElement("span");
      chip.className = "activity-counts-chip";
      chip.textContent = `${entry.tasks_in} in → ${entry.tasks_out} out`;

      head.append(agent, chip);

      const action = document.createElement("div");
      action.className = "activity-step-action";
      action.textContent = entry.action;

      const detail = document.createElement("p");
      detail.className = "activity-step-detail";
      detail.textContent = entry.detail;

      body.append(head, action, detail);
      item.append(badge, body);
      els.activityList.appendChild(item);
    }
  }

  async function loadHealth() {
    try {
      const data = await apiFetch("/api/health");
      updateModeBadge(data.mode);
    } catch (err) {
      els.modeBadgeText.textContent = "Backend unreachable";
      showError(err.message);
    }
  }

  async function loadSamples() {
    try {
      const samples = await apiFetch("/api/samples");
      state.samples = samples;
      for (const sample of samples) {
        const opt = document.createElement("option");
        opt.value = sample.id;
        opt.textContent = sample.label;
        els.sampleSelect.appendChild(opt);
      }
    } catch {
      // Sample loading is non-fatal
    }
  }

  async function refreshBoard() {
    const [tasks, summary] = await Promise.all([
      apiFetch("/api/tasks"),
      apiFetch("/api/summary"),
    ]);
    state.tasks = tasks;
    state.latestMarkdown = summary.markdown || "";
    renderBoard();
    els.summaryPreview.textContent = state.latestMarkdown || "No tasks yet — extract tasks from your notes and your Markdown summary will appear here.";
    els.summaryPreview.classList.toggle("summary-empty", !state.latestMarkdown);
  }

  function renderBoard() {
    for (const status of STATUSES) {
      const columnTasks = state.tasks.filter((t) => t.status === status);
      const countEl = document.querySelector(`[data-count-for="${status}"]`);
      const dropzone = document.querySelector(`[data-dropzone="${status}"]`);
      if (!countEl || !dropzone) continue;

      countEl.textContent = String(columnTasks.length);
      countEl.classList.toggle("count-pill-active", columnTasks.length > 0);
      dropzone.innerHTML = "";

      if (columnTasks.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty-column";
        const emptyTitle = document.createElement("span");
        emptyTitle.className = "empty-column-title";
        emptyTitle.textContent =
          status === "To Do" ? "No tasks yet" : `Nothing ${status.toLowerCase()} yet`;
        const emptyHint = document.createElement("span");
        emptyHint.className = "empty-column-hint";
        emptyHint.textContent =
          status === "To Do"
            ? "Extract tasks from your notes or add one manually."
            : `Drag a card here to mark it ${status}.`;
        empty.append(emptyTitle, emptyHint);
        dropzone.appendChild(empty);
        continue;
      }

      for (const task of columnTasks) {
        dropzone.appendChild(createTaskCard(task));
      }
    }
  }

  function createTaskCard(task) {
    const card = document.createElement("article");
    card.className = "task-card";
    card.dataset.taskId = String(task.id);

    if (state.editingTaskId === task.id) {
      card.draggable = false;
      card.appendChild(buildInlineEditForm(task));
      return card;
    }

    card.draggable = true;
    card.addEventListener("dragstart", (event) => {
      state.draggedTaskId = task.id;
      card.classList.add("dragging");
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", String(task.id));
    });
    card.addEventListener("dragend", () => {
      state.draggedTaskId = null;
      card.classList.remove("dragging");
      document
        .querySelectorAll(".kanban-column.drag-over")
        .forEach((col) => col.classList.remove("drag-over"));
    });

    const topRow = document.createElement("div");
    topRow.className = "task-top-row";

    const titleEl = document.createElement("h4");
    titleEl.className = "task-title";
    titleEl.textContent = task.title;

    const prioChip = document.createElement("span");
    prioChip.className = `priority-chip priority-${task.priority}`;
    prioChip.textContent = task.priority;

    topRow.append(titleEl, prioChip);
    card.appendChild(topRow);

    const meta = document.createElement("div");
    meta.className = "task-meta";

    const ownerChip = document.createElement("span");
    ownerChip.className = "meta-chip";
    ownerChip.textContent = `Owner: ${task.owner || "Unassigned"}`;
    meta.appendChild(ownerChip);

    const dueChip = document.createElement("span");
    dueChip.className = "meta-chip";
    dueChip.textContent = `Due: ${task.due_date || "None"}`;
    meta.appendChild(dueChip);

    if (task.meeting_title) {
      const meetingChip = document.createElement("span");
      meetingChip.className = "meta-chip";
      meetingChip.textContent = task.meeting_title;
      meta.appendChild(meetingChip);
    }
    card.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "task-actions";

    const moveBtns = document.createElement("div");
    moveBtns.className = "move-btns";
    const statusIdx = STATUSES.indexOf(task.status);

    if (statusIdx > 0) {
      const prevBtn = document.createElement("button");
      prevBtn.type = "button";
      prevBtn.className = "icon-pill";
      prevBtn.textContent = `← ${STATUSES[statusIdx - 1]}`;
      prevBtn.addEventListener("click", () => moveTask(task.id, STATUSES[statusIdx - 1]));
      moveBtns.appendChild(prevBtn);
    }

    if (statusIdx < STATUSES.length - 1) {
      const nextBtn = document.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "icon-pill";
      nextBtn.textContent = `${STATUSES[statusIdx + 1]} →`;
      nextBtn.addEventListener("click", () => moveTask(task.id, STATUSES[statusIdx + 1]));
      moveBtns.appendChild(nextBtn);
    }

    const crudBtns = document.createElement("div");
    crudBtns.className = "crud-btns";

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "icon-pill";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => {
      state.editingTaskId = task.id;
      renderBoard();
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "icon-pill icon-pill-danger";
    delBtn.textContent = "Delete";
    delBtn.addEventListener("click", () => deleteTaskById(task.id));

    crudBtns.append(editBtn, delBtn);
    actions.append(moveBtns, crudBtns);
    card.appendChild(actions);

    return card;
  }

  function buildInlineEditForm(task) {
    const form = document.createElement("form");
    form.className = "inline-edit-form";

    const titleInput = document.createElement("input");
    titleInput.type = "text";
    titleInput.className = "text-input";
    titleInput.required = true;
    titleInput.maxLength = 300;
    titleInput.value = task.title;
    titleInput.placeholder = "Task title";

    const row1 = document.createElement("div");
    row1.className = "inline-edit-row";

    const ownerInput = document.createElement("input");
    ownerInput.type = "text";
    ownerInput.className = "text-input";
    ownerInput.maxLength = 120;
    ownerInput.value = task.owner || "";
    ownerInput.placeholder = "Owner";

    const dueInput = document.createElement("input");
    dueInput.type = "date";
    dueInput.className = "text-input";
    dueInput.value = task.due_date || "";

    row1.append(ownerInput, dueInput);

    const row2 = document.createElement("div");
    row2.className = "inline-edit-row";

    const prioSelect = document.createElement("select");
    prioSelect.className = "text-input";
    for (const p of ["High", "Medium", "Low"]) {
      const opt = document.createElement("option");
      opt.value = p;
      opt.textContent = p;
      opt.selected = task.priority === p;
      prioSelect.appendChild(opt);
    }

    const statusSelect = document.createElement("select");
    statusSelect.className = "text-input";
    for (const s of STATUSES) {
      const opt = document.createElement("option");
      opt.value = s;
      opt.textContent = s;
      opt.selected = task.status === s;
      statusSelect.appendChild(opt);
    }

    row2.append(prioSelect, statusSelect);

    const btnRow = document.createElement("div");
    btnRow.className = "inline-edit-actions";

    const saveBtn = document.createElement("button");
    saveBtn.type = "submit";
    saveBtn.className = "pill-btn pill-primary";
    saveBtn.textContent = "Save";

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "pill-btn pill-outlined";
    cancelBtn.textContent = "Cancel";
    cancelBtn.addEventListener("click", () => {
      state.editingTaskId = null;
      renderBoard();
    });

    btnRow.append(saveBtn, cancelBtn);
    form.append(titleInput, row1, row2, btnRow);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      clearError();
      const trimmedTitle = titleInput.value.trim();
      if (!trimmedTitle) {
        showError("Task title cannot be empty.");
        return;
      }
      try {
        await apiFetch(`/api/tasks/${task.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: trimmedTitle,
            owner: ownerInput.value.trim() || null,
            due_date: dueInput.value || null,
            priority: prioSelect.value,
            status: statusSelect.value,
          }),
        });
        state.editingTaskId = null;
        await refreshBoard();
      } catch (err) {
        showError(err.message);
      }
    });

    return form;
  }

  async function moveTask(taskId, newStatus) {
    clearError();
    try {
      await apiFetch(`/api/tasks/${taskId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus }),
      });
      await refreshBoard();
    } catch (err) {
      showError(err.message);
    }
  }

  async function deleteTaskById(taskId) {
    clearError();
    try {
      await apiFetch(`/api/tasks/${taskId}`, { method: "DELETE" });
      if (state.editingTaskId === taskId) {
        state.editingTaskId = null;
      }
      await refreshBoard();
    } catch (err) {
      showError(err.message);
    }
  }

  function setupColumnDropzones() {
    document.querySelectorAll(".kanban-column").forEach((col) => {
      const targetStatus = col.dataset.status;
      col.addEventListener("dragover", (event) => {
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        col.classList.add("drag-over");
      });
      col.addEventListener("dragleave", (event) => {
        if (!col.contains(event.relatedTarget)) {
          col.classList.remove("drag-over");
        }
      });
      col.addEventListener("drop", async (event) => {
        event.preventDefault();
        col.classList.remove("drag-over");
        const rawId = event.dataTransfer.getData("text/plain") || state.draggedTaskId;
        const taskId = Number(rawId);
        if (!taskId || !targetStatus) return;
        const existing = state.tasks.find((t) => t.id === taskId);
        if (existing && existing.status === targetStatus) return;
        await moveTask(taskId, targetStatus);
      });
    });
  }

  function clearAttachedFile() {
    state.selectedFile = null;
    els.fileInput.value = "";
    els.attachedFileName.textContent = "";
    els.attachedFileBar.classList.add("hidden");
  }

  async function handleExtract() {
    clearError();
    clearStatus();

    const meetingTitle = els.meetingTitle.value.trim();
    const notesText = els.notesInput.value.trim();

    if (!state.selectedFile && !notesText) {
      showError("Paste meeting notes or upload a .txt file before extracting tasks.");
      return;
    }

    setExtracting(true);
    try {
      let result;
      if (state.selectedFile) {
        const formData = new FormData();
        formData.append("file", state.selectedFile);
        if (meetingTitle) {
          formData.append("meeting_title", meetingTitle);
        }
        result = await apiFetch("/api/extract-file", {
          method: "POST",
          body: formData,
        });
      } else {
        result = await apiFetch("/api/extract", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            notes: notesText,
            meeting_title: meetingTitle || null,
          }),
        });
      }

      updateModeBadge(result.mode);
      renderActivity(result.activity, result.mode);
      const modeLabel = result.mode === "gemini" ? "AI mode" : "Local mode";
      showStatus(
        `Extracted ${result.count} task${result.count === 1 ? "" : "s"} using ${modeLabel}.`
      );
      if (state.selectedFile) {
        clearAttachedFile();
      }
      await refreshBoard();
    } catch (err) {
      showError(err.message);
    } finally {
      setExtracting(false);
    }
  }

  function bindEvents() {
    els.sampleSelect.addEventListener("change", () => {
      clearError();
      clearStatus();
      const selected = state.samples.find((s) => s.id === els.sampleSelect.value);
      if (!selected) return;
      clearAttachedFile();
      els.meetingTitle.value = selected.meeting_title;
      els.notesInput.value = selected.content;
    });

    els.fileInput.addEventListener("change", async () => {
      clearError();
      clearStatus();
      const file = els.fileInput.files && els.fileInput.files[0];
      if (!file) return;
      if (!file.name.toLowerCase().endsWith(".txt")) {
        showError("Please choose a .txt file.");
        clearAttachedFile();
        return;
      }
      state.selectedFile = file;
      els.attachedFileName.textContent = file.name;
      els.attachedFileBar.classList.remove("hidden");
      try {
        const previewText = await file.text();
        els.notesInput.value = previewText;
        if (!els.meetingTitle.value.trim()) {
          els.meetingTitle.value = file.name.replace(/\.txt$/i, "").replace(/[_-]+/g, " ");
        }
      } catch {
        // File upload will still work via FormData
      }
    });

    els.clearFileBtn.addEventListener("click", clearAttachedFile);

    els.clearNotesBtn.addEventListener("click", () => {
      clearError();
      clearStatus();
      clearAttachedFile();
      els.sampleSelect.value = "";
      els.meetingTitle.value = "";
      els.notesInput.value = "";
    });

    els.extractBtn.addEventListener("click", handleExtract);

    els.toggleAddTaskBtn.addEventListener("click", () => {
      els.manualTaskForm.classList.toggle("hidden");
      if (!els.manualTaskForm.classList.contains("hidden")) {
        els.manualTitle.focus();
      }
    });

    els.cancelManualBtn.addEventListener("click", () => {
      els.manualTaskForm.reset();
      els.manualTaskForm.classList.add("hidden");
    });

    els.manualTaskForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      clearError();
      const title = els.manualTitle.value.trim();
      if (!title) {
        showError("Task title is required.");
        return;
      }
      try {
        await apiFetch("/api/tasks", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title,
            owner: els.manualOwner.value.trim() || null,
            due_date: els.manualDue.value || null,
            priority: els.manualPriority.value,
            status: "To Do",
            meeting_title: els.meetingTitle.value.trim() || null,
          }),
        });
        els.manualTaskForm.reset();
        els.manualTaskForm.classList.add("hidden");
        await refreshBoard();
      } catch (err) {
        showError(err.message);
      }
    });

    els.copySummaryBtn.addEventListener("click", async () => {
      clearError();
      if (!state.latestMarkdown) return;
      try {
        await navigator.clipboard.writeText(state.latestMarkdown);
        const orig = els.copySummaryBtn.textContent;
        els.copySummaryBtn.textContent = "Copied!";
        setTimeout(() => {
          els.copySummaryBtn.textContent = orig;
        }, 1600);
      } catch {
        showError("Clipboard copy failed. You can copy directly from the summary box.");
      }
    });

    els.downloadSummaryBtn.addEventListener("click", () => {
      const blob = new Blob([state.latestMarkdown], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "actionboard-summary.md";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    });
  }

  async function init() {
    bindEvents();
    setupColumnDropzones();
    await loadHealth();
    await loadSamples();
    try {
      await refreshBoard();
    } catch (err) {
      showError(err.message);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
