// Copy-to-clipboard for any button with data-copy-target="<css selector>".
// Delegated, so it also works on buttons htmx swaps in later.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-target]");
  if (!button) return;
  const source = document.querySelector(button.dataset.copyTarget);
  if (!source) return;
  // Change only the label, so an icon next to it stays.
  const target = button.querySelector("[data-copy-label]") || button;
  const label = target.textContent;
  try {
    await navigator.clipboard.writeText(source.innerText);
    target.textContent = "Copied";
  } catch {
    target.textContent = "Copy failed";
  }
  setTimeout(() => { target.textContent = label; }, 1500);
});

// Readable error panels when no server panel can arrive (PAR-149). Server errors are
// HTML panels and swap in as usual; these cover a request that times out (htmx-config
// `timeout` in base.html), a server that cannot be reached, and an error response
// that is not one of ours (e.g. a proxy's plain-text 502). The panel is the server's
// own markup, cloned from <template id="client-error">. Elements marked
// data-quiet-errors (the domain picker's background load) keep what they show.
const CLIENT_ERRORS = {
  timeout: [
    "No answer from the server",
    "Nothing came back after {seconds} s. The model or the database may be slow or down; try again.",
  ],
  unreachable: [
    "Can't reach the Parlance server",
    "The request did not get through. Check that the server is still running, then try again.",
  ],
  foreign: [
    "Unexpected error response",
    "The server answered with HTTP {status} and no explanation. Try again; if it keeps happening, check the server log.",
  ],
};

function showClientError(detail, kind, values = {}) {
  const elt = detail.elt;
  if (!elt || elt.closest("[data-quiet-errors]")) return;
  const template = document.getElementById("client-error");
  const target = detail.target || elt;
  if (!template || !target) return;
  const panel = template.content.firstElementChild.cloneNode(true);
  const [title, message] = CLIENT_ERRORS[kind];
  const fill = (text) => text.replace(/\{(\w+)\}/g, (_, key) => String(values[key] ?? ""));
  panel.querySelector("h3").textContent = fill(title);
  panel.querySelector("p").textContent = fill(message);
  target.replaceChildren(panel);
}

document.addEventListener("htmx:timeout", (event) => {
  const seconds = Math.round((window.htmx?.config.timeout || 0) / 1000);
  showClientError(event.detail, "timeout", { seconds });
});

document.addEventListener("htmx:sendError", (event) => {
  showClientError(event.detail, "unreachable");
});

document.addEventListener("htmx:beforeSwap", (event) => {
  const xhr = event.detail.xhr;
  if (xhr.status < 400) return;
  const type = xhr.getResponseHeader("content-type") || "";
  if (type.startsWith("text/html")) return; // our readable panel: let it swap
  event.detail.shouldSwap = false;
  showClientError(event.detail, "foreign", { status: xhr.status });
});

// Seconds elapsed, in any [data-elapsed] inside the element making a request (e.g.
// "Translating… 12 s"), so a long translation visibly keeps going.
const elapsedTimers = new WeakMap();

document.addEventListener("htmx:beforeRequest", (event) => {
  const counters = event.detail.elt.querySelectorAll("[data-elapsed]");
  if (!counters.length) return;
  const started = Date.now();
  const tick = () => {
    const seconds = Math.floor((Date.now() - started) / 1000);
    counters.forEach((counter) => { counter.textContent = seconds ? `${seconds} s` : ""; });
  };
  tick();
  elapsedTimers.set(event.detail.elt, setInterval(tick, 1000));
});

document.addEventListener("htmx:afterRequest", (event) => {
  const timer = elapsedTimers.get(event.detail.elt);
  if (timer === undefined) return;
  clearInterval(timer);
  elapsedTimers.delete(event.detail.elt);
});
