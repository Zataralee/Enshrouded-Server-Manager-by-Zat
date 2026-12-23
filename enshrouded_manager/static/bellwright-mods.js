(() => {
  const section = document.querySelector("#bellwrightMods");
  const list = document.querySelector("#bellwrightModList");
  const status = document.querySelector("#bellwrightModStatus");
  const upload = document.querySelector("#bellwrightModUpload");
  const workshop = document.querySelector("#bellwrightModWorkshop");
  const checkUpdates = document.querySelector("#bellwrightModCheckUpdates");
  const startupStatus = document.querySelector("#bellwrightModStartupStatus");
  const pactStatus = document.querySelector("#bellwrightVillagePactStatus");
  const pactDetails = document.querySelector("#bellwrightVillagePactDetails");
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

  const timeLabel = seconds => seconds ? new Date(seconds * 1000).toLocaleString() : "Unavailable";
  const bytesLabel = bytes => bytes == null ? "Unknown" : `${bytes.toLocaleString()} bytes`;

  function renderPact(data) {
    const {state: readiness, running, host, workshop, bridge, network, log_times: logs} = data;
    const labels = {
      ready: "Ready · Host reported the bridge ready",
      loading: "Loading · Waiting for the Host to report readiness",
      error: "Needs attention · Check installation or runtime diagnostics below",
      warning: "Warning · Host reports a payload or display limitation",
      stale: running ? "Stale · Current readiness has not been recently observed" : "Stopped · Last observed diagnostics",
      off: "Off · Village rules are disabled in this world",
      unknown: running ? "Readiness unavailable" : "Stopped · No runtime diagnostics available",
    };
    const summary = labels[readiness] || "Readiness unavailable";
    if (pactStatus.textContent !== summary) pactStatus.textContent = summary;
    pactStatus.dataset.state = readiness;
    const rows = [];
    function row(label, value, wide = false) {
      const item = document.createElement("div");
      if (wide) item.className = "wide";
      const title = document.createElement("strong");
      const description = document.createElement("div");
      title.textContent = label;
      description.textContent = value;
      item.append(title, description);
      rows.push(item);
    }
    row("Workshop client", workshop.present
      ? `${workshop.enabled ? "Enabled" : "Disabled"} · ${workshop.version || "Version unknown"}${workshop.workshop_updated ? ` · Workshop revision ${timeLabel(workshop.workshop_updated)}` : ""}`
      : "Package not detected. Install the matching Village Pact Workshop client on the server.");
    const enabledLabel = value => value == null ? "enablement unknown" : value ? "enabled" : "disabled";
    row("Windows Host", host.present
      ? `${host.version || "Version unknown"} · ${enabledLabel(host.enabled)}`
      : "Host scripts not detected. Install the matching Windows Host package separately.");
    row("Native component", host.native_present ? `Detected · ${enabledLabel(host.native_enabled)}` : "Native DLL not detected.");
    row("Bridge observation", bridge.observed_at
      ? `${bridge.status} · ${timeLabel(bridge.observed_at)} · ${bridge.source === "ue4ss" ? "UE4SS log" : "Host log"}${bridge.version ? ` · Loaded Host ${bridge.version}` : ""}`
      : "No matching startup or bridge event found in the recent Host log.");
    if (bridge.payload) {
      const {total, fields, at} = bridge.payload;
      row("Raw panel payload", `${bytesLabel(total)} · ${timeLabel(at)}${total > 140000 ? " · Above the repair's raw-byte compaction threshold" : ""}`);
      row("Payload fields", Object.entries(fields).map(([name, bytes]) => `${name}: ${bytesLabel(bytes)}`).join(" · "), true);
    } else {
      row("Raw panel payload", "No measurement recorded in the recent startup log.");
    }
    if (bridge.compaction) {
      row("Last stock compaction", bridge.compaction.restored ? `Localized item paths restored · ${timeLabel(bridge.compaction.at)}`
        : `${bytesLabel(bridge.compaction.before)} → ${bytesLabel(bridge.compaction.after)} · ${timeLabel(bridge.compaction.at)}`);
    }
    if (bridge.geometry) {
      const geometry = bridge.geometry;
      row("Candidate map geometry", `Points ${geometry.points_shown}/${geometry.points_total} · Dots ${geometry.dots_shown}/${geometry.dots_total} · Runs ${geometry.runs_shown}/${geometry.runs_total} · ${timeLabel(geometry.at)}`);
    }
    if (bridge.actor_size) {
      const size = bridge.actor_size;
      row("Actor-wide size estimate", `${bytesLabel(size.retained_est)} retained · ${bytesLabel(size.candidate_est)} candidate · ${bytesLabel(size.limit)} Host guard ceiling · ${timeLabel(size.at)}`);
      row("Host payload guard", `${size.outcome.replaceAll("_", " ")} · Warning threshold ${bytesLabel(size.warn)} · Reserve ${bytesLabel(size.reserve)} · High-water ${bytesLabel(size.high_water)}`);
      row("Candidate sections", `Panel: ${bytesLabel(size.panel_est)} estimated (${bytesLabel(size.panel_raw)} raw) · Area: ${bytesLabel(size.area_est)} estimated · Notices: ${bytesLabel(size.notice_est)} estimated`);
      if (Object.keys(bridge.actor_fields).length) {
        const disclosure = document.createElement("details");
        disclosure.open = !!pactDetails.querySelector("details")?.open;
        const heading = document.createElement("summary");
        heading.textContent = "Candidate actor fields";
        const values = document.createElement("div");
        values.textContent = Object.entries(bridge.actor_fields).map(([field, entry]) => `${field}: ${entry.count.toLocaleString()} entries, ${bytesLabel(entry.raw)} raw, ${bytesLabel(entry.estimated)} estimated`).join(" · ");
        disclosure.append(heading, values);
        rows.push(disclosure);
      }
    }
    if (Object.keys(bridge.guard_health).length) {
      row("Guard health", Object.entries(bridge.guard_health).map(([section, event]) => `${section.replaceAll("_", " ")}: ${event.state.replaceAll("_", " ")} (${timeLabel(event.at)})`).join(" · "), true);
    }
    row("Oversized network bunches", !logs.game ? "Game log unavailable" : network.last
      ? `${network.count} in examined log window · Last ${timeLabel(network.last.at)} · ${bytesLabel(network.last.size)} / ${bytesLabel(network.last.limit)} limit${network.last.village_pact ? " · Village Pact actor" : " · Instance-wide warning"}`
      : "None found in examined log window.");
    row("Last log writes", `Host: ${timeLabel(logs.host)} · UE4SS: ${timeLabel(logs.ue4ss)} · Game: ${timeLabel(logs.game)}`, true);
    const note = document.createElement("p");
    note.className = "form-note";
    note.textContent = "Reads up to the latest 512 KiB of each server log. A log quiet for 15 minutes may show stale readiness. Raw panel bytes exclude network serialization overhead. Client receipt and package compatibility require separate verification.";
    pactDetails.replaceChildren(...rows, note);
  }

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
      pactStatus.textContent = "Checking Village Pact…";
      pactStatus.dataset.state = "loading";
      pactDetails.replaceChildren();
    }
    if (!current()) return;
    startupStatus.textContent = state.server?.mod_update_message || "";
    updateButtons();
    if (busy) return;
    const request = ++refreshNumber;
    const pactRequest = api(`${endpoint}/village-pact?${query(instance)}`).then(data => {
      if (current() && selected === instance && request === refreshNumber) renderPact(data);
    }).catch(() => {
      if (current() && selected === instance && request === refreshNumber) {
        pactStatus.textContent = "Village Pact diagnostics unavailable. Retrying on refresh.";
        pactStatus.dataset.state = "error";
        pactDetails.replaceChildren();
      }
    });
    try {
      const result = await api(`${endpoint}?${query(instance)}`);
      if (current() && selected === instance && request === refreshNumber) render(result.mods);
    } catch (error) {
      if (current() && selected === instance) status.textContent = error.message;
    }
    await pactRequest;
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
