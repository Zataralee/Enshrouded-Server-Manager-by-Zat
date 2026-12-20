(() => {
  const form = document.querySelector("#bellwrightWorldSettingsForm");
  const fields = document.querySelector("#bellwrightWorldSettingsFields");
  const status = document.querySelector("#bellwrightWorldSettingsStatus");
  const apply = form.querySelector('button[type="submit"]');
  const reload = document.querySelector("#bellwrightWorldSettingsRefresh");
  let context = "";
  let settings = [];
  let dirty = false;
  let busy = false;
  let request = 0;

  function group(name) {
    if (/raid|patrol|migration|threat/.test(name)) return "Raids and bandits";
    if (/village/.test(name)) return "Villages";
    if (/damage|requirements/.test(name)) return "Combat";
    return "Survival and progression";
  }

  function render(rules) {
    settings = rules;
    fields.replaceChildren();
    const groups = new Map();
    for (const setting of rules) {
      const category = group(setting.name);
      if (!groups.has(category)) {
        const section = document.createElement("fieldset");
        section.className = "form-grid";
        const legend = document.createElement("legend");
        legend.textContent = category;
        section.append(legend);
        fields.append(section);
        groups.set(category, section);
      }
      const label = document.createElement("label");
      label.textContent = setting.label;
      const input = document.createElement(setting.kind === "enum" || setting.kind === "bool" ? "select" : "input");
      input.name = setting.name;
      if (setting.kind === "enum" || setting.kind === "bool") {
        const options = setting.kind === "bool" ? [true, false] : setting.options;
        for (const option of options) input.add(new Option(typeof option === "boolean" ? (option ? "Enabled" : "Disabled") : option, option));
      } else {
        input.type = "number";
        input.min = setting.min;
        input.max = setting.max;
        input.step = "any";
        input.required = true;
      }
      input.value = String(setting.value);
      const hint = document.createElement("small");
      hint.textContent = `Default ${setting.default}${setting.kind === "number" ? ` · ${setting.min}–${setting.max}` : ""}`;
      label.append(input, hint);
      groups.get(category).append(label);
    }
    dirty = false;
    apply.disabled = true;
  }

  async function refresh(force = false) {
    const instance = selectedInstance();
    const server = state.server || {};
    const available = instance.game === "bellwright" && can("settings") && server.save_available;
    const nextContext = `${selectedInstanceId()}:${server.pid || ""}:${available}`;
    if (context !== nextContext) {
      context = nextContext;
      request++;
      busy = false;
      render([]);
      status.textContent = available ? "Refresh to load settings." : "Start Bellwright from ESM-Z to manage its world settings.";
    }
    if (!document.querySelector("#bellwrightWorldSettings").classList.contains("active")) return;
    reload.disabled = !available || busy;
    if (!available || busy || (!force && (settings.length || dirty))) return;
    if (dirty && !confirm("Discard unsaved world settings changes?")) return;
    const token = ++request;
    const id = selectedInstanceId();
    busy = true;
    reload.disabled = true;
    apply.disabled = true;
    status.textContent = "Loading live settings…";
    try {
      const result = await api(`/api/bellwright/world-settings?instance_id=${encodeURIComponent(id)}`);
      if (token !== request || id !== selectedInstanceId()) return;
      render(result.settings);
      status.textContent = "Current world settings loaded.";
    } catch (error) {
      if (token === request) status.textContent = error.message;
    } finally {
      if (token === request) {
        busy = false;
        reload.disabled = false;
        apply.disabled = !dirty;
      }
    }
  }

  function changes() {
    return Object.fromEntries(settings.flatMap(setting => {
      const input = form.elements[setting.name];
      const value = setting.kind === "number" ? input.valueAsNumber : setting.kind === "bool" ? input.value === "true" : input.value;
      return value === setting.value ? [] : [[setting.name, value]];
    }));
  }

  form.addEventListener("input", () => {
    dirty = Object.keys(changes()).length > 0;
    apply.disabled = busy || !dirty;
  });
  reload.addEventListener("click", () => refresh(true));
  document.querySelector("#openBellwrightWorldSettings").addEventListener("click", () => activateTab("bellwrightWorldSettings"));
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy || !dirty || !context.startsWith(`${selectedInstanceId()}:`) || !form.reportValidity()) return;
    const id = selectedInstanceId();
    const token = ++request;
    const patch = changes();
    busy = true;
    apply.disabled = true;
    reload.disabled = true;
    for (const input of fields.querySelectorAll("input, select")) input.disabled = true;
    status.textContent = "Applying changes and saving world…";
    try {
      const result = await api("/api/bellwright/world-settings", {method: "POST", body: JSON.stringify({instance_id: id, changes: patch})});
      if (token !== request || id !== selectedInstanceId()) return;
      render(result.settings);
      status.textContent = "World settings applied and save confirmed.";
    } catch (error) {
      if (token === request) status.textContent = error.message;
    } finally {
      if (token === request) {
        busy = false;
        reload.disabled = false;
        apply.disabled = !dirty;
        for (const input of fields.querySelectorAll("input, select")) input.disabled = false;
      }
    }
  });
  window.bellwrightWorldSettings = {refresh, dirty: () => dirty};
})();
