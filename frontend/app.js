// helpers shared by every page

const STATUS_LABELS = {
  on_time: "On time",
  late: "Late",
  missing: "Missing",
  open: "Not due yet",
  not_member: "Before joining",
};

const FLAG_LABELS = {
  missing: "Missing a week",
  late: "Late submission",
  gpa_below: "GPA below",
  class_below: "Any class below (%)",
  gpa_drop: "GPA dropped by at least",
  class_drop: "A class dropped by at least (%)",
  missed_in_row: "Missed weeks in a row",
};

// outline icons for the sidebar, drawn on a 24x24 grid (feather icons, mit license)
const ICONS = {
  submit: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
  classes: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
  history: '<path d="M3 3v18h18"/><path d="M7 14l4-4 4 4 5-5"/>',
  members: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>',
};

// pages lists every page that should light up that link
const NAV = {
  member: [
    { href: "submit.html", text: "Submit", icon: "submit", pages: ["submit.html"] },
    { href: "classes.html", text: "My classes", icon: "classes", pages: ["classes.html"] },
    { href: "history.html", text: "History", icon: "history", pages: ["history.html"] },
  ],
  chair: [
    { href: "chair.html", text: "Members", icon: "members", pages: ["chair.html", "member.html"] },
    { href: "settings.html", text: "Settings", icon: "settings", pages: ["settings.html"] },
  ],
};

const ROLE_LABELS = {
  member: "Member",
  chair: "Scholarship chair",
};

function homeFor(user) {
  if (user.role === "chair") {
    return "chair.html";
  }
  return "submit.html";
}

// send them away if they are not logged in as the right role
function requireRole(role) {
  const user = currentUser();
  if (!user) {
    window.location.href = "index.html";
    return null;
  }
  if (user.role !== role) {
    window.location.href = homeFor(user);
    return null;
  }
  renderHeader(user);
  return user;
}

// builds an svg icon from the ICONS table, the markup is our own so innerHTML is safe here
function icon(name) {
  const span = el("span", { class: "icon", "aria-hidden": "true" });
  span.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + ICONS[name] + "</svg>";
  return span;
}

// first letters of the first and last name
function initials(name) {
  const parts = name.trim().split(/\s+/);
  let text = parts[0].charAt(0);
  if (parts.length > 1) {
    text += parts[parts.length - 1].charAt(0);
  }
  return text.toUpperCase();
}

// the sidebar on desktop, a top bar on phones
function renderHeader(user) {
  document.body.classList.add("app");
  const header = document.getElementById("header");
  header.className = "sidebar";
  header.innerHTML = "";

  const brand = el("a", { class: "brand", href: homeFor(user) });
  brand.appendChild(el("span", { class: "brand-mark" }, "GS"));
  brand.appendChild(el("span", { class: "brand-name" }, "Greek Scholar"));
  header.appendChild(brand);

  const nav = el("nav", { class: "side-nav" });
  const page = window.location.pathname.split("/").pop();
  NAV[user.role].forEach((link) => {
    const a = el("a", { href: link.href, class: "nav-link", title: link.text });
    a.appendChild(icon(link.icon));
    a.appendChild(el("span", {}, link.text));
    if (link.pages.includes(page)) {
      a.classList.add("active");
      a.setAttribute("aria-current", "page");
    }
    nav.appendChild(a);
  });
  header.appendChild(nav);

  const who = el("div", { class: "side-user" });
  who.appendChild(el("span", { class: "avatar" }, initials(user.name)));
  const text = el("div", { class: "side-user-text" });
  text.appendChild(el("div", { class: "side-user-name" }, user.name));
  text.appendChild(el("div", { class: "side-user-role" }, ROLE_LABELS[user.role]));
  who.appendChild(text);
  const out = el("button", { class: "icon-btn", type: "button", title: "Log out", "aria-label": "Log out" });
  out.appendChild(icon("logout"));
  out.addEventListener("click", () => {
    logout();
    window.location.href = "index.html";
  });
  who.appendChild(out);
  header.appendChild(who);
}

// small dom builder
function el(tag, attrs, text) {
  const node = document.createElement(tag);
  if (attrs) {
    Object.keys(attrs).forEach((key) => node.setAttribute(key, attrs[key]));
  }
  if (text !== undefined && text !== null) {
    node.textContent = text;
  }
  return node;
}

function showMessage(id, text, kind) {
  const msg = document.getElementById(id);
  msg.textContent = text;
  msg.className = "message " + kind;
}

function statusBadge(status) {
  return el("span", { class: "badge status-" + status }, STATUS_LABELS[status] || status);
}

function flagBadge(flag) {
  const badge = el("span", { class: "badge flag" }, flag.label);
  // muted flags stay visible but gray, with the reason on hover
  if (flag.muted) {
    badge.classList.add("muted-flag");
    badge.textContent = flag.label + " (muted)";
    badge.title = "Muted: " + (flag.mute_reason || "");
  }
  return badge;
}

// only flags the chair hasn't muted
function activeFlags(flags) {
  return flags.filter((f) => !f.muted);
}

