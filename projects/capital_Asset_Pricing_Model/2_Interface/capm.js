
const tabs = document.querySelectorAll(".mc-card");
const panels = document.querySelectorAll(".mc-panel");

function openTab(name, scroll) {
    tabs.forEach(tab => {
        tab.classList.toggle("active", tab.dataset.tab === name);
    });
    panels.forEach(panel => {
        panel.classList.toggle("active", panel.id === name);
    });
    if (scroll) {
        document.getElementById(name).scrollIntoView({ behavior: "smooth", block: "start" });
    }
}

tabs.forEach(tab => {
    tab.addEventListener("click", event => {
        event.preventDefault();
        openTab(tab.dataset.tab, true);
        history.replaceState(null, "", "#" + tab.dataset.tab);
    });
});

const fromHash = window.location.hash.replace("#", "");
const hashPanel = document.getElementById(fromHash);
if (hashPanel && hashPanel.classList.contains("mc-panel")) {
    openTab(fromHash, false);
}


/* ---------- TAB 2: kode dan hasil ---------- */
const KODE_URL = "../1_Model/CAPM.py";
const HASIL_URL = "../1_Model/outputs/hasil.json";

const codeText = document.getElementById("codeText");
const copyButton = document.getElementById("copyCode");

fetch(KODE_URL)
    .then(response => {
        if (!response.ok) throw new Error("not found");
        return response.text();
    })
    .then(text => {
        codeText.textContent = text.trimEnd();
    })
    .catch(() => {
        codeText.textContent =
            "Could not load CAPM.py. Open this page with Live Server " +
            "or the published site, not by double-clicking the file.";
    });

copyButton.addEventListener("click", () => {
    navigator.clipboard.writeText(codeText.textContent).then(() => {
        copyButton.textContent = "Copied";
        setTimeout(() => {
            copyButton.textContent = "Copy Code";
        }, 1500);
    });
});

const formatPersen = x => (x * 100).toFixed(1) + "%";
const formatRupiah = x => "Rp" + Math.round(x).toLocaleString("en-US");

/* fetch(HASIL_URL)
    .then(response => {
        if (!response.ok) throw new Error("not found");
        return response.json();
    })
    .then(h => {
        document.getElementById("mProfit").textContent = formatPersen(h.peluang_untung);
        document.getElementById("mLoss").textContent = formatPersen(h.peluang_rugi);
        document.getElementById("mVar").textContent = formatRupiah(h.var_95);
        document.getElementById("mVarNote").textContent =
        formatPersen(h.var_95 / h.modal_awal) + " of the initial capital";
        const setText = (id, text) => { document.getElementById(id).textContent = text; };
        setText("mEs", formatRupiah(h.es_95));
        setText("mEsNote", formatPersen(h.es_95 / h.modal_awal) + " of the initial capital");
        setText("mAvg", formatRupiah(h.rata_akhir));
        setText("mMed", formatRupiah(h.median_akhir));
        setText("mP5", formatRupiah(h.persentil_5));
        setText("mP95", formatRupiah(h.persentil_95));
        setText("mKey", "Key finding: a " + formatPersen(h.peluang_untung) +
            " chance of profit, but the worst 5% of scenarios lose " +
            formatRupiah(h.es_95) + " on average.");
        document.getElementById("mMeta").textContent =
            h.saham.join(", ") + " · " + h.periode[0] + " to " + h.periode[1] + " · " +
            h.jumlah_simulasi.toLocaleString("en-US") + " simulations · " +
            h.jumlah_hari + " trading days";
    })
    .catch(() => {
        document.getElementById("mMeta").textContent =
            "Results file not found yet. Run the Python script once to create it.";
    }); */


/* ---------- TAB 2: CAPM RESULTS ---------- */
const fmtPct = (x, d = 1) => (x * 100).toFixed(d) + "%";
const fmtP = p => (p < 0.001 ? "<0.001" : p.toFixed(3));

