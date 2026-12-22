/* ---------- TABS ---------- */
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


/* ---------- TAB 2: CODE AND RESULTS ---------- */
const KODE_URL = "../1_Model/blacksholes_and_greeks.py";
const HASIL_URL = "../1_Model/output/hasil.json";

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
            "Could not load blacksholes_and_greeks.py. Open this page with Live Server " +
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

const resMoney = x => x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const resPct = x => (x * 100).toFixed(2) + "%";

fetch(HASIL_URL)
    .then(response => {
        if (!response.ok) throw new Error("not found");
        return response.json();
    })
    .then(h => {
        const setText = (id, text) => { document.getElementById(id).textContent = text; };
        const i = h.inputs, eu = h.european, am = h.american, v = h.validation;

        setText("mMeta", h.meta
            ? "Tesla (TSLA) data as of " + h.meta.as_of + " (" + h.meta.source + "). European prices use the Black-Scholes formula; American prices use a " +
              i.steps + "-step binomial tree."
            : "Example inputs. European prices use the Black-Scholes formula; American prices use a " + i.steps + "-step binomial tree.");

        setText("rSpot", resMoney(i.S));
        setText("rVol", resPct(i.sigma));
        setText("rVolNote", h.meta ? "historical, last " + h.meta.vol_window + " trading days" : "annualised");
        setText("rRate", (i.r * 100).toFixed(3) + "%");
        setText("rMat", i.T.toFixed(2) + " years");
        setText("rStrike", "strike " + resMoney(i.K) + (Math.abs(i.S - i.K) / i.S < 0.01 ? " (at the money)" : ""));

        const priceRow = (label, e, a) =>
            "<tr><td>" + label + "</td><td>" + resMoney(e) + "</td><td>" + resMoney(a) +
            "</td><td>" + resMoney(a - e) + "</td></tr>";
        document.getElementById("priceRows").innerHTML =
            priceRow("Call", eu.call.price, am.call.price) + priceRow("Put", eu.put.price, am.put.price);

        const greekRows = [["Delta", "delta", 4], ["Gamma", "gamma", 5], ["Theta (per day)", "theta_day", 4],
                           ["Vega (per 1 vol pt)", "vega", 4], ["Rho (per 1% rate)", "rho", 4]];
        document.getElementById("greekRows").innerHTML = greekRows.map(([label, key, d]) =>
            "<tr><td>" + label + "</td><td>" + eu.call[key].toFixed(d) + "</td><td>" + eu.put[key].toFixed(d) +
            "</td><td>" + am.call[key].toFixed(d) + "</td><td>" + am.put[key].toFixed(d) + "</td></tr>").join("");

        setText("rValid", v.python_passed + " of " + v.python_total + " Python checks passed, plus " +
                v.excel_checks + " checks that compare the Excel formulas with Python.");
    })
    .catch(() => {
        document.getElementById("mMeta").textContent =
            "Results file not found yet. Run blacksholes_and_greeks.py once to create hasil.json.";
    });


/* ---------- TAB 3: BLACK-SCHOLES CALCULATOR ---------- */

/* Standard normal CDF and PDF (double precision, West 2005 / Hart 1968) */
function normPdf(x) { return Math.exp(-0.5 * x * x) / Math.sqrt(2 * Math.PI); }

function normCdf(x) {
    const a = Math.abs(x);
    let c;
    if (a > 37) {
        c = 0;
    } else {
        const e = Math.exp(-a * a / 2);
        if (a < 7.07106781186547) {
            let b = 3.52624965998911e-02 * a + 0.700383064443688;
            b = b * a + 6.37396220353165;
            b = b * a + 33.912866078383;
            b = b * a + 112.079291497871;
            b = b * a + 221.213596169931;
            b = b * a + 220.206867912376;
            c = e * b;
            b = 8.83883476483184e-02 * a + 1.75566716318264;
            b = b * a + 16.064177579207;
            b = b * a + 86.7807322029461;
            b = b * a + 296.564248779674;
            b = b * a + 637.333633378831;
            b = b * a + 793.826512519948;
            b = b * a + 440.413735824752;
            c = c / b;
        } else {
            let b = a + 0.65;
            b = a + 4 / b;
            b = a + 3 / b;
            b = a + 2 / b;
            b = a + 1 / b;
            c = e / b / 2.506628274631;
        }
    }
    return x > 0 ? 1 - c : c;
}

