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
  roster: '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1" ry="1"/><line x1="9" y1="12" x2="15" y2="12"/><line x1="9" y1="16" x2="15" y2="16"/>',
  houses: '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
  back: '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/>',
  key: '<path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>',
};

// every sidebar link, pages lists every page that should light up that link
const LINKS = {
  submit: { href: "submit.html", text: "Submit", icon: "submit", pages: ["submit.html"] },
  classes: { href: "classes.html", text: "My classes", icon: "classes", pages: ["classes.html"] },
  history: { href: "history.html", text: "History", icon: "history", pages: ["history.html"] },
  members: { href: "chair.html", text: "Members", icon: "members", pages: ["chair.html", "member.html"] },
  roster: { href: "roster.html", text: "Roster", icon: "roster", pages: ["roster.html"] },
  settings: { href: "settings.html", text: "Settings", icon: "settings", pages: ["settings.html"] },
  houses: { href: "admin.html", text: "Houses", icon: "houses", pages: ["admin.html", "admin-house.html"] },
  users: { href: "admin-users.html", text: "Users", icon: "members", pages: ["admin-users.html", "admin-user.html"] },
};

const CHAIR_LINKS = ["members", "roster", "settings"];

// a chair is a member with chair permission
function isChair(user) {
  return user.role === "member" && user.is_chair === true;
}

// the chair pages work for the chair, and for the admin after "open chair dashboard"
function canUseChairPages(user) {
  if (isChair(user)) {
    return true;
  }
  return user.role === "admin" && adminHouse() !== null;
}

function roleLabel(user) {
  if (user.role === "admin") {
    return "Site admin";
  }
  if (isChair(user)) {
    return "Scholarship chair";
  }
  return "Member";
}

// groups of links for the sidebar, a group can have a small label above it
function navGroups(user) {
  if (user.role === "admin") {
    const groups = [{ label: "", links: ["houses", "users"] }];
    const house = adminHouse();
    if (house) {
      groups.push({ label: "Chair · " + house.name, links: CHAIR_LINKS });
    }
    return groups;
  }
  const groups = [{ label: "", links: ["submit", "classes", "history"] }];
  if (isChair(user)) {
    groups.push({ label: "Chair", links: CHAIR_LINKS });
  }
  return groups;
}

function homeFor(user) {
  if (user.role === "admin") {
    return "admin.html";
  }
  if (user.status === "pending") {
    return "waiting.html";
  }
  if (user.must_change_password) {
    return "change-password.html";
  }
  if (isChair(user)) {
    return "chair.html";
  }
  return "submit.html";
}

// member pages take any house member, chair included
function allowed(user, role) {
  if (role === "admin") {
    return user.role === "admin";
  }
  if (role === "chair") {
    return canUseChairPages(user);
  }
  if (role === "member") {
    return user.role === "member";
  }
  return false;
}

// pending users and people with a temporary password only see their own page
function blockedPage(user) {
  if (user.role !== "admin" && user.status === "pending") {
    return "waiting.html";
  }
  if (user.must_change_password) {
    return "change-password.html";
  }
  return null;
}

// pages anyone logged in can open, like changing your password
function requireLogin() {
  const user = currentUser();
  if (!user) {
    window.location.href = "index.html";
    return null;
  }
  renderHeader(user);
  return user;
}

// send them away if they are not logged in as the right role
function requireRole(role) {
  const user = currentUser();
  if (!user) {
    window.location.href = "index.html";
    return null;
  }
  const blocked = blockedPage(user);
  if (blocked) {
    window.location.href = blocked;
    return null;
  }
  if (!allowed(user, role)) {
    window.location.href = homeFor(user);
    return null;
  }
  renderHeader(user);
  recheckUser(role);
  return user;
}

