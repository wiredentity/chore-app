const choresList = document.querySelector("#chores-list");
const statusMessage = document.querySelector("#dashboard-status");
const createForm = document.querySelector("#create-chore-form");
const frequencySelect = document.querySelector("#chore-frequency");
const assigneeSelect = document.querySelector("#chore-assignee");
const activityMessage = document.querySelector("#activity-message");
const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

let members = [];
let currentUserId = "";
let currentUserIsOwner = false;
let latestActivity = null;
let activityUnavailable = false;

async function requestJson(url, options = {}) {
  const headers = { "X-CSRFToken": csrfToken, ...(options.headers || {}) };
  if (options.body) headers["Content-Type"] = "application/json";
  const response = await fetch(url, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The request failed.");
  return result;
}

function setStatus(message, isError = false) {
  statusMessage.textContent = message;
  statusMessage.classList.toggle("error", isError);
}

function makeElement(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

function addOwnerActions(item, chore) {
  const editButton = makeElement("button", "Rename");
  editButton.type = "button";
  editButton.addEventListener("click", async () => {
    const name = window.prompt("Chore name", chore.name);
    if (name === null) return;
    try {
      await requestJson(`/api/chores/${chore.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name }),
      });
      await loadChores("Chore updated.");
    } catch (error) {
      setStatus(error.message, true);
    }
  });
  item.append(editButton);

  if (chore.frequency === "weekly") {
    const select = document.createElement("select");
    select.setAttribute("aria-label", `Assignee for ${chore.name}`);
    members.forEach((member) => {
      const option = document.createElement("option");
      option.value = member.id;
      option.textContent = member.username;
      option.selected = member.id === chore.assigned_to;
      select.append(option);
    });
    select.addEventListener("change", async () => {
      try {
        await requestJson(`/api/chores/${chore.id}`, {
          method: "PATCH",
          body: JSON.stringify({ assigned_to: select.value }),
        });
        await loadChores("Assignment updated.");
      } catch (error) {
        setStatus(error.message, true);
        await loadChores();
      }
    });
    item.append(select);
  }

  const deleteButton = makeElement("button", "Delete");
  deleteButton.type = "button";
  deleteButton.addEventListener("click", async () => {
    if (!window.confirm(`Delete ${chore.name}?`)) return;
    try {
      await requestJson(`/api/chores/${chore.id}`, { method: "DELETE" });
      await loadChores("Chore deleted.");
    } catch (error) {
      setStatus(error.message, true);
    }
  });
  item.append(deleteButton);
}

function addCompletionControl(item, chore) {
  const label = document.createElement("label");
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.checked = chore.frequency === "weekly"
    ? chore.completed
    : chore.completed_by.includes(currentUserId);
  checkbox.disabled = chore.frequency === "weekly" && chore.assigned_to !== currentUserId;
  checkbox.addEventListener("change", async () => {
    checkbox.disabled = true;
    try {
      await requestJson(`/api/chores/${chore.id}/complete`, {
        method: "PATCH",
        body: JSON.stringify({
          completed: checkbox.checked,
          period_start: chore.period_start,
        }),
      });
      await loadChores("Completion updated.");
      await loadActivity();
    } catch (error) {
      checkbox.checked = !checkbox.checked;
      checkbox.disabled = false;
      setStatus(error.message, true);
    }
  });
  label.append(checkbox, document.createTextNode(" Mark complete"));
  item.append(label);
}

function renderChores(chores) {
  choresList.textContent = "";
  if (chores.length === 0) {
    choresList.append(makeElement("li", "No chores yet."));
    return;
  }

  chores.forEach((chore) => {
    const item = document.createElement("li");
    item.className = "chore-item";
    item.append(makeElement("h4", chore.name));
    item.append(makeElement("p", chore.frequency === "weekly"
      ? `Weekly · assigned to ${chore.assignee_name}`
      : `Monthly shared · completed by ${chore.completed_by.length} of ${members.length}`));
    addCompletionControl(item, chore);
    if (currentUserIsOwner) addOwnerActions(item, chore);
    choresList.append(item);
  });
}

async function loadChores(successMessage = "") {
  setStatus("Loading chores...");
  try {
    const data = await requestJson("/api/chores", { method: "GET" });
    members = data.members;
    currentUserId = data.current_user_id;
    currentUserIsOwner = data.is_owner;
    if (assigneeSelect) {
      const selected = assigneeSelect.value;
      assigneeSelect.textContent = "";
      members.forEach((member) => {
        const option = document.createElement("option");
        option.value = member.id;
        option.textContent = member.username;
        assigneeSelect.append(option);
      });
      if (members.some((member) => member.id === selected)) assigneeSelect.value = selected;
    }
    renderChores(data.chores);
    setStatus(successMessage || "Chores are up to date.");
  } catch (error) {
    setStatus(error.message, true);
  }
}

async function loadActivity() {
  if (!activityMessage) return;
  try {
    const data = await requestJson("/api/activity", { method: "GET" });
    latestActivity = data.activity[0] || null;
    activityUnavailable = false;
    showActivity();
  } catch (error) {
    latestActivity = null;
    activityUnavailable = true;
    showActivity();
  }
}

function showActivity() {
  if (activityUnavailable) {
    activityMessage.textContent = "Recent activity is temporarily unavailable.";
    return;
  }
  if (!latestActivity) {
    activityMessage.textContent = "No recent completions yet—complete a chore to start the feed!";
    return;
  }
  const event = latestActivity;
  const occurredAt = new Date(event.timestamp);
  const timeText = Number.isNaN(occurredAt.getTime())
    ? ""
    : ` · ${occurredAt.toLocaleString()}`;
  activityMessage.textContent = `${event.username} completed ${event.chore_name}${timeText}`;
}

if (createForm) {
  frequencySelect.addEventListener("change", () => {
    const weekly = frequencySelect.value === "weekly";
    assigneeSelect.disabled = !weekly;
    assigneeSelect.required = weekly;
  });

  createForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = {
      name: document.querySelector("#chore-name").value,
      frequency: frequencySelect.value,
    };
    if (body.frequency === "weekly") body.assigned_to = assigneeSelect.value;
    try {
      await requestJson("/api/chores", {
        method: "POST",
        body: JSON.stringify(body),
      });
      createForm.reset();
      frequencySelect.dispatchEvent(new Event("change"));
      await loadChores("Chore created.");
    } catch (error) {
      setStatus(error.message, true);
    }
  });
}

loadChores();
loadActivity();
window.setInterval(loadActivity, 30000);