/* European Black-Scholes-Merton: price and Greeks */
function bsEuropean(S, K, r, v, T, q, isCall) {
    const sq = Math.sqrt(T);
    const d1 = (Math.log(S / K) + (r - q + 0.5 * v * v) * T) / (v * sq);
    const d2 = d1 - v * sq;
    const dq = Math.exp(-q * T), dr = Math.exp(-r * T);
    const pdf = normPdf(d1);
    const common = -S * dq * pdf * v / (2 * sq);
    let price, delta, thetaYear, rho;
    if (isCall) {
        price = S * dq * normCdf(d1) - K * dr * normCdf(d2);
        delta = dq * normCdf(d1);
        thetaYear = common - r * K * dr * normCdf(d2) + q * S * dq * normCdf(d1);
        rho = K * T * dr * normCdf(d2) / 100;
    } else {
        price = K * dr * normCdf(-d2) - S * dq * normCdf(-d1);
        delta = -dq * normCdf(-d1);
        thetaYear = common + r * K * dr * normCdf(-d2) - q * S * dq * normCdf(-d1);
        rho = -K * T * dr * normCdf(-d2) / 100;
    }
    return {
        price: price, delta: delta,
        gamma: dq * pdf / (S * v * sq),
        theta: thetaYear / 365,
        vega: S * dq * pdf * sq / 100,
        rho: rho, d1: d1, d2: d2
    };
}

/* Cox-Ross-Rubinstein binomial tree (American or European) */
function crrTree(S, K, r, v, T, q, isCall, american, N) {
    const dt = T / N, lnu = v * Math.sqrt(dt);
    const u = Math.exp(lnu), d = 1 / u;
    const p = (Math.exp((r - q) * dt) - d) / (u - d);
    if (!(p > 0 && p < 1)) return null;
    const disc = Math.exp(-r * dt), sg = isCall ? 1 : -1;
    const pw = new Float64Array(2 * N + 1);          // pw[k + N] = u^k
    for (let k = -N; k <= N; k++) pw[k + N] = Math.exp(k * lnu);
    const val = new Float64Array(N + 1);
    for (let j = 0; j <= N; j++) val[j] = Math.max(sg * (S * pw[(N - 2 * j) + N] - K), 0);
    const nodes = {};
    for (let i = N - 1; i >= 0; i--) {
        for (let j = 0; j <= i; j++) {
            let x = disc * (p * val[j] + (1 - p) * val[j + 1]);
            if (american) {
                const ex = sg * (S * pw[(i - 2 * j) + N] - K);
                if (ex > x) x = ex;
            }
            val[j] = x;
        }
        if (i <= 2) nodes[i] = Array.from(val.subarray(0, i + 1));
    }
    return { price: val[0], nodes: nodes, u: u, d: d, dt: dt };
}

/* American option: price and Greeks (tree Delta/Gamma/Theta, bumped Vega/Rho) */
function bsAmerican(S, K, r, v, T, q, isCall, N) {
    if (isCall && q <= 0 && r >= 0) {                // no early exercise: equals Black-Scholes
        return bsEuropean(S, K, r, v, T, q, true);
    }
    const t = crrTree(S, K, r, v, T, q, isCall, true, N);
    if (!t) return null;
    const v1 = t.nodes[1], v2 = t.nodes[2];
    const su = S * t.u, sd = S * t.d, suu = S * t.u * t.u, sdd = S * t.d * t.d;
    const delta = (v1[0] - v1[1]) / (su - sd);
    const dUp = (v2[0] - v2[1]) / (suu - S), dDn = (v2[1] - v2[2]) / (S - sdd);
    const gamma = (dUp - dDn) / (0.5 * (suu - sdd));
    const theta = (v2[1] - t.price) / (2 * t.dt) / 365;
    const px = (rr, vv) => crrTree(S, K, rr, vv, T, q, isCall, true, N).price;
    const hv = Math.min(0.01, v / 2), hr = 0.0005;
    const vega = (px(r, v + hv) - px(r, v - hv)) / (2 * hv) / 100;
    const rho = (px(r + hr, v) - px(r - hr, v)) / (2 * hr) / 100;
    return { price: t.price, delta: delta, gamma: gamma, theta: theta, vega: vega, rho: rho };
}

