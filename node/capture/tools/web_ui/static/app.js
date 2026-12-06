"use strict";

/*
 * pi5la monitor test page.
 *
 * One monitor session runs at a time (pi5la holds /dev/pio0). While it runs,
 * the page polls /api/status and /api/sessions/<name> once a second and draws
 * the session's bursts on a timeline. Times on the timeline come from the
 * Pi's own clock: the live edge is the session start plus the elapsed time
 * Flask reports, so a browser whose clock differs from the Pi's still lines up.
 */

const POLL_MS = 1000;        // while a session runs
const IDLE_POLL_MS = 5000;   // while nothing runs
const FRAME_MS = 500;        // live timeline redraw
const MAX_ROWS = 500;        // newest bursts shown in the table
const LABEL_PX = 160;        // timeline label column
const LANES = [               // fixed order, coloured by protocol (design system section 2)
    { key: "uart", label: "UART" },
    { key: "spi", label: "SPI" },
    { key: "i2c", label: "I²C" },
    { key: "raw", label: "Raw" },
];
const FIELD_FOR_ERROR = [     // first words of an args.InvalidInput message -> form field
    ["decode channel", "decode_channel"], ["trigger channel", "trigger_channel"],
    ["base gpio", "base_gpio"], ["gpio", "base_gpio"], ["rate", "rate"],
    ["channels", "channels"], ["duration", "duration"], ["silence", "silence_timeout"],
    ["gap", "gap"], ["pre", "pre"], ["post", "post"], ["max size", "max_size"],
    ["trigger", "trigger"], ["dma", "dma_buf"], ["dut id", "dut_id"],
    ["baud", "baud"], ["uart type", "uart_type"], ["spi channels must", "spi_clk"],
    ["spi_clk channel", "spi_clk"], ["spi_mosi channel", "spi_mosi"],
    ["spi_miso channel", "spi_miso"], ["spi_cs channel", "spi_cs"],
    ["spi mode", "spi_mode"], ["spi bit order", "spi_bitorder"],
    ["spi chip select polarity", "spi_cs_polarity"],
];

const $ = (id) => document.getElementById(id);
const form = $("capture-form");
const picker = $("session-picker");
const timeline = $("timeline");
const tooltip = $("tooltip");
const log = $("log");

const state = {
    job: null,
    env: null,
    statusAt: 0,              // performance.now() when job.elapsed was read
    sessions: [],
    session: null,            // the selected session, with its bursts
    selected: null,           // burst name, "mon-.../burst-0001.sr"
    detailsKey: "",
    windowS: 60,
    hovered: null,
    events: null,
};

/* --- small helpers ------------------------------------------------------- */

function el(tag, props, children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
        if (k === "class") node.className = v;
        else if (k === "text") node.textContent = v;
        else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
        else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v === true ? "" : v);
    }
    for (const child of children || []) node.append(child);
    return node;
}

async function api(url, options) {
    const res = await fetch(url, options);
    let data = {};
    try { data = await res.json(); } catch (e) { /* a non-JSON answer: report the status */ }
    if (!res.ok) {
        const err = new Error(data.error || `The request failed with HTTP ${res.status}.`);
        err.status = res.status;
        throw err;
    }
    return data;
}

const post = (url, body) => api(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
});

function sentence(text) {
    const t = String(text || "").trim();
    if (!t) return t;
    const s = t[0].toUpperCase() + t.slice(1);
    return /[.!?]$/.test(s) ? s : s + ".";
}

function plural(n, one, many) { return `${n.toLocaleString()} ${n === 1 ? one : many}`; }

function clock(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
}

function duration(seconds) {
    if (seconds === null || seconds === undefined) return "–";
    if (seconds < 1e-3) return `${(seconds * 1e6).toFixed(0)} µs`;
    if (seconds < 1) return `${(seconds * 1e3).toFixed(1)} ms`;
    return `${seconds.toFixed(2)} s`;
}

function offset(seconds, digits) {
    return `+${seconds.toFixed(digits === undefined ? 3 : digits)} s`;
}

/* 2026-10-22 01:42:07.123456 UTC, from integer nanoseconds or float seconds. */
function isoUtc(ns, seconds) {
    let ms, micro;
    if (typeof ns === "number" && ns > 0) {
        ms = Math.floor(ns / 1e6);
        micro = Math.floor((ns - ms * 1e6) / 1e3);
    } else if (typeof seconds === "number") {
        ms = Math.floor(seconds * 1e3);
        micro = Math.round((seconds * 1e6) % 1000);
    } else {
        return "–";
    }
    const base = new Date(ms).toISOString().replace("T", " ").replace("Z", "");
    return `${base}${String(Math.max(0, Math.min(999, micro))).padStart(3, "0")} UTC`;
}

