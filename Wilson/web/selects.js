/* Bootstrap menu presentation for the existing single-choice research controls.
   The native select remains the source of truth, so all existing change handlers work. */
(() => {
  "use strict";
  const controls = new WeakMap();
  let scheduled = false;
  let serial = 0;
  function labelFor(select) {
    const label = select.closest("label") || select.labels?.[0];
    const text = label?.querySelector(":scope > span")?.textContent.trim() ||
      (label && !label.contains(select) ? label.textContent.trim() : "");
    return text || select.getAttribute("aria-label") || "";
  }
  function optionsOf(select) { return Array.from(select.options).filter((option) => !option.hidden); }
  function createControl(select) {
    const wrapper = document.createElement("div");
    wrapper.className = "dropdown rq1-choice";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "btn dropdown-toggle rq1-choice-toggle";
    toggle.id = `rq1-choice-${++serial}`;
    toggle.setAttribute("data-bs-toggle", "dropdown");
    toggle.setAttribute("data-bs-boundary", "viewport");
    toggle.setAttribute("aria-haspopup", "menu");
    toggle.setAttribute("aria-expanded", "false");
    const caption = document.createElement("span");
    caption.className = "rq1-choice-text";
    toggle.append(caption);
    const menu = document.createElement("div");
    menu.className = "dropdown-menu rq1-choice-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-labelledby", toggle.id);
    wrapper.append(toggle, menu);
    select.insertAdjacentElement("afterend", wrapper);
    select.classList.add("rq1-native-select");
    select.hidden = true;
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    const state = { wrapper, toggle, caption, menu, signature: null };
    controls.set(select, state);
    function change(value) {
      const id = select.id;
      window.bootstrap.Dropdown.getInstance(toggle)?.hide();
      if (select.value !== value) {
        select.value = value;
        select.dispatchEvent(new Event("change", { bubbles: true }));
      }
      requestAnimationFrame(() => {
        enhanceAll();
        const current = id ? document.getElementById(id) : select;
        controls.get(current)?.toggle.focus({ preventScroll: true });
      });
    }
    menu.addEventListener("click", (event) => {
      const item = event.target.closest("[data-choice-value]");
      if (!item || item.disabled) return;
      event.preventDefault();
      event.stopPropagation();
      change(item.dataset.choiceValue);
    });
    select.addEventListener("change", () => { if (select.isConnected) sync(select, state); });
    return state;
  }
  function sync(select, state) {
    const options = optionsOf(select);
    const signature = JSON.stringify(options.map((option) => [option.value, option.label, option.disabled]));
    if (signature !== state.signature) {
      state.menu.replaceChildren();
      for (const option of options) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "dropdown-item rq1-choice-option";
        item.dataset.choiceValue = option.value;
        item.setAttribute("role", "menuitemradio");
        item.disabled = option.disabled;
        const check = document.createElement("span");
        check.className = "rq1-choice-check";
        check.textContent = "✓";
        check.setAttribute("aria-hidden", "true");
        const text = document.createElement("span");
        text.className = "rq1-choice-option-text";
        text.textContent = option.label;
        item.append(check, text);
        state.menu.append(item);
      }
      state.signature = signature;
    }
    const selected = select.selectedOptions[0]?.label || "";
    if (state.caption.textContent !== selected) state.caption.textContent = selected;
    const label = labelFor(select);
    state.toggle.title = selected;
    state.toggle.setAttribute("aria-label", label ? `${label}: ${selected}` : selected);
    state.toggle.disabled = select.disabled;
    for (const item of state.menu.children) {
      const checked = item.dataset.choiceValue === select.value;
      item.classList.toggle("is-selected", checked);
      item.setAttribute("aria-checked", String(checked));
    }
  }
  function enhanceAll() {
    if (!window.bootstrap?.Dropdown) return;
    document.querySelectorAll("select:not([multiple])").forEach((select) => {
      const state = controls.get(select) || createControl(select);
      sync(select, state);
    });
    document.querySelectorAll('input[type="checkbox"], input[type="radio"]').forEach((input) => input.classList.add("form-check-input"));
  }
  function scheduleEnhance() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => { scheduled = false; enhanceAll(); });
  }
  window.enhanceRQ1Selects = enhanceAll;
  function start() {
    // Gallery, classification and explorer rerender dynamically; reapply only when
    // new selects (or native options) enter the DOM. Do not observe attribute updates.
    new MutationObserver((records) => {
      if (records.some((record) => Array.from(record.addedNodes).some((node) => node.nodeType === 1 &&
          (node.matches("select,option,input[type='checkbox'],input[type='radio']") || node.querySelector("select,input[type='checkbox'],input[type='radio']"))))) scheduleEnhance();
    }).observe(document.body, { childList: true, subtree: true });
    enhanceAll();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
  else start();
})();
