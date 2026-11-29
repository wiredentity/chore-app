const weeklyList = document.querySelector("#weekly-chores");
const monthlyList = document.querySelector("#monthly-chores");
const monthlySection = document.querySelector("#monthly-section");
const statusMessage = document.querySelector("#dashboard-status");
const createForm = document.querySelector("#create-chore-form");
const frequencySelect = document.querySelector("#chore-frequency");
const assigneeSelect = document.querySelector("#chore-assignee");
const activityMessage = document.querySelector("#activity-message");
const activityMessageCopy = document.querySelector("#activity-message-copy");
const progressCount = document.querySelector("#weekly-progress-count");
const progressBar = document.querySelector("#weekly-progress-bar");
const progressTrack = document.querySelector(".progress-track");
const weekCaption = document.querySelector("#week-caption");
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

function updateCalendarHeading() {
  const today = new Date();
  document.querySelector("#month-label").textContent = today.toLocaleDateString(undefined, {
    month: "long",
    year: "numeric",
  });

  const monday = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const daysSinceMonday = (monday.getDay() + 6) % 7;
  monday.setDate(monday.getDate() - daysSinceMonday);
  const sunday = new Date(monday);
  sunday.setDate(monday.getDate() + 6);
  const range = new Intl.DateTimeFormat(undefined, { month: "long", day: "numeric" });
  const startMonth = monday.getMonth();
  const endText = sunday.toLocaleDateString(undefined, {
    ...(sunday.getMonth() === startMonth ? {} : { month: "long" }),
    day: "numeric",
  });
  weekCaption.textContent = `${range.format(monday)}–${endText} · Weekly chores`;

  const daysUntilMonday = (8 - today.getDay()) % 7 || 7;
  const nextMonday = new Date(today.getFullYear(), today.getMonth(), today.getDate() + daysUntilMonday);
  document.querySelector("#rotation-note").textContent = `⟳  Next assignment rotation: Monday, ${nextMonday.toLocaleDateString(undefined, { month: "long", day: "numeric" })}`;
}

function makeChoreIcon(name) {
  const text = name.toLowerCase();
  let iconPath = "M12 3 14 9l6 3-6 2-2 7-2-7-6-2 6-3z";
  if (/kitchen|dish|oven|fridge/.test(text)) {
    iconPath = "M7 3v7m0-7c-2 0-2 4 0 4m0-4c2 0 2 4 0 4m0 0v14m9-18v18m0-18c-3 2-3 6 0 8";
  } else if (/bath|toilet|shower/.test(text)) {
    iconPath = "M3 12h18v3a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5zm3 0V6a3 3 0 0 1 6 0v1m-7 13-1 2m11-2 1 2";
  } else if (/trash|recycl|garbage/.test(text)) {
    iconPath = "M4 7h16M6 7l1 14h10l1-14M9 7V4h6v3m-5 4v6m4-6v6";
  } else if (/vacuum|sweep|mop|floor/.test(text)) {
    iconPath = "m5 20 5-5m-5 5 5-1-4-4-1 5zm5-5 8-9m-2-2 4 4m-7 1 3 3";
  }

  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", iconPath);
  svg.append(path);
  return svg;
}

function addOwnerActions(item, chore) {
  const actions = makeElement("div", "", "owner-actions");
  const editButton = makeElement("button", "Rename");
  editButton.className = "text-button";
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
  actions.append(editButton);

  if (chore.frequency === "weekly") {
    const select = document.createElement("select");
    select.className = "owner-assignee";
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
    actions.append(select);
  }

  const deleteButton = makeElement("button", "Delete");
  deleteButton.className = "text-button delete-button";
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
  actions.append(deleteButton);
  item.append(actions);
}

async function setChoreCompletion(chore, completed, control) {
  control.disabled = true;
  try {
    await requestJson(`/api/chores/${chore.id}/complete`, {
      method: "PATCH",
      body: JSON.stringify({ completed, period_start: chore.period_start }),
    });
    await loadChores("Completion updated.");
    await loadActivity();
  } catch (error) {
    control.disabled = false;
    setStatus(error.message, true);
  }
}