function humanSize(bytes) {
    if (bytes >= 1e9) return (bytes / 1e9).toFixed(2) + " GB";
    if (bytes >= 1e6) return (bytes / 1e6).toFixed(1) + " MB";
    if (bytes >= 1e3) return (bytes / 1e3).toFixed(1) + " kB";
    return bytes + " B";
}

const burstFile = (name) => name.split("/")[1] || name;
const burstNumber = (name) => (burstFile(name).match(/burst-(\d+)/) || [, burstFile(name)])[1];
function laneKeys(protocol, burst) {
    if (protocol !== "uart-spi") {
        return [["uart", "spi", "i2c"].includes(protocol) ? protocol : "raw"];
    }
    const moved = burst?.active_channels;
    if (!Array.isArray(moved)) return ["uart", "spi"];
    const keys = [];
    if (moved.includes(burst.decode_channel)) keys.push("uart");
    if (moved.includes(burst.spi?.clk)) keys.push("spi");
    return keys.length ? keys : ["raw"];
}
const laneLabel = (key) => LANES.find((l) => l.key === key).label;

/* --- toasts and confirmation --------------------------------------------- */

function toast(text, opts) {
    const error = opts && opts.error;
    const node = el("div", { class: "toast", role: error ? "alert" : "status" },
        [el("span", { text: sentence(text) })]);
    const close = () => node.remove();
    if (error) node.append(el("button", { type: "button", text: "Dismiss", onclick: close }));
    else setTimeout(close, (opts && opts.ms) || 4000);
    $("toasts").append(node);
}

function confirmDialog(text, okLabel) {
    const dialog = $("confirm-dialog");
    $("confirm-text").textContent = text;
    $("confirm-ok").textContent = okLabel;
    return new Promise((resolve) => {
        const done = (answer) => {
            $("confirm-ok").onclick = $("confirm-cancel").onclick = dialog.oncancel = null;
            dialog.close();
            resolve(answer);
        };
        $("confirm-ok").onclick = () => done(true);
        $("confirm-cancel").onclick = () => done(false);
        dialog.oncancel = () => done(false);
        dialog.showModal();
        $("confirm-cancel").focus();
    });
}

function busy(on) { $("busy-bar").hidden = !on; }

/* --- settings form -------------------------------------------------------- */

function formValues() {
    const out = {};
    for (const input of form.elements) {
        if (!input.name) continue;
        out[input.name] = input.type === "checkbox" ? input.checked : input.value;
    }
    return out;
}

function clearFieldErrors() {
    form.querySelectorAll(".field-error.from-server").forEach((n) => n.remove());
    form.querySelectorAll("[aria-invalid]").forEach((n) => n.removeAttribute("aria-invalid"));
}

/* Put a server-side validation message under the field it is about. */
function showFieldError(message) {
    const lower = message.toLowerCase();
    const match = FIELD_FOR_ERROR.find(([prefix]) => lower.startsWith(prefix)
        || lower.startsWith("invalid " + prefix));
    const input = match && form.elements[match[1]];
    if (!input) return false;
    input.setAttribute("aria-invalid", "true");
    const id = "err-" + input.name;
    input.setAttribute("aria-describedby", id);
    input.closest(".field").append(el("p", { class: "field-error from-server", id, text: sentence(message) }));
    const group = input.closest("details");
    if (group) group.open = true;
    input.focus();
    return true;
}

form.addEventListener("input", (e) => {
    if (e.target.getAttribute("aria-invalid")) {
        e.target.removeAttribute("aria-invalid");
        const err = $("err-" + e.target.name);
        if (err) err.remove();
    }
    if (["silence_timeout", "duration"].includes(e.target.name)) updateStopNote();
});

function updateStopNote() {
    const silence = form.elements.silence_timeout.value.trim();
    const limit = form.elements.duration.value.trim();
    $("stop-note").textContent = silence
        ? `Stops by itself after ${silence} of silence. Clear it to monitor until you press Stop.`
        : limit
            ? `Stops by itself after ${limit}. Clear it to monitor until you press Stop.`
            : "Runs until you press Stop.";
}

/* --- job state ------------------------------------------------------------ */

const running = () => !!(state.job && state.job.state === "running");
const liveSession = () => (running() ? state.job.out_name : null);

/* The Pi's "now", in the session's own clock (seconds since the epoch). */
function serverNow() {
    const s = state.session;
    if (!running() || !s || !s.running) return null;
    const started = s.started || (s.bursts[0] && s.bursts[0].start_time);
    if (!started) return null;
    return started + state.job.elapsed + (performance.now() - state.statusAt) / 1000;
}

