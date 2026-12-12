// calls to the fastapi backend

const API_BASE = "http://localhost:8000";
const TOKEN_KEY = "gs_token";
const USER_KEY = "gs_user";
// the house the admin opened with "open chair dashboard"
const ADMIN_HOUSE_KEY = "gs_admin_house";
// while the admin views the app as someone, their own login waits here
const ADMIN_TOKEN_KEY = "gs_admin_token";
const ADMIN_USER_KEY = "gs_admin_user";
const VIEW_RETURN_KEY = "gs_view_return";

// sessionStorage keeps each tab logged in on its own, so logging in somewhere
// else never changes which account another tab is using

// turn fastapi error bodies into one readable message
function errorMessage(body, status) {
  if (body && typeof body.detail === "string") {
    return body.detail;
  }
  if (body && Array.isArray(body.detail) && body.detail.length > 0) {
    const first = body.detail[0];
    const field = first.loc[first.loc.length - 1];
    return field + ": " + first.msg;
  }
  return "Something went wrong (" + status + ")";
}

// the admin's chosen house as { id, name }, or null
function adminHouse() {
  const raw = sessionStorage.getItem(ADMIN_HOUSE_KEY);
  if (!raw) {
    return null;
  }
  try {
    return JSON.parse(raw);
  } catch (err) {
    return null;
  }
}

function setAdminHouse(house) {
  if (house) {
    sessionStorage.setItem(ADMIN_HOUSE_KEY, JSON.stringify({ id: house.id, name: house.name }));
  } else {
    sessionStorage.removeItem(ADMIN_HOUSE_KEY);
  }
}

function authHeaders() {
  const headers = {};
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (token) {
    headers["Authorization"] = "Bearer " + token;
  }
  // the admin works in one house at a time, the server ignores this for everyone else
  const user = currentUser();
  const house = adminHouse();
  if (user && user.role === "admin" && house) {
    headers["X-House-Id"] = String(house.id);
  }
  return headers;
}

// true while the admin is looking at the app as someone else
function isViewing() {
  return sessionStorage.getItem(ADMIN_TOKEN_KEY) !== null;
}

// swaps in a read-only token for this user and opens their home page
async function startViewAs(userId) {
  const data = await request("POST", "/admin/view-as/" + userId);
  sessionStorage.setItem(ADMIN_TOKEN_KEY, sessionStorage.getItem(TOKEN_KEY));
  sessionStorage.setItem(ADMIN_USER_KEY, sessionStorage.getItem(USER_KEY));
  sessionStorage.setItem(VIEW_RETURN_KEY, window.location.pathname.split("/").pop() + window.location.search);
  saveSession(data);
  window.location.href = homeFor(data.user);
}

// throws away the view token and goes back to the admin page it started from
function exitViewAs() {
  const token = sessionStorage.getItem(ADMIN_TOKEN_KEY);
  const user = sessionStorage.getItem(ADMIN_USER_KEY);
  let back = sessionStorage.getItem(VIEW_RETURN_KEY);
  sessionStorage.removeItem(ADMIN_TOKEN_KEY);
  sessionStorage.removeItem(ADMIN_USER_KEY);
  sessionStorage.removeItem(VIEW_RETURN_KEY);
  if (token && user) {
    sessionStorage.setItem(TOKEN_KEY, token);
    sessionStorage.setItem(USER_KEY, user);
  } else {
    logout();
  }
  if (!back || !back.startsWith("admin")) {
    back = "admin.html";
  }
  window.location.href = back;
}

// some 403s mean the user belongs on another page
async function handleForbidden(data) {
  if (!data || !data.code) {
    return;
  }
  if (data.code === "must_change_password") {
    window.location.href = "change-password.html";
  } else if (data.code === "pending") {
    window.location.href = "waiting.html";
  } else if (data.code === "not_chair") {
    // a former chair, send them home with their new permissions
    let fresh = null;
    try {
      fresh = await refreshUser();
    } catch (err) {
      fresh = null;
    }
    if (fresh) {
      window.location.href = homeFor(fresh);
    }
  }
}

