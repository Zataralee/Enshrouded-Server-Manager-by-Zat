(() => {
  const tab = document.querySelector("#bellwrightFiles");
  const list = document.querySelector("#bellwrightFilesList");
  const form = document.querySelector("#bellwrightFilesEditor");
  const status = document.querySelector("#bellwrightFilesStatus");
  const up = document.querySelector("#bellwrightFilesUp");
  const upload = document.querySelector("#bellwrightFilesUpload");
  const download = document.querySelector("#bellwrightFilesDownload");
  const picker = document.querySelector("#bellwrightFilesPicker");
  const endpoint = "/api/bellwright/files";
  let instance = "";
  let directory = "";
  let opened = null;
  let selectedFile = null;
  let request = 0;
  let saving = false;
  let entries = [];
  let folderReady = false;

  const visible = () => tab.classList.contains("active") && !tab.classList.contains("hidden");
  const current = () => visible() && instance === selectedInstanceId();

  function updateEditor() {
    const canSave = current() && opened?.editable && !state.server?.running && !saving;
    form.elements.content.readOnly = !canSave;
    form.querySelector("button[type=submit]").disabled = !canSave;
    upload.disabled = !current() || !folderReady || state.server?.running || saving;
    download.disabled = !current() || !selectedFile;
  }

  function selectFile(entry, button) {
    ++request;
    list.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
    button.setAttribute("aria-pressed", "true");
    selectedFile = entry;
    opened = null;
    form.elements.content.value = "";
    form.classList.add("hidden");
    status.textContent = "";
    updateEditor();
    if (entry.previewable) open(entry.path);
  }

  async function open(path) {
    const id = instance;
    const number = ++request;
    status.textContent = "Opening…";
    try {
      const result = await api(`${endpoint}?${new URLSearchParams({instance_id: id, path})}`);
      if (!current() || id !== instance || number !== request) return;
      if (result.entries) {
        directory = result.path;
        entries = result.entries;
        folderReady = true;
        selectedFile = null;
        document.querySelector("#bellwrightFilesPath").textContent = directory || "Server folder";
        up.disabled = !directory;
        list.replaceChildren();
        if (!result.entries.length) list.textContent = "This folder is empty.";
        for (const entry of entries) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = entry.name + (entry.folder ? "/" : "");
          if (entry.folder) {
            button.onclick = () => open(entry.path);
          } else {
            button.setAttribute("aria-pressed", "false");
            button.onclick = () => selectFile(entry, button);
          }
          list.append(button);
        }
        opened = null;
        form.classList.add("hidden");
      } else {
        opened = result;
        document.querySelector("#bellwrightFilesTitle").textContent = result.path.split("/").at(-1);
        form.elements.content.value = result.text;
        form.classList.remove("hidden");
      }
      status.textContent = "";
      updateEditor();
    } catch (error) {
      if (current() && id === instance && number === request) status.textContent = error.message;
    }
  }

  function refresh() {
    const selected = visible() ? selectedInstanceId() || "" : "";
    if (selected !== instance) {
      instance = selected;
      directory = "";
      entries = [];
      folderReady = false;
      selectedFile = null;
      opened = null;
      form.elements.content.value = "";
      form.classList.add("hidden");
      list.replaceChildren();
      status.textContent = "";
      if (instance) open("");
    }
    updateEditor();
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!current() || !opened?.editable || state.server?.running || saving) return;
    const id = instance;
    const file = opened;
    const text = form.elements.content.value;
    saving = true;
    updateEditor();
    try {
      const result = await api(endpoint, {method: "POST", body: JSON.stringify({
        instance_id: id, path: file.path, revision: file.revision, text,
      })});
      if (current() && id === instance && opened === file) {
        opened = result;
        status.textContent = "Configuration saved.";
      }
    } catch (error) {
      if (current() && id === instance) status.textContent = error.message;
    } finally {
      saving = false;
      updateEditor();
    }
  });

  upload.onclick = () => picker.click();
  download.onclick = () => {
    if (!current() || !selectedFile) return;
    const link = document.createElement("a");
    link.href = `${endpoint}/download?${new URLSearchParams({instance_id: instance, path: selectedFile.path})}`;
    link.download = selectedFile.name;
    link.click();
  };
  picker.onchange = async () => {
    const file = picker.files[0];
    picker.value = "";
    if (!file || upload.disabled) return;
    const id = instance;
    const targetDirectory = directory;
    const exists = entries.some(entry => !entry.folder && entry.name.toLowerCase() === file.name.toLowerCase());
    if (exists && !confirm(`Replace ${file.name} in this folder?`)) return;
    const query = new URLSearchParams({instance_id: id, directory: targetDirectory, name: file.name, replace: exists ? "1" : "0"});
    saving = true;
    updateEditor();
    status.textContent = `Uploading ${file.name}…`;
    try {
      await api(`${endpoint}/upload?${query}`, {
        method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file,
      });
      if (current() && directory === targetDirectory) {
        await open(targetDirectory);
        if (current() && directory === targetDirectory) status.textContent = `Uploaded ${file.name}.`;
      }
    } catch (error) {
      if (current() && directory === targetDirectory) status.textContent = error.message;
    } finally {
      saving = false;
      updateEditor();
    }
  };

  up.onclick = () => open(directory.split("/").slice(0, -1).join("/"));
  document.querySelector("#bellwrightFilesReload").onclick = () => open(opened?.path || directory);
  document.addEventListener("click", event => {
    if (event.target.closest("nav button, #subNav button")) refresh();
  });
  window.bellwrightFiles = {refresh};
})();
