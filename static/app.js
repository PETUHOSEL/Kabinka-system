"use strict";

// Состояние страницы. Источник правды о бронях — ответы сервера.
const $ = (id) => document.getElementById(id);
let profile,
  today,
  day,
  schedule,
  selected,
  offset = 0,
  pending = false;
let timer;
const labels = { free: "Свободно", busy: "Занято", mine: "Моя бронь", past: "Прошло" };
const columns = () => (innerWidth < 570 ? 2 : innerWidth < 790 ? 3 : innerWidth < 990 ? 4 : 6);

// Календарные даты сдвигаем в UTC, чтобы часовой пояс браузера не изменил день.
// Время слота уже переведено сервером в часовой пояс площадки.
function shift(value, days) {
  const d = new Date(value + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
function format(value, opts) {
  return new Date(value.slice(0, 10) + "T00:00:00Z").toLocaleDateString("ru-RU", {
    timeZone: "UTC",
    ...opts,
  });
}
const shortDate = (value) => format(value, { day: "numeric", month: "long" });
const hm = (value) => value.slice(11, 16);
const slotLabel = (slot) => slot.break_no === -1 ? "Тест" : "Перемена " + slot.break_no;
const describe = (slot) => (slot.break_no ? slotLabel(slot) + " · " : "") + interval(slot);
const interval = (slot) => hm(slot.start) + "–" + hm(slot.end);

// Внешние строки помещаем только в textContent. SVG берём из локального набора.
function node(tag, text, cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + name);
  svg.append(use);
  return svg;
}

async function api(path, method = "GET", data) {
  const headers = { "Content-Type": "application/json" };
  if (profile) headers["X-Profile"] = profile;
  const response = await fetch("/api/" + path, {
    method,
    headers,
    body: JSON.stringify(data),
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
  });
  if (response.status === 204) return;
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error);
    error.status = response.status;
    throw error;
  }
  return result;
}

// Одна операция за раз. При потере связи результат записи может быть неизвестен,
// поэтому предлагаем перечитать базу, не повторяя POST автоматически.
async function run(action) {
  if (pending) return;
  pending = true;
  $("error").hidden = true;
  $("book").disabled = true;
  $("user").disabled = $("date").disabled = true;
  document.body.classList.add("loading");
  try {
    await action();
  } catch (error) {
    if ([400, 404, 409].includes(error.status)) {
      try {
        await refresh(false);
      } catch {
        schedule = null;
      }
    } else {
      schedule = null;
    }
    if (!schedule) {
      $("grid").textContent = "Расписание недоступно";
      $("list").replaceChildren();
      $("count").textContent = "—";
      selected = null;
    }
    $("error").querySelector("span").textContent = error.status
      ? error.message
      : "Нет ответа от сервера. Обновите страницу, чтобы проверить состояние брони.";
    $("error").hidden = false;
  } finally {
    pending = false;
    $("user").disabled = $("date").disabled = false;
    document.body.classList.remove("loading");
    summary();
  }
}

function notify(message) {
  clearTimeout(timer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 3000);
}

// В полосе семь дней с выбранной недели. Можно перейти сразу к дате через календарь.
let first;
function renderDays() {
  $("days").replaceChildren();
  // Если выбрали последний день года 9999, не выходим за границу календаря.
  if (first > "9999-12-25") first = "9999-12-25";
  $("month").textContent = format(day, { month: "long", year: "numeric" }).replace(/ г\.$/, "");
  $("date").value = day;
  $("date").min = today;
  $("weekBack").disabled = first <= today;
  $("weekNext").disabled = first >= "9999-12-25";
  for (let i = 0; i < 7; i++) {
    const value = shift(first, i);
    const button = node("button");
    button.setAttribute("aria-pressed", value === day);
    const title =
      value === today
        ? "Сегодня"
        : value === shift(today, 1)
          ? "Завтра"
          : format(value, { weekday: "short" });
    button.append(
      node("span", title),
      node("b", format(value, { day: "numeric", month: "short" }).replace(".", "")),
    );
    button.onclick = () => run(() => changeDate(value, first));
    $("days").append(button);
  }
  const active = $("days").querySelector('[aria-pressed="true"]');
  if (active) $("days").scrollLeft = active.offsetLeft - $("days").offsetLeft;
}

function summary() {
  $("book").disabled = pending || !selected || !schedule;
  $("choice").textContent = selected
    ? selected.name + " · " + shortDate(day) + ", " + describe(selected)
    : "Выберите кабинку и перемену";
  if (schedule) {
    $("hint").textContent = selected?.break_no === -1 ? "Тестовая бронь занимает все перемены этой кабинки" : "Одна бронь действует всю перемену";
  }
}

function createSlotButton(cabin, slot) {
  const active = selected?.id === cabin.id && selected.start === slot.start;
  const button = node("button", undefined, "slot " + slot.status);
  button.disabled = slot.status !== "free";
  button.setAttribute("aria-pressed", active);
  button.setAttribute("aria-label", [cabin.name, describe(slot), labels[slot.status]].join(", "));
  if (active || slot.status === "mine") button.append(icon("check"));
  else if (!button.disabled) button.append(icon("plus"));
  button.append(node("span", active ? "Выбрано" : labels[slot.status]));
  button.onclick = () => {
    if (pending) return;
    selected = active ? null : { ...slot, id: cabin.id, name: cabin.name };
    renderGrid();
    $("grid").querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
  };
  return button;
}

