"use strict";

const get = (id) => document.getElementById(id);
const create = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
};
let catalog;
let profiles, categories, include, exclude, overrides, custom;
let activeView = "all";
let stopQueue = false;
let activeScanId;
const storageKey = "jesuspdf-redaction-profiles";

function checkbox(text, checked, change) {
    const label = create("label");
    label.className = "check";
    const input = create("input");
    input.type = "checkbox";
    input.checked = checked;
    input.addEventListener("change", () => change(input.checked));
    label.append(input, document.createTextNode(text));
    return label;
}

function enabled(entity) {
    return overrides[entity.id]?.action !== "ignore" && !exclude.has(entity.id) && (include.has(entity.id) ||
        custom.some((rule) => rule.id === entity.id) ||
        (entity.enabled && (categories.has(entity.category) || entity.profiles.some((profile) => profiles.has(profile)))));
}

function customEntities() {
    return custom.map((rule) => ({
        id: rule.id, display_name: rule.name, category: rule.category, profiles: [],
        risk_level: rule.risk, description: "Custom " + rule.method + " rule",
    }));
}

function setEntity(id, checked) {
    include.delete(id);
    exclude.delete(id);
    const entity = [...catalog.entities, ...customEntities()].find((item) => item.id === id);
    if (checked !== enabled(entity)) (checked ? include : exclude).add(id);
    updateCount();
}

function updateCount() {
    const count = [...catalog.entities, ...customEntities()].filter(enabled).length;
    get("selectionCount").textContent = count + " entities enabled";
}

function entityRow(entity) {
    const row = create("div");
    row.className = "entity-option";
    row.append(checkbox(entity.display_name, enabled(entity), (checked) => setEntity(entity.id, checked)));
    const details = create("details");
    const risk = overrides[entity.id]?.risk || entity.risk_level;
    details.append(create("summary", risk), create("p", entity.description));
    const select = create("select");
    const riskLabel = create("label", "Sensitivity ");
    ["", "L1", "L2", "L3", "L4"].forEach((level) => select.add(new Option(level || "Registry default", level)));
    select.value = overrides[entity.id]?.risk || "";
    riskLabel.append(select);
    const action = create("select");
    const actionLabel = create("label", " Review policy ");
    [["", "Review"], ["suggest", "Suggest acceptance"], ["ignore", "Ignore"]].forEach(([value, label]) => action.add(new Option(label, value)));
    action.value = overrides[entity.id]?.action || "";
    actionLabel.append(action);
    const confidenceLabel = create("label", " Minimum confidence (%) ");
    const confidence = create("input");
    Object.assign(confidence, {type: "number", min: 0, max: 100, placeholder: "Default"});
    if (overrides[entity.id]?.min_confidence !== undefined) confidence.value = overrides[entity.id].min_confidence * 100;
    confidenceLabel.append(confidence);
    function updateOverride() {
        const settings = {};
        if (select.value) settings.risk = select.value;
        if (action.value) settings.action = action.value;
        if (confidence.value !== "" && confidence.checkValidity()) settings.min_confidence = +confidence.value / 100;
        if (Object.keys(settings).length) overrides[entity.id] = settings;
        else delete overrides[entity.id];
        details.querySelector("summary").textContent = select.value || entity.risk_level;
        updateCount();
    }
    for (const control of [select, action, confidence]) control.addEventListener("change", updateOverride);
    details.append(riskLabel, actionLabel, confidenceLabel);
    if (entity.id.startsWith("CUSTOM_")) {
        const remove = create("button", "Remove");
        remove.type = "button";
        remove.className = "secondary";
        remove.addEventListener("click", () => {
            custom = custom.filter((rule) => rule.id !== entity.id);
            include.delete(entity.id);
            exclude.delete(entity.id);
            delete overrides[entity.id];
            render();
        });
        details.append(remove);
    }
    row.append(details);
    return row;
}

