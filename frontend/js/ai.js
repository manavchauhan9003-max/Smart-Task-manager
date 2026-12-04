// TaskFlow AI — all frontend AI features live in this file.
// Depends on: api.js (authFetch, unwrapResponse), toast.js (showToast),
// modal.js (closeAllModals), dashboard.js (allTasks, loadTasks, escapeTaskHtml).

// ---------------------------------------------------------------------------
// Phase 1: AI status (is AI configured on the server?)
// ---------------------------------------------------------------------------
let aiStatus = { enabled: null, model: null }; // null = not checked yet

async function loadAIStatus() {
    try {
        const response = await fetch(API_BASE_URL + "/ai/status");
        const { data } = await unwrapResponse(response);
        aiStatus = data || { enabled: false, model: null };
    } catch (err) {
        console.warn("Could not load AI status:", err);
        aiStatus = { enabled: false, model: null };
    }
    renderAIStatusBanner();
    return aiStatus;
}

function renderAIStatusBanner() {
    const banner = document.getElementById("ai-status-banner");
    if (!banner) return;
    if (aiStatus.enabled) {
        banner.className = "ai-status-banner ok";
        banner.innerHTML = `<span class="ai-status-dot"></span> AI is connected${aiStatus.model ? ` · <code>${escapeTaskHtml(aiStatus.model)}</code>` : ""}`;
    } else {
        banner.className = "ai-status-banner off";
        banner.innerHTML = `<span class="ai-status-dot"></span> AI is not configured on the server. Add <code>OPENAI_API_KEY</code> to your environment variables and restart/redeploy.`;
    }
}

// Returns true if AI can be used; otherwise shows a helpful toast.
async function ensureAIEnabled() {
    if (aiStatus.enabled === null) await loadAIStatus();
    if (!aiStatus.enabled) {
        showToast("AI is not configured. Set OPENAI_API_KEY on the server.", "error");
        return false;
    }
    return true;
}

// POST helper for AI endpoints with a client-side timeout.
async function aiPost(path, body) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 120000);
    try {
        const response = await authFetch(path, {
            method: "POST",
            body: body ? JSON.stringify(body) : undefined,
            signal: controller.signal,
        });
        return await unwrapResponse(response);
    } catch (err) {
        if (err.name === "AbortError") throw new Error("AI request timed out. Please try again.");
        throw err;
    } finally {
        clearTimeout(timer);
    }
}

// ---------------------------------------------------------------------------
// Phase 2: Task breakdown (✨ button on every task card)
// ---------------------------------------------------------------------------
let currentAIBreakdown = null;        // the parent task
let currentAIBreakdownResult = null;  // { subtasks: [...] } from the API
let selectedAISubtasks = new Set();

async function generateTaskBreakdown(taskId) {
    const task = allTasks.find(t => t.id === taskId);
    if (!task) {
        showToast("Task not found", "error");
        return;
    }
    if (!(await ensureAIEnabled())) return;

    currentAIBreakdown = task;
    currentAIBreakdownResult = null;
    selectedAISubtasks.clear();

    const titleEl = document.getElementById("ai-breakdown-title");
    if (titleEl) titleEl.textContent = `Break down: ${task.title}`;

    openAIBreakdownModal();
    setAIBreakdownLoading(true);

    try {
        const { data } = await aiPost(`/ai/tasks/${taskId}/breakdown`);
        if (!data || !Array.isArray(data.subtasks)) {
            throw new Error("Invalid AI response");
        }
        // Ignore the result if the user closed the modal / opened another task meanwhile.
        if (!currentAIBreakdown || currentAIBreakdown.id !== taskId) return;

        currentAIBreakdownResult = data;
        renderAIBreakdown(data);
    } catch (err) {
        console.error("AI breakdown error:", err);
        closeAIBreakdownModal();
        showToast(err.message || "Unable to generate AI breakdown", "error");
    }
}

function openAIBreakdownModal() {
    closeAllModals();
    const modal = document.getElementById("ai-breakdown-modal");
    if (modal) {
        modal.classList.add("show");
        modal.setAttribute("aria-hidden", "false");
    }
}