function updateJobChip() {
    const chip = $("job-chip");
    const job = state.job;
    chip.className = "chip";
    if (!job) {
        $("job-text").textContent = "Stopped";
    } else if (running()) {
        chip.classList.add("running");
        const elapsed = job.elapsed + (performance.now() - state.statusAt) / 1000;
        $("job-text").textContent = `Running ${clock(elapsed)}`;
    } else if (job.state === "failed") {
        chip.classList.add("problem");
        $("job-text").textContent = `Failed, exit code ${job.exit_code}. See Output`;
    } else {
        $("job-text").textContent = `Stopped after ${clock(job.elapsed)}`;
    }
}

function updateForwardingChip() {
    const chip = $("forwarding-chip");
    const error = $("forwarding-error");
    const env = state.env;
    let warning = "";
    let text;
    if (!env) {
        text = "Checking Fluent Bit configuration";
    } else if (!env.forwarding_configured) {
        text = "Fluent Bit URL not set";
        warning = "Bursts stay on disk. Set FLUENT_BIT_URL in node.conf or the environment and restart the web UI.";
    } else if (!env.forwarding_url_usable) {
        text = "Fluent Bit URL not usable";
        warning = "Bursts stay on disk. Set FLUENT_BIT_URL to an HTTP or HTTPS URL with a host and no credentials, query or fragment, then restart the web UI.";
    } else if (running() && state.session?.name === liveSession()) {
        const sent = state.session.bursts.reduce((count, b) =>
            count + (b.shipped ? b.shipped_docs || 0 : 0), 0);
        text = `Fluent Bit input accepted ${plural(sent, "event", "events")}`;
    } else {
        text = "Fluent Bit forwarding enabled";
    }
    chip.classList.toggle("problem", Boolean(warning));
    if (chip.textContent !== text) chip.textContent = text;
    chip.title = warning;
    if (error.textContent !== warning) error.textContent = warning;
    error.hidden = !warning;
}

function applyJob() {
    const on = running();
    $("start-capture").disabled = on;
    $("stop-job").disabled = !on;
    $("settings").disabled = on;
    updateJobChip();
    updateForwardingChip();
    updateDeleteButton();
}

async function refreshStatus() {
    const wasRunning = running();
    const data = await api("/api/status");
    state.job = data.job;
    state.statusAt = performance.now();
    if (data.env) state.env = data.env;
    if (data.node) {
        $("node-name").textContent = data.node.node_name || "";
        $("dut-id").placeholder = data.node.dut_id ? `${data.node.dut_id}, from node.conf` : "none";
    }
    applyJob();
    if (running() && !state.sessions.some((s) => s.name === state.job.out_name)) {
        await loadSessions(state.job.out_name);
    }
    if (wasRunning && !running()) {
        if (state.job && state.job.state === "failed") $("output-panel").open = true;
        await loadSessions(picker.value);
    }
    return state.job;
}

/* --- output log ------------------------------------------------------------ */

function classFor(event) {
    if (event.type === "status") return "status";
    if (/warning|note:/i.test(event.text)) return "warn";
    return /error|cannot|invalid|DROPPED|overflow|refused|not accepted/i.test(event.text) ? "err" : "";
}

function write(text, cls) {
    log.append(el("span", { class: cls || "", text: text + "\n" }));
    if (log.childNodes.length > 2000) log.firstChild.remove();
    log.scrollTop = log.scrollHeight;
}

function follow() {
    if (state.events) state.events.close();
    state.events = new EventSource("/api/events");
    state.events.onmessage = (msg) => {
        const event = JSON.parse(msg.data);
        write(event.text, classFor(event));
        if (event.type === "status" && event.text.startsWith("exit code")) {
            state.events.close();
            state.events = null;
            refreshStatus();
        }
    };
    state.events.onerror = () => { /* the stream ended; status polling takes over */ };
}

$("clear-log").addEventListener("click", (e) => {
    e.preventDefault();          // inside <summary>: do not fold the panel
    log.textContent = "";
});

/* --- start and stop --------------------------------------------------------- */

$("start-capture").addEventListener("click", async () => {
    clearFieldErrors();
    busy(true);
    try {
        const data = await post("/api/capture", formValues());
        log.textContent = "";
        (data.warnings || []).forEach((w) => {
            write("warning: " + w, "warn");
            toast(w, { ms: 8000 });
        });
        state.job = data.job;
        state.statusAt = performance.now();
        state.selected = null;
        await loadSessions(data.job.out_name);
        applyJob();
        follow();
    } catch (e) {
        if (!(e.status === 400 && showFieldError(e.message))) toast(e.message, { error: true });
        refreshStatus();
    } finally {
        busy(false);
    }
});

$("stop-job").addEventListener("click", async () => {
    $("stop-job").disabled = true;
    try {
        await post("/api/stop");
        toast("Stopping the session. pi5la closes the current burst first");
    } catch (e) {
        toast(e.message, { error: true });
    }
});