function render() {
    const view = get("categoryView");
    const opened = new Set([...view.querySelectorAll("details[open]")].map((item) => item.dataset.category));
    view.replaceChildren();
    const query = get("categorySearch").value.trim().toLowerCase();
    const risk = get("riskView").value;
    const match = (text) => text.toLowerCase().includes(query);
    get("customRule").hidden = activeView !== "custom";
    if (activeView === "profiles") {
        const grid = create("div");
        grid.className = "profile-grid";
        for (const [id, profile] of Object.entries(catalog.profiles)) {
            if (!match(profile.name)) continue;
            const item = checkbox(profile.name, profiles.has(id), (checked) => {
                (checked ? profiles.add(id) : profiles.delete(id));
                updateCount();
            });
            item.title = profile.categories.map((key) => catalog.categories[key]).join(", ");
            grid.append(item);
        }
        view.append(grid);
    } else if (activeView === "custom") {
        for (const rule of customEntities()) {
            if (match(rule.display_name) && (!risk || (overrides[rule.id]?.risk || rule.risk_level) === risk)) view.append(entityRow(rule));
        }
    } else {
        for (const [code, name] of Object.entries(catalog.categories)) {
            const entities = catalog.entities.filter((item) => item.category === code &&
                (match(name) || match(code) || match(item.display_name)) &&
                (!risk || (overrides[item.id]?.risk || item.risk_level) === risk));
            if (!entities.length) continue;
            const group = create("details");
            group.dataset.category = code;
            group.className = "category-group";
            group.open = Boolean(query || risk || opened.has(code));
            group.append(create("summary", name + " (" + entities.length + ")"));
            group.append(checkbox("Enable " + name, categories.has(code), (checked) => {
                (checked ? categories.add(code) : categories.delete(code));
                group.querySelectorAll(".entity-option .check input").forEach((input, index) => {
                    input.checked = enabled(entities[index]);
                });
                updateCount();
            }));
            for (const entity of entities) group.append(entityRow(entity));
            view.append(group);
        }
        if (activeView === "all") {
            for (const rule of customEntities()) {
                if (match(rule.display_name) && (!risk || (overrides[rule.id]?.risk || rule.risk_level) === risk)) view.append(entityRow(rule));
            }
        }
    }
    if (!view.querySelector("input")) view.append(create("p", "No matching categories or rules."));
    updateCount();
}

function configuration() {
    return {
        version: catalog.version,
        profiles: [...profiles], categories: [...categories], include: [...include], exclude: [...exclude],
        overrides, custom, ocr: get("ocr").checked,
        countries: get("country").value ? [get("country").value] : [],
        min_confidence: +get("confidence").value / 100,
        risk_levels: [...get("riskSettings").querySelectorAll("input:checked")].map((input) => input.value),
    };
}

function restore(data = {}) {
    if (data.version && data.version !== catalog.version) throw Error("This profile uses an unsupported registry version.");
    const requireList = (name, valid) => {
        const items = data[name] ?? [];
        if (!Array.isArray(items) || items.some((id) => typeof id !== "string" || (valid && !valid.has(id)))) {
            throw Error("Profile contains invalid " + name + ".");
        }
        return new Set(items);
    };
    const nextProfiles = requireList("profiles", new Set(Object.keys(catalog.profiles)));
    const nextCategories = data.categories === undefined ? new Set(["PII"]) : requireList("categories", new Set(Object.keys(catalog.categories)));
    const rules = data.custom ?? [];
    if (!Array.isArray(rules) || rules.length > 20 || rules.some((rule) => !rule ||
        typeof rule.id !== "string" || !/^CUSTOM_[A-Z0-9_]{1,40}$/.test(rule.id) ||
        typeof rule.name !== "string" || !rule.name.trim() || rule.name.length > 80 ||
        !Object.hasOwn(catalog.categories, rule.category) ||
        !/^L[1-4]$/.test(rule.risk) || !["keyword", "regex"].includes(rule.method) ||
        typeof rule.pattern !== "string" || !rule.pattern.trim() || rule.pattern.length > 240) ||
        new Set(rules.map((rule) => rule.id)).size !== rules.length) throw Error("Profile contains invalid custom rules.");
    const ids = new Set([...catalog.entities.map((entity) => entity.id), ...rules.map((rule) => rule.id)]);
    const nextInclude = requireList("include", ids);
    const nextExclude = requireList("exclude", ids);
    const nextOverrides = Object.create(null);
    const importedOverrides = data.overrides ?? {};
    if (Array.isArray(importedOverrides) || typeof importedOverrides !== "object") throw Error("Invalid entity policy.");
    for (const [id, entry] of Object.entries(importedOverrides)) {
        if (!ids.has(id) || !entry || typeof entry !== "object" ||
            (entry.risk !== undefined && !/^L[1-4]$/.test(entry.risk)) ||
            (entry.action !== undefined && !["review", "suggest", "ignore"].includes(entry.action)) ||
            (entry.min_confidence !== undefined && (!Number.isFinite(entry.min_confidence) || entry.min_confidence < 0 || entry.min_confidence > 1))) {
            throw Error("Invalid entity policy.");
        }
        nextOverrides[id] = entry;
    }
    const riskLevels = data.risk_levels === undefined ? new Set(["L1", "L2", "L3", "L4"]) : requireList("risk_levels", new Set(["L1", "L2", "L3", "L4"]));
    const country = requireList("countries", new Set(["IN", "US"]));
    if (country.size > 1) throw Error("Choose one country rule set or all countries.");
    const confidence = data.min_confidence ?? 0.55;
    if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) throw Error("Invalid confidence threshold.");
    [profiles, categories, include, exclude, overrides, custom] =
        [nextProfiles, nextCategories, nextInclude, nextExclude, nextOverrides, rules];
    get("confidence").value = confidence * 100;
    get("country").value = country.values().next().value || "";
    get("ocr").checked = Boolean(data.ocr && catalog.ocr_available);
    get("riskSettings").querySelectorAll("input").forEach((input) => { input.checked = riskLevels.has(input.value); });
    render();
}

