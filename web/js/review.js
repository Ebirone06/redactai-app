"use strict";

const get = (id) => document.getElementById(id);
const create = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
};
const jobId = decodeURIComponent(window.location.hash.slice(1));
const query = "?job_id=" + encodeURIComponent(jobId);
const states = new Map();
const edits = new Map();
const manual = [];
let catalog, documentInfo, hits;
let pageIndex = 0;
let pageGeometry, pageUrl, activeHit, drawing, dragStart;
let previewRequest = 0;
let exported = false;
let reviewRevision;
let reviewVersion = 0;
let savedVersion = -1;
let syncing = null;
let verifying = false;
let conflict = false;

async function json(url, options) {
    const response = await fetch(url, options);
    const result = await response.json();
    if (!response.ok) {
        const error = Error(typeof result.detail === "string" ? result.detail : "The request could not be completed.");
        error.status = response.status;
        error.verification = result.verification;
        error.record = result.verification_record;
        throw error;
    }
    return result;
}

function visibleHits() {
    const category = get("categoryFilter").value;
    const sector = get("sectorFilter").value;
    const risk = get("riskFilter").value;
    return hits.filter((hit) => (!category || hit.category === category) &&
        (!sector || hit.profiles.includes(sector)) && (!risk || hit.risk === risk));
}

function invalidateExport() {
    exported = false;
    for (const id of ["downloadPdf", "downloadAudit"]) {
        get(id).hidden = true;
        get(id).removeAttribute("href");
    }
    get("verification").replaceChildren();
    get("exportStatus").textContent = "";
}

function reviewSelection() {
    return {
        decisions: hits.map((hit) => ({id: hit.id, status: states.get(hit.id) || "pending", region: edits.get(hit.id) ?? null})),
        manual: manual.slice(),
    };
}

async function saveReview() {
    while (savedVersion !== reviewVersion) {
        const version = reviewVersion;
        const body = JSON.stringify(reviewSelection());
        let result;
        try {
            result = await json("/review" + query, {
                method: "PUT",
                headers: {"Content-Type": "application/json", "X-Review-Revision": reviewRevision},
                body,
            });
        } catch (error) {
            if (error.status === 409 || error.status === undefined) {
                const current = await json("/review" + query).catch(() => null);
                if (current && JSON.stringify(current.selection) === body) result = current;
            }
            if (!result) {
                conflict = error.status === 409;
                get("exportStatus").textContent = conflict
                    ? "Another tab changed this document. Your edits are still here. Reopen the document to review the saved revision."
                    : "Changes could not be synchronized. Select Verify and prepare PDF to retry.";
                return false;
            }
        }
        reviewRevision = result.revision;
        savedVersion = version;
    }
    get("exportStatus").textContent = "Document modified. Verification required.";
    return true;
}

function synchronizeReview() {
    if (conflict) return Promise.resolve(false);
    get("exportStatus").textContent = "Synchronizing changes…";
    if (syncing) return syncing;
    syncing = saveReview().finally(() => {
        syncing = null;
        counts();
    });
    counts();
    return syncing;
}

function reviewChanged() {
    ++reviewVersion;
    invalidateExport();
    if (conflict) {
        get("exportStatus").textContent = "Another tab changed this document. Your edits are still here. Reopen the document to review the saved revision.";
        return;
    }
    void synchronizeReview();
}

function counts() {
    const accepted = [...states.values()].filter((status) => status === "accepted").length;
    const rejected = [...states.values()].filter((status) => status === "rejected").length;
    get("total").textContent = hits.length;
    get("approved").textContent = accepted + manual.length;
    get("rejected").textContent = rejected;
    get("pending").textContent = hits.length - accepted - rejected;
    get("exportPdf").disabled = hits.length !== accepted + rejected || verifying || !!syncing || conflict;
}