/* --- sessions --------------------------------------------------------------- */

async function loadSessions(prefer) {
    const data = await api("/api/captures");
    state.sessions = data.captures;
    picker.textContent = "";
    for (const s of state.sessions) {
        const live = s.name === liveSession() ? ", running" : "";
        picker.append(el("option", { value: s.name, text: `${s.name} · ${plural(s.burst_count, "burst", "bursts")}${live}` }));
    }
    const names = state.sessions.map((s) => s.name);
    const live = liveSession();
    if (live && !names.includes(live)) {
        /* pi5la creates the session folder a moment after it starts. */
        picker.prepend(el("option", { value: live, text: `${live} · starting` }));
        names.unshift(live);
    }
    const pick = names.includes(prefer) ? prefer : live || names[0];
    $("empty").hidden = names.length > 0;
    $("view").hidden = names.length === 0;
    if (!pick) {
        state.session = null;
        updateDeleteButton();
        return;
    }
    picker.value = pick;
    await loadSession(pick);
}

async function loadSession(name) {
    try {
        const data = await api("/api/sessions/" + encodeURIComponent(name));
        if (picker.value !== name) return;   // the user picked another one meanwhile
        state.session = data.session;
        const option = picker.selectedOptions[0];
        if (option) {
            option.textContent = `${name} · ${plural(data.session.burst_count, "burst", "bursts")}` +
                (data.session.running ? ", running" : "");
        }
    } catch (e) {
        if (e.status !== 404) throw e;
        if (name !== liveSession()) return loadSessions();
        state.session = { name, running: true, protocol: "uart-spi", bursts: [], burst_count: 0, started: null };
    }
    render();
}

picker.addEventListener("change", () => {
    state.selected = null;
    state.detailsKey = "";
    loadSession(picker.value);
});

function updateDeleteButton() {
    const s = state.session;
    $("delete-session").disabled = !s || s.name === liveSession();
    $("delete-session").title = s && s.name === liveSession() ? "Stop the session before deleting it" : "";
}

$("delete-session").addEventListener("click", async () => {
    const s = state.session;
    if (!s) return;
    const ok = await confirmDialog(
        `Delete session ${s.name} and its ${plural(s.bursts.length, "burst", "bursts")}? ` +
        "The files are removed from this Node and cannot be recovered.", "Delete session");
    if (!ok) return;
    try {
        await api("/api/sessions/" + encodeURIComponent(s.name), { method: "DELETE" });
        toast(`Session ${s.name} deleted`);
        state.selected = null;
        await loadSessions();
    } catch (e) {
        toast(e.message, { error: true });
    }
});

/* --- rendering --------------------------------------------------------------- */

function origin(s) {
    return s.started || (s.bursts[0] && s.bursts[0].start_time) || 0;
}

function render() {
    const s = state.session;
    if (!s) return;
    renderStats(s);
    renderTimeline(s);
    renderTable(s);
    renderDetails(s);
    updateDeleteButton();
    updateForwardingChip();
}

function renderStats(s) {
    const bursts = s.bursts;
    const sent = bursts.filter((b) => b.shipped);
    $("stat-bursts").textContent = bursts.length.toLocaleString();
    $("stat-events").textContent = sent.reduce((n, b) => n + (b.shipped_docs || 0), 0).toLocaleString();
    $("stat-sent").textContent = sent.length.toLocaleString();
    $("stat-waiting").textContent = bursts.filter((b) => !b.shipped && b.on_disk).length.toLocaleString();
    const last = bursts[bursts.length - 1];
    const now = serverNow();
    const lastEl = $("stat-last");
    lastEl.className = "small";
    if (!last) lastEl.textContent = "none";
    else if (now) lastEl.textContent = `${Math.max(0, now - last.start_time).toFixed(1)} s ago`;
    else lastEl.textContent = offset(last.start_time - origin(s), 1);
}

