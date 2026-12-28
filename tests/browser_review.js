import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const [port, origin, source, output, mode, screenshotDirectory] = process.argv.slice(2);
const debug = 'http://127.0.0.1:' + port;
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(action, description) {
    for (let attempt = 0; attempt < 160; attempt++) {
        try {
            const result = await action();
            if (result) return result;
        } catch (error) {
            if (!String(error).includes('context') && !(error instanceof TypeError)) throw error;
        }
        await pause(100);
    }
    throw Error('Timed out waiting for ' + description);
}

async function attach(target) {
    const socket = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise(resolve => socket.addEventListener('open', resolve, {once: true}));
    const pending = new Map();
    const exceptions = [];
    let serial = 0;
    socket.addEventListener('message', ({data}) => {
        const message = JSON.parse(data);
        if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails.text);
        const request = pending.get(message.id);
        if (!request) return;
        pending.delete(message.id);
        if (message.error) request.reject(Error(message.error.message));
        else request.resolve(message.result);
    });
    function send(method, params = {}) {
        return new Promise((resolve, reject) => {
            pending.set(++serial, {resolve, reject});
            socket.send(JSON.stringify({id: serial, method, params}));
        });
    }
    async function js(expression) {
        const answer = await send('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true});
        if (answer.exceptionDetails) throw Error(answer.exceptionDetails.exception?.description || answer.exceptionDetails.text);
        return answer.result.value;
    }
    await send('Runtime.enable');
    await send('DOM.enable');
    await send('Page.enable');
    return {socket, send, js, exceptions};
}

const see = id => 'document.getElementById(' + JSON.stringify(id) + ')';
const hash = data => createHash('sha256').update(data).digest('hex');
const firstTarget = await until(async () => {
    const tabs = await (await fetch(debug + '/json/list')).json();
    return tabs.find(tab => tab.type === 'page');
}, 'browser');
const tab = await attach(firstTarget);
let second;
async function click(tab, id) {
    await tab.js(see(id) + '.click()');
}
async function preview(tab) {
    await until(() => tab.js('!!document.querySelector("#previewImage")?.naturalWidth && !document.querySelector("#exportPdf")?.disabled'), 'review preview');
}
async function setArea(tab, y, right = 280) {
    await tab.js(`(() => { const coordinates = document.querySelector("#coordinateForm");
        [40, ${y - 16}, ${right}, ${y + 8}].forEach((value, index) => coordinates.querySelectorAll("input")[index].value = value);
        coordinates.requestSubmit(); })()`);
}
async function addArea(tab, y) {
    await click(tab, 'addRegion');
    await setArea(tab, y);
}
async function saved(tab) {
    await until(() => tab.js(see('exportStatus') + '.textContent.includes("Verification required")'), 'review acknowledgment');
}
async function http(tab, path) {
    return tab.js(`(async () => {
        const response = await fetch(${JSON.stringify(path)});
        return response.status;
    })()`);
}
async function current(tab, query) {
    return tab.js(`(async () => (await fetch("/verification" + ${JSON.stringify(query)})).json())()`);
}
async function screenshot(tab, name) {
    if (!screenshotDirectory) return;
    const {data} = await tab.send('Page.captureScreenshot', {format: 'png'});
    await writeFile(join(screenshotDirectory, name + '.png'), Buffer.from(data, 'base64'), {mode: 0o600});
}
async function download(tab) {
    const result = await tab.js(`(async () => {
        const link = document.querySelector("#downloadPdf");
        const response = await fetch(link.href);
        const audit = await (await fetch(document.querySelector("#downloadAudit").href)).json();
        return {status: response.status, path: link.getAttribute("href"),
            bytes: Array.from(new Uint8Array(await response.arrayBuffer())), audit};
    })()`);
    assert.equal(result.status, 200);
    const bytes = Buffer.from(result.bytes);
    const digest = hash(bytes);
    if (result.audit.verification_record) assert.equal(digest, result.audit.verification_record.artifact_sha256);
    return {path: result.path, audit: result.audit, bytes, digest};
}
async function exportFrom(tab) {
    await until(() => tab.js('!' + see('exportPdf') + '.disabled'), 'available verification control');
    await click(tab, 'exportPdf');
    await until(async () => {
        const state = await tab.js(`({
            ready: !document.getElementById("downloadPdf").hidden,
            done: !document.getElementById("exportPdf").disabled,
            note: document.getElementById("exportStatus").textContent,
        })`);
        if (state.ready) return true;
        if (state.done && state.note.includes("failed")) {
            const job = await tab.js("decodeURIComponent(location.hash.slice(1))");
            const record = await current(tab, "?job_id=" + encodeURIComponent(job));
            throw Error("Verification held: " + JSON.stringify({
                state: record.state, reasons: record.reason_codes,
                independent: record.independent_evidence?.outcomes,
            }));
        }
        return false;
    }, 'verified browser export');
    return download(tab);
}