function renderHits() {
    const tbody = get("entityTable").tBodies[0];
    tbody.replaceChildren();
    const visible = visibleHits();
    for (const hit of visible) {
        const row = tbody.insertRow();
        row.setAttribute("role", "row");
        const detection = row.insertCell();
        detection.append(create("strong", hit.label), create("div", hit.entity), create("small", hit.method.replaceAll("_", " ")));
        const classification = row.insertCell();
        classification.append(create("div", catalog.categories[hit.category]), create("small", hit.profiles.map((id) => catalog.profiles[id]?.name || id).join(", ") || "Universal"));
        row.insertCell().textContent = hit.risk + " · " + Math.round(hit.confidence * 100) + "%";
        const location = row.insertCell();
        const current = edits.get(hit.id) || {page: hit.page, box: hit.bbox};
        if (current.page !== null) {
            const show = create("button", "Page " + (current.page + 1));
            show.className = "secondary";
            show.addEventListener("click", () => goToHit(hit, false).catch(showPreviewError));
            const edit = create("button", "Edit area");
            edit.className = "secondary";
            edit.addEventListener("click", () => goToHit(hit, true).catch(showPreviewError));
            location.append(show, edit, create("small", current.box.map((value) => Number(value).toFixed(1)).join(", ")));
        } else {
            location.textContent = "Document";
        }
        const status = create("select");
        status.setAttribute("aria-label", "Review " + hit.label);
        [["pending", "Pending"], ["accepted", "Accept"], ["rejected", "Reject"]].forEach(([id, label]) => status.add(new Option(label, id)));
        status.value = states.get(hit.id) || "pending";
        const exportCell = create("span", exported && status.value === "accepted" ? "Redacted" :
            status.value === "rejected" ? "Excluded" : "Awaiting export");
        status.addEventListener("change", () => {
            states.set(hit.id, status.value);
            reviewChanged();
            tbody.querySelectorAll(".export-cell").forEach((cell) => {
                cell.textContent = states.get(+cell.dataset.id) === "rejected" ? "Excluded" : "Awaiting export";
            });
            counts();
        });
        row.insertCell().append(status);
        const cell = row.insertCell();
        cell.className = "export-cell";
        cell.dataset.id = hit.id;
        cell.append(exportCell);
        for (const entry of row.cells) entry.setAttribute("role", "cell");
    }
    if (!visible.length) {
        const cell = tbody.insertRow().insertCell();
        cell.colSpan = 6;
        cell.textContent = hits.length ? "No detections match these filters." : "No detections. You can still add manual redactions.";
    }
    counts();
}

function bulk(status) {
    const changed = visibleHits().filter((hit) => states.get(hit.id) !== status);
    if (!changed.length) return;
    for (const hit of changed) states.set(hit.id, status);
    reviewChanged();
    renderHits();
}

function transform(point, matrix) {
    const [x, y] = point;
    const [a, b, c, d, e, f] = matrix;
    return [a * x + c * y + e, b * x + d * y + f];
}

function inverse(point, matrix) {
    const [a, b, c, d, e, f] = matrix;
    const determinant = a * d - b * c;
    const [x, y] = [point[0] - e, point[1] - f];
    return [(d * x - c * y) / determinant, (-b * x + a * y) / determinant];
}

function rectangle(first, second) {
    return [Math.min(first[0], second[0]), Math.min(first[1], second[1]),
        Math.max(first[0], second[0]), Math.max(first[1], second[1])];
}

function paintPreview(box, transient = false) {
    if (!pageGeometry) return;
    const area = rectangle(transform(box.slice(0, 2), pageGeometry.matrix), transform(box.slice(2), pageGeometry.matrix));
    const node = create("div");
    node.className = "preview-mark" + (transient ? " drawing" : "");
    const x0 = area[0] / pageGeometry.width * 100;
    const y0 = area[1] / pageGeometry.height * 100;
    Object.assign(node.style, {
        left: x0 + "%", top: y0 + "%",
        width: (area[2] / pageGeometry.width * 100 - x0) + "%",
        height: (area[3] / pageGeometry.height * 100 - y0) + "%",
    });
    get("previewBoxes").append(node);
}