function closeAIBreakdownModal() {
    const modal = document.getElementById("ai-breakdown-modal");
    if (modal) {
        modal.classList.remove("show");
        modal.setAttribute("aria-hidden", "true");
    }
    currentAIBreakdown = null;
    currentAIBreakdownResult = null;
    selectedAISubtasks.clear();
}

function setAIBreakdownLoading(isLoading) {
    const loading = document.getElementById("ai-breakdown-loading");
    const content = document.getElementById("ai-breakdown-content");
    const footer = document.getElementById("ai-breakdown-footer");
    if (loading) loading.style.display = isLoading ? "flex" : "none";
    if (content) content.style.display = isLoading ? "none" : "flex";
    if (footer) footer.style.display = isLoading ? "none" : "block";
}

function renderAIBreakdown(data) {
    const container = document.getElementById("ai-breakdown-content");
    if (!container) return;
    container.innerHTML = "";

    if (!data.subtasks || data.subtasks.length === 0) {
        container.innerHTML = `<div class="ai-empty-state"><p>No actionable subtasks were generated.</p></div>`;
        setAIBreakdownLoading(false);
        updateAISelectionCount();
        return;
    }

    data.subtasks.forEach((subtask, index) => {
        const item = document.createElement("label");
        item.className = "ai-subtask-item";
        item.innerHTML = `
            <input type="checkbox" class="ai-subtask-checkbox" data-index="${index}" checked>
            <span class="ai-subtask-title">${escapeTaskHtml(subtask)}</span>
        `;
        selectedAISubtasks.add(index); // pre-select everything; user can untick
        item.querySelector("input").addEventListener("change", function () {
            if (this.checked) selectedAISubtasks.add(index);
            else selectedAISubtasks.delete(index);
            updateAISelectionCount();
        });
        container.appendChild(item);
    });

    setAIBreakdownLoading(false);
    updateAISelectionCount();
}

function updateAISelectionCount() {
    const count = selectedAISubtasks.size;
    const countEl = document.getElementById("ai-selected-count");
    const addBtn = document.getElementById("add-ai-tasks-btn");
    if (countEl) countEl.textContent = `${count} ${count === 1 ? "subtask" : "subtasks"} selected`;
    if (addBtn) addBtn.disabled = count === 0;
}

function selectAllAISubtasks() {
    document.querySelectorAll(".ai-subtask-checkbox").forEach(cb => {
        cb.checked = true;
        selectedAISubtasks.add(Number(cb.dataset.index));
    });
    updateAISelectionCount();
}

function clearAllAISubtasks() {
    document.querySelectorAll(".ai-subtask-checkbox").forEach(cb => (cb.checked = false));
    selectedAISubtasks.clear();
    updateAISelectionCount();
}

async function addSelectedAITasks() {
    if (!currentAIBreakdown || !currentAIBreakdownResult) {
        showToast("No breakdown to add", "error");
        return;
    }
    if (selectedAISubtasks.size === 0) {
        showToast("Select at least one subtask", "error");
        return;
    }

    const addBtn = document.getElementById("add-ai-tasks-btn");
    const parent = currentAIBreakdown;
    const selected = Array.from(selectedAISubtasks)
        .sort((a, b) => a - b)
        .map(i => currentAIBreakdownResult.subtasks[i])
        .filter(Boolean);

    try {
        if (addBtn) {
            addBtn.disabled = true;
            addBtn.textContent = "Adding...";
        }
        // Sequential so tasks are created in the suggested order.
        for (const subtask of selected) {
            await createTask({
                title: subtask,
                description: `Subtask of "${parent.title}" (AI-generated)`,
                priority: parent.priority || "medium",
            });
        }
        closeAIBreakdownModal();
        showToast(`${selected.length} ${selected.length === 1 ? "task" : "tasks"} added`, "success");
        await loadTasks();
    } catch (err) {
        console.error("Failed to add AI tasks:", err);
        showToast(err.message || "Failed to add AI tasks", "error");
        await loadTasks();
    } finally {
        if (addBtn) {
            addBtn.disabled = selectedAISubtasks.size === 0;
            addBtn.textContent = "Add Selected to Tasks";
        }
    }
}