/* A tick step that keeps labels at least 72 px apart, and at most 10 of them. */
function tickStep(span, width) {
    const most = Math.max(2, Math.min(10, Math.floor(width / 72)));
    const steps = [1e-3, 2e-3, 5e-3, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
    return steps.find((st) => span / st <= most) || 7200;
}

function tickLabel(sec, step) {
    if (step >= 60) return `+${(sec / 60).toFixed(step % 60 ? 1 : 0)} min`;
    return `+${sec.toFixed(Math.max(0, Math.ceil(-Math.log10(step) - 1e-9)))} s`;
}

function timeWindow(s) {
    const t0 = origin(s);
    const bursts = s.bursts;
    const lastEnd = bursts.length
        ? Math.max(...bursts.map((b) => b.start_time + (b.duration_s || 0))) : t0;
    const end = serverNow() || lastEnd;
    if (state.windowS === 0) {
        const span = Math.max(end - t0, 1);
        return { a: t0, b: t0 + span * 1.02, t0 };
    }
    const b = Math.max(end, t0 + state.windowS * 0.98) + state.windowS * 0.02;
    return { a: b - state.windowS, b, t0 };
}

function burstSummary(b, t0) {
    const clockErr = typeof b.clock_max_error_us === "number" ? ` ±${b.clock_max_error_us} µs` : "";
    const buses = laneKeys(b.protocol, b).map(laneLabel).join(" + ");
    return `Burst ${burstNumber(b.name)} · ${buses}\n` +
        `Start     ${offset(b.start_time - t0)}${clockErr}\n` +
        `Duration  ${duration(b.duration_s)}\n` +
        `Status    ${statusText(b)}`;
}

function renderTimeline(s) {
    const width = Math.max(timeline.clientWidth - LABEL_PX, 200);
    const { a, b, t0 } = timeWindow(s);
    const span = b - a;
    const x = (t) => ((t - a) / span) * width;

    const ruler = $("ruler");
    ruler.textContent = "";
    const step = tickStep(span, width);
    for (let t = Math.ceil((a - t0) / step) * step; t0 + t <= b; t += step) {
        if (t < 0) continue;
        ruler.append(el("div", { class: "tick", style: `left:${x(t0 + t)}px` },
            [el("span", { text: tickLabel(t, step) })]));
    }

    const lanes = $("lanes");
    lanes.textContent = "";
    const mixed = s.protocol === "uart-spi" || s.bursts.some((burst) => burst.protocol === "uart-spi");
    const declared = laneKeys(mixed ? "uart-spi" : s.protocol);
    const used = new Set(s.bursts.flatMap((burst) => laneKeys(burst.protocol, burst)));
    const shown = LANES.filter((lane) => used.has(lane.key) || ((mixed || !used.size) && declared.includes(lane.key)));
    for (const lane of shown) {
        const inLane = s.bursts.filter((b) => laneKeys(b.protocol, b).includes(lane.key));
        const latest = inLane[inLane.length - 1];
        const rx = latest?.decode_channel ?? s.decode_channel;
        const spi = latest?.spi ?? s.spi;
        let sub = "";
        if (lane.key === "uart" && Number.isInteger(rx)) sub = `RX CH${rx}`;
        if (lane.key === "spi" && spi) {
            const channels = [spi.clk, spi.mosi, spi.miso, spi.cs].filter(Number.isInteger);
            if (channels.length) sub = `CH${channels.join("/")}`;
        }
        const track = el("div", { class: "lane-track" });
        for (const bu of inLane) {
            const end = bu.start_time + (bu.duration_s || 0);
            if (end < a || bu.start_time > b) continue;
            const left = x(bu.start_time);
            const block = el("button", {
                type: "button", class: "block", tabindex: "-1",
                style: `left:${left.toFixed(1)}px;width:${Math.max(3, x(end) - left - 1).toFixed(1)}px`,
                "aria-label": `${lane.label}, ${offset(bu.start_time - t0, 1)}, ${duration(bu.duration_s)}`,
                "aria-pressed": String(bu.name === state.selected),
                "data-name": bu.name,
            });
            block.addEventListener("click", () => select(bu.name));
            block.addEventListener("mouseenter", () => showTooltip(block, bu, t0));
            block.addEventListener("mouseleave", hideTooltip);
            if (bu.name === state.hovered) requestAnimationFrame(() => showTooltip(block, bu, t0));
            track.append(block);
        }
        lanes.append(el("div", { class: "lane lane-" + lane.key }, [
            el("div", { class: "lane-label" }, [
                el("span", { class: "swatch", "aria-hidden": "true" }),
                el("span", { text: lane.label }),
                el("span", { class: "mono", text: sub }),
            ]),
            track,
        ]));
    }

    const empty = $("timeline-empty");
    if (!s.bursts.length) {
        empty.hidden = false;
        empty.textContent = s.running
            ? "Listening. A burst starts at the first edge on any channel and appears here when it closes."
            : "This session has no bursts.";
    } else {
        empty.hidden = true;
    }
}

function showTooltip(block, b, t0) {
    state.hovered = b.name;
    tooltip.textContent = burstSummary(b, t0);
    tooltip.hidden = false;
    const frame = tooltip.parentElement.getBoundingClientRect();
    const r = block.getBoundingClientRect();
    const left = Math.min(r.left - frame.left, frame.width - tooltip.offsetWidth - 8);
    tooltip.style.left = `${Math.max(8, left)}px`;
    tooltip.style.top = `${r.bottom - frame.top + 8}px`;
}

function hideTooltip() {
    state.hovered = null;
    tooltip.hidden = true;
}

function statusText(b) {
    if (b.shipped) return b.shipped_docs
        ? `Input accepted ${plural(b.shipped_docs, "event", "events")}` : "No events decoded";
    if (!b.on_disk) return "Removed";
    if (state.session?.running && state.env?.forwarding_url_usable) return "Waiting";
    return "Not sent";
}

function renderTable(s) {
    const tbody = document.querySelector("#bursts tbody");
    const t0 = origin(s);
    const rows = s.bursts.slice(-MAX_ROWS).reverse();
    $("burst-count-note").textContent = s.bursts.length > MAX_ROWS
        ? `Newest ${MAX_ROWS} of ${s.bursts.length.toLocaleString()}` : "";
    tbody.textContent = "";
    for (const b of rows) {
        const tr = el("tr", {
            tabindex: "0", "aria-selected": String(b.name === state.selected),
            onclick: () => select(b.name),
            onkeydown: (e) => { if (e.key === "Enter") { select(b.name); $("details").focus(); } },
        }, [
            el("td", { class: "id", text: burstNumber(b.name) }),
            el("td", { class: "num", text: offset(b.start_time - t0), title: isoUtc(b.first_edge_time_ns, b.start_time) }),
            el("td", { class: "num", text: duration(b.duration_s) }),
            el("td", { class: "num", text: b.gap_before_s ? duration(b.gap_before_s) : "–" }),
            el("td", { class: "num", text: b.edges !== null && b.edges !== undefined ? b.edges.toLocaleString() : "–" }),
            el("td", { text: statusText(b) }),
        ]);
        tbody.append(tr);
    }
}

/* --- selection and details ---------------------------------------------------- */

function select(name) {
    state.selected = name;
    render();
}

function selectedBurst() {
    const s = state.session;
    return s && state.selected ? s.bursts.find((b) => b.name === state.selected) : null;
}

timeline.addEventListener("keydown", (e) => {
    const s = state.session;
    if (!s || !s.bursts.length) return;
    const i = s.bursts.findIndex((b) => b.name === state.selected);
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        const next = i < 0 ? s.bursts.length - 1
            : Math.max(0, Math.min(s.bursts.length - 1, i + (e.key === "ArrowRight" ? 1 : -1)));
        select(s.bursts[next].name);
    } else if (e.key === "Enter" && i >= 0) {
        $("details").focus();
    } else if (e.key === "Escape") {
        state.selected = null;
        render();
    }
});