async function request(method, path, body) {
  const headers = authHeaders();

  const options = { method, headers };
  // forms and file uploads set their own content type
  if (body instanceof URLSearchParams || body instanceof FormData) {
    options.body = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }

  let res;
  try {
    res = await fetch(API_BASE + path, options);
  } catch (err) {
    throw new Error("Can't reach the server. Is the backend running on port 8000?");
  }

  let data = null;
  const text = await res.text();
  if (text) {
    // a server crash sends plain text, not json
    try {
      data = JSON.parse(text);
    } catch (err) {
      data = null;
    }
  }

  // expired or bad token, send them back to log in
  const loginPaths = ["/login", "/login/code", "/change-password"];
  if (res.status === 401 && !loginPaths.includes(path)) {
    // a view token only lasts an hour, the admin's own login is still there
    if (isViewing()) {
      exitViewAs();
    } else {
      logout();
      window.location.href = "index.html";
    }
  }
  if (res.status === 403) {
    await handleForbidden(data);
  }
  if (!res.ok) {
    throw new Error(errorMessage(data, res.status));
  }
  return data;
}

function saveSession(data) {
  sessionStorage.setItem(TOKEN_KEY, data.access_token);
  sessionStorage.setItem(USER_KEY, JSON.stringify(data.user));
  return data.user;
}

function saveUser(user) {
  sessionStorage.setItem(USER_KEY, JSON.stringify(user));
}

// the server's copy of who is logged in, saved for the next page
async function refreshUser() {
  if (!sessionStorage.getItem(TOKEN_KEY)) {
    return null;
  }
  const user = await request("GET", "/me");
  saveUser(user);
  return user;
}

function currentUser() {
  const raw = sessionStorage.getItem(USER_KEY);
  if (!raw || !sessionStorage.getItem(TOKEN_KEY)) {
    return null;
  }
  return JSON.parse(raw);
}

function logout() {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(USER_KEY);
  sessionStorage.removeItem(ADMIN_HOUSE_KEY);
  sessionStorage.removeItem(ADMIN_TOKEN_KEY);
  sessionStorage.removeItem(ADMIN_USER_KEY);
  sessionStorage.removeItem(VIEW_RETURN_KEY);
}

function query(params) {
  const q = new URLSearchParams();
  Object.keys(params).forEach((key) => {
    if (params[key] !== "" && params[key] !== null && params[key] !== undefined) {
      q.append(key, params[key]);
    }
  });
  const s = q.toString();
  if (!s) {
    return "";
  }
  return "?" + s;
}

// auth

// resolves to { user } when logged in, or { ticket } when a two-step code is still needed
async function login(email, password) {
  const form = new URLSearchParams({ username: email, password });
  const data = await request("POST", "/login", form);
  if (data.needs_code) {
    return { ticket: data.login_ticket };
  }
  return { user: saveSession(data) };
}

async function loginCode(ticket, code) {
  return saveSession(await request("POST", "/login/code", { login_ticket: ticket, code }));
}

// the server logs out every other session and sends a fresh token for this tab
async function changePassword(currentPassword, newPassword) {
  const data = await request("POST", "/change-password", { current_password: currentPassword, new_password: newPassword });
  return saveSession(data);
}

const lookupJoinCode = (code) => request("GET", "/join/" + encodeURIComponent(code.trim()));

async function register(joinCode, name, email, password, pledgeClass) {
  return saveSession(await request("POST", "/register", { join_code: joinCode, name, email, password, pledge_class: pledgeClass }));
}

// shared

const getCurrentTerm = () => request("GET", "/terms/current");
const getWeeks = () => request("GET", "/weeks");
const getGradeScale = () => request("GET", "/settings/grade-scale");

// member

const getCourses = (includeDropped) => request("GET", "/courses" + query({ include_dropped: includeDropped }));
const addCourse = (code, name, credits) => request("POST", "/courses", { code, name, credits });
const dropCourse = (id) => request("DELETE", "/courses/" + id);
const getWeekCourses = (weekId) => request("GET", "/weeks/" + weekId + "/courses");
// grades and the canvas screenshot are sent together, the backend saves both or neither
function submitWeek(weekId, grades, screenshot) {
  const form = new FormData();
  form.append("week_id", weekId);
  form.append("grades", JSON.stringify(grades));
  form.append("screenshot", screenshot, screenshot.name || "screenshot.png");
  return request("POST", "/submissions", form);
}