// shows an image in a popup next to a short list of text, frees the image when closed
function imageDialog(title, url, lines) {
  const dialog = el("dialog", { class: "dialog wide" });
  dialog.appendChild(el("h3", {}, title));

  const body = el("div", { class: "shot-view" });
  const img = el("img", { alt: title });
  img.src = url;
  body.appendChild(img);

  const side = el("div");
  side.appendChild(el("div", { class: "muted" }, "Grades they typed"));
  lines.forEach((line) => side.appendChild(el("div", {}, line)));
  const full = el("a", { href: url, target: "_blank", rel: "noopener" }, "Open full size");
  side.appendChild(el("p", {}, ""));
  side.lastChild.appendChild(full);
  body.appendChild(side);
  dialog.appendChild(body);

  const close = el("button", { type: "button", class: "secondary" }, "Close");
  close.addEventListener("click", () => dialog.close());
  const row = el("div", { class: "row" });
  row.appendChild(close);
  dialog.appendChild(row);

  dialog.addEventListener("close", () => {
    dialog.remove();
    URL.revokeObjectURL(url);
  });
  document.body.appendChild(dialog);
  dialog.showModal();
}

// a small form in a popup, resolves to the filled in values or null if cancelled
// fields: [{ name, label, type: "text" | "number" | "textarea" | "select", value, options, required, min, max, step }]
function formDialog(title, fields, confirmText, danger, help) {
  return new Promise((resolve) => {
    const dialog = el("dialog", { class: "dialog" });
    const form = el("form", { method: "dialog" });
    form.appendChild(el("h3", {}, title));
    if (help) {
      form.appendChild(el("p", { class: "muted" }, help));
    }

    fields.forEach((f) => {
      const label = el("label", {}, f.label);
      let input;
      if (f.type === "textarea") {
        input = el("textarea", { rows: "4" });
      } else if (f.type === "select") {
        input = el("select");
        f.options.forEach((o) => input.appendChild(el("option", { value: o.value }, o.text)));
      } else {
        input = el("input", { type: f.type || "text" });
        ["min", "max", "step"].forEach((key) => {
          if (f[key] !== undefined) {
            input.setAttribute(key, f[key]);
          }
        });
      }
      input.name = f.name;
      if (f.required) {
        input.required = true;
      }
      if (f.value !== undefined && f.value !== null) {
        input.value = f.value;
      }
      label.appendChild(input);
      form.appendChild(label);
    });

    const buttons = el("div", { class: "row" });
    const cancel = el("button", { type: "button", class: "secondary" }, "Cancel");
    const ok = el("button", { type: "submit" }, confirmText);
    if (danger) {
      ok.classList.add("danger");
    }
    buttons.appendChild(cancel);
    buttons.appendChild(ok);
    form.appendChild(buttons);
    dialog.appendChild(form);
    document.body.appendChild(dialog);

    let result = null;
    cancel.addEventListener("click", () => dialog.close());
    form.addEventListener("submit", () => {
      result = {};
      fields.forEach((f) => {
        result[f.name] = form.elements[f.name].value;
      });
    });
    dialog.addEventListener("close", () => {
      dialog.remove();
      resolve(result);
    });
    dialog.showModal();
  });
}

function formatDue(iso) {
  return new Date(iso).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function formatDate(iso) {
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function formatGpa(gpa) {
  if (gpa === null || gpa === undefined) {
    return "–";
  }
  return gpa.toFixed(2);
}

// arrow and size of a change, empty if there is nothing to compare
function changeCell(change, digits, suffix) {
  const span = el("span", { class: "change" });
  if (change === null || change === undefined) {
    span.textContent = "–";
    span.classList.add("muted");
    return span;
  }
  if (change > 0) {
    span.textContent = "▲ " + change.toFixed(digits) + suffix;
    span.classList.add("up");
  } else if (change < 0) {
    span.textContent = "▼ " + Math.abs(change).toFixed(digits) + suffix;
    span.classList.add("down");
  } else {
    span.textContent = "0" + suffix;
    span.classList.add("muted");
  }
  return span;
}

// same math as the backend so the submit page can preview
function letterFor(percent, scale) {
  for (const row of scale) {
    if (percent >= row.min_percent) {
      return row;
    }
  }
  return null;
}

function previewGpa(entries, scale) {
  let points = 0;
  let credits = 0;
  entries.forEach((e) => {
    const row = letterFor(e.percent, scale);
    if (row) {
      points += row.points * e.credits;
      credits += e.credits;
    }
  });
  if (credits === 0) {
    return null;
  }
  return points / credits;
}

function weekLabel(week) {
  let text = "Week " + week.number + " · due " + formatDue(week.due_at);
  if (week.status) {
    text += " · " + STATUS_LABELS[week.status];
  }
  return text;
}

// pledge classes for sign-up, newest first: next season, this season, then back about 4 years
// january to may is spring, june to december is fall
function pledgeClassOptions(today) {
  const fall = today.getMonth() >= 5 ? 1 : 0;
  const next = today.getFullYear() * 2 + fall + 1;
  const options = [];
  for (let i = next; i > next - 9; i--) {
    const year = Math.floor(i / 2);
    options.push((i % 2 === 1 ? "Fall " : "Spring ") + year);
  }
  return options;
}

// shared chart colors
const CHART_COLORS = ["#4f46e5", "#e11d48", "#059669", "#d97706", "#7c3aed", "#0891b2", "#64748b"];