function drawMarks() {
    get("previewBoxes").replaceChildren();
    for (const item of manual) if (item.page === pageIndex) paintPreview(item.box);
    if (!activeHit) return;
    const edited = edits.get(activeHit.id);
    if (edited) {
        if (edited.page === pageIndex) paintPreview(edited.box);
    } else {
        for (const [page, box] of activeHit.locations) if (page === pageIndex) paintPreview(box);
    }
}

function showPreviewError(error) {
    get("previewStatus").textContent = error.message;
}

function setZoom() {
    if (!pageGeometry) return;
    const mode = get("previewZoom").value;
    const scroller = get("previewScroll");
    const width = Math.max(120, scroller.clientWidth - 32);
    const height = Math.max(240, scroller.clientHeight - 32);
    const atPageHeight = height * pageGeometry.width / pageGeometry.height;
    const documentWidth = pageGeometry.width * 96 / 72;
    const adjusted = mode === "width" ? width : mode === "page" ? Math.min(width, atPageHeight) : documentWidth * Number(mode) / 100;
    get("previewCanvas").style.width = adjusted + "px";
}

function browsePage(page) {
    activeHit = null;
    loadPage(page).catch(showPreviewError);
}

function refreshPageNavigation() {
    const thumbnail = create("button");
    const picture = create("img");
    picture.src = pageUrl;
    picture.alt = "";
    thumbnail.className = "page-thumb secondary";
    thumbnail.append(picture, create("span", pageIndex + 1 + " / " + documentInfo.pages));
    thumbnail.setAttribute("aria-label", "Current page " + (pageIndex + 1));
    thumbnail.addEventListener("click", () => get("previewScroll").focus());
    get("pageThumbnails").replaceChildren(thumbnail);
    get("prevPage").disabled = pageIndex === 0;
    get("nextPage").disabled = pageIndex === documentInfo.pages - 1;
}

async function loadPage(page) {
    if (!Number.isInteger(page) || page < 0 || page >= documentInfo.pages) throw Error("Enter a valid page number.");
    const request = ++previewRequest;
    cancelDrawing();
    get("previewStatus").textContent = "Loading page…";
    const response = await fetch("/preview" + query + "&page=" + page);
    if (!response.ok) throw Error("This preview is unavailable.");
    const blob = await response.blob();
    if (request !== previewRequest) return false;
    if (pageUrl) URL.revokeObjectURL(pageUrl);
    pageUrl = URL.createObjectURL(blob);
    get("previewImage").src = pageUrl;
    pageIndex = page;
    get("pageNumber").value = page + 1;
    pageGeometry = {
        width: +response.headers.get("X-Page-Width"),
        height: +response.headers.get("X-Page-Height"),
        matrix: response.headers.get("X-Page-Rotation-Matrix").split(",").map(Number),
    };
    setZoom();
    refreshPageNavigation();
    drawMarks();
    get("previewStatus").textContent = "Page " + (page + 1) + " of " + documentInfo.pages;
    return true;
}

async function goToHit(hit, edit) {
    activeHit = hit;
    const area = edits.get(hit.id) || {page: hit.page, box: hit.bbox};
    if (await loadPage(area.page)) {
        if (edit) startDrawing(hit.id, area.box);
        get("pagePanel").scrollIntoView({block: "start"});
    }
}

function startDrawing(id = null, area = []) {
    if (!pageGeometry) return;
    drawing = {id};
    get("previewCanvas").classList.add("drawing-mode");
    const form = get("coordinateForm");
    form.hidden = false;
    [...form.querySelectorAll("input")].forEach((input, index) => { input.value = area[index] ?? ""; });
    get("previewStatus").textContent = "Drag across the page or enter coordinates in PDF points.";
}

function cancelDrawing() {
    drawing = null;
    dragStart = null;
    get("previewCanvas").classList.remove("drawing-mode");
    get("coordinateForm").hidden = true;
    drawMarks();
}

