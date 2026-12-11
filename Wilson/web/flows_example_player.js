(() => {
  "use strict";

  const durations = [1250, 1650, 2250];
  const phaseLabels = ["input", "process", "output"];
  const byId = id => document.getElementById(`flow-example-${id}`);

  function create({ motion, onComplete, onManual }) {
    const { ui, nodes } = window.RQ1_HYBRID_FLOW_EXAMPLES;
    const scenes = window.RQ1_FLOW_EXAMPLE_SVG;
    const slot = document.getElementById("flow-node-example");
    const player = byId("player");
    const visual = byId("visual");
    const playButton = byId("play");
    const expandButton = byId("expand");
    const dialog = byId("dialog");
    const phaseButtons = [...byId("steps").querySelectorAll("[data-phase]")];
    let locale;
    let labels;
    let example;
    let identity;
    let phase = 2;
    let status = "ready";
    let timer;
    let startedAt;
    let remaining;

    function labelButton(button, label) {
      button.title = label;
      button.setAttribute("aria-label", label);
    }

    function updateControls() {
      for (const [index, button] of phaseButtons.entries()) {
        button.textContent = labels[phaseLabels[index]];
        button.setAttribute("aria-pressed", String(index === phase));
        button.dataset.complete = String(index < phase);
      }
      const action = status === "playing" ? "pause" : status === "paused" ? "resume" : "replay";
      labelButton(playButton, labels[action]);
      playButton.disabled = motion.matches;
      byId("play-icon").textContent = { pause: "Ⅱ", resume: "▶", replay: "↻" }[action];
    }

    function display(index, reducedMotion = motion.matches) {
      phase = index;
      const svg = visual.querySelector("svg");
      svg.dataset.paused = "false";
      svg.unpauseAnimations?.();
      scenes.animate(svg, phase, { reducedMotion });
      byId("caption").textContent = example.steps[phase][locale];
      updateControls();
    }

    function runPhase() {
      startedAt = performance.now();
      timer = setTimeout(() => {
        if (phase < durations.length - 1) {
          display(phase + 1);
          remaining = durations[phase];
          runPhase();
        } else {
          status = "ready";
          updateControls();
          onComplete();
        }
      }, remaining);
    }

    function play({ restart = false } = {}) {
      if (motion.matches || (status === "playing" && !restart)) return;
      clearTimeout(timer);
      const resume = status === "paused" && !restart;
      status = "playing";
      if (resume) {
        const svg = visual.querySelector("svg");
        svg.dataset.paused = "false";
        svg.unpauseAnimations?.();
        updateControls();
      } else {
        display(0);
        remaining = durations[0];
      }
      runPhase();
    }

    function pause() {
      if (status !== "playing") return;
      clearTimeout(timer);
      remaining = Math.max(0, remaining - (performance.now() - startedAt));
      status = "paused";
      const svg = visual.querySelector("svg");
      svg.dataset.paused = "true";
      svg.pauseAnimations?.();
      updateControls();
    }

    function show({ method, key, title, language, basis, timing, autoplay, restart }) {
      const source = window.RQ1_FLOW_METHOD_EXAMPLES[method]?.[key] ?? nodes[key];
      const variants = [basis, timing].filter(value => source.variants?.[value]);
      const next = [method, key, language, ...variants].join(":");
      if (identity === next) {
        if (restart) play({ restart: true });
        return;
      }

      clearTimeout(timer);
      identity = next;
      locale = language;
      labels = ui[locale];
      example = Object.assign({}, source, ...variants.map(value => source.variants[value]));
      status = "ready";
      byId("title").textContent = labels.title;
      byId("sample").textContent = labels.sample;
      byId("dialog-title").textContent = title;
      byId("close").textContent = labels.close;
      labelButton(expandButton, labels.expand);
      const start = autoplay && !motion.matches ? 0 : 2;
      visual.innerHTML = scenes.render(example, {
        ...labels,
        title: `${labels.title} · ${title}`,
        process: example.action?.[locale] ?? labels.process
      }, { id: "flow-example-scene", phase: start, reducedMotion: start === 2 });
      slot.hidden = false;
      if (autoplay && !motion.matches) play({ restart: true });
      else display(start, true);
    }

    byId("steps").addEventListener("click", event => {
      const button = event.target.closest("[data-phase]");
      if (!button) return;
      onManual();
      clearTimeout(timer);
      status = "ready";
      display(Number(button.dataset.phase));
    });
    playButton.addEventListener("click", () => {
      onManual();
      if (status === "playing") pause();
      else play();
    });
    expandButton.addEventListener("click", () => {
      onManual();
      expandButton.hidden = true;
      byId("dialog-body").append(player);
      dialog.showModal();
      if (status !== "paused") play({ restart: true });
    });
    dialog.addEventListener("close", () => {
      slot.append(player);
      expandButton.hidden = false;
      expandButton.focus({ preventScroll: true });
    });
    dialog.addEventListener("click", event => {
      if (event.target === dialog) dialog.close();
    });
    motion.addEventListener("change", () => {
      if (!identity) return;
      if (motion.matches) {
        clearTimeout(timer);
        status = "ready";
        display(phase, true);
      } else updateControls();
    });
    return { show, play, pause, ui };
  }

  window.RQ1_FLOW_EXAMPLE_PLAYER = { create };
})();
