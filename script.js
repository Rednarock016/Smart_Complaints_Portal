const messageDiv = document.getElementById("messages");
const msgInput = document.getElementById("msg-input");
const sendBtn = document.getElementById("send-btn");
const ticketBtn = document.getElementById("ticket-btn");
const nameInput = document.getElementById("name-input");

const chatView = document.getElementById("chat-view");
const dashView = document.getElementById("dash-view");
const tabChat = document.getElementById("tab-chat");
const tabDash = document.getElementById("tab-dash");

const statTotal = document.getElementById("stat-total");
const statOpen = document.getElementById("stat-open");
const statUrgent = document.getElementById("stat-urgent");
const statHigh = document.getElementById("stat-high");
const statMedium = document.getElementById("stat-medium");
const statLow = document.getElementById("stat-low");

const filterSeverity = document.getElementById("filter-severity");
const filterStatus = document.getElementById("filter-status");
const refreshBtn = document.getElementById("refresh-btn");
const ticketList = document.getElementById("ticket-list");

let history = [];

function showView(view) {
    const isChat = view === "chat";
    chatView.hidden = !isChat;
    dashView.hidden = isChat;
    tabChat.classList.toggle("active", isChat);
    tabDash.classList.toggle("active", !isChat);
    window.location.hash = isChat ? "chat" : "dash";
    if (!isChat) {
        loadDashboard();
    }
}

tabChat.onclick = () => showView("chat");
tabDash.onclick = () => showView("dash");

function addMessage(text, type) {
    const div = document.createElement("div");
    div.className = "msg " + type;
    div.textContent = text;
    messageDiv.appendChild(div);
    messageDiv.scrollTop = messageDiv.scrollHeight;
}

async function sendMessage() {
    const text = msgInput.value.trim();
    if (!text) return;

    addMessage(text, "user");
    history.push({ role: "user", content: text });
    msgInput.value = "";
    sendBtn.disabled = true;

    try {
        const res = await fetch("/api/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ messages: history }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Chatbot error");

        addMessage(data.reply, "bot");
        history.push({ role: "assistant", content: data.reply });
    } catch (err) {
        addMessage(err.message || "Could not reach the chatbot. Check your GROQ_API_KEY.", "error");
    } finally {
        sendBtn.disabled = false;
        msgInput.focus();
    }
}

sendBtn.onclick = sendMessage;
msgInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
        e.preventDefault();
        sendMessage();
    }
});

ticketBtn.onclick = async () => {
    let complaint = history
        .filter((m) => m.role === "user")
        .map((m) => m.content)
        .join("\n");

    const draft = msgInput.value.trim();
    if (!complaint && draft) {
        complaint = draft;
        addMessage(draft, "user");
        msgInput.value = "";
    }

    if (!complaint) {
        addMessage("Tell the assistant about your problem first, then raise a ticket.", "note");
        return;
    }

    ticketBtn.disabled = true;
    try {
        const res = await fetch("/api/tickets", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                name: nameInput.value.trim(),
                complaint,
            }),
        });
        const ticket = await res.json();
        if (!res.ok) throw new Error(ticket.detail || "Failed to create ticket");

        addMessage(
            `Ticket #${ticket.id} raised — Category: ${ticket.category}, Severity: ${ticket.severity}.`,
            "note"
        );
        history = [];
    } catch (err) {
        addMessage(err.message || "Could not create ticket.", "error");
    } finally {
        ticketBtn.disabled = false;
    }
};

async function updateTicketStatus(ticketId, status, selectEl) {
    selectEl.disabled = true;
    try {
        const res = await fetch(`/api/tickets/${ticketId}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Failed to update ticket");
        await loadDashboard();
    } catch (err) {
        alert(err.message || "Could not update ticket status.");
        selectEl.disabled = false;
    }
}

function renderTickets(tickets) {
    ticketList.innerHTML = "";
    if (!tickets.length) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = "No complaints match the current filter.";
        ticketList.appendChild(empty);
        return;
    }

    tickets.forEach((t) => {
        const card = document.createElement("article");
        card.className = `card ${t.severity}`;

        const top = document.createElement("div");
        top.className = "card-top";

        const badges = document.createElement("div");
        badges.className = "badges";

        const idBadge = document.createElement("span");
        idBadge.className = "badge";
        idBadge.textContent = `#${t.id}`;

        const catBadge = document.createElement("span");
        catBadge.className = "badge";
        catBadge.textContent = t.category;

        const sevBadge = document.createElement("span");
        sevBadge.className = `badge sev-${t.severity}`;
        sevBadge.textContent = t.severity;

        badges.append(idBadge, catBadge, sevBadge);

        const statusSelect = document.createElement("select");
        statusSelect.setAttribute("aria-label", `Status for ticket #${t.id}`);
        [
            ["open", "Open"],
            ["in_progress", "In Progress"],
            ["resolved", "Resolved"],
        ].forEach(([value, label]) => {
            const opt = document.createElement("option");
            opt.value = value;
            opt.textContent = label;
            if (t.status === value) opt.selected = true;
            statusSelect.appendChild(opt);
        });
        statusSelect.onchange = () => updateTicketStatus(t.id, statusSelect.value, statusSelect);

        top.append(badges, statusSelect);

        const summary = document.createElement("p");
        summary.className = "card-summary";
        summary.textContent = t.summary;

        const complaint = document.createElement("p");
        complaint.className = "card-complaint";
        complaint.textContent = t.complaint;

        const meta = document.createElement("div");
        meta.className = "card-meta";
        const who = document.createElement("span");
        who.textContent = `Submitted by ${t.name || "Anonymous"}`;
        const when = document.createElement("span");
        when.textContent = t.created_at || "";
        meta.append(who, when);

        card.append(top, summary, complaint, meta);
        ticketList.appendChild(card);
    });
}

async function loadDashboard() {
    const params = new URLSearchParams();
    if (filterSeverity.value) params.set("severity", filterSeverity.value);
    if (filterStatus.value) params.set("status", filterStatus.value);
    const qs = params.toString() ? `?${params.toString()}` : "";

    try {
        const [statsRes, ticketsRes] = await Promise.all([
            fetch("/api/stats"),
            fetch(`/api/tickets${qs}`),
        ]);
        if (!statsRes.ok || !ticketsRes.ok) {
            throw new Error("Failed to load dashboard data");
        }
        const [stats, tickets] = await Promise.all([
            statsRes.json(),
            ticketsRes.json(),
        ]);

        statTotal.textContent = stats.total;
        statOpen.textContent = stats.open;
        statUrgent.textContent = stats.urgent;
        statHigh.textContent = stats.high;
        statMedium.textContent = stats.medium;
        statLow.textContent = stats.low;

        renderTickets(tickets);
    } catch (err) {
        ticketList.innerHTML = "";
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = err.message || "Could not load dashboard.";
        ticketList.appendChild(empty);
    }
}

filterSeverity.onchange = loadDashboard;
filterStatus.onchange = loadDashboard;
refreshBtn.onclick = loadDashboard;

if (window.location.hash === "#dash") {
    showView("dash");
}
