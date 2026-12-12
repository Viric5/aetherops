"use strict";

const $ = id => document.getElementById(id);
const money = (amount, currency) => new Intl.NumberFormat("ru-RU", {
  style: "currency", currency, minimumFractionDigits: 0, maximumFractionDigits: 2,
}).format(amount);
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[c]);
const icon = id => '<svg aria-hidden="true"><use href="#' + id + '"/></svg>';

let products = [];
let demo = false;
let hasAI = false;
let pending = false;
let previousRequest;

async function api(path, data) {
  const response = await fetch(path, data === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = typeof result.detail === "string" ? result.detail : "Проверьте заполненные поля.";
    throw new Error(response.status === 401 ? "Сессия истекла. Обновите страницу." : message);
  }
  return result;
}

function link(item, label) {
  const url = item.product_url || item.source_url;
  if (!url || !/^https:\/\//i.test(url)) return "";
  return '<a href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">' +
    escapeHtml(label) + " " + icon("external") + "</a>";
}

function price(item, quantity = 1) {
  const old = item.previous_price ? "<del>" + money(item.previous_price * quantity, item.currency) + "</del>" : "";
  const unit = quantity > 1 ? "<small>" + quantity + " × " + money(item.price, item.currency) + "</small>" : "";
  return '<div class="price">' + money(item.price * quantity, item.currency) + old + unit + "</div>";
}

function statusOf(item) {
  if (demo || item.source_url) {
    if (item.available === null) return "Наличие неизвестно";
    return item.available ? "В наличии" : "Нет в наличии";
  }
  return item.stock ? "На складе " + item.stock + " шт." : "Добавлено вручную";
}

function editRequest() {
  $("answer").hidden = true;
  $("advice-form").hidden = false;
  $("advice-error").textContent = "";
}

function setBusy(busy) {
  pending = busy;
  for (const id of ["ask", "import-button", "reload", "try-demo", "exit-demo", "source", "add-manual"]) {
    $(id).disabled = busy;
  }
}

function showMode() {
  const enabled = hasAI && $("use-ai").checked;
  $("mode").textContent = enabled ? "Подбор с ИИ" : "Локальный подбор";
  $("mode-button").classList.toggle("active", enabled);
  $("privacy").textContent = enabled
    ? "Модель получит запрос и данные до 24 товаров. Отключить ИИ можно в настройках подбора." : "";
}

function renderCatalog() {
  const term = $("search").value.trim().toLocaleLowerCase("ru");
  const rows = products.filter(p => (!$("source").value || p.source_url === $("source").value)
    && (p.name + " " + p.details).toLocaleLowerCase("ru").includes(term));
  $("count").textContent = products.length;
  $("empty").hidden = !!products.length;
  $("filled").hidden = !products.length;
  $("search").hidden = products.length < 6;
  $("reload").hidden = !$("source").value;
  $("catalog").innerHTML = rows.map(item => {
    const date = item.checked_at ? " · " + new Date(item.checked_at).toLocaleDateString("ru-RU") : "";
    const title = link(item, item.name) || "<strong>" + escapeHtml(item.name) + "</strong>";
    return '<div class="row"><div>' + title + "<p>" + statusOf(item) + date + "</p></div>" +
      price(item) + "</div>";
  }).join("") || '<p class="hint">В списке нет совпадений.</p>';
}

function selectCurrency(preferred) {
  const codes = products.filter(p => !$("source").value || p.source_url === $("source").value)
    .map(item => item.currency);
  if (preferred || (codes.length && !codes.includes($("currency").value))) {
    const code = preferred || codes[0];
    if (code !== $("currency").value) $("budget").value = "";
    $("currency").value = code;
  }
}

async function loadCatalog(source = "", currency) {
  const rows = await api(demo ? "/shopping/example" : "/products");
  products = rows.filter(p => p.listed);
  const urls = [...new Set(products.map(p => p.source_url).filter(Boolean))];
  $("source").replaceChildren(new Option("Все источники", ""));
  for (const url of urls) {
    const parsed = new URL(url);
    $("source").add(new Option(parsed.hostname + parsed.pathname + parsed.search, url));
  }
  if (urls.includes(source)) $("source").value = source;
  else if (urls.length === 1 && products.every(p => p.source_url)) $("source").value = urls[0];
  $("sources").hidden = !urls.length;
  $("search").value = "";
  $("catalog-actions").hidden = demo;
  $("demo-bar").hidden = !demo;
  $("catalog-title").textContent = demo ? "Пример каталога" : "Мой каталог";
  selectCurrency(currency);
  renderCatalog();
  editRequest();
}

function renderAdvice(advice) {
  $("summary").textContent = advice.response;
  const info = [advice.response_source === "llm" ? "Подбор с ИИ" : "Локальный подбор",
    "После фильтров — " + advice.considered];
  if (advice.budget) info.push("Бюджет " + money(advice.budget, advice.currency));
  $("analysis-info").textContent = info.join(" · ") + (advice.notice ? ". " + advice.notice : "");
  $("recommendations").innerHTML = advice.recommendations.map(item => {
    const facts = [statusOf(item), item.details].filter(Boolean).join(" · ");
    const store = item.source_url ? new URL(item.product_url || item.source_url).hostname : "";
    const date = item.checked_at ? " · " + new Date(item.checked_at).toLocaleString("ru-RU") : "";
    return '<article class="result"><div class="result-top"><h3>' + escapeHtml(item.name) + "</h3>" +
      price({ ...item, price: item.unit_price }, item.quantity) +
      '</div><p class="facts">' + escapeHtml(facts) + "</p><p>" + escapeHtml(item.reason) +
      "</p>" + link(item, store) + '<span class="hint">' + date + "</span></article>";
  }).join("");
  $("answer").hidden = false;
  $("advice-form").hidden = true;
  $("request-panel").scrollIntoView({ block: "nearest" });
}

$("advice-form").onsubmit = async event => {
  event.preventDefault();
  if (pending) return;
  $("advice-error").textContent = "";
  if (!products.length) {
    $("status").className = "error";
    $("status").textContent = "Для сравнения добавьте товары или откройте пример.";
    $("url").focus();
    return;
  }
  setBusy(true);
  $("ask").querySelector("span").textContent = "Сравниваю товары…";
  try {
    const data = {
      need: $("need").value.trim(), quantity: Number($("quantity").value),
      budget: $("budget").value ? Number($("budget").value) : null,
      currency: $("currency").value, only_available: $("only-available").checked,
      priority: new FormData(event.currentTarget).get("priority"),
      source_url: $("source").value || null, use_ai: hasAI && $("use-ai").checked, demo,
    };
    const advice = await api("/shopping/advice", data);
    renderAdvice(advice);
  } catch (error) {
    $("advice-error").textContent = error.message;
  } finally {
    setBusy(false);
    $("ask").querySelector("span").textContent = "Подобрать товары";
  }
};

async function importCatalog(url, refresh) {
  if (pending) return;
  setBusy(true);
  $("status").className = "hint";
  $("status").textContent = "Читаю карточки товаров…";
  try {
    const result = await api("/products/import", { url });
    await loadCatalog(refresh ? result.source_url : "");
    $("url").value = "";
    const counts = ["Добавлено " + result.imported_count, "обновлено " + result.updated_count,
      "без изменений " + result.skipped_count];
    if (result.retired_count) counts.push("снято с подбора " + result.retired_count);
    $("status").textContent = counts.join(" · ");
  } catch (error) {
    $("status").textContent = error.message;
    $("status").className = "error";
  } finally { setBusy(false); }
}

$("catalog-import-form").onsubmit = event => {
  event.preventDefault();
  importCatalog($("url").value.trim(), false);
};
$("reload").onclick = () => importCatalog($("source").value, true);
$("source").onchange = () => { selectCurrency(); renderCatalog(); editRequest(); };
$("search").oninput = renderCatalog;
$("manual-currency").innerHTML = $("currency").innerHTML;
$("add-manual").onclick = () => {
  $("manual-error").textContent = "";
  $("manual-currency").value = $("currency").value;
  $("manual").showModal();
};
$("product-form").onsubmit = async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = Object.fromEntries(new FormData(form));
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    await api("/products", { ...data, stock: Number(data.stock), price: Number(data.price) });
    await loadCatalog("", data.currency);
    $("manual").close();
    form.reset();
    $("status").className = "hint";
    $("status").textContent = "Товар добавлен.";
  } catch (error) {
    $("manual-error").textContent = error.message;
  } finally { button.disabled = false; }
};