try {
    const original = await readFile(source);
    await tab.send('Page.navigate', {url: origin + '/web/index.html?v=workspace'});
    await until(() => tab.js('!!document.querySelector(".entity-option")'), 'category controls');
    await tab.js(`document.querySelector("#deselectAll").click();
        const search = document.querySelector("#categorySearch");
        search.value = "Email address";
        search.dispatchEvent(new Event("input"));
        [...document.querySelectorAll(".entity-option label")].find(label => label.textContent.trim() === "Email address")
            .querySelector("input").click();`);
    const {root} = await tab.send('DOM.getDocument');
    const {nodeId} = await tab.send('DOM.querySelector', {nodeId: root.nodeId, selector: '#pdfUpload'});
    await tab.send('DOM.setFileInputFiles', {nodeId, files: [source]});
    await click(tab, 'scan');
    await until(() => tab.js('!!document.querySelector("#previewImage")?.naturalWidth'), 'synthetic PDF review');
    assert.equal(await tab.js(see('total') + '.textContent'), '1');
    await click(tab, 'acceptAll');
    const first = await exportFrom(tab);
    const reviewUrl = await tab.js('location.href');
    const query = '?job_id=' + encodeURIComponent(decodeURIComponent(new URL(reviewUrl).hash.slice(1)));
    await screenshot(tab, 'first-verified');
    if (mode === 'default') {
        await click(tab, 'nextPage');
        await until(() => tab.js(see('previewStatus') + '.textContent.includes("Page 2")'), 'page navigation');
    }
    await tab.js(`const zoom = document.querySelector("#previewZoom"); zoom.selectedIndex = zoom.options.length - 1;
        zoom.dispatchEvent(new Event("change"));`);
    assert.equal(await http(tab, first.path), 200);

    await addArea(tab, 115);
    assert(await tab.js(see('downloadPdf') + '.hidden'));
    if (mode === 'baseline') {
        const afterEdit = await http(tab, first.path);
        const audit = await http(tab, '/audit' + query);
        await writeFile(output, first.bytes, {mode: 0o600});
        process.stdout.write(JSON.stringify({afterEdit, audit, first_sha256: first.digest}));
    } else {
        await saved(tab);
        const status = await current(tab, query);
        assert.equal(status.state, 'REVIEW_REQUIRED');
        assert.notEqual(status.document_revision, first.audit.verification_record.document_revision);
        assert.equal(await http(tab, first.path), 404);
        assert.equal(await http(tab, '/download' + query), 404);
        assert.equal(await http(tab, '/audit' + query), 404);
        await screenshot(tab, 'review-revoked');

        const fresh = await exportFrom(tab);
        assert.equal(fresh.audit.verification_record.document_revision, status.document_revision);
        assert.equal(fresh.audit.redacted_entity_count, 2);
        assert.notEqual(fresh.digest, first.digest);
        await writeFile(output, fresh.bytes, {mode: 0o600});
        await screenshot(tab, 'current-verified');

        const target = await (await fetch(debug + '/json/new?about:blank', {method: 'PUT'})).json();
        second = await attach(target);
        await second.send('Page.navigate', {url: reviewUrl});
        await preview(second);
        assert.equal(await second.js(see('manualRegions') + '.children.length'), 1);

        // Fail one save before it reaches the real server, then retry from the existing UI.
        await tab.js(`window.realFetch = window.fetch;
          window.fetch = (url, options) => {
              if (url.startsWith("/review?") && options?.method === "PUT") {
                  window.fetch = window.realFetch;
                  return Promise.reject(new TypeError("Synthetic synchronization failure"));
              }
              return window.realFetch(url, options);
          };`);
        await tab.js('document.querySelector("#manualRegions button").click()');
        await until(() => tab.js(see('exportStatus') + '.textContent.includes("could not be synchronized")'), 'failed synchronization notice');
        assert(await tab.js(see('downloadPdf') + '.hidden && !' + see('downloadPdf') + '.hasAttribute("href")'));
        assert.equal(await http(tab, fresh.path), 200);
        const retry = await exportFrom(tab);
        assert.equal(retry.audit.redacted_entity_count, 1);
        assert.equal(await http(tab, fresh.path), 404);

        // A stale tab can retain its draft, but loses the optimistic update.
        await click(second, 'rejectAll');
        await until(() => second.js(see('exportStatus') + '.textContent.includes("Another tab changed")'), 'stale-tab conflict');
        assert.equal(await second.js(see('rejected') + '.textContent'), '1');
        assert(await second.js(see('exportPdf') + '.disabled'));
        assert.equal(await http(tab, retry.path), 200);

        // Delay acknowledgment of an accepted first edit while queueing another edit.
        await tab.js(`window.reviewWrites = 0;
            window.fetch = async (url, options) => {
                if (!url.startsWith("/review?") || options?.method !== "PUT") return window.realFetch(url, options);
                const delay = ++window.reviewWrites === 1;
                const response = await window.realFetch(url, options);
                if (delay) await new Promise(resolve => { window.releaseAck = resolve; });
                return response;
            };`);
        await click(tab, 'rejectAll');
        await until(() => tab.js('!!window.releaseAck'), 'delayed review acknowledgment');
        assert.equal(await http(tab, retry.path), 404);
        await click(tab, 'acceptAll');
        assert(await tab.js(see('downloadPdf') + '.hidden && ' + see('exportPdf') + '.disabled'));
        await tab.js('window.releaseAck()');
        await saved(tab);
        assert.equal(await tab.js('window.reviewWrites'), 2);
        assert.equal(await tab.js(see('approved') + '.textContent'), '1');

        const final = await exportFrom(tab);
        assert.equal(final.audit.redacted_entity_count, 1);
        // Start a real verification and delay its response after the server verifies it.
        await tab.js(`window.fetch = async (url, options) => {
            const response = await window.realFetch(url, options);
            if (url.startsWith("/redact?")) await new Promise(resolve => { window.releaseExport = resolve; });
            return response;
        };`);
        await click(tab, 'exportPdf');
        await until(() => tab.js('!!window.releaseExport'), 'delayed verified response');
        await addArea(tab, 115);
        await saved(tab);
        await tab.js('window.fetch = window.realFetch; window.releaseExport()');
        await until(() => tab.js('!' + see('exportPdf') + '.disabled'), 'stale response discarded');
        assert(await tab.js(see('downloadPdf') + '.hidden'));
        assert.equal(await http(tab, final.path), 404);

        // Exercise the existing Edit area control and geometry persistence.
        await tab.js('[...document.querySelectorAll("#entityTable button")].find(button => button.textContent === "Edit area").click()');
        await until(() => tab.js('!' + see('coordinateForm') + '.hidden'), 'editable detection area');
        await setArea(tab, 65, 290);
        await saved(tab);
        const moved = await exportFrom(tab);
        assert.equal(moved.audit.redacted_entity_count, 2);
        assert.deepEqual(await readFile(source), original);
        assert.deepEqual([...tab.exceptions, ...second.exceptions], []);
        const {cookies} = await tab.send('Network.getCookies', {urls: [origin]});
        process.stdout.write(JSON.stringify({
            stale_pdf_http: 404, stale_audit_http: 404, verified_sha256: fresh.digest,
            authoritative_revision_changed: true, old_artifact_not_reused: true,
            delayed_acknowledgment_writes: 2, delayed_verification_suppressed: true,
            same_session_conflict: true, failed_edit_retry: true, visual_change_preserved_export: true,
            manual_edit_remove_and_resize: true, browser_exceptions: 0,
            restart_job: new URLSearchParams(query).get('job_id'),
            restart_cookie: cookies.find(value => value.name === 'jesuspdf_session'),
        }));
    }
} finally {
    tab.socket.close();
    second?.socket.close();
}