fetch(HASIL_URL)
    .then(response => {
        if (!response.ok) throw new Error("not found");
        return response.json();
    })
    .then(h => {
        const setText = (id, text) => { document.getElementById(id).textContent = text; };
        const stocks = h.stocks;

        const months = stocks.map(s => s.observations);
        const minM = Math.min(...months), maxM = Math.max(...months);
        const monthsText = minM === maxM ? String(minM) : minM + "–" + maxM;

        setText("mMeta", stocks.map(s => s.company).join(", ") + " · market index " + h.market_index +
            " · " + h.period[0] + " to " + h.period[1] + " · " + monthsText + " monthly observations");
        setText("mPremium", fmtPct(h.market_premium_annual, 2));
        setText("mRf", fmtPct(h.risk_free_last, 2));
        setText("mMkt", fmtPct(h.market_return_annual, 2));
        setText("mMonths", monthsText);

        const byBeta = stocks.slice().sort((a, b) => b.beta - a.beta);
        const hi = byBeta[0], lo = byBeta[byBeta.length - 1];
        let key = "Key finding: " + hi.company + " has the highest beta (" + hi.beta.toFixed(2) +
            ") and " + lo.company + " the lowest (" + lo.beta.toFixed(2) +
            "). A beta above 1 means the stock tends to move more than the market; below 1, less.";
        if (h.market_premium_annual <= 0) {
            key += " Note: the market risk premium is not positive in this sample, so the CAPM expected returns are not economically meaningful.";
        }
        setText("mKey", key);

        document.getElementById("capmRows").innerHTML = stocks.map(s =>
            "<tr><td><strong>" + s.company + "</strong><br><small>" + s.ticker + "</small></td>" +
            "<td>" + s.beta.toFixed(3) + "</td>" +
            "<td>" + s.beta_ci_low.toFixed(3) + " to " + s.beta_ci_high.toFixed(3) + "</td>" +
            "<td>" + s.beta_t.toFixed(2) + "</td>" +
            "<td>" + fmtP(s.beta_p) + "</td>" +
            "<td>" + s.r2.toFixed(3) + "</td>" +
            "<td>" + fmtPct(s.alpha_monthly, 2) + "</td>" +
            "<td>" + fmtP(s.alpha_p) + "</td>" +
            "<td>" + fmtPct(s.capm_expected_annual) + "</td>" +
            "<td>" + fmtPct(s.historical_return_annual) + "</td></tr>").join("");
    })
    .catch(() => {
        document.getElementById("mMeta").textContent =
            "Results file not found yet. Run CAPM.py once to create hasil.json.";
    });



 /* ---------- TAB 3: UPLOAD CSV & DATA ---------- */
const stocks = new Map(); // nama -> {dates, closes, priceCol}
const MAX_FILES = 10;
const MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, mei: 5, jun: 6, jul: 7,
                 aug: 8, agu: 8, sep: 9, oct: 10, okt: 10, nov: 11, dec: 12, des: 12 };

const csvInput = document.getElementById("csvFiles");
const dropZone = document.getElementById("dropZone");
const fileListEl = document.getElementById("fileList");
const csvStatus = document.getElementById("csvStatus");
const runButton = document.getElementById("runSimulation");
const simResults = document.getElementById("simResults");