function addWeeklyCompletion(item, chore) {
  if (chore.assigned_to !== currentUserId) {
    item.append(makeElement("span", chore.completed ? "✓" : "Pending", chore.completed ? "done-mark" : "pending-mark"));
    return;
  }

  const button = makeElement("button", chore.completed ? "✓" : "Complete");
  button.className = chore.completed ? "completion-check is-complete" : "complete-button";
  button.type = "button";
  button.setAttribute("aria-label", chore.completed ? `Mark ${chore.name} incomplete` : `Complete ${chore.name}`);
  button.addEventListener("click", () => setChoreCompletion(chore, !chore.completed, button));
  item.append(button);
}

function addMonthlyMembers(item, chore) {
  const memberList = makeElement("div", "", "member-pills");
  members.forEach((member) => {
    const isComplete = chore.completed_by.includes(member.id);
    const isCurrentUser = member.id === currentUserId;
    const pill = document.createElement(isCurrentUser ? "button" : "span");
    pill.className = `member-pill ${isComplete ? "is-complete" : ""}`;
    pill.textContent = `${isComplete ? "✓" : "●"} ${member.username}${isCurrentUser ? " · You" : ""}`;
    if (isCurrentUser) {
      pill.type = "button";
      pill.setAttribute("aria-label", isComplete ? "Mark your monthly chore incomplete" : "Mark your monthly chore complete");
      pill.addEventListener("click", () => setChoreCompletion(chore, !isComplete, pill));
    }
    memberList.append(pill);
  });
  item.append(memberList);
}

function makeChoreCard(chore, frequency) {
  const item = makeElement("li", "", `chore-card ${frequency}-chore-card`);
  const icon = makeElement("span", "", "chore-icon");
  icon.append(makeChoreIcon(chore.name));
  const copy = makeElement("div", "", "chore-copy");
  const name = makeElement("span", chore.name, "chore-name");
  if (chore.is_complete) name.classList.add("is-complete");
  copy.append(name);

  if (frequency === "weekly") {
    const assignee = chore.assigned_to === currentUserId ? "You" : chore.assignee_name;
    copy.append(makeElement("span", `Assigned to ${assignee}`, "chore-assignee"));
  } else {
    copy.append(makeElement("span", `Everyone participates · Completed by ${chore.completed_by.length} of ${members.length}`, "chore-assignee"));
  }

  item.append(icon, copy);
  if (frequency === "weekly") addWeeklyCompletion(item, chore);
  else addMonthlyMembers(item, chore);
  if (currentUserIsOwner) addOwnerActions(item, chore);
  return item;
}

function renderChores(chores) {
  const weekly = chores.filter((chore) => chore.frequency === "weekly");
  const monthly = chores.filter((chore) => chore.frequency === "monthly");
  const completedCount = weekly.filter((chore) => chore.completed).length;
  const percent = weekly.length ? Math.round((completedCount / weekly.length) * 100) : 0;

  weeklyList.textContent = "";
  monthlyList.textContent = "";
  progressCount.textContent = `${completedCount} of ${weekly.length} complete`;
  progressBar.style.width = `${percent}%`;
  progressTrack.setAttribute("aria-valuenow", String(percent));

  if (!weekly.length) weeklyList.append(makeElement("li", "No weekly chores yet.", "empty-state"));
  weekly.forEach((chore) => weeklyList.append(makeChoreCard(chore, "weekly")));

  monthlySection.hidden = monthly.length === 0;
  monthly.forEach((chore) => monthlyList.append(makeChoreCard(chore, "monthly")));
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
    setActivityMessage("Recent activity is temporarily unavailable.");
    return;
  }
  if (!latestActivity) {
    setActivityMessage("No recent completions yet—complete a chore to start the feed!");
    return;
  }
  const event = latestActivity;
  const occurredAt = new Date(event.timestamp);
  if (Number.isNaN(occurredAt.getTime())) {
    setActivityMessage(`${event.username} completed ${event.chore_name}!`);
    return;
  }
  const time = occurredAt.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  setActivityMessage(`${event.username} completed ${event.chore_name}! · ${time}`);
}

function setActivityMessage(message) {
  activityMessage.textContent = message;
  activityMessageCopy.textContent = message;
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
updateCalendarHeading();
window.setInterval(loadActivity, 30000);