document.querySelectorAll("[data-window]").forEach((btn) => {
    btn.addEventListener("click", () => {
        state.windowS = Number(btn.dataset.window);
        document.querySelectorAll("[data-window]").forEach((b) =>
            b.setAttribute("aria-pressed", String(b === btn)));
        if (state.session) renderTimeline(state.session);
    });
});

function renderDetails(s) {
    const b = selectedBurst();
    const key = b ? JSON.stringify(b) : "";
    if (key === state.detailsKey) return;   // unchanged: keep any decode output on screen
    state.detailsKey = key;
    const body = $("details-body");
    body.textContent = "";
    if (!b) {
        $("details-title").textContent = "Burst details";
        body.append(el("p", { class: "hint", text: "Select a burst on the timeline or in the table to see its bytes." }));
        return;
    }
    const t0 = origin(s);
    const protocol = b.protocol || s.protocol;
    $("details-title").textContent = `Burst ${burstNumber(b.name)}`;

    const clockText = typeof b.clock_max_error_us === "number"
        ? `±${b.clock_max_error_us} µs, ${b.clock_synchronised ? "synchronised" : "not synchronised"}` : "not recorded";
    const rows = [
        ["First edge", isoUtc(b.first_edge_time_ns, b.start_time)],
        ["Offset", offset(b.start_time - t0)],
        ["Clock error", clockText],
        ["Duration", duration(b.duration_s)],
        ["Gap before", b.gap_before_s ? duration(b.gap_before_s) : "–"],
        ["Edges", b.edges !== null && b.edges !== undefined ? b.edges.toLocaleString() : "–"],
    ];
    if (b.baud) rows.push(["UART", `CH${b.decode_channel}, ${b.baud.toLocaleString()} baud`]);
    if (b.spi) {
        const wires = ["clk", "mosi", "miso", "cs"].filter((key) => Number.isInteger(b.spi[key]));
        rows.push(["SPI", "Mode " + b.spi.mode + ", " +
            wires.map((key) => key.toUpperCase() + " CH" + b.spi[key]).join(", ")]);
    }
    if (b.dut_id) rows.push(["DUT ID", b.dut_id]);
    rows.push(["Status", statusText(b)]);
    if (b.on_disk) rows.push(["On disk", humanSize(b.size)]);
    const meta = el("dl", { class: "meta" });
    for (const [k, v] of rows) meta.append(el("dt", { text: k }), el("dd", { text: v }));
    body.append(meta);

    const primary = laneKeys(protocol).filter((key) => key !== "raw");
    const panes = new Map();
    for (const { key, label } of LANES) {
        if (key === "raw" || (!b.on_disk && !primary.includes(key))) continue;
        const heading = el("summary", { class: `badge lane-${key}` }, [
            el("span", { class: "swatch", "aria-hidden": "true" }), label,
        ]);
        const preview = el("div");
        panes.set(key, preview);
        const pane = el("details", { class: "bytes protocol-pane", open: primary.includes(key) }, [heading, preview]);
        if (b.on_disk) pane.append(decodeForm(b, s, key));
        body.append(pane);
    }
    if (b.has_preview) loadPreview(b, panes);
    if (!b.on_disk) {
        body.append(el("p", { class: "hint", text: b.has_preview
            ? "The waveform was removed. The saved preview is available above."
            : "The waveform and decoded preview are unavailable." }));
    }
    if (b.on_disk) {
        body.append(el("a", { class: "btn", style: "display:inline-flex;align-items:center;align-self:flex-start;text-decoration:none",
            href: "/api/captures/" + b.name.split("/").map(encodeURIComponent).join("/"), text: "Download .sr" }));
    }
}