const esc = s => s.replace(/[&<>"]/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const iso = (y, m, d) => y + "-" + String(m).padStart(2, "0") + "-" + String(d).padStart(2, "0");

// memecah satu baris CSV dengan memperhatikan tanda kutip
function splitLine(line, sep) {
    const out = [];
    let cur = "", quoted = false;
    for (const ch of line) {
        if (ch === '"') quoted = !quoted;
        else if (ch === sep && !quoted) { out.push(cur.trim()); cur = ""; }
        else cur += ch;
    }
    out.push(cur.trim());
    return out;
}

// "5,250.00" / "5.250,00" / "5250" -> angka
function parseNumber(raw) {
    let s = raw.replace(/[^\d.,-]/g, "");
    if (!s) return NaN;
    const hasDot = s.includes("."), hasComma = s.includes(",");
    if (hasDot && hasComma) {
        s = s.lastIndexOf(",") > s.lastIndexOf(".")
            ? s.replace(/\./g, "").replace(",", ".")
            : s.replace(/,/g, "");
    } else if (hasComma) {
        s = /^-?\d{1,3}(,\d{3})+$/.test(s) ? s.replace(/,/g, "") : s.replace(",", ".");
    } else if (hasDot && /^-?\d{1,3}(\.\d{3})+$/.test(s)) {
        s = s.replace(/\./g, "");
    }
    return parseFloat(s);
}

// semua format tanggal -> YYYY-MM-DD
function parseDates(rawList) {
    let dayFirst = rawList.some(r => /^\d{1,2}\.\d{1,2}\.\d{4}$/.test(r));
    for (const r of rawList) {
        const m = r.match(/^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})$/);
        if (!m) continue;
        if (+m[1] > 12) { dayFirst = true; break; }
        if (+m[2] > 12) { dayFirst = false; break; }
    }
    return rawList.map(r => {
        let m = r.match(/^(\d{4})[\/.-](\d{1,2})[\/.-](\d{1,2})/);
        if (m) return iso(m[1], m[2], m[3]);
        m = r.match(/^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})$/);
        if (m) return dayFirst ? iso(m[3], m[2], m[1]) : iso(m[3], m[1], m[2]);
        m = r.match(/^([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})$/);
        if (m && MONTHS[m[1].toLowerCase()]) return iso(m[3], MONTHS[m[1].toLowerCase()], m[2]);
        m = r.match(/^(\d{1,2}) ([A-Za-z]{3})[a-z]*\.? (\d{4})$/);
        if (m && MONTHS[m[2].toLowerCase()]) return iso(m[3], MONTHS[m[2].toLowerCase()], m[1]);
        return null;
    });
}

function parseCsv(text, numFn = parseNumber) {
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).filter(l => l.trim());
    if (lines.length < 3) throw new Error("file is empty");

    const commas = (lines[0].match(/,/g) || []).length;
    const semis = (lines[0].match(/;/g) || []).length;
    const sep = semis > commas ? ";" : ",";
    const head = splitLine(lines[0], sep).map(h => h.toLowerCase());

    const di = head.findIndex(h => h === "date" || h === "tanggal");
    let pi = -1;
    for (const name of ["adj close", "adj_close", "close", "price", "terakhir", "penutupan", "last"]) {
        pi = head.indexOf(name);
        if (pi >= 0) break;
    }
    if (di < 0 || pi < 0) {
        throw new Error("Date or Close column not found (columns: " + head.join(", ") + ")");
    }

    const rows = lines.slice(1).map(l => splitLine(l, sep));
    const dates = parseDates(rows.map(r => r[di] || ""));
    const map = new Map();
    rows.forEach((r, i) => {
        const p = numFn(r[pi] || "");
        if (dates[i] && p > 0) map.set(dates[i], p);
    });
    if (map.size < 13) {
        throw new Error("only " + map.size + " valid rows read. First data row: " + lines[1].slice(0, 70));
    }

    const sorted = Array.from(map.keys()).sort();
    return { dates: sorted, closes: sorted.map(d => map.get(d)), priceCol: head[pi] };
}

function cleanName(file) {
    const n = file.name.replace(/\.csv$/i, "")
        .replace(/stock price history|historical data|riwayat harga saham|data historis|\(\d+\)/gi, "")
        .replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
    return (n || file.name).slice(0, 28);
}


/* ---------- TAB 3: CAPM INPUTS ---------- */
let market = null, rfData = null;
const mktFile = document.getElementById("mktFile");
const mktDrop = document.getElementById("mktDrop");
const mktInfo = document.getElementById("mktInfo");
const rfFile = document.getElementById("rfFile");
const rfDrop = document.getElementById("rfDrop");
const rfInfo = document.getElementById("rfInfo");