const BS_STEPS = 1000;
const bsIn = {
    S: document.getElementById("bsS"), K: document.getElementById("bsK"),
    r: document.getElementById("bsR"), v: document.getElementById("bsVol"),
    T: document.getElementById("bsT"), q: document.getElementById("bsQ")
};
const bsOut = document.getElementById("simResults");

const bsMoney = x => x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const bsGreek = (x, digits) => x.toFixed(digits === undefined ? 4 : digits);
const bsRead = el => { const x = parseFloat(el.value); return isNaN(x) ? null : x; };

function bsMetric(label, value, note) {
    return '<article class="mc-metric"><span>' + label + '</span><strong>' + bsMoney(value) +
           '</strong><small>' + note + '</small></article>';
}

function bsGreekRow(label, key, ec, ep, ac, ap, digits) {
    return "<tr><td>" + label + "</td><td>" + bsGreek(ec[key], digits) + "</td><td>" + bsGreek(ep[key], digits) +
           "</td><td>" + bsGreek(ac[key], digits) + "</td><td>" + bsGreek(ap[key], digits) + "</td></tr>";
}

function renderBS() {
    const S = bsRead(bsIn.S), K = bsRead(bsIn.K), r = bsRead(bsIn.r),
          v = bsRead(bsIn.v), T = bsRead(bsIn.T), q = bsRead(bsIn.q);

    if ([S, K, r, v, T, q].some(x => x === null) || S <= 0 || K <= 0 || v <= 0 || T <= 0 || q < 0) {
        bsOut.innerHTML = '<p class="mc-placeholder">Enter a positive stock price, strike, volatility and ' +
                          'maturity (and a dividend yield of 0 or more) to see the results.</p>';
        return;
    }

    const R = r / 100, V = v / 100, Q = q / 100;
    const ec = bsEuropean(S, K, R, V, T, Q, true);
    const ep = bsEuropean(S, K, R, V, T, Q, false);
    const ac = bsAmerican(S, K, R, V, T, Q, true, BS_STEPS);
    const ap = bsAmerican(S, K, R, V, T, Q, false, BS_STEPS);

    if (!ac || !ap) {
        bsOut.innerHTML = '<p class="mc-placeholder">These values are outside the range the binomial tree can ' +
                          'handle. Try a higher volatility or a shorter maturity.</p>';
        return;
    }

    const premium = ap.price - ep.price;
    const callNote = (Q <= 0 && R >= 0)
        ? "With no dividends an American call is never exercised early, so it equals the European call."
        : "With dividends, early exercise of the call can be worth something.";

    bsOut.innerHTML =
        '<div class="mc-metrics">' +
            bsMetric("European Call", ec.price, "Black-Scholes") +
            bsMetric("European Put", ep.price, "Black-Scholes") +
            bsMetric("American Call", ac.price, "binomial tree") +
            bsMetric("American Put", ap.price, "binomial tree") +
        "</div>" +
        '<div class="mc-chart-card">' +
            "<h3>Greeks</h3>" +
            '<p class="mc-caption">Theta per calendar day, Vega per +1 volatility point, Rho per +1% interest rate.</p>' +
            '<table class="mc-result-table"><thead><tr><th>GREEK</th><th>EUROPEAN CALL</th><th>EUROPEAN PUT</th>' +
            "<th>AMERICAN CALL</th><th>AMERICAN PUT</th></tr></thead><tbody>" +
            bsGreekRow("Delta", "delta", ec, ep, ac, ap) +
            bsGreekRow("Gamma", "gamma", ec, ep, ac, ap, 5) +
            bsGreekRow("Theta (per day)", "theta", ec, ep, ac, ap) +
            bsGreekRow("Vega (per 1 vol pt)", "vega", ec, ep, ac, ap) +
            bsGreekRow("Rho (per 1% rate)", "rho", ec, ep, ac, ap) +
            "</tbody></table>" +
            '<p class="mc-caption">Early-exercise premium of the put (American minus European): <strong>' +
            bsMoney(premium) + "</strong>. " + callNote + "</p>" +
        "</div>";
}

Object.values(bsIn).forEach(el => el.addEventListener("input", renderBS));

renderBS();