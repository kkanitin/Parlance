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