async function createTask({ title, description, priority }) {
    const response = await authFetch("/tasks", {
        method: "POST",
        body: JSON.stringify({
            title: String(title).slice(0, 255),
            description: description ? String(description).slice(0, 2000) : null,
            priority: ["low", "medium", "high"].includes(priority) ? priority : "medium",
        }),
    });
    return await unwrapResponse(response);
}

// ---------------------------------------------------------------------------
// Phase 3: Plan my day
// ---------------------------------------------------------------------------
let aiPlanRunning = false;

async function runDailyPlan() {
    if (aiPlanRunning) return;
    if (!(await ensureAIEnabled())) return;

    const btn = document.getElementById("ai-plan-btn");
    const box = document.getElementById("ai-plan-result");
    aiPlanRunning = true;
    if (btn) { btn.disabled = true; btn.textContent = "Planning..."; }
    if (box) {
        box.style.display = "block";
        box.innerHTML = `<div class="ai-inline-loading"><div class="ai-spinner"></div><span>Looking at your tasks…</span></div>`;
    }

    try {
        const { data } = await aiPost("/ai/plan");
        renderDailyPlan(data);
    } catch (err) {
        console.error("AI plan error:", err);
        if (box) box.innerHTML = `<div class="ai-empty-state"><p>${escapeTaskHtml(err.message || "Could not generate a plan")}</p></div>`;
        showToast(err.message || "Could not generate a plan", "error");
    } finally {
        aiPlanRunning = false;
        if (btn) { btn.disabled = false; btn.textContent = "Regenerate plan"; }
    }
}

function renderDailyPlan(plan) {
    const box = document.getElementById("ai-plan-result");
    if (!box || !plan) return;

    const items = (plan.focus || []).map((item, i) => `
        <li class="ai-plan-item">
            <span class="ai-plan-num">${i + 1}</span>
            <div class="ai-plan-body">
                <div class="ai-plan-title">${escapeTaskHtml(item.title)}</div>
                <div class="ai-plan-reason">${escapeTaskHtml(item.reason)}</div>
            </div>
            <button class="action-btn" title="Break down with AI" onclick="generateTaskBreakdown(${Number(item.task_id)})">✨</button>
        </li>`).join("");

    const tips = (plan.tips || []).length
        ? `<div class="ai-plan-tips"><strong>Tips</strong><ul>${plan.tips.map(t => `<li>${escapeTaskHtml(t)}</li>`).join("")}</ul></div>`
        : "";

    box.innerHTML = `
        <p class="ai-plan-summary">${escapeTaskHtml(plan.summary || "")}</p>
        ${items ? `<ol class="ai-plan-list">${items}</ol>` : ""}
        ${tips}
    `;
    box.style.display = "block";
}

// ---------------------------------------------------------------------------
// Phase 4: Quick add from natural language
// ---------------------------------------------------------------------------
function openAIQuickAdd() {
    switchView("ai");
    const input = document.getElementById("ai-quick-add-input");
    if (input) setTimeout(() => input.focus(), 50);
}

async function runAIQuickAdd(e) {
    if (e) e.preventDefault();
    const input = document.getElementById("ai-quick-add-input");
    const btn = document.getElementById("ai-quick-add-btn");
    const text = (input?.value || "").trim();
    if (!text) {
        showToast("Describe the task first", "error");
        input?.focus();
        return;
    }
    if (!(await ensureAIEnabled())) return;

    try {
        if (btn) { btn.disabled = true; btn.textContent = "Thinking..."; }
        const { data } = await aiPost("/ai/tasks/parse", { text });

        // Let the user review/edit before saving — reuse the normal create modal.
        openCreateTaskModal();
        document.getElementById("task-title-input").value = data.title || "";
        document.getElementById("task-desc-input").value = data.description || "";
        document.getElementById("task-priority-select").value = data.priority || "medium";
        document.getElementById("modal-task-title-text").textContent = "New Task (AI draft)";
        if (input) input.value = "";
    } catch (err) {
        console.error("AI quick add error:", err);
        showToast(err.message || "Could not understand that task", "error");
    } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Create with AI"; }
    }
}

document.getElementById("ai-quick-add-form")?.addEventListener("submit", runAIQuickAdd);
document.getElementById("ai-quick-add-input")?.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) runAIQuickAdd(e);
});

// ---------------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------------
loadAIStatus();
