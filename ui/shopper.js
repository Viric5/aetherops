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
    throw new Error(body.detail || `Request failed (${response.status})`);
  }
  return response.json();
}

function renderRecommendation(item, index) {
  const budgetFact = item.within_budget === null
    ? ""
    : `<span class="fact ${item.within_budget ? "" : "warn"}">${item.within_budget ? "WITHIN BUDGET" : "OVER BUDGET"}</span>`;
  const stockFact = item.shortage
    ? `<span class="fact warn">${item.available_stock} IN STOCK · ${item.shortage} TO SOURCE</span>`
    : `<span class="fact">${item.available_stock} IN STOCK</span>`;
  return `<article class="recommendation ${index === 0 ? "top-pick" : ""}">
    <div class="recommendation-head">
      <div>${index === 0 ? '<span class="pick-label">TOP MATCH</span>' : ""}
        <h3>${escapeHtml(item.name)}</h3>
      </div>
      <div class="price">€${Number(item.total_price).toFixed(2)}
        <small>€${Number(item.unit_price).toFixed(2)} / unit</small>
      </div>
    </div>
    <div class="facts"><span class="fact">${item.quantity} UNITS</span>${budgetFact}${stockFact}</div>
    <p class="reason">${escapeHtml(item.reason)}</p>
    <button class="buy-button" type="button" data-product-id="${item.product_id}" data-quantity="${item.quantity}">
      Send through purchase checks ↗
    </button>
  </article>`;
}

function renderAdvice(advice) {
  document.getElementById("answer-title").textContent = advice.needs_clarification
    ? "One detail would improve this match"
    : "Here is your best fit";
  document.getElementById("answer-copy").textContent = advice.notice
    ? `${advice.response} ${advice.notice}`
    : advice.response;
  const badge = document.getElementById("mode-badge");
  badge.textContent = advice.response_source === "llm" ? "AI EXPLANATION" : "LOCAL ANALYSIS";
  badge.classList.toggle("ai", advice.response_source === "llm");
  results.innerHTML = advice.recommendations.length
    ? advice.recommendations.map(renderRecommendation).join("")
    : '<p class="muted">There are no products in the catalog yet.</p>';
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.textContent = "";
  submitButton.disabled = true;
  submitButton.textContent = "Comparing options…";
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
    submitButton.innerHTML = 'Find the best fit <span>↗</span>';
  }
});

results.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-product-id]");
  if (!button) return;
  const status = document.getElementById("order-status");
  const customerId = Number(document.getElementById("customer").value);
  if (!customerId) {
    status.textContent = "Choose who this purchase is for first.";
    return;
  }
  button.disabled = true;
  status.textContent = "Starting the purchasing workflow…";
  try {
    const order = await fetchJson("/orders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        customer_id: customerId,
        items: [{
          product_id: Number(button.dataset.productId),
          quantity: Number(button.dataset.quantity),
        }],
      }),
    });
    status.innerHTML = `Workflow #${order.workflow_id} started. <a href="/">View agent decisions ↗</a>`;
  } catch (error) {
    status.textContent = error.message;
    button.disabled = false;
  }
});

async function loadPageData() {
  try {
    const [customers, products] = await Promise.all([
      fetchJson("/customers"),
      fetchJson("/products"),
    ]);
    document.getElementById("customer").innerHTML = customers
      .map((item) => `<option value="${item.id}">${escapeHtml(item.name)}</option>`)
      .join("");
    document.getElementById("catalog").innerHTML = products.length
      ? products.map((item) => `<div class="catalog-item">
          <div><strong>${escapeHtml(item.name)}</strong><small>${item.stock} UNITS ON HAND</small></div>
          <b>€${Number(item.price).toFixed(2)}</b>
        </div>`).join("")
      : '<p class="muted">The catalog is empty.</p>';
  } catch (error) {
    errorBox.textContent = error.message;
    document.getElementById("catalog").innerHTML = '<p class="muted">Catalog could not be loaded.</p>';
  }
}

async function initializePage() {
  try {
    await fetchJson("/auth/guest", { method: "POST" });
    await loadPageData();
  } catch (error) {
    errorBox.textContent = error.message;
  }
}

initializePage();
