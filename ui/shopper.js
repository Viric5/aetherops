const form = document.getElementById("advice-form");
const submitButton = document.getElementById("submit-button");
const errorBox = document.getElementById("error");
const results = document.getElementById("recommendations");

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `Ошибка запроса (${response.status})`);
  }
  return response.json();
}

function renderRecommendation(item, index) {
  const budgetFact = item.within_budget === null
    ? ""
    : `<span class="fact ${item.within_budget ? "" : "warn"}">${item.within_budget ? "В БЮДЖЕТЕ" : "ВЫШЕ БЮДЖЕТА"}</span>`;
  const stockFact = item.shortage
    ? `<span class="fact warn">НА СКЛАДЕ ${item.available_stock} · ДОЗАКУПИТЬ ${item.shortage}</span>`
    : `<span class="fact">НА СКЛАДЕ ${item.available_stock}</span>`;
  return `<article class="recommendation ${index === 0 ? "top-pick" : ""}">
    <div class="recommendation-head">
      <div>${index === 0 ? '<span class="pick-label">ЛУЧШЕЕ СОВПАДЕНИЕ</span>' : ""}
        <h3>${escapeHtml(item.name)}</h3>
      </div>
      <div class="price">€${Number(item.total_price).toFixed(2)}
        <small>€${Number(item.unit_price).toFixed(2)} / ед.</small>
      </div>
    </div>
    <div class="facts"><span class="fact">${item.quantity} ШТ.</span>${budgetFact}${stockFact}</div>
    <p class="reason">${escapeHtml(item.reason)}</p>
    <button class="buy-button" type="button" data-product-id="${item.product_id}" data-quantity="${item.quantity}">
      Запустить проверку закупки ↗
    </button>
  </article>`;
}

function renderAdvice(advice) {
  document.getElementById("answer-title").textContent = advice.needs_clarification
    ? "Уточните запрос для точного совпадения"
    : "Результат сравнения";
  document.getElementById("answer-copy").textContent = advice.notice
    ? `${advice.response} ${advice.notice}`
    : advice.response;
  const badge = document.getElementById("mode-badge");
  badge.textContent = advice.response_source === "llm" ? "ПОЯСНЕНИЕ ИИ" : "РАСЧЁТ ПО ПРАВИЛАМ";
  badge.classList.toggle("ai", advice.response_source === "llm");
  results.innerHTML = advice.recommendations.length
    ? advice.recommendations.map(renderRecommendation).join("")
    : '<p class="muted">В каталоге пока нет товаров. Импортируйте открытую страницу каталога или добавьте товары вручную.</p>';
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.textContent = "";
  submitButton.disabled = true;
  submitButton.textContent = "Сравниваем варианты…";
  const budgetValue = document.getElementById("budget").value;
  try {
    const advice = await fetchJson("/shopping/advice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        need: document.getElementById("need").value.trim(),
        quantity: Number(document.getElementById("quantity").value),
        budget: budgetValue ? Number(budgetValue) : null,
      }),
    });
    renderAdvice(advice);
  } catch (error) {
    errorBox.textContent = error.message;
  } finally {
    submitButton.disabled = false;
    submitButton.innerHTML = 'Сравнить варианты <span>↗</span>';
  }
});

results.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-product-id]");
  if (!button) return;
  const status = document.getElementById("order-status");
  button.disabled = true;
  status.textContent = "Запускаем проверку агентами…";
  try {
    const order = await fetchJson("/orders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        items: [{
          product_id: Number(button.dataset.productId),
          quantity: Number(button.dataset.quantity),
        }],
      }),
    });
    status.innerHTML = `Анализ заказа №${order.workflow_id} начат. <a href="/">Открыть решения агентов ↗</a>`;
  } catch (error) {
    status.textContent = error.message;
    button.disabled = false;
  }
});

async function loadPageData() {
  const products = await fetchJson("/products");
  document.getElementById("catalog").innerHTML = products.length
    ? products.map((item) => `<div class="catalog-item">
        <div><strong>${escapeHtml(item.name)}</strong><small>ОСТАТОК: ${item.stock} ШТ.${item.source_url ? ` · <a href="${escapeHtml(item.source_url)}" target="_blank" rel="noopener noreferrer">ИСТОЧНИК ↗</a>` : ""}</small></div>
        <b>€${Number(item.price).toFixed(2)}</b>
      </div>`).join("")
    : '<p class="muted">Каталог пуст. Добавьте реальные товары и остатки.</p>';
  document.getElementById("supplier-product").innerHTML = products.length
    ? products.map((item) => `<option value="${item.id}">${escapeHtml(item.name)}</option>`).join("")
    : '<option value="">Сначала добавьте товар</option>';
  document.querySelectorAll("#supplier-form button").forEach((button) => {
    button.disabled = products.length === 0;
  });
}

async function submitDataForm(formId, endpoint, getPayload, successMessage) {
  const dataForm = document.getElementById(formId);
  dataForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorBox.textContent = "";
    const button = dataForm.querySelector("button");
    button.disabled = true;
    try {
      await fetchJson(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(getPayload(new FormData(dataForm))),
      });
      dataForm.reset();
      await loadPageData();
      document.getElementById("order-status").textContent = successMessage;
    } catch (error) {
      errorBox.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}

submitDataForm("product-form", "/products", (data) => ({
  name: data.get("name"),
  price: Number(data.get("price")),
  stock: Number(data.get("stock")),
}), "Товар добавлен в каталог.");
submitDataForm("supplier-form", "/suppliers", (data) => ({
  product_id: Number(data.get("product_id")),
  name: data.get("name"),
  unit_price: Number(data.get("unit_price")),
  risk: data.get("risk"),
  available_qty: Number(data.get("available_qty")),
}), "Поставщик добавлен для выбранного товара.");

document.getElementById("catalog-import-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const importForm = event.currentTarget;
  const button = importForm.querySelector("button");
  const status = document.getElementById("catalog-import-status");
  const data = new FormData(importForm);
  button.disabled = true;
  status.textContent = "Загружаем страницу каталога…";
  try {
    const result = await fetchJson("/products/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: String(data.get("url")).trim(),
        initial_stock: Number(data.get("initial_stock")),
      }),
    });
    status.textContent = `Добавлено товаров: ${result.imported_count}. Уже было в каталоге: ${result.skipped_count}.`;
    await loadPageData();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

async function initializePage() {
  try {
    await fetchJson("/auth/guest", { method: "POST" });
    const [health] = await Promise.all([
      fetchJson("/health"),
      loadPageData(),
    ]);
    document.getElementById("model-status").textContent = health.llm_enabled
      ? `Подключена модель ${health.llm_model}.`
      : "Модель не подключена: агент использует проверяемые расчёты по правилам. Для Gemma 4 задайте LLM_API_KEY и LLM_ENABLED=true.";
  } catch (error) {
    errorBox.textContent = error.message;
    document.getElementById("catalog").innerHTML = '<p class="muted">Не удалось загрузить каталог.</p>';
  }
}

initializePage();