// images need the login token, so they're downloaded and shown from memory instead of a plain link
async function screenshotUrl(id) {
  let res;
  try {
    res = await fetch(API_BASE + "/screenshots/" + id, { headers: authHeaders() });
  } catch (err) {
    throw new Error("Can't reach the server. Is the backend running on port 8000?");
  }
  if (!res.ok) {
    throw new Error("Couldn't load the screenshot (" + res.status + ")");
  }
  return URL.createObjectURL(await res.blob());
}
const getMyHistory = () => request("GET", "/submissions/me");

// chair

const getMembers = (filters) => request("GET", "/members" + query(filters));
const getMemberHistory = (id) => request("GET", "/members/" + id + "/history");
const getWeeklyStats = () => request("GET", "/stats/weekly");
const getPledgeClasses = () => request("GET", "/pledge-classes");
const getFlagRules = () => request("GET", "/settings/flags");
const saveFlagRules = (rules) => request("PUT", "/settings/flags", rules);
const saveGradeScale = (rows) => request("PUT", "/settings/grade-scale", rows);
const createTerm = (term) => request("POST", "/terms", term);

// the chair's house tools

const getHouse = () => request("GET", "/house");
const newJoinCode = () => request("POST", "/house/join-code");
const setJoinEnabled = (enabled) => request("POST", "/house/join-enabled", { enabled });
const getRoster = () => request("GET", "/roster");
const previewRoster = (text) => request("POST", "/roster/preview", { text });
const addRoster = (text) => request("POST", "/roster", { text });
const removeRosterEntry = (id) => request("DELETE", "/roster/" + id);
const getPending = () => request("GET", "/pending");
const approvePending = (userId, rosterEntryId) => request("POST", "/pending/" + userId + "/approve", { roster_entry_id: rosterEntryId });
const rejectPending = (userId) => request("POST", "/pending/" + userId + "/reject");

// chair management, always done as the chair on the member's data

const muteFlag = (userId, weekId, kind, courseId, reason) =>
  request("POST", "/members/" + userId + "/weeks/" + weekId + "/mutes", { kind, course_id: courseId, reason });
const unmuteFlag = (muteId) => request("DELETE", "/mutes/" + muteId);
const correctGrade = (userId, weekId, courseId, percent, reason) =>
  request("PUT", "/members/" + userId + "/weeks/" + weekId + "/grades/" + courseId, { percent, reason });
const getNotes = (userId) => request("GET", "/members/" + userId + "/notes");
const addNote = (userId, text, weekId) => request("POST", "/members/" + userId + "/notes", { text, week_id: weekId });
const editNote = (noteId, text, weekId) => request("PUT", "/notes/" + noteId, { text, week_id: weekId });
const deleteNote = (noteId) => request("DELETE", "/notes/" + noteId);
const editMember = (userId, changes) => request("PATCH", "/members/" + userId, changes);
const deactivateMember = (userId, reason) => request("POST", "/members/" + userId + "/deactivate", { reason });
const reactivateMember = (userId, reason) => request("POST", "/members/" + userId + "/reactivate", { reason });
const makeChair = (userId) => request("POST", "/members/" + userId + "/make-chair");
const deleteMember = (userId, confirmName, reason) => request("DELETE", "/members/" + userId, { confirm_name: confirmName, reason });
const getMemberLog = (userId) => request("GET", "/members/" + userId + "/log");

// site admin

const getAdminHouses = () => request("GET", "/admin/houses");
const createHouse = (house) => request("POST", "/admin/houses", house);
const getAdminHouse = (id) => request("GET", "/admin/houses/" + id);
const editHouse = (id, changes) => request("PATCH", "/admin/houses/" + id, changes);
const deactivateHouse = (id) => request("POST", "/admin/houses/" + id + "/deactivate");
const reactivateHouse = (id) => request("POST", "/admin/houses/" + id + "/reactivate");
const newHouseJoinCode = (id) => request("POST", "/admin/houses/" + id + "/join-code");
const setHouseChair = (id, userId) => request("POST", "/admin/houses/" + id + "/chair", { user_id: userId });
const deleteHouse = (id, confirmName) => request("DELETE", "/admin/houses/" + id, { confirm_name: confirmName });
const getAdminUsers = (filters) => request("GET", "/admin/users" + query(filters));
const getAdminUser = (id) => request("GET", "/admin/users/" + id);
const editAdminUser = (id, changes) => request("PATCH", "/admin/users/" + id, changes);
const setTempPassword = (id) => request("POST", "/admin/users/" + id + "/temp-password");