function savedProfiles() {
    return new Map(JSON.parse(localStorage.getItem(storageKey) || "[]"));
}

function refreshSaved() {
    const select = get("savedProfiles");
    select.replaceChildren(new Option("Choose a profile", ""));
    for (const name of savedProfiles().keys()) select.add(new Option(name));
}

function reportError(error) {
    get("profileStatus").textContent = error.message;
}

function showFiles() {
    const selected = [...get("pdfUpload").files];
    get("fileSummary").replaceChildren(...selected.map((file) =>
        create("li", file.name + " · " + (file.size / 1024).toFixed(1) + " KiB")));
}

function validFiles(files) {
    if (files.some((file) => !/\.pdf$/i.test(file.name) && file.type !== "application/pdf")) {
        get("scanStatus").textContent = "Choose PDF files.";
        return false;
    }
    if (files.some((file) => file.size > 32 * 1024 * 1024)) {
        get("scanStatus").textContent = "Each PDF must be 32 MiB or less.";
        return false;
    }
    return true;
}

function setupDropZone() {
    const input = get("pdfUpload");
    const zone = get("dropZone");
    input.addEventListener("change", () => {
        get("scanStatus").textContent = "";
        if (!validFiles([...input.files])) input.value = "";
        showFiles();
    });
    zone.addEventListener("dragover", (event) => {
        event.preventDefault();
        if (!input.disabled) zone.classList.add("drag-over");
    });
    zone.addEventListener("dragleave", (event) => {
        if (!zone.contains(event.relatedTarget)) zone.classList.remove("drag-over");
    });
    zone.addEventListener("drop", (event) => {
        event.preventDefault();
        zone.classList.remove("drag-over");
        if (input.disabled || !event.dataTransfer.files.length) return;
        get("scanStatus").textContent = "";
        if (validFiles([...event.dataTransfer.files])) {
            input.files = event.dataTransfer.files;
            showFiles();
        }
    });
}

async function uploadPDF() {
    const files = [...get("pdfUpload").files];
    if (!files.length) {
        get("scanStatus").textContent = "Choose at least one PDF.";
        return;
    }
    if (!validFiles(files) || !get("confidence").reportValidity()) return;
    const settings = JSON.stringify(configuration());
    stopQueue = false;
    get("scan").disabled = true;
    get("pdfUpload").disabled = true;
    get("stop").hidden = false;
    get("pageProgress").hidden = false;
    get("progress").hidden = false;
    get("progress").max = files.length;
    get("progress").value = 0;
    get("jobs").replaceChildren();
    let finished = 0;
    for (const file of files) {
        if (stopQueue) break;
        get("scanStatus").textContent = `Scanning ${finished + 1} of ${files.length}: ${file.name}`;
        const scanId = Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");
        const form = new FormData();
        form.append("file", file);
        form.append("scan_id", scanId);
        activeScanId = scanId;
        get("pageProgress").removeAttribute("value");
        form.append("settings", settings);
        const item = create("li");
        get("jobs").append(item);
        const timer = setInterval(async () => {
            try {
                const response = await fetch("/scan/" + scanId);
                if (!response.ok || activeScanId !== scanId) return;
                const scan = await response.json();
                if (stopQueue) {
                    await fetch("/scan/" + scanId, {method: "DELETE"});
                } else if (scan.total) {
                    get("pageProgress").max = scan.total;
                    get("pageProgress").value = scan.completed;
                }
            } catch {
                // Upload error handling below still reports the final request outcome.
            }
        }, 300);
        try {
            const response = await fetch("/upload", {method: "POST", body: form});
            const result = await response.json();
            if (!response.ok) throw Error(typeof result.detail === "string" ? result.detail : "Scan failed.");
            const link = create("a", `Review ${file.name} · ${result.entities_found} detections`);
            link.href = "/web/review.html?v=workspace#" + encodeURIComponent(result.id);
            item.append(link);
            if (files.length === 1 && !stopQueue) window.location.assign(link.href);
            else {
                link.target = "_blank";
                link.rel = "noopener";
            }
        } catch (error) {
            item.textContent = file.name + " — " + error.message;
        } finally {
            clearInterval(timer);
            activeScanId = undefined;
        }
        get("progress").value = ++finished;
    }
    get("scanStatus").textContent = stopQueue ? "Scan queue stopped." : "Scan finished.";
    get("pageProgress").hidden = true;
    get("scan").disabled = false;
    get("pdfUpload").disabled = false;
    get("stop").hidden = true;
}

