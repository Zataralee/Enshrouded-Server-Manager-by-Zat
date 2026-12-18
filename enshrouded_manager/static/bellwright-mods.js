(() => {
  const section = document.querySelector("#bellwrightMods");
  const list = document.querySelector("#bellwrightModList");
  const status = document.querySelector("#bellwrightModStatus");
  const upload = document.querySelector("#bellwrightModUpload");
  const workshop = document.querySelector("#bellwrightModWorkshop");
  const checkUpdates = document.querySelector("#bellwrightModCheckUpdates");
  const startupStatus = document.querySelector("#bellwrightModStartupStatus");
  const editor = document.querySelector("#bellwrightModConfig");
  const file = editor.elements.file;
  const content = editor.elements.content;
  const endpoint = "/api/bellwright/mods";
  let selected = "";
  let editing = "";
  let busy = false;
  let editorReady = false;
  let refreshNumber = 0;
  let updateResults = {};
  let checking = false;
  let renderedMods = [];

  const visible = () => section.classList.contains("active") && !section.classList.contains("hidden");
  const current = () => visible() && selectedInstanceId() === selected;
  const canEdit = () => current() && !!selected && !!selectedInstance().installed && !state.server?.running && state.server?.activity === "idle" && !state.server?.operation_pending;
  const query = (id, args = {}) => new URLSearchParams({instance_id: id, ...args});

  function updateButtons() {
    const disabled = busy || !canEdit();
    upload.querySelector("button").disabled = disabled;
    workshop.querySelector("button").disabled = disabled;
    checkUpdates.disabled = checking || busy || !current() || !selectedInstance().installed;
    editor.querySelector("button[type=submit]").disabled = disabled || !editorReady;
    list.querySelectorAll("button[data-changes-mod]").forEach(button => { button.disabled = disabled; });
  }

  function closeEditor() {
    editing = "";
    editorReady = false;
    editor.classList.add("hidden");
    content.value = "";
  }

  async function loadFile() {
    const instance = selected;
    const mod = editing;
    const name = file.value;
    editorReady = false;
    content.value = "";
    content.disabled = true;
    updateButtons();
    try {
      const result = await api(`${endpoint}/config?${query(instance, {mod_id: mod, file: name})}`);
      if (!current() || editing !== mod || file.value !== name) return;
      content.value = result.content;
      content.disabled = false;
      editorReady = true;
      updateButtons();
    } catch (error) {
      if (current()) status.textContent = error.message;
    }
  }

  function render(mods) {
    renderedMods = mods;
    list.replaceChildren();
    if (!mods.length) list.textContent = "No Bellwright mods installed.";
    for (const mod of mods) {
      const row = document.createElement("div");
      row.className = "panel";
      const title = document.createElement("strong");
      title.textContent = mod.name || mod.id;
      const detail = document.createElement("p");
      detail.textContent = mod.enabled ? "Enabled" : "Disabled";
      if (mod.workshop_id) {
        const result = updateResults[mod.id];
        const latest = result?.latest;
        const updateText = !result ? "Workshop · Update check available"
          : !latest ? "Workshop · Could not verify latest version"
          : mod.workshop_updated === latest ? "Workshop · Up to date"
          : mod.workshop_updated ? "Workshop · Update available"
          : "Workshop · Installed version needs verification";
        detail.textContent += ` · ${updateText}`;
        if (mod.workshop_installed_at) {
          detail.textContent += ` · Installed ${new Date(mod.workshop_installed_at * 1000).toLocaleString()}`;
        }
      } else {
        detail.textContent += " · Manual package";
      }
      const actions = document.createElement("div");
      actions.className = "actions";
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.dataset.changesMod = "";
      toggle.textContent = mod.enabled ? "Disable" : "Enable";
      toggle.onclick = () => mutate("enable", JSON.stringify({instance_id: selected, mod_id: mod.id, enabled: !mod.enabled}));
      actions.append(toggle);
      if (mod.config_files.length) {
        const configure = document.createElement("button");
        configure.type = "button";
        configure.textContent = "Configure";
        configure.onclick = () => {
          editing = mod.id;
          document.querySelector("#bellwrightModConfigTitle").textContent = `Configure ${mod.name || mod.id}`;
          file.replaceChildren(...mod.config_files.map(name =>
            new Option(name === "@server-settings" ? "Server settings (modsettings.json)" : name, name)));
          editor.classList.remove("hidden");
          loadFile();
        };
        actions.append(configure);
      } else if (!mod.host_required) {
        detail.textContent += " · No settings available yet. Some mods generate settings on first start.";
      }
      row.append(title, detail, actions);
      if (mod.host_required) {
        const host = document.createElement("p");
        host.textContent = "Village Pact also requires its matching Windows Host release and Steam platform mode.";
        row.append(host);
      }
      list.append(row);
    }
    updateButtons();
  }

  async function refresh() {
    const instance = selectedInstanceId() || "";
    if (!visible() || selected !== instance) {
      closeEditor();
      list.replaceChildren();
      selected = instance;
      status.textContent = "";
      updateResults = {};
      renderedMods = [];
    }
    if (!current()) return;
    startupStatus.textContent = state.server?.mod_update_message || "";
    updateButtons();
    if (busy) return;
    const request = ++refreshNumber;
    try {
      const result = await api(`${endpoint}?${query(instance)}`);
      if (current() && selected === instance && request === refreshNumber) render(result.mods);
    } catch (error) {
      if (current() && selected === instance) status.textContent = error.message;
    }
  }

  checkUpdates.addEventListener("click", async () => {
    if (checking || !current()) return;
    const instance = selected;
    checking = true;
    updateButtons();
    status.textContent = "Checking Steam Workshop for updates…";
    try {
      const result = await api(`${endpoint}/updates?${query(instance)}`);
      if (current() && selected === instance) {
        updateResults = result.updates;
        render(renderedMods);
        const count = renderedMods.filter(mod => {
          const current = updateResults[mod.id];
          return current?.latest && current.latest !== mod.workshop_updated;
        }).length;
        const unavailable = Object.values(updateResults).filter(item => item.status === "unavailable").length;
        status.textContent = `${count} Workshop mod(s) need an update or verification.` +
          (unavailable ? ` ${unavailable} could not be checked.` : "") +
          (count ? " Enabled mods will be updated before the next start." : "");
      }
    } catch (error) {
      if (current() && selected === instance) status.textContent = error.message;
    } finally {
      checking = false;
      updateButtons();
    }
  });

  async function mutate(route, body, zip = false) {
    if (busy || !canEdit()) return;
    const instance = selected;
    busy = true;
    ++refreshNumber;
    updateButtons();
    const downloading = route === "workshop";
    status.textContent = downloading ? "Downloading from Steam Workshop…" : zip ? "Uploading mod…" : "Saving changes…";
    try {
      const suffix = zip ? `?${query(instance)}` : "";
      const options = {method: "POST", body};
      if (zip) options.headers = {"Content-Type": "application/zip"};
      const result = await api(`${endpoint}/${route}${suffix}`, options);
      if (current() && selected === instance) {
        render(result.mods);
        status.textContent = zip || downloading ? "Mod installed and disabled." : "Changes saved. They apply on the next start.";
        if (zip) upload.reset();
        if (downloading) workshop.reset();
      }
    } catch (error) {
      if (current() && selected === instance) status.textContent = error.message;
    } finally {
      busy = false;
      updateButtons();
    }
  }

  upload.addEventListener("submit", event => {
    event.preventDefault();
    const packageFile = upload.elements.package.files[0];
    if (packageFile) mutate("upload", packageFile, true);
  });
  workshop.addEventListener("submit", event => {
    event.preventDefault();
    mutate("workshop", JSON.stringify({instance_id: selected, link: workshop.elements.link.value.trim()}));
  });
  editor.addEventListener("submit", event => {
    event.preventDefault();
    if (!editing || !editorReady) return;
    mutate("config", JSON.stringify({instance_id: selected, mod_id: editing, file: file.value, content: content.value}));
  });
  file.addEventListener("change", loadFile);
  document.querySelector("#bellwrightModCloseConfig").addEventListener("click", closeEditor);
  document.addEventListener("click", event => {
    if (event.target.closest('button[data-tab="bellwrightMods"]')) refresh();
  });
  window.bellwrightMods = {refresh};
})();
