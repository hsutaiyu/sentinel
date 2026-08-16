// Sentinel PWA dashboard — talks to the /api endpoints, gated by a shared key.

// Register the service worker so the app is installable / add-to-home-screen.
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/service-worker.js").catch(() => {});
}

// The dashboard key is stored locally after the first prompt.
function getKey() {
  let key = localStorage.getItem("sentinel_key");
  if (!key) {
    key = window.prompt("Enter the Sentinel dashboard key:") || "";
    if (key) localStorage.setItem("sentinel_key", key);
  }
  return key;
}

function authHeaders() {
  return { "X-Sentinel-Key": getKey() };
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { ...(opts.headers || {}), ...authHeaders() },
  });
  if (res.status === 401) {
    localStorage.removeItem("sentinel_key");
    throw new Error("Unauthorized — key cleared, reload to re-enter.");
  }
  return res;
}

async function loadWatchlist() {
  const el = document.getElementById("watchlist");
  try {
    const items = await (await api("/api/watchlist")).json();
    if (!items.length) {
      el.innerHTML = '<div class="empty">No symbols yet. Add one below.</div>';
      return;
    }
    el.innerHTML = items
      .map(
        (i) => `<div class="row">
          <span class="sym">${i.symbol}</span>
          <button class="ghost" data-id="${i.id}">Remove</button>
        </div>`
      )
      .join("");
    el.querySelectorAll("button[data-id]").forEach((b) =>
      b.addEventListener("click", async () => {
        await api(`/api/watchlist/${b.dataset.id}`, { method: "DELETE" });
        loadWatchlist();
      })
    );
  } catch (e) {
    el.innerHTML = `<div class="empty">${e.message}</div>`;
  }
}

async function loadLogs() {
  const el = document.getElementById("logs");
  try {
    const logs = await (await api("/api/logs")).json();
    if (!logs.length) {
      el.innerHTML = '<div class="empty">No alerts yet.</div>';
      return;
    }
    el.innerHTML = logs
      .map(
        (l) => `<div class="log">
          <div class="msg">${l.message}</div>
          <div class="meta">${l.symbol} · ${l.rule} · ${new Date(l.at).toLocaleString()}</div>
        </div>`
      )
      .join("");
  } catch (e) {
    el.innerHTML = `<div class="empty">${e.message}</div>`;
  }
}

document.getElementById("add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("symbol");
  const body = new FormData();
  body.append("symbol", input.value);
  await api("/api/watchlist", { method: "POST", body });
  input.value = "";
  loadWatchlist();
});

loadWatchlist();
loadLogs();
setInterval(loadLogs, 15000);