async function loadPreview(b, panes) {
    const [session, file] = b.name.split("/");
    try {
        const data = await api(`/api/sessions/${encodeURIComponent(session)}/bursts/${encodeURIComponent(file)}/preview`);
        const preview = data.preview;
        if (preview.directions) {
            for (const [name, payload] of Object.entries(preview.directions)) {
                if (name === "uart") panes.get("uart")?.append(...hexView(payload));
                if (name === "mosi" || name === "miso") {
                    panes.get("spi")?.append(el("div", { class: "eyebrow", text: name.toUpperCase() }),
                        ...spiPreview(payload));
                }
            }
        } else {
            const protocol = preview.protocol.toLowerCase();
            panes.get(protocol)?.append(...(protocol === "spi" ? spiPreview(preview) : hexView(preview)));
        }
    } catch (e) {
        for (const pane of panes.values()) {
            pane.append(el("p", { class: "hint", text: sentence(e.message) }));
        }
    }
}

function spiPreview(preview) {
    const bytes = preview.bytes_hex?.match(/[0-9a-f]{2}/gi) || [];
    if (!bytes.length) return [el("p", { class: "hint", text: "This burst decoded to no bytes." })];
    const decoded = bytes.map((hex) => {
        const byte = parseInt(hex, 16);
        return (byte >= 32 && byte <= 126) || [9, 10, 13].includes(byte)
            ? String.fromCharCode(byte) : ".";
    }).join("").replace(/[\r\n]+$/, "");
    const result = [el("pre", { class: "hex decode-out", text: decoded || "No printable text." })];
    if (preview.truncated) {
        result.push(el("p", { class: "hint", text: `Preview shows the first ${bytes.length} bytes.` }));
    }
    return result;
}

/* Offset, eight bytes, ASCII; design system section 5, hex and payload views. */
function hexView(p) {
    const bytes = (p.bytes_hex || "").trim().split(/\s+/).filter(Boolean);
    const out = [];
    if (!bytes.length) return [el("p", { class: "hint", text: "This burst decoded to no bytes." })];
    const pre = el("pre", { class: "hex", "aria-label": `${bytes.length} bytes` });
    for (let i = 0; i < bytes.length; i += 8) {
        const row = bytes.slice(i, i + 8);
        const ascii = row.map((h) => {
            const c = parseInt(h, 16);
            return c >= 0x20 && c < 0x7f ? String.fromCharCode(c) : ".";
        }).join("");
        pre.append(el("span", { class: "off", text: i.toString(16).toUpperCase().padStart(4, "0") }),
            "  " + row.map((h) => h.toUpperCase()).join(" ").padEnd(23) + "  ",
            el("span", { class: "asc", text: ascii }), "\n");
    }
    out.push(pre);
    if (p.ascii) out.push(el("div", { class: "ascii-line", text: p.ascii, title: "As text" }));
    const note = `${plural(bytes.length, "byte", "bytes")} from ${plural(p.events || 0, "event", "events")}`;
    out.push(el("p", { class: "hint", text: p.truncated ? `Preview shows the first ${note}.` : sentence(note) }));
    return out;
}