async function initialize() {
    const [response, session] = await Promise.all([fetch("/registry"), fetch("/session")]);
    if (!session.ok) throw Error("Could not start a local document session.");
    if (!response.ok) throw Error("Could not load the sensitive entity registry.");
    catalog = await response.json();
    for (const [id, name] of Object.entries(catalog.categories)) get("ruleCategory").add(new Option(name, id));
    get("ocr").disabled = !catalog.ocr_available;
    if (!catalog.ocr_available) get("ocrStatus").textContent = "English OCR data is unavailable on this host.";
    restore();
    refreshSaved();
    setupDropZone();
    get("scan").disabled = false;
    get("scan").addEventListener("click", uploadPDF);
    get("stop").addEventListener("click", async () => {
        stopQueue = true;
        get("scanStatus").textContent = "Cancelling the current scan.";
        if (activeScanId) {
            try {
                await fetch("/scan/" + activeScanId, {method: "DELETE"});
            } catch {
                get("scanStatus").textContent = "Could not contact the scanner. The queue will stop after this document.";
            }
        }
    });
    for (const tab of document.querySelectorAll("[data-view]")) {
        tab.addEventListener("click", () => {
            activeView = tab.dataset.view;
            document.querySelectorAll("[data-view]").forEach((node) => node.setAttribute("aria-pressed", String(node === tab)));
            render();
        });
    }
    get("categorySearch").addEventListener("input", render);
    get("riskView").addEventListener("change", render);
    get("selectAll").addEventListener("click", () => {
        if (activeView === "profiles") {
            const query = get("categorySearch").value.toLowerCase();
            for (const [id, item] of Object.entries(catalog.profiles)) {
                if (item.name.toLowerCase().includes(query)) profiles.add(id);
            }
        } else {
            for (const item of [...catalog.entities, ...customEntities()]) {
                if (activeView !== "custom" || item.id.startsWith("CUSTOM_")) setEntity(item.id, true);
            }
        }
        render();
    });
    get("deselectAll").addEventListener("click", () => {
        if (activeView === "profiles") profiles.clear();
        else if (activeView === "custom") custom.forEach((item) => setEntity(item.id, false));
        else {
            profiles.clear();
            categories.clear();
            include.clear();
            exclude = new Set(custom.map((item) => item.id));
        }
        render();
    });
    get("customRule").addEventListener("submit", (event) => {
        event.preventDefault();
        if (custom.length >= 20) {
            get("scanStatus").textContent = "A profile can contain up to 20 custom rules.";
            return;
        }
        custom.push({
            id: "CUSTOM_" + crypto.getRandomValues(new Uint32Array(2)).join("_"),
            name: get("ruleName").value.trim(), category: get("ruleCategory").value,
            risk: get("ruleRisk").value, method: get("ruleMethod").value, pattern: get("rulePattern").value.trim(),
        });
        event.target.reset();
        render();
    });
    get("reset").addEventListener("click", () => { restore(); get("profileStatus").textContent = "Default settings restored."; });
    get("saveProfile").addEventListener("click", () => {
        try {
            const name = get("profileName").value.trim();
            if (!name) throw Error("Enter a profile name.");
            const saved = savedProfiles();
            saved.set(name, configuration());
            localStorage.setItem(storageKey, JSON.stringify([...saved]));
            refreshSaved();
            get("profileStatus").textContent = "Profile saved in this browser.";
        } catch (error) { reportError(error); }
    });
    get("savedProfiles").addEventListener("change", () => {
        try {
            const name = get("savedProfiles").value;
            if (name) {
                restore(savedProfiles().get(name));
                get("profileName").value = name;
            }
        } catch (error) { reportError(error); }
    });
    get("exportProfile").addEventListener("click", () => {
        const url = URL.createObjectURL(new Blob([JSON.stringify(configuration(), null, 2)], {type: "application/json"}));
        const link = create("a");
        link.href = url;
        link.download = "redaction-profile.json";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    get("importProfile").addEventListener("click", () => get("profileFile").click());
    get("profileFile").addEventListener("change", async () => {
        try {
            const file = get("profileFile").files[0];
            if (!file || file.size > 32_000) throw Error("Choose a profile JSON smaller than 32 KB.");
            restore(JSON.parse(await file.text()));
            get("profileStatus").textContent = "Profile imported.";
        } catch (error) { reportError(error); }
        get("profileFile").value = "";
    });
}

initialize().catch((error) => { get("scanStatus").textContent = error.message; });