function mousePoint(event) {
    const view = get("previewImage").getBoundingClientRect();
    const coordinate = (value) => Math.min(1, Math.max(0, value));
    return inverse([
        coordinate((event.clientX - view.left) / view.width) * pageGeometry.width,
        coordinate((event.clientY - view.top) / view.height) * pageGeometry.height,
    ], pageGeometry.matrix);
}

function saveRegion(box) {
    if (box.some((value) => !Number.isFinite(value)) || box[2] <= box[0] || box[3] <= box[1]) {
        showPreviewError(Error("Enter a region with positive width and height."));
        return;
    }
    const region = {page: pageIndex, box};
    if (drawing.id === null) manual.push(region);
    else edits.set(drawing.id, region);
    cancelDrawing();
    reviewChanged();
    get("previewStatus").textContent = "Redaction area saved.";
    renderManual();
    renderHits();
}

function renderManual() {
    const list = get("manualRegions");
    list.replaceChildren();
    manual.forEach((item, index) => {
        const li = create("li", "Manual redaction · Page " + (item.page + 1) + " ");
        const remove = create("button", "Remove");
        remove.className = "secondary";
        remove.addEventListener("click", () => {
            manual.splice(index, 1);
            reviewChanged();
            renderManual();
            drawMarks();
            counts();
        });
        li.append(remove);
        list.append(li);
    });
}

function renderVerification(verification) {
    get("verification").replaceChildren(...[...verification.checks, ...verification.findings].map((text) => create("li", text)));
}

async function downloadPDF() {
    if (verifying || conflict) return;
    const signatureWarning = documentInfo.warnings.find((warning) => warning.includes("invalidate existing signatures"));
    if (signatureWarning && !window.confirm(signatureWarning + " Continue with export?")) return;
    const version = reviewVersion;
    verifying = true;
    counts();
    try {
        if (savedVersion !== version && !await synchronizeReview()) return;
        if (version !== reviewVersion) return;
        const revision = reviewRevision;
        invalidateExport();
        get("exportStatus").textContent = "Applying redactions and checking the export…";
        const result = await json("/redact" + query, {
            method: "POST", headers: {"Content-Type": "application/json", "X-Review-Revision": revision},
            body: JSON.stringify(reviewSelection()),
        });
        if (version !== reviewVersion || revision !== reviewRevision) return;
        const record = result.verification_record;
        const current = await json("/verification" + query);
        if (version !== reviewVersion || revision !== reviewRevision) return;
        if (record.document_revision !== revision || current.document_revision !== revision
                || record.verification_id !== current.verification_id || !current.download_authorized) {
            throw Error("The current review has no verified export.");
        }
        const reference = query + "&revision=" + encodeURIComponent(revision)
            + "&attempt=" + encodeURIComponent(record.verification_id);
        exported = true;
        get("downloadPdf").href = "/download" + reference;
        get("downloadAudit").href = "/audit" + reference;
        get("downloadPdf").hidden = false;
        get("downloadAudit").hidden = false;
        get("exportStatus").textContent = "Export is ready. Review the verification results below.";
        renderVerification(result.verification);
    } catch (error) {
        if (version !== reviewVersion) return;
        if (error.status === 409 && !error.record) {
            get("exportStatus").textContent = error.message;
        } else if (error.verification) {
            get("exportStatus").textContent = "Verification failed. Review the findings.";
            renderVerification(error.verification);
            if (error.record?.document_revision === reviewRevision) {
                get("downloadAudit").href = "/audit" + query + "&revision=" + encodeURIComponent(reviewRevision)
                    + "&attempt=" + encodeURIComponent(error.record.verification_id);
                get("downloadAudit").hidden = false;
            }
        } else {
            get("exportStatus").textContent = error.message;
        }
    } finally {
        verifying = false;
        renderHits();
    }
}