// permissions can change while logged in (a chair hands off the role), so check the server copy
async function recheckUser(role) {
  let fresh;
  try {
    fresh = await refreshUser();
  } catch (err) {
    return;
  }
  if (!fresh) {
    return;
  }
  if (blockedPage(fresh) || !allowed(fresh, role)) {
    window.location.href = homeFor(fresh);
  }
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

function navLink(key, page) {
  const link = LINKS[key];
  const a = el("a", { href: link.href, class: "nav-link", title: link.text });
  a.appendChild(icon(link.icon));
  a.appendChild(el("span", {}, link.text));
  if (link.pages.includes(page)) {
    a.classList.add("active");
    a.setAttribute("aria-current", "page");
  }
  return a;
}

// the sidebar on desktop, a top bar on phones
function renderHeader(user) {
  document.body.classList.add("app");
  const header = document.getElementById("header");
  header.className = "sidebar";
  header.innerHTML = "";

  const brand = el("a", { class: "brand", href: homeFor(user) });
  brand.appendChild(el("span", { class: "brand-mark" }, "GS"));
  const brandText = el("span", { class: "brand-text" });
  brandText.appendChild(el("span", { class: "brand-name" }, "Greek Scholar"));
  // members and chairs see their house under the logo
  if (user.house_name) {
    brandText.appendChild(el("span", { class: "brand-house" }, user.house_name));
  }
  brand.appendChild(brandText);
  header.appendChild(brand);

  const nav = el("nav", { class: "side-nav" });
  const page = window.location.pathname.split("/").pop();
  // someone waiting for approval or with a temporary password has nowhere else to go yet
  let groups = navGroups(user);
  if (blockedPage(user)) {
    groups = [];
  }
  groups.forEach((group) => {
    if (group.label) {
      nav.appendChild(el("div", { class: "nav-group" }, group.label));
    }
    group.links.forEach((key) => nav.appendChild(navLink(key, page)));
  });
  if (user.role === "admin" && adminHouse() && groups.length > 0) {
    const back = el("a", { href: "admin.html", class: "nav-link", title: "Back to admin" });
    back.appendChild(icon("back"));
    back.appendChild(el("span", {}, "Back to admin"));
    back.addEventListener("click", () => setAdminHouse(null));
    nav.appendChild(back);
  }
  header.appendChild(nav);
  // on phones the links scroll sideways, so keep the current page's link in view
  const current = nav.querySelector(".nav-link.active");
  if (current && nav.scrollWidth > nav.clientWidth) {
    nav.scrollLeft = current.offsetLeft - nav.offsetLeft - 12;
  }

  const who = el("div", { class: "side-user" });
  who.appendChild(el("span", { class: "avatar" }, initials(user.name)));
  const text = el("div", { class: "side-user-text" });
  text.appendChild(el("div", { class: "side-user-name" }, user.name));
  text.appendChild(el("div", { class: "side-user-role" }, roleLabel(user)));
  who.appendChild(text);
  const key = el("a", { class: "icon-btn", href: "change-password.html", title: "Change password", "aria-label": "Change password" });
  key.appendChild(icon("key"));
  key.hidden = isViewing();
  who.appendChild(key);
  const out = el("button", { class: "icon-btn", type: "button", title: "Log out", "aria-label": "Log out" });
  out.appendChild(icon("logout"));
  out.addEventListener("click", () => {
    // while viewing as someone, this goes back to the admin instead
    if (isViewing()) {
      exitViewAs();
      return;
    }
    logout();
    window.location.href = "index.html";
  });
  who.appendChild(out);
  header.appendChild(who);

  if (isViewing()) {
    showViewingBanner(user);
  }
}

// the admin is looking through someone else's eyes, so say so and grey out every save button
// the server refuses the writes anyway, this just makes it clear
function showViewingBanner(user) {
  document.body.classList.add("viewing");
  let banner = document.getElementById("viewing-banner");
  if (!banner) {
    banner = el("div", { class: "viewing-banner", id: "viewing-banner", role: "status" });
    document.body.prepend(banner);
  }
  banner.innerHTML = "";
  banner.appendChild(el("span", {}, "Viewing as " + user.name + " (read only)"));
  banner.appendChild(document.createTextNode(" · "));
  const exit = el("button", { type: "button", class: "link" }, "Exit");
  exit.addEventListener("click", exitViewAs);
  banner.appendChild(exit);

  disableWrites();
  // pages add buttons and dialogs after loading, catch those too
  if (!window.viewingObserver) {
    window.viewingObserver = new MutationObserver(disableWrites);
    window.viewingObserver.observe(document.body, { childList: true, subtree: true });
  }
}

function disableWrites() {
  document.querySelectorAll("button[type=submit], [data-write], input[type=file]").forEach((item) => {
    if (!item.disabled) {
      item.disabled = true;
      item.title = "Read-only view";
    }
  });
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

// shows a temporary password once, with a copy button, it is never shown again
function tempPasswordDialog(title, password, help) {
  const dialog = el("dialog", { class: "dialog" });
  dialog.appendChild(el("h3", {}, title));
  if (help) {
    dialog.appendChild(el("p", { class: "muted" }, help));
  }
  const box = el("div", { class: "secret-box" });
  box.appendChild(el("code", { class: "secret" }, password));
  const copy = el("button", { type: "button", class: "secondary small" }, "Copy");
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(password);
      copy.textContent = "Copied";
    } catch (err) {
      copy.textContent = "Select and copy it";
    }
  });
  box.appendChild(copy);
  dialog.appendChild(box);
  dialog.appendChild(el("p", { class: "muted" }, "This is the only time it's shown."));
  const row = el("div", { class: "row" });
  const done = el("button", { type: "button" }, "Done");
  done.addEventListener("click", () => dialog.close());
  row.appendChild(done);
  dialog.appendChild(row);
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => {
      dialog.remove();
      resolve();
    });
    document.body.appendChild(dialog);
    dialog.showModal();
  });
}

const USER_STATUS = {
  active: ["Active", "status-on_time"],
  pending: ["Pending", "status-late"],
  inactive: ["Inactive", "status-not_member"],
};

function userStatusBadge(status) {
  let info = USER_STATUS[status];
  if (!info) {
    info = [status, "status-not_member"];
  }
  return el("span", { class: "badge " + info[1] }, info[0]);
}

function formatWhen(iso) {
  if (!iso) {
    return "Never";
  }
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
}

const WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

// "every Sunday at 11:59 PM" from a term's due day and time
function dueText(term) {
  const parts = term.due_time.split(":");
  let hour = Number(parts[0]);
  const minute = parts[1];
  let half = "AM";
  if (hour >= 12) {
    half = "PM";
  }
  hour = hour % 12;
  if (hour === 0) {
    hour = 12;
  }
  return "every " + WEEKDAY_NAMES[term.due_weekday] + " at " + hour + ":" + minute + " " + half;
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
  let fall = 0;
  if (today.getMonth() >= 5) {
    fall = 1;
  }
  const next = today.getFullYear() * 2 + fall + 1;
  const options = [];
  for (let i = next; i > next - 9; i--) {
    const year = Math.floor(i / 2);
    let season = "Spring ";
    if (i % 2 === 1) {
      season = "Fall ";
    }
    options.push(season + year);
  }
  return options;
}

// shared chart colors
const CHART_COLORS = ["#4f46e5", "#e11d48", "#059669", "#d97706", "#7c3aed", "#0891b2", "#64748b"];