// bond yields are never above 100, so a lone comma is a decimal comma ("6,543" = 6.543)
function parseYieldNumber(raw) {
    let s = String(raw).replace(/[^\d.,-]/g, "");
    if (!s) return NaN;
    if (s.includes(",") && s.includes(".")) {
        s = s.lastIndexOf(",") > s.lastIndexOf(".") ? s.replace(/\./g, "").replace(",", ".") : s.replace(/,/g, "");
    } else if (s.includes(",")) {
        s = s.replace(",", ".");
    }
    return parseFloat(s);
}

const monthKey = d => d.slice(0, 7);                       // "2024-03-15" -> "2024-03"
function shiftMonth(k, step) {
    const t = parseInt(k.slice(0, 4), 10) * 12 + parseInt(k.slice(5), 10) - 1 + step;
    return Math.floor(t / 12) + "-" + String(t % 12 + 1).padStart(2, "0");
}

// last observation of each month (dates are sorted), like resample("ME").last() in Python
function lastPerMonth(dates, values) {
    const out = new Map();
    dates.forEach((d, i) => out.set(monthKey(d), values[i]));
    return out;
}

// simple monthly return; a month without a previous month gets no return (like pct_change)
function monthlyReturns(levels) {
    const out = new Map();
    levels.forEach((v, k) => {
        const prev = levels.get(shiftMonth(k, -1));
        if (prev !== undefined) out.set(k, v / prev - 1);
    });
    return out;
}

function buildMonthly() {
    const mktRet = monthlyReturns(lastPerMonth(market.dates, market.closes));
    const yields = lastPerMonth(rfData.dates, rfData.closes.map(v => v / 100));   // annual yield as a decimal
    // risk-free rate for month t = yield at the end of month t-1, converted to a monthly rate
    const rfMonthly = new Map();
    yields.forEach((y, k) => rfMonthly.set(shiftMonth(k, 1), Math.pow(1 + y, 1 / 12) - 1));

    const perStock = Array.from(stocks.entries()).map(([name, s]) => {
        const r = monthlyReturns(lastPerMonth(s.dates, s.closes));
        const months = Array.from(r.keys()).filter(k => mktRet.has(k) && rfMonthly.has(k));
        const dropped = Array.from(r.keys()).filter(k => mktRet.has(k) && !rfMonthly.has(k)).length;
        return { name, months, dropped,
                 stock: months.map(k => r.get(k)),
                 market: months.map(k => mktRet.get(k)),
                 rf: months.map(k => rfMonthly.get(k)) };
    });
    const premiumMonths = Array.from(mktRet.keys()).filter(k => rfMonthly.has(k));
    return { perStock, yields, rfMonthly, mktRet, premiumMonths };
}

const describe = s => fmtInt0(s.dates.length) + " prices · " + s.dates[0] + " to " +
    s.dates[s.dates.length - 1] + " · column \"" + s.priceCol + "\"";
const fmtInt0 = x => x.toLocaleString("en-US");

function renderInputs() {
    fileListEl.innerHTML = "";
    stocks.forEach((s, name) => {
        const li = document.createElement("li");
        li.innerHTML = '<div><strong></strong><small></small></div><button type="button" aria-label="Remove">×</button>';
        li.querySelector("strong").textContent = name;
        li.querySelector("small").textContent = describe(s);
        li.querySelector("button").addEventListener("click", () => { stocks.delete(name); renderInputs(); });
        fileListEl.appendChild(li);
    });
    csvStatus.textContent = stocks.size ? stocks.size + " stock file(s) loaded." : "No stock files yet.";
    mktInfo.textContent = market ? market.name + " · " + describe(market) : "No market file yet.";
    rfInfo.textContent = rfData
        ? rfData.name + " · " + describe(rfData) + " · latest yield " + rfData.closes[rfData.closes.length - 1].toFixed(2) + "%"
        : "No risk-free file yet.";
    runButton.disabled = !(stocks.size && market && rfData);
}