function renderGrid() {
  if (!schedule) return;
  const grid = $("grid");
  const slots = schedule.cabins[0]?.slots || [];
  if (!slots.length) {
    grid.textContent = "Нет доступных кабинок или интервалов";
    return;
  }
  // Меняем число столбцов вместо горизонтальной прокрутки всей страницы.
  offset = Math.max(0, Math.min(offset, slots.length - columns()));
  const visible = slots.slice(offset, offset + columns());
  $("range").textContent = "Расписание";
  $("prev").hidden = $("nextTime").hidden = slots.length <= columns();
  $("prev").disabled = offset === 0;
  $("nextTime").disabled = offset + columns() >= slots.length;
  grid.style.setProperty("--cols", visible.length);
  grid.replaceChildren(node("span", "Кабинка", "col first"));
  for (const slot of visible) {
    const title = node("span", slotLabel(slot), "col");
    title.append(node("small", interval(slot)));
    grid.append(title);
  }

  schedule.cabins.forEach((cabin, i) => {
    const info = node("div", undefined, "cabin");
    const picture = node("img");
    picture.src = "/static/pod.svg";
    picture.alt = "";
    if (i % 2) picture.className = "orange";
    info.append(picture, node("strong", cabin.name));
    grid.append(info);

    for (const slot of cabin.slots.slice(offset, offset + columns())) {
      grid.append(createSlotButton(cabin, slot));
    }
  });
  summary();
}

function renderMine(items) {
  $("count").textContent = items.length;
  const list = $("list");
  list.replaceChildren();
  if (!items.length) {
    const empty = node("div", undefined, "empty");
    empty.append(icon("bookmark"), node("span", "У вас пока нет активных бронирований"));
    list.append(empty);
  }
  for (const item of items) {
    const row = node("div", undefined, "booking");
    const cancel = node("button", "Отменить");
    cancel.onclick = () =>
      run(async () => {
        await api("bookings/" + encodeURIComponent(item.id), "DELETE");
        notify("Бронь отменена");
        await refresh(false);
      });
    row.append(
      icon("calendar"),
      node("strong", item.name),
      node("span", shortDate(item.start) + ", " + describe(item)),
      cancel,
    );
    list.append(row);
  }
}

async function refresh(reset = true) {
  const [data, items] = await Promise.all([api("schedule?date=" + day), api("bookings/mine")]);
  schedule = data;
  today = data.today;
  selected = null;
  if (reset) {
    // Открываем ближайшие доступные часы, сохраняя возможность листать назад.
    const index = data.cabins[0]?.slots.findIndex((_, i) =>
      data.cabins.some((c) => c.slots[i].status !== "past"),
    );
    offset = index < 0 ? Infinity : index || 0;
  }
  renderDays();
  renderGrid();
  renderMine(items);
}

async function changeDate(value, beginning) {
  day = value;
  first = beginning;
  await refresh();
}

async function chooseProfile(uid) {
  await api("demo/session", "POST", { user_id: uid });
  profile = uid;
  $("user").value = uid;
  const name = $("user").selectedOptions[0].textContent;
  $("username").textContent = name;
  $("avatar").textContent = name[0];
  await refresh();
}

// После перезапуска сервера новая сессия восстанавливает выбранный демо-профиль.
async function init() {
  const data = await api("demo/users");
  today = day = first = data.today;
  $("user").replaceChildren(...data.users.map((u) => new Option(u.name, u.id)));
  const last = data.current || localStorage.getItem("profile");
  const uid = data.users.find((u) => u.id === last)?.id || data.users[0]?.id;
  if (!uid) throw Object.assign(new Error("В базе нет пользователей."), { status: 503 });
  await chooseProfile(uid);
}
$("user").onchange = () =>
  run(async () => {
    await chooseProfile($("user").value);
    localStorage.setItem("profile", profile);
  });
$("date").onchange = () => {
  const value = $("date").value;
  if (!value || !$("date").validity.valid) {
    $("date").value = day;
    return;
  }
  run(() => changeDate(value, value));
};
$("weekBack").onclick = () =>
  run(() => {
    const value = shift(first, -7) < today ? today : shift(first, -7);
    return changeDate(value, value);
  });
$("weekNext").onclick = () =>
  run(() => {
    const value = first > "9999-12-18" ? "9999-12-25" : shift(first, 7);
    return changeDate(value, value);
  });
function move(direction) {
  if (pending || !schedule) return;
  selected = null;
  offset += direction * columns();
  renderGrid();
}
$("prev").onclick = () => move(-1);
$("nextTime").onclick = () => move(1);
$("reload").onclick = () => location.reload();
$("book").onclick = () =>
  run(async () => {
    if (!selected) return;
    await api("bookings", "POST", { cabin_id: selected.id, date: day, break_no: selected.break_no });
    notify("Кабинка забронирована");
    await refresh(false);
  });
window.addEventListener("resize", renderGrid);
run(init);