$("try-demo").onclick = async () => {
  if (pending) return;
  previousRequest = [$("need").value, $("budget").value, $("currency").value, $("quantity").value];
  demo = true;
  setBusy(true);
  try {
    await loadCatalog("", "RUB");
    $("need").value = "Беспроводные наушники с шумоподавлением для поездок";
    $("budget").value = "8000";
    $("quantity").value = "1";
    $("need").oninput();
    $("request-panel").scrollIntoView({ block: "nearest" });
  } catch (error) {
    demo = false;
    $("page-error").textContent = error.message;
  } finally { setBusy(false); }
};
$("exit-demo").onclick = async () => {
  demo = false;
  setBusy(true);
  try {
    await loadCatalog();
    [$("need").value, $("budget").value, $("currency").value, $("quantity").value] = previousRequest;
    $("need").oninput();
    $("status").textContent = "";
  } catch (error) {
    demo = true;
    $("page-error").textContent = error.message;
  } finally { setBusy(false); }
};
$("need").oninput = () => { $("counter").textContent = $("need").value.length + " / 500"; };
$("minus").onclick = () => $("quantity").stepDown();
$("more").onclick = () => $("quantity").stepUp();
$("back").onclick = $("again").onclick = () => { editRequest(); $("need").focus(); };
$("mode-button").onclick = $("help-button").onclick = () => $("help-dialog").showModal();
$("use-ai").onchange = showMode;
document.querySelectorAll(".close").forEach(button => { button.onclick = () => button.closest("dialog").close(); });

async function initialize() {
  setBusy(true);
  try {
    await api("/auth/guest", {});
    const [health] = await Promise.all([api("/health"), loadCatalog()]);
    hasAI = health.llm_enabled;
    $("ai-label").hidden = !hasAI;
    $("model-status").textContent = hasAI ? "Основная модель — " + health.llm_model + "."
      : "Сейчас доступен локальный подбор. Для ИИ нужны LLM_ENABLED=true и ключ LLM_API_KEY на сервере.";
    if (health.shopping_fallbacks?.length) {
      $("model-status").textContent += " При её недоступности OpenRouter может выбрать другую бесплатную модель.";
    }
    showMode();
    setBusy(false);
  } catch (error) {
    $("page-error").textContent = "Не удалось открыть каталог. " + error.message;
    $("mode").textContent = "Нет связи";
  }
}
initialize();