function decodeForm(b, s, protocol) {
    const wrap = el("form", { class: "decode-form", novalidate: true });
    const field = (label, name, value, placeholder) => el("label", { class: "field" }, [label,
        el("input", { name, value: value === undefined || value === null ? "" : String(value), placeholder: placeholder || null, inputmode: "numeric" })]);
    const spi = b.spi || s.spi || { clk: 0, mosi: 1, mode: 0, bitorder: "msb-first", cs_polarity: "active-low" };
    const choice = (label, name, selected, options) => el("label", { class: "field" }, [
        label, el("select", { name }, options.map((value) =>
            el("option", { value, text: value, selected: String(selected) === value }))),
    ]);
    const groups = {
        uart: el("div", { class: "pair" }, [field("RX channel", "rx", b.decode_channel ?? s.decode_channel ?? 0), field("Baud rate", "baudrate", b.baud || 115200)]),
        i2c: el("div", { class: "pair" }, [field("SCL channel", "scl", 0), field("SDA channel", "sda", 1)]),
        spi: el("div", {}, [
            el("div", { class: "pair" }, [field("Clock channel", "clk", spi.clk), field("MOSI channel", "mosi", spi.mosi, "optional")]),
            el("div", { class: "pair" }, [field("MISO channel", "miso", spi.miso, "optional"), field("Chip select channel", "cs", spi.cs, "optional")]),
            el("div", { class: "pair" }, [choice("SPI mode", "mode", spi.mode, ["0", "1", "2", "3"]),
                choice("Bit order", "bitorder", spi.bitorder, ["msb-first", "lsb-first"])]),
            choice("Chip select polarity", "cs_polarity", spi.cs_polarity, ["active-low", "active-high"]),
        ]),
    };
    const out = el("pre", { class: "hex decode-out", hidden: true, "aria-live": "polite" });
    const run = el("button", { type: "submit", class: "btn", text: `Decode ${laneLabel(protocol)}` });
    wrap.append(groups[protocol], run, out);
    wrap.addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = { name: b.name, channels: s.channels || 8, base_gpio: s.base_gpio ?? 2, protocol };
        for (const input of groups[protocol].querySelectorAll("input, select")) body[input.name] = input.value;
        run.disabled = true;
        out.hidden = false;
        out.textContent = "Decoding…";
        try {
            const data = await post("/api/decode", body);
            const output = data.text.trim();
            out.textContent = data.exit_code
                ? `Decoder exited with code ${data.exit_code}.${output ? "\n" + output : ""}`
                : output || "No output. Check the channels and decoder settings.";
        } catch (err) {
            out.textContent = sentence(err.message);
        } finally {
            run.disabled = false;
        }
    });
    return wrap;
}

/* --- chrome: theme and sidebar ------------------------------------------------- */

function syncThemeButton() {
    const dark = document.documentElement.classList.contains("ws-dark");
    $("toggle-theme").setAttribute("aria-label", dark ? "Use light theme" : "Use dark theme");
}

$("toggle-theme").addEventListener("click", () => {
    const dark = document.documentElement.classList.toggle("ws-dark");
    localStorage.setItem("ws-theme", dark ? "dark" : "light");
    syncThemeButton();
});

function setSidebar(open) {
    document.querySelector(".shell").classList.toggle("collapsed", !open);
    $("toggle-sidebar").setAttribute("aria-expanded", String(open));
    $("toggle-sidebar").setAttribute("aria-label", open ? "Hide settings" : "Show settings");
    localStorage.setItem("ws-sidebar", open ? "open" : "closed");
    if (state.session) renderTimeline(state.session);
}

$("toggle-sidebar").addEventListener("click", () =>
    setSidebar(document.querySelector(".shell").classList.contains("collapsed")));

window.addEventListener("resize", () => { if (state.session) renderTimeline(state.session); });

/* --- loops --------------------------------------------------------------------- */

async function poll() {
    try {
        await refreshStatus();
        const live = liveSession();
        if (live && picker.value === live) await loadSession(live);
    } catch (e) {
        /* The page server is down or restarting; say so once, keep trying. */
        if (!state.offline) toast("The page server is not answering. It is retried every few seconds", { error: true });
        state.offline = true;
        setTimeout(poll, IDLE_POLL_MS);
        return;
    }
    state.offline = false;
    setTimeout(poll, running() ? POLL_MS : IDLE_POLL_MS);
}

setInterval(() => {
    if (!running()) return;
    updateJobChip();
    const s = state.session;
    if (s && s.running) {
        renderTimeline(s);
        renderStats(s);
    }
}, FRAME_MS);

(async function init() {
    syncThemeButton();
    if (localStorage.getItem("ws-sidebar") === "closed") setSidebar(false);
    updateStopNote();
    updateForwardingChip();
    try {
        await refreshStatus();
        await loadSessions(liveSession());
        if (running()) follow();
    } catch (e) {
        toast(e.message, { error: true });
    }
    setTimeout(poll, running() ? POLL_MS : IDLE_POLL_MS);
})();