async function initialize() {
    if (!jobId) throw Error("Open a document from the upload page first.");
    [catalog, documentInfo, hits] = await Promise.all([
        json("/registry"), json("/document" + query), json("/entities" + query),
    ]);
    const review = await json("/review" + query);
    reviewRevision = review.revision;
    get("documentName").textContent = documentInfo.name + " · " + documentInfo.pages + " pages";
    if (documentInfo.warnings.length) {
        get("warnings").hidden = false;
        get("warningCount").textContent = "(" + documentInfo.warnings.length + ")";
        get("warningList").append(...documentInfo.warnings.map((warning) => create("li", warning)));
        get("warnings").open = true;
    }
    for (const [control, field, render] of [
        ["categoryFilter", "category", (id) => catalog.categories[id]],
        ["sectorFilter", "profiles", (id) => catalog.profiles[id]?.name],
        ["riskFilter", "risk", (id) => id],
    ]) {
        const counts = new Map();
        for (const hit of hits) {
            for (const id of [hit[field]].flat()) counts.set(id, (counts.get(id) || 0) + 1);
        }
        for (const [id, count] of counts) get(control).add(new Option(render(id) + " (" + count + ")", id));
        get(control).addEventListener("change", renderHits);
    }
    if (review.selection) {
        for (const item of review.selection.decisions) {
            states.set(item.id, item.status);
            if (item.region) edits.set(item.id, item.region);
        }
        manual.push(...review.selection.manual);
        savedVersion = reviewVersion;
        renderManual();
    } else {
        for (const hit of hits) if (hit.suggested) states.set(hit.id, "accepted");
    }
    get("acceptAll").addEventListener("click", () => bulk("accepted"));
    get("rejectAll").addEventListener("click", () => bulk("rejected"));
    get("pagePanel").hidden = false;
    get("pageSidebar").hidden = false;
    get("previewZoom").addEventListener("change", () => {
        if (dragStart) cancelDrawing();
        setZoom();
    });
    document.fonts?.ready.then(setZoom);
    new ResizeObserver(setZoom).observe(get("previewScroll"));
    get("prevPage").addEventListener("click", () => browsePage(pageIndex - 1));
    get("nextPage").addEventListener("click", () => browsePage(pageIndex + 1));
    get("pageNumber").max = documentInfo.pages;
    get("showPage").addEventListener("click", () => browsePage(+get("pageNumber").value - 1));
    get("addRegion").addEventListener("click", () => startDrawing());
    get("cancelRegion").addEventListener("click", cancelDrawing);
    get("coordinateForm").addEventListener("submit", (event) => {
        event.preventDefault();
        saveRegion([...event.target.querySelectorAll("input")].map((input) => +input.value));
    });
    const canvas = get("previewCanvas");
    canvas.addEventListener("pointerdown", (event) => {
        if (!drawing || event.button !== 0 || !get("previewImage").complete) return;
        dragStart = mousePoint(event);
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", (event) => {
        if (!dragStart) return;
        drawMarks();
        paintPreview(rectangle(dragStart, mousePoint(event)), true);
    });
    canvas.addEventListener("pointerup", (event) => {
        if (dragStart) {
            const box = rectangle(dragStart, mousePoint(event));
            dragStart = null;
            drawMarks();
            if (box[2] - box[0] > 1 && box[3] - box[1] > 1) saveRegion(box);
        }
    });
    canvas.addEventListener("pointercancel", () => { dragStart = null; drawMarks(); });
    get("exportPdf").addEventListener("click", downloadPDF);
    get("discard").disabled = false;
    get("discard").addEventListener("click", async () => {
        const response = await fetch("/document" + query, {
            method: "DELETE", headers: {"X-Review-Revision": reviewRevision},
        });
        if (response.ok) window.location.assign("/web/index.html?v=workspace");
        else get("exportStatus").textContent = "Could not clear this document.";
    });
    renderHits();
    await loadPage(0);
}

initialize().catch((error) => { get("exportStatus").textContent = error.message; });