async function addStocks(files) {
    const errors = [];
    for (const file of Array.from(files)) {
        if (stocks.size >= MAX_FILES) { errors.push("maximum " + MAX_FILES + " files"); break; }
        if (file.size > 5 * 1024 * 1024) { errors.push(file.name + ": larger than 5 MB"); continue; }
        try {
            const data = parseCsv(await file.text());
            const base = cleanName(file);
            let name = base, k = 2;
            while (stocks.has(name)) name = base + " " + k++;
            stocks.set(name, data);
        } catch (err) {
            errors.push(file.name + ": " + err.message);
        }
    }
    renderInputs();
    if (errors.length) csvStatus.textContent += " Problem: " + errors.join(" | ");
}

async function loadSingle(file, kind) {
    if (!file) return;
    const info = kind === "rf" ? rfInfo : mktInfo;
    try {
        if (file.size > 5 * 1024 * 1024) throw new Error("larger than 5 MB");
        const text = await file.text();
        const data = kind === "rf" ? parseCsv(text, parseYieldNumber) : parseCsv(text);
        if (kind === "rf" && Math.max(...data.closes) > 100) {
            throw new Error("values above 100 do not look like a yield in percent per year");
        }
        data.name = cleanName(file);
        if (kind === "rf") rfData = data; else market = data;
        renderInputs();
    } catch (err) {
        renderInputs();
        info.textContent = "Could not read the file: " + err.message;
    }
}

function wireDrop(zone, input, handler) {
    input.addEventListener("change", e => { handler(e.target.files); input.value = ""; });
    ["dragenter", "dragover"].forEach(ev =>
        zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.add("dragover"); }));
    ["dragleave", "drop"].forEach(ev =>
        zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.remove("dragover"); }));
    zone.addEventListener("drop", e => handler(e.dataTransfer.files));
}
wireDrop(dropZone, csvInput, addStocks);
wireDrop(mktDrop, mktFile, files => loadSingle(files[0], "market"));
wireDrop(rfDrop, rfFile, files => loadSingle(files[0], "rf"));

// temporary: shows what the monthly data looks like (the CAPM regression comes in the next step)
function showDataCheck() {
    const d = buildMonthly();
    const rows = d.perStock.map(s =>
        "<tr><td>" + esc(s.name) + "</td><td>" + s.months.length + "</td><td>" + (s.months[0] || "–") +
        "</td><td>" + (s.months[s.months.length - 1] || "–") + "</td><td>" + s.dropped + "</td></tr>").join("");
    const few = d.perStock.filter(s => s.months.length < 24).map(s => s.name);
    const dropped = d.perStock.filter(s => s.dropped > 0).map(s => s.name);

    simResults.innerHTML =
        '<div class="mc-res-head"><h3>Data check</h3><span>monthly returns built from your files</span></div>' +
        '<div class="mc-chart-card"><h3>Monthly observations per stock</h3>' +
        '<p class="mc-caption">Each stock is matched with the market return and the risk-free rate of the same month. ' +
        "Market premium months: " + d.premiumMonths.length + ".</p>" +
        '<div class="mc-table-wrap"><table class="mc-result-table"><thead><tr><th>STOCK</th><th>MONTHLY OBSERVATIONS</th>' +
        "<th>FIRST MONTH</th><th>LAST MONTH</th><th>MONTHS WITHOUT RISK-FREE DATA</th></tr></thead><tbody>" + rows + "</tbody></table></div>" +
        (few.length ? '<p class="mc-hint">⚠ Fewer than 24 monthly observations for: ' + few.join(", ") +
            ". A beta estimated from so few months is very imprecise.</p>" : "") +
        (dropped.length ? '<p class="mc-hint">⚠ Some months were dropped because the risk-free file does not cover them (' +
            dropped.join(", ") + "). Upload a yield file that covers the same period.</p>" : "") + "</div>";
}
runButton.addEventListener("click", showDataCheck);

renderInputs();