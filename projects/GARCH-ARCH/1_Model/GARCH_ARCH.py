"""
PEMODELAN VOLATILITAS USD/IDR: ARCH / GARCH / GJR / EGARCH + faktor global (VIX, DXY) + event (FOMC, BI)
=========================================================================================================
Hanya memakai numpy, pandas, scipy, matplotlib, openpyxl (tanpa statsmodels/arch).
Estimasi = Maximum Likelihood buatan sendiri (scipy.optimize), standard error = robust (sandwich, Bollerslev-Wooldridge).

TAHAP
 1  Baca, validasi, bersihkan, gabungkan data (+ pagar pengaman: seri salah, celah tanggal)
 2  Log-return, deskriptif, ADF/KPSS, Jarque-Bera, Ljung-Box, ARCH-LM, pemilihan persamaan rata-rata
 3  Estimasi ARCH(q) dan GARCH(1,1) [utama], GJR, EGARCH; normal & Student-t; seleksi AIC/BIC
 4  Diagnostik residual terstandarisasi + sign-bias test
 5  Model dengan regresor eksogen (EGARCH-X utama, GJR-X pelengkap): VIX, DXY, event; uji LR; persistensi sebelum/sesudah
 6  Event study (FOMC & BI, per jenis keputusan)
 7  Peramalan volatilitas, VaR/ES, backtest Kupiec & Christoffersen (out-of-sample)
 8  Ekspor Excel, grafik PNG, ringkasan insight

Jalankan:  python model_volatilitas_usdidr.py            (analisis penuh)
           python model_volatilitas_usdidr.py --validate (uji estimator dgn data simulasi)
Variabel lingkungan: IN_DIR, OUT_DIR
"""
import os, sys, glob, warnings, time
import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import minimize
from scipy.signal import lfilter
from scipy.special import gammaln
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

warnings.filterwarnings("ignore")
IN = os.environ.get("IN_DIR", os.path.join(os.getcwd(), "data") if not os.path.isdir("/mnt/user-data/uploads") else "/mnt/user-data/uploads")
OUT = os.environ.get("OUT_DIR", os.path.join(os.getcwd(), "hasil") if not os.path.isdir("/mnt/user-data/outputs") else "/mnt/user-data/outputs")
SAMPLE_START = "2018-01-01"       # data RDG BI tersedia sejak 2018
MAX_GAP_DAYS = 10                 # celah data > 10 hari kalender dianggap putus
OOS_DAYS = 250                    # panjang jendela uji out-of-sample VaR
os.makedirs(OUT, exist_ok=True)
LOG = []
def say(s=""):
    print(s, flush=True); LOG.append(str(s))
def hdr(t):
    say("\n" + "=" * 78); say(t); say("=" * 78)

# =============================================================================================
# ALAT STATISTIK
# =============================================================================================
def ols(y, X):
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b; s2 = e @ e / (len(y) - X.shape[1])
    se = np.sqrt(np.diag(s2 * np.linalg.pinv(X.T @ X)))
    return b, se, e

def adf(x, maxlag=12):
    dx = np.diff(x); best = None
    for p in range(0, maxlag + 1):
        y = dx[p:]
        cols = [np.ones(len(y)), x[p:-1]]
        for j in range(1, p + 1): cols.append(dx[p - j:-j])
        X = np.column_stack(cols); b, se, e = ols(y, X)
        aic = len(y) * np.log(e @ e / len(y)) + 2 * X.shape[1]
        if best is None or aic < best[0]: best = (aic, p, b[1] / se[1])
    return best[2], best[1]

def kpss(x):
    e = x - x.mean(); n_ = len(e); S = np.cumsum(e)
    l = int(np.ceil(12 * (n_ / 100) ** 0.25)); s2 = e @ e / n_
    for k in range(1, l + 1): s2 += 2 * (1 - k / (l + 1)) * (e[k:] @ e[:-k]) / n_
    return (S @ S) / (n_ ** 2 * s2)

def ljung_box(x, m, dof_adj=0):
    x = x - x.mean(); n_ = len(x); d = x @ x
    ac = np.array([(x[k:] @ x[:-k]) / d for k in range(1, m + 1)])
    Q = n_ * (n_ + 2) * np.sum(ac ** 2 / (n_ - np.arange(1, m + 1)))
    return Q, 1 - stats.chi2.cdf(Q, max(m - dof_adj, 1))

def arch_lm(e, m):
    e2 = e ** 2; y = e2[m:]
    X = np.column_stack([np.ones(len(y))] + [e2[m - j:-j] for j in range(1, m + 1)])
    b, _, res = ols(y, X); R2 = 1 - (res @ res) / ((y - y.mean()) ** 2).sum(); LM = len(y) * R2
    return LM, 1 - stats.chi2.cdf(LM, m)

def acf(x, m=30):
    x = x - x.mean(); return np.array([(x[k:] @ x[:-k]) / (x @ x) for k in range(1, m + 1)])

def kupiec(exc, n, p):
    x = int(exc); ph = x / n if n else np.nan
    if x == 0: lr = -2 * (n * np.log(1 - p))
    elif x == n: lr = -2 * (n * np.log(p))
    else: lr = -2 * ((n - x) * np.log(1 - p) + x * np.log(p) - (n - x) * np.log(1 - ph) - x * np.log(ph))
    return lr, 1 - stats.chi2.cdf(lr, 1)

def christoffersen_ind(hits):
    h = np.asarray(hits).astype(int); a, b = h[:-1], h[1:]
    n00 = np.sum((a == 0) & (b == 0)); n01 = np.sum((a == 0) & (b == 1))
    n10 = np.sum((a == 1) & (b == 0)); n11 = np.sum((a == 1) & (b == 1))
    if n01 + n11 == 0 or (n00 + n01) == 0: return np.nan, np.nan
    p01 = n01 / (n00 + n01); p11 = n11 / (n10 + n11) if (n10 + n11) else 0; p = (n01 + n11) / (n00 + n01 + n10 + n11)
    def L(pp, k, m):
        return (k * np.log(pp) if k else 0) + ((m - k) * np.log(1 - pp) if m - k else 0)
    ll0 = L(p, n01 + n11, n00 + n01 + n10 + n11)
    ll1 = L(p01, n01, n00 + n01) + (L(p11, n11, n10 + n11) if (n10 + n11) else 0)
    lr = -2 * (ll0 - ll1); return lr, 1 - stats.chi2.cdf(lr, 1)

# =============================================================================================
# TAHAP 1: DATA
# =============================================================================================
def num_id(s):
    return pd.to_numeric(s.astype(str).str.replace(".", "", regex=False).str.replace(",", ".", regex=False), errors="coerce")

def read_investing(path):
    df = pd.read_csv(path, encoding="utf-8-sig", dtype=str)
    out = pd.DataFrame({"date": pd.to_datetime(df["Tanggal"], format="%d/%m/%Y")})
    for src, c in [("Terakhir", "close"), ("Pembukaan", "open"), ("Tertinggi", "high"), ("Terendah", "low")]:
        out[c] = num_id(df[src])
    return out

PLAUSIBLE = {  # (median minimum, median maksimum) -> pagar pengaman terhadap seri yang salah
    "idr": (5000, 30000, "USD/IDR"), "vix": (8, 60, "VIX"), "dxy": (60, 140, "DXY")}


def find_files(pattern):
    """Cari file di IN, lalu folder kerja, lalu subfolder (rekursif). Tidak peka huruf besar/kecil."""
    import fnmatch
    seen = []; hits = []
    for root in [IN, os.getcwd()]:                 # cari di IN dulu; folder kerja hanya jika IN tidak menemukan apa pun
        if hits: break
        if not os.path.isdir(root): continue
        for dp, dn, fn in os.walk(root):
            if any(x in dp for x in ("hasil", "__pycache__", ".git")): continue
            for f in fn:
                if fnmatch.fnmatch(f.lower(), pattern.lower()):
                    p = os.path.join(dp, f)
                    if p not in seen: seen.append(p); hits.append(p)
    return sorted(hits, key=os.path.getmtime)

def list_folder_hint():
    say(f"\n  [!] Folder data yang dibaca: {IN}")
    say(f"      Ada? {os.path.isdir(IN)}")
    if os.path.isdir(IN):
        fl = sorted(os.listdir(IN)); say(f"      Isi folder ({len(fl)} item): {fl[:30]}")
    say(f"      Folder kerja saat ini: {os.getcwd()}")
    say("      Pastikan CSV ada di folder 'data' dan namanya memuat kata: USD & IDR | CBOE | US & Dollar & Index | keputusan & fed | events & bi")

def load_market(name, pattern):
    lo, hi, label = PLAUSIBLE[name]; ok = []
    files = find_files(pattern)
    for f in files:
        try: d = read_investing(f)
        except Exception as e:
            say(f"  [!] {os.path.basename(f)} gagal dibaca ({e}) -> dilewati"); continue
        med = d.close.median()
        if not (lo <= med <= hi):
            say(f"  [!] {os.path.basename(f)} DITOLAK sebagai {label}: median = {med:,.1f}, di luar rentang wajar "
                f"{lo}-{hi}. (Kemungkinan seri lain, mis. VVIX alih-alih VIX.)")
            continue
        d["src"] = os.path.basename(f); ok.append(d)
        say(f"  {label:8s} <- {os.path.basename(f)}: {len(d)} baris, {d.date.min().date()}..{d.date.max().date()}, median {med:,.2f}")
    if not ok:
        list_folder_hint(); raise SystemExit(f"\nTidak ada file {label} yang valid. Lihat petunjuk di atas.")
    allr = pd.concat(ok).drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    return allr

def contiguous_end(dates, start):
    d = pd.DatetimeIndex(sorted(dates[dates >= pd.Timestamp(start)]))
    gaps = np.diff(d.values).astype("timedelta64[D]").astype(int)
    bad = np.where(gaps > MAX_GAP_DAYS)[0]
    return (d[bad[0]], d[bad[0] + 1]) if len(bad) else (d[-1], None)

def read_events(pattern, sep):
    parts = []
    for f in find_files(pattern):
        e = pd.read_csv(f, sep=sep, encoding="utf-8-sig", dtype=str)
        e.columns = [c.strip() for c in e.columns]; e = e.loc[:, ~e.columns.str.startswith("Unnamed")]
        e["date"] = pd.to_datetime(e["date"].str.strip(), format="%d/%m/%Y")
        e["type"] = e["type"].str.strip(); e["decision"] = e["decision"].str.strip().str.lower(); parts.append(e)
    if not parts:
        list_folder_hint(); raise SystemExit(f"Tidak ada file event dengan pola {pattern}")
    e = pd.concat(parts).drop_duplicates(["date", "type"], keep="last").dropna(subset=["date"]).sort_values("date")
    return e.reset_index(drop=True)

def stage1():
    hdr("TAHAP 1: VALIDASI & PENGGABUNGAN DATA")
    idr_raw = load_market("idr", "*USD*IDR*.csv")
    vix_raw = load_market("vix", "*CBOE*.csv")
    dxy_raw = load_market("dxy", "*US*Dollar*Index*.csv")

    # --- cakupan & celah
    ends = {}
    for k, d in [("USD/IDR", idr_raw), ("VIX", vix_raw), ("DXY", dxy_raw)]:
        e, nxt = contiguous_end(d.date, SAMPLE_START); ends[k] = e
        msg = f"  {k:8s}: data kontinu sampai {e.date()}"
        if nxt is not None: msg += f"  | CELAH sampai {nxt.date()} (data setelah celah tidak dipakai)"
        say(msg)
    sample_end = min(ends.values())
    say(f"\n  >>> Sampel estimasi: {SAMPLE_START} s/d {sample_end.date()}")
    last_any = max(idr_raw.date.max(), vix_raw.date.max(), dxy_raw.date.max())
    if sample_end < last_any - pd.Timedelta(days=MAX_GAP_DAYS):
        say(f"  [PERINGATAN] Ada data sampai {last_any.date()}, tetapi sampel dipotong di {sample_end.date()} karena "
            f"seri lain putus. Lengkapi seri yang berakhir paling awal ({min(ends, key=ends.get)}) lalu jalankan ulang.")

    # --- bersihkan USD/IDR
    idr = idr_raw.copy()
    flat = (idr.open == idr.high) & (idr.high == idr.low) & (idr.low == idr.close)
    say(f"\n  USD/IDR kuotasi 'beku' (O=H=L=C, hari libur) dibuang: {int(flat.sum())} baris")
    idr = idr.loc[~flat & (idr.date.dt.dayofweek < 5), ["date", "close"]].rename(columns={"close": "idr"}).reset_index(drop=True)
    idr["r"] = 100 * np.log(idr.idr).diff()
    vix = vix_raw.loc[vix_raw.date.dt.dayofweek < 5, ["date", "close"]].rename(columns={"close": "vix"}).copy()
    vix["dlnvix"] = 100 * np.log(vix.vix).diff()
    dxy = dxy_raw.loc[dxy_raw.date.dt.dayofweek < 5, ["date", "close"]].rename(columns={"close": "dxy"}).copy()
    dxy["r_dxy"] = 100 * np.log(dxy.dxy).diff(); dxy["abs_r_dxy"] = dxy.r_dxy.abs()

    # --- gabung TANPA look-ahead: observasi VIX/DXY terakhir yang tanggalnya < t
    df = idr.sort_values("date")
    df = pd.merge_asof(df, vix[["date", "dlnvix"]].rename(columns={"date": "d_v"}), left_on="date", right_on="d_v",
                       allow_exact_matches=False, direction="backward")
    df = pd.merge_asof(df, dxy[["date", "r_dxy", "abs_r_dxy"]].rename(columns={"date": "d_d"}), left_on="date", right_on="d_d",
                       allow_exact_matches=False, direction="backward")
    df = df.rename(columns={"dlnvix": "dlnvix_l1", "r_dxy": "r_dxy_l1", "abs_r_dxy": "abs_r_dxy_l1"}).drop(columns=["d_v", "d_d"])

    # --- event
    fed = read_events("*keputusan*fed*.csv", ";"); bi = read_events("*events*bi*.csv", ",")
    say(f"\n  Event FOMC: {len(fed)} rapat {fed.date.min().date()}..{fed.date.max().date()} {fed.decision.value_counts().to_dict()}")
    say(f"  Event BI  : {len(bi)} RDG   {bi.date.min().date()}..{bi.date.max().date()} {bi.decision.value_counts().to_dict()}")
    df = df[(df.date >= SAMPLE_START) & (df.date <= sample_end)].reset_index(drop=True)
    days = pd.DatetimeIndex(df.date); pos = {d: i for i, d in enumerate(days)}
    def day0(d, after):
        i = days.searchsorted(d, side="right" if after else "left"); return days[i] if i < len(days) else pd.NaT
    fed["jkt_day0"] = fed.date.apply(lambda d: day0(d, True))     # FOMC 14.00 ET = dini hari WIB -> hari kerja berikutnya
    bi["jkt_day0"] = bi.date.apply(lambda d: day0(d, False))      # RDG BI ~14.00 WIB -> hari yang sama
    fed.loc[fed.date > sample_end, "jkt_day0"] = pd.NaT; bi.loc[bi.date > sample_end, "jkt_day0"] = pd.NaT
    fed.loc[fed.date < pd.Timestamp(SAMPLE_START) - pd.Timedelta(days=3), "jkt_day0"] = pd.NaT
    for ev, lab in [(fed, "FOMC"), (bi, "BI")]:
        for k in (0, 1, 2):
            col = np.zeros(len(days))
            for d0 in ev.jkt_day0.dropna():
                i = pos[d0] + k
                if i < len(days): col[i] = 1
            df[f"{lab}_d{k}"] = col
    df = df.dropna(subset=["r", "dlnvix_l1", "r_dxy_l1"]).reset_index(drop=True)
    say(f"\n  N = {len(df)} hari | FOMC hari-0 aktif: {int(df.FOMC_d0.sum())} | BI hari-0 aktif: {int(df.BI_d0.sum())}")
    say(f"  return = 0 persis: {(df.r == 0).sum()} hari ({(df.r == 0).mean():.1%}) [kuotasi basi Investing.com, dicatat sebagai keterbatasan]")
    sd = df.r.std(); big = df.loc[df.r.abs() > 5 * sd, ["date", "idr", "r"]]
    say(f"  outlier |r| > 5 sd ({sd:.3f}%): {len(big)} hari (dipertahankan: kejadian pasar nyata)")
    if len(big): say(big.round(3).to_string(index=False))
    df.to_csv(os.path.join(OUT, "data_gabungan.csv"), index=False)
    return df, fed, bi, sample_end

# =============================================================================================
# TAHAP 2: DESKRIPTIF & UJI
# =============================================================================================
def stage2(df, fed, bi):
    hdr("TAHAP 2: STATISTIK DESKRIPTIF & UJI PENDAHULUAN")
    r = df.r.values; n = len(r)
    def desc(x):
        return dict(N=len(x), Mean=np.mean(x), Median=np.median(x), Std=np.std(x, ddof=1), Min=np.min(x), Max=np.max(x),
                    Skewness=stats.skew(x), Kurtosis=stats.kurtosis(x, fisher=False))
    D = pd.DataFrame({"USD/IDR return (%)": desc(df.r), "dlnVIX (%)": desc(df.dlnvix_l1), "DXY return (%)": desc(df.r_dxy_l1)}).T
    say(D.round(4).to_string()); say(f"\n  Volatilitas tahunan tanpa model: {np.std(r, ddof=1) * np.sqrt(252):.2f}%")
    lg = np.log(df.idr.values); rows = []
    t, p = adf(lg); rows.append(("ADF log(USD/IDR) level", t, p, t < -2.86))
    t, p = adf(r); rows.append(("ADF return USD/IDR", t, p, t < -2.86))
    t, p = adf(df.dlnvix_l1.values); rows.append(("ADF dlnVIX", t, p, t < -2.86))
    t, p = adf(df.r_dxy_l1.values); rows.append(("ADF return DXY", t, p, t < -2.86))
    ST = pd.DataFrame(rows, columns=["Uji", "Statistik", "Lag", "Tolak H0 (5%)"])
    say("\n  Uji akar unit (kritis ADF: 5% = -2,86; 1% = -3,43):"); say(ST.round(3).to_string(index=False))
    say(f"  KPSS level = {kpss(lg):.3f} | KPSS return = {kpss(r):.3f} (kritis 5% = 0,463)")
    jb, jbp = stats.jarque_bera(r); say(f"  Jarque-Bera return = {jb:,.0f} (p = {jbp:.4g})")
    # persamaan rata-rata: AR(p) dipilih BIC pada sampel seragam
    pmax = 3; y = r[pmax:]; res = []
    for p in range(0, pmax + 1):
        X = np.column_stack([np.ones(len(y))] + [r[pmax - j:-j] for j in range(1, p + 1)]) if p else np.ones((len(y), 1))
        b, se, e = ols(y, X); k = X.shape[1]; s2 = e @ e / len(y)
        res.append((p, len(y) * np.log(s2) + k * np.log(len(y)), len(y) * np.log(s2) + 2 * k, b[1] if p else np.nan))
    MEAN = pd.DataFrame(res, columns=["AR(p)", "BIC", "AIC", "phi1"])
    p_star = int(MEAN.loc[MEAN.BIC.idxmin(), "AR(p)"]); say(f"\n  Persamaan rata-rata (BIC): AR({p_star}) terpilih"); say(MEAN.round(3).to_string(index=False))
    e = r - r.mean(); LB = []
    for m in (10, 20):
        q1, p1 = ljung_box(r, m); q2, p2 = ljung_box(e ** 2, m); LB.append((m, q1, p1, q2, p2))
    LB = pd.DataFrame(LB, columns=["lag", "Q(r)", "p(r)", "Q(r^2)", "p(r^2)"])
    say("\n  Ljung-Box:"); say(LB.round(4).to_string(index=False))
    AL = pd.DataFrame([(m, *arch_lm(e, m)) for m in (1, 5, 10, 20)], columns=["lag", "LM", "p-value"])
    AL["Kesimpulan"] = np.where(AL["p-value"] < 0.05, "ADA efek ARCH", "tidak ada efek ARCH")
    say("\n  ARCH-LM (H0: tidak ada efek ARCH):"); say(AL.round(4).to_string(index=False))
    has_arch = bool((AL["p-value"] < 0.05).any())
    say(f"\n  >>> {'Efek ARCH TERDETEKSI: lanjut ke estimasi ARCH/GARCH.' if has_arch else 'Efek ARCH TIDAK terdeteksi: model GARCH tidak diperlukan.'}")
    dow = df.assign(d=df.date.dt.day_name()).groupby("d").r.agg(lambda x: x.abs().mean()).reindex(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
    fig, ax = plt.subplots(3, 1, figsize=(11, 9), sharex=True)
    ax[0].plot(df.date, df.idr, lw=.9); ax[0].set_title("USD/IDR (level)")
    ax[1].plot(df.date, df.r, lw=.6, color="tab:red"); ax[1].set_title("Log-return harian (%)")
    ax[2].plot(df.date, df.r ** 2, lw=.6, color="purple"); ax[2].set_title("Return kuadrat (volatility clustering)")
    plt.tight_layout(); plt.savefig(f"{OUT}/g1_harga_return.png", dpi=130); plt.close()
    fig, ax = plt.subplots(1, 3, figsize=(14, 4)); ax[0].hist(r, bins=80, density=True, alpha=.7)
    xs = np.linspace(r.min(), r.max(), 400); ax[0].plot(xs, stats.norm.pdf(xs, r.mean(), r.std()), "r"); ax[0].set_title("Histogram vs normal")
    stats.probplot(r, dist="norm", plot=ax[1]); ax[1].set_title("QQ-plot return")
    ax[2].bar(range(1, 31), acf(e ** 2)); ax[2].axhline(1.96 / np.sqrt(n), color="r", ls="--"); ax[2].axhline(-1.96 / np.sqrt(n), color="r", ls="--")
    ax[2].set_title("ACF return kuadrat"); plt.tight_layout(); plt.savefig(f"{OUT}/g2_distribusi_acf.png", dpi=130); plt.close()
    return dict(D=D, ST=ST, MEAN=MEAN, LB=LB, AL=AL, dow=dow, p=p_star, has_arch=has_arch)

# =============================================================================================
# TAHAP 3+: MESIN ESTIMASI MAXIMUM LIKELIHOOD
# =============================================================================================
def e_abs_z(dist, nu):
    if dist == "n": return np.sqrt(2 / np.pi)
    return 2 * np.sqrt(nu - 2) * np.exp(gammaln((nu + 1) / 2) - gammaln(nu / 2)) / ((nu - 1) * np.sqrt(np.pi))

class Model:
    """kind: arch | garch | gjr | egarch ; dist: n | t ; X: regresor eksogen di persamaan varians."""
    def __init__(self, kind, dist, r, Z, q=1, X=None, xnames=None, xpos=False, label=None):
        self.kind, self.dist, self.q = kind, dist, q
        self.r, self.Z = np.asarray(r, float), np.asarray(Z, float); self.p = self.Z.shape[1]
        self.X = np.zeros((len(self.r), 0)) if X is None else np.asarray(X, float)
        self.xn = list(xnames or []); self.kx = self.X.shape[1]; self.xpos = xpos
        nm, lb, ub = ["mu"], [-2.0], [2.0]
        for j in range(self.p): nm.append(f"phi{j + 1}"); lb.append(-.95); ub.append(.95)
        if kind == "arch":
            nm += ["omega"] + [f"alpha{j + 1}" for j in range(q)]; lb += [1e-8] + [0] * q; ub += [50] + [1] * q
        elif kind == "garch":
            nm += ["omega", "alpha", "beta"]; lb += [1e-8, 0, 0]; ub += [50, 1, 1]
        elif kind == "gjr":
            nm += ["omega", "alpha", "gamma", "beta"]; lb += [1e-8, 0, -1, 0]; ub += [50, 1, 1, 1]
        elif kind == "egarch":
            nm += ["omega", "alpha", "gamma", "beta"]; lb += [-5, -3, -3, -.9999]; ub += [5, 3, 3, .9999]
        for x in self.xn: nm.append(x); lb.append(0 if (xpos and kind != "egarch") else -5); ub.append(10 if (xpos and kind != "egarch") else 5)
        if dist == "t": nm.append("nu"); lb.append(2.1); ub.append(100)
        self.names, self.lb, self.ub = nm, np.array(lb, float), np.array(ub, float); self.k = len(nm)
        self.ix = {n_: i for i, n_ in enumerate(nm)}
        self.label = label or self._label(); self.var0 = np.var(self.r)

    def _label(self):
        b = {"arch": f"ARCH({self.q})", "garch": "GARCH(1,1)", "gjr": "GJR-GARCH(1,1)", "egarch": "EGARCH(1,1)"}[self.kind]
        if self.kx: b += "-X"
        return f"{b}-{self.dist}"

    def persistence(self, th):
        g = lambda n_: th[self.ix[n_]]
        if self.kind == "arch": return sum(th[self.ix[f"alpha{j + 1}"]] for j in range(self.q))
        if self.kind == "garch": return g("alpha") + g("beta")
        if self.kind == "gjr": return g("alpha") + g("gamma") / 2 + g("beta")
        return g("beta")

    def filt(self, th, n=None):
        n = len(self.r) if n is None else n; ix = self.ix
        mu = th[0]; phi = th[1:1 + self.p]; eps = self.r[:n] - mu - (self.Z[:n] @ phi if self.p else 0.0)
        xb = self.X[:n] @ np.array([th[ix[x]] for x in self.xn]) if self.kx else np.zeros(n)
        nu = th[ix["nu"]] if self.dist == "t" else None; e2 = eps ** 2; v0 = self.var0
        if self.kind == "arch":
            q = self.q; pad = np.concatenate([np.full(q, v0), e2]); s2 = th[ix["omega"]] + xb
            for j in range(1, q + 1): s2 = s2 + th[ix[f"alpha{j}"]] * pad[q - j:n + q - j]
        elif self.kind in ("garch", "gjr"):
            e2l = np.concatenate([[v0], e2[:-1]]); c = th[ix["omega"]] + th[ix["alpha"]] * e2l + xb
            if self.kind == "gjr":
                il = np.concatenate([[0.5 * v0], e2[:-1] * (eps[:-1] > 0)]); c = c + th[ix["gamma"]] * il
            b = th[ix["beta"]]; s2 = lfilter([1.0], [1.0, -b], c, zi=[b * v0])[0]
        else:
            om, al, ga, be = (th[ix[k_]] for k_ in ("omega", "alpha", "gamma", "beta")); ez = e_abs_z(self.dist, nu)
            ls = np.empty(n); ls_prev = np.log(v0); z_prev = 0.0; absz_prev = ez
            for t_ in range(n):
                ls_t = om + al * (absz_prev - ez) + ga * z_prev + be * ls_prev + xb[t_]
                ls_t = min(max(ls_t, -20.0), 20.0); ls[t_] = ls_t
                z_prev = eps[t_] / np.exp(0.5 * ls_t); absz_prev = abs(z_prev); ls_prev = ls_t
            s2 = np.exp(ls)
        return eps, np.maximum(s2, 1e-10)

    def ll_vec(self, th, n=None):
        eps, s2 = self.filt(th, n)
        if self.dist == "n": return -0.5 * (np.log(2 * np.pi) + np.log(s2) + eps ** 2 / s2)
        nu = th[self.ix["nu"]]
        return (gammaln((nu + 1) / 2) - gammaln(nu / 2) - 0.5 * np.log(np.pi * (nu - 2)) - 0.5 * np.log(s2)
                - (nu + 1) / 2 * np.log1p(eps ** 2 / (s2 * (nu - 2))))

    def starts(self, base=None):
        v = self.var0; mu = float(np.mean(self.r)); th = np.zeros(self.k); th[0] = mu
        S = []
        for a0, b0 in [(0.08, 0.88), (0.15, 0.70)]:
            t = th.copy(); ix = self.ix
            if self.kind == "arch":
                t[ix["omega"]] = v * 0.5
                for j in range(self.q): t[ix[f"alpha{j + 1}"]] = 0.6 / self.q
            elif self.kind == "garch": t[ix["omega"]] = v * (1 - a0 - b0); t[ix["alpha"]] = a0; t[ix["beta"]] = b0
            elif self.kind == "gjr":
                t[ix["omega"]] = v * (1 - a0 - b0); t[ix["alpha"]] = a0 * .7; t[ix["gamma"]] = a0 * .6; t[ix["beta"]] = b0
            else: t[ix["omega"]] = 0.0; t[ix["alpha"]] = 0.1; t[ix["gamma"]] = 0.02; t[ix["beta"]] = 0.97 if a0 < .1 else 0.9
            if self.dist == "t": t[ix["nu"]] = 6.0
            for x in self.xn: t[ix[x]] = 0.0
            S.append(t)
        if base is not None: S.insert(0, base)
        return S

    def fit(self, n_fit=None, base=None):
        n = len(self.r) if n_fit is None else n_fit; self.n_fit = n; self.var0 = np.var(self.r[:n])
        f = lambda th: -np.sum(self.ll_vec(th, n)) / n
        cons = []
        if self.kind in ("arch", "garch", "gjr"):
            cons.append({"type": "ineq", "fun": lambda th: 0.9999 - self.persistence(th)})
        if self.kind == "gjr":
            cons.append({"type": "ineq", "fun": lambda th: th[self.ix["alpha"]] + th[self.ix["gamma"]]})
        best = None
        for s0 in self.starts(base):
            s0 = np.clip(s0, self.lb + 1e-9, self.ub - 1e-9)
            try:
                res = minimize(f, s0, method="SLSQP", bounds=list(zip(self.lb, self.ub)), constraints=cons,
                               options=dict(maxiter=400, ftol=1e-11, eps=1e-7))
            except Exception: continue
            if np.isfinite(res.fun) and (best is None or res.fun < best.fun): best = res
        if best is None: raise RuntimeError(f"Estimasi {self.label} gagal")
        th = best.x; ll = -best.fun * n
        # --- standard error robust (sandwich), turunan numerik
        h = 5e-4 * np.maximum(np.abs(th), 0.05); k = self.k
        H = np.zeros((k, k)); f0 = np.sum(self.ll_vec(th, n))
        for i in range(k):
            for j in range(i, k):
                ei = np.zeros(k); ej = np.zeros(k); ei[i] = h[i]; ej[j] = h[j]
                if i == j: v = (np.sum(self.ll_vec(th + ei, n)) - 2 * f0 + np.sum(self.ll_vec(th - ei, n))) / h[i] ** 2
                else: v = (np.sum(self.ll_vec(th + ei + ej, n)) - np.sum(self.ll_vec(th + ei - ej, n))
                           - np.sum(self.ll_vec(th - ei + ej, n)) + np.sum(self.ll_vec(th - ei - ej, n))) / (4 * h[i] * h[j])
                H[i, j] = H[j, i] = v
        S = np.zeros((n, k))
        for i in range(k):
            ei = np.zeros(k); ei[i] = h[i]; S[:, i] = (self.ll_vec(th + ei, n) - self.ll_vec(th - ei, n)) / (2 * h[i])
        Hi = np.linalg.pinv(-H); cov_r = Hi @ (S.T @ S) @ Hi
        se = np.sqrt(np.maximum(np.diag(cov_r), 0)); se_h = np.sqrt(np.maximum(np.diag(Hi), 0))
        eps, s2 = self.filt(th, n); z = eps / np.sqrt(s2)
        if self.dist == "t": z = z * 1.0
        atb = (th - self.lb < 1e-4 * np.maximum(1, np.abs(self.ub - self.lb))) | (self.ub - th < 1e-4 * np.maximum(1, np.abs(self.ub - self.lb)))
        tt = np.where(se > 0, th / np.where(se > 0, se, 1), np.nan)
        pv = 2 * (1 - stats.norm.cdf(np.abs(tt)))
        per = self.persistence(th)
        R = dict(model=self, label=self.label, th=th, se=se, se_hess=se_h, t=tt, p=pv, at_bound=atb, ll=ll, k=k, n=n,
                 aic=-2 * ll + 2 * k, bic=-2 * ll + k * np.log(n), eps=eps, s2=s2, z=z, persistence=per,
                 halflife=(np.log(0.5) / np.log(per) if 0 < per < 1 else np.nan), converged=bool(best.success))
        R["table"] = pd.DataFrame({"param": self.names, "estimate": th, "se_robust": se, "t": tt, "p": pv, "di_batas": atb})
        return R

# =============================================================================================
# TAHAP 3: ESTIMASI MODEL DASAR
# =============================================================================================
def stage3(df, p_ar):
    hdr("TAHAP 3: ESTIMASI ARCH/GARCH/GJR/EGARCH (tanpa regresor)")
    r = df.r.values; Z = np.column_stack([np.r_[np.zeros(j), r[:-j]] for j in range(1, p_ar + 1)]) if p_ar else np.zeros((len(r), 0))
    sl = slice(p_ar, None)
    data = dict(r=r[sl], Z=Z[sl], idx=np.arange(len(r))[sl])
    specs = [("garch", 1)] + [("gjr", 1), ("egarch", 1)] + [("arch", q) for q in (1, 2, 3, 5, 10)]   # GARCH(1,1) tampil pertama
    fits = {}; t0 = time.time()
    for kind, q in specs:
        for dist in ("n", "t"):
            m = Model(kind, dist, data["r"], data["Z"], q=q); R = m.fit(); fits[R["label"]] = R
            say(f"  {R['label']:20s} LL={R['ll']:10.2f}  BIC={R['bic']:10.2f}  persist={R['persistence']:.4f}  "
                f"{'OK' if R['converged'] else 'konv?'}  ({time.time() - t0:.0f}s)")
    T = pd.DataFrame([dict(Model=l, k=R["k"], LogLik=R["ll"], AIC=R["aic"], BIC=R["bic"], Persistensi=R["persistence"],
                           HalfLife_hari=R["halflife"], Konvergen=R["converged"]) for l, R in fits.items()])
    T["rank_BIC"] = T.BIC.rank().astype(int); T["rank_AIC"] = T.AIC.rank().astype(int)
    say("\n  Seleksi model (urut sesuai penyajian; makin kecil AIC/BIC makin baik):"); say(T.round(3).to_string(index=False))
    best = T.loc[T.BIC.idxmin(), "Model"]; say(f"\n  >>> BIC terbaik: {best}")
    main = fits["GARCH(1,1)-t"]; say("\n  MODEL UTAMA GARCH(1,1)-t (SE robust):"); say(main["table"].round(4).to_string(index=False))
    say(f"  Persistensi = {main['persistence']:.4f} | half-life = {main['halflife']:.1f} hari | "
        f"varians jangka panjang = {main['th'][main['model'].ix['omega']] / max(1 - main['persistence'], 1e-9):.4f} "
        f"(vol tahunan {np.sqrt(252 * main['th'][main['model'].ix['omega']] / max(1 - main['persistence'], 1e-9)):.2f}%)")
    say("\n  ARCH(5)-t sebagai pembanding:"); say(fits["ARCH(5)-t"]["table"].round(4).to_string(index=False))
    fig, ax = plt.subplots(figsize=(11, 5)); Ts = T.sort_values("BIC")
    ax.barh(Ts.Model, Ts.BIC - Ts.BIC.min(), color=["tab:green" if m == best else "tab:blue" for m in Ts.Model]); ax.invert_yaxis()
    ax.set_xlabel("Selisih BIC terhadap model terbaik (makin kecil makin baik)"); ax.set_title("Seleksi model"); plt.tight_layout()
    plt.savefig(f"{OUT}/g3_seleksi_model.png", dpi=130); plt.close()
    return fits, T, best, data

# =============================================================================================
# TAHAP 4: DIAGNOSTIK
# =============================================================================================
def stage4(fits, label, dates):
    hdr(f"TAHAP 4: DIAGNOSTIK RESIDUAL TERSTANDARISASI ({label})")
    R = fits[label]; z = R["z"]; rows = []
    for m in (10, 20):
        q1, p1 = ljung_box(z, m, 0); q2, p2 = ljung_box(z ** 2, m, 0); rows.append((m, q1, p1, q2, p2))
    LB = pd.DataFrame(rows, columns=["lag", "Q(z)", "p(z)", "Q(z^2)", "p(z^2)"])
    AL = pd.DataFrame([(m, *arch_lm(z, m)) for m in (5, 10)], columns=["lag", "LM", "p-value"])
    say(LB.round(4).to_string(index=False)); say("  ARCH-LM sisa:"); say(AL.round(4).to_string(index=False))
    ok = bool((LB["p(z^2)"] > .05).all() and (AL["p-value"] > .05).all())
    say(f"  >>> {'Efek ARCH sudah habis di residual: spesifikasi memadai.' if ok else 'Masih ada sisa efek ARCH/korelasi pada z^2: pertimbangkan spesifikasi lain (cek EGARCH/GJR, orde lebih tinggi).'}")
    # sign bias test (Engle-Ng): z_t^2 pada S-_{t-1}
    zz = z[1:] ** 2; Sm = (R["eps"][:-1] < 0).astype(float); e1 = R["eps"][:-1]
    X = np.column_stack([np.ones(len(zz)), Sm, Sm * e1, (1 - Sm) * e1]); b, se, _ = ols(zz, X)
    SB = pd.DataFrame({"koefisien": ["const", "sign(-)", "sign(-)*eps", "sign(+)*eps"], "b": b, "t": b / se, "p": 2 * (1 - stats.norm.cdf(np.abs(b / se)))})
    say("\n  Sign-bias test (signifikan = asimetri belum tertangkap):"); say(SB.round(4).to_string(index=False))
    fig, ax = plt.subplots(1, 3, figsize=(15, 4)); nu = R["th"][R["model"].ix["nu"]] if R["model"].dist == "t" else None
    if nu: stats.probplot(z, dist=stats.t, sparams=(nu,), plot=ax[0]); ax[0].set_title(f"QQ-plot z vs t(nu={nu:.1f})")
    else: stats.probplot(z, dist="norm", plot=ax[0]); ax[0].set_title("QQ-plot z vs normal")
    a = acf(z ** 2, 30); ax[1].bar(range(1, 31), a); ax[1].axhline(1.96 / np.sqrt(len(z)), color="r", ls="--"); ax[1].axhline(-1.96 / np.sqrt(len(z)), color="r", ls="--"); ax[1].set_title("ACF z^2")
    a = acf(z, 30); ax[2].bar(range(1, 31), a); ax[2].axhline(1.96 / np.sqrt(len(z)), color="r", ls="--"); ax[2].axhline(-1.96 / np.sqrt(len(z)), color="r", ls="--"); ax[2].set_title("ACF z")
    plt.tight_layout(); plt.savefig(f"{OUT}/g4_diagnostik_residual.png", dpi=130); plt.close()
    return dict(LB=LB, AL=AL, SB=SB, ok=ok)

# =============================================================================================
# TAHAP 5: MODEL DENGAN REGRESOR (GARCH-X)
# =============================================================================================
def lr_test(r0, r1):
    lr = 2 * (r1["ll"] - r0["ll"]); df_ = r1["k"] - r0["k"]; return lr, df_, 1 - stats.chi2.cdf(max(lr, 0), df_)

def stage5(df, data, fits, p_ar):
    hdr("TAHAP 5: GARCH-X (VIX, DXY, event FOMC & BI)")
    d = df.iloc[data["idx"]].reset_index(drop=True)
    XG = pd.DataFrame({"dlnVIX_l1": d.dlnvix_l1 / 10, "absDXY_l1": d.abs_r_dxy_l1})
    XE = d[["FOMC_d0", "FOMC_d1", "FOMC_d2", "BI_d0", "BI_d1", "BI_d2"]].copy()
    sets = {"Global (VIX,DXY)": XG, "Event (FOMC,BI)": XE, "Semua": pd.concat([XG, XE], axis=1)}
    out = {}; t0 = time.time()
    for fam in ("egarch", "gjr"):
        base = fits[f"{'EGARCH(1,1)' if fam == 'egarch' else 'GJR-GARCH(1,1)'}-t"]
        for nm, X in sets.items():
            Xm = X.copy()
            if fam == "gjr" and "dlnVIX_l1" in Xm:      # X harus >= 0 agar varians positif: pakai kenaikan VIX saja
                Xm["dlnVIX_l1"] = np.maximum(Xm["dlnVIX_l1"], 0); Xm = Xm.rename(columns={"dlnVIX_l1": "VIXup_l1"})
            m = Model(fam, "t", data["r"], data["Z"], X=Xm.values, xnames=list(Xm.columns), xpos=(fam == "gjr"))
            b0 = np.zeros(m.k)
            for n_ in base["model"].names: b0[m.ix[n_]] = base["th"][base["model"].ix[n_]]
            R = m.fit(base=b0); R["lr"] = lr_test(base, R); R["base"] = base["label"]; R["set"] = nm; R["fam"] = fam
            out[f"{fam}|{nm}"] = R
            say(f"  {R['label']:22s} [{nm:17s}] LL={R['ll']:10.2f} LR={R['lr'][0]:7.2f} (df={R['lr'][1]}) p={R['lr'][2]:.4f}  "
                f"persist={R['persistence']:.4f}  ({time.time() - t0:.0f}s)")
    key = "egarch|Semua"; R = out[key]
    say(f"\n  KOEFISIEN {R['label']} (varians dalam log; SE robust):"); say(R["table"].round(4).to_string(index=False))
    R2 = out["gjr|Semua"]; say(f"\n  KOEFISIEN {R2['label']} (koefisien X dibatasi >= 0 agar varians positif; kolom di_batas=True berarti SE tidak andal):")
    say(R2["table"].round(4).to_string(index=False))
    pr = []
    for fam, bl in (("egarch", "EGARCH(1,1)-t"), ("gjr", "GJR-GARCH(1,1)-t")):
        for nm in sets:
            pr.append(dict(Keluarga=fam, Set_X=nm, Persist_dasar=fits[bl]["persistence"], Persist_X=out[f"{fam}|{nm}"]["persistence"],
                           Selisih=out[f"{fam}|{nm}"]["persistence"] - fits[bl]["persistence"],
                           HL_dasar=fits[bl]["halflife"], HL_X=out[f"{fam}|{nm}"]["halflife"]))
    PR = pd.DataFrame(pr); say("\n  Persistensi sebelum vs sesudah X dimasukkan:"); say(PR.round(4).to_string(index=False))
    # grafik koefisien X
    tb = R["table"]; tb = tb[tb.param.isin(list(XG.columns) + list(XE.columns))]
    fig, ax = plt.subplots(figsize=(9, 5)); yv = np.arange(len(tb))
    ax.errorbar(tb.estimate, yv, xerr=1.96 * tb.se_robust, fmt="o", capsize=4); ax.axvline(0, color="r", ls="--")
    ax.set_yticks(yv); ax.set_yticklabels(tb.param); ax.invert_yaxis(); ax.set_title("Koefisien X pada log-varians EGARCH-X-t (95% CI robust)")
    plt.tight_layout(); plt.savefig(f"{OUT}/g8_koefisien_X.png", dpi=130); plt.close()
    return out, PR

# =============================================================================================
# TAHAP 6: EVENT STUDY
# =============================================================================================
def stage6(df, data, R_base, fed, bi):
    hdr("TAHAP 6: EVENT STUDY (rata-rata z^2 di sekitar hari event; 1 = normal)")
    d = df.iloc[data["idx"]].reset_index(drop=True); z2 = R_base["z"] ** 2; days = pd.DatetimeIndex(d.date); pos = {x: i for i, x in enumerate(days)}
    out = {}; rows = []
    for nm, ev in (("FOMC", fed), ("BI", bi)):
        d0s = [x for x in ev.jkt_day0.dropna() if x in pos]
        for k in range(-5, 6):
            v = np.array([z2[pos[x] + k] for x in d0s if 0 <= pos[x] + k < len(z2)])
            m, s = v.mean(), v.std(ddof=1) / np.sqrt(len(v)); rows.append((nm, "semua", k, len(v), m, s, (m - 1) / s))
        for dec in ("hike", "cut", "hold"):
            sub = ev.loc[ev.decision == dec, "jkt_day0"].dropna(); v = np.array([z2[pos[x]] for x in sub if x in pos])
            if len(v) > 2: rows.append((nm, dec, 0, len(v), v.mean(), v.std(ddof=1) / np.sqrt(len(v)), (v.mean() - 1) / (v.std(ddof=1) / np.sqrt(len(v)))))
    ES = pd.DataFrame(rows, columns=["event", "jenis", "hari", "n", "mean_z2", "se", "t_vs_1"]); ES["p"] = 2 * (1 - stats.norm.cdf(np.abs(ES.t_vs_1)))
    say(ES.round(3).to_string(index=False))
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.5), sharey=True)
    for a, nm in zip(ax, ("FOMC", "BI")):
        s = ES[(ES.event == nm) & (ES.jenis == "semua")]; a.errorbar(s.hari, s.mean_z2, yerr=1.96 * s.se, fmt="o-", capsize=3)
        a.axhline(1, color="r", ls="--"); a.axvline(0, color="grey", ls=":"); a.set_title(f"{nm}: rata-rata z^2 (hari 0 = hari reaksi di Jakarta)"); a.set_xlabel("hari relatif")
    plt.tight_layout(); plt.savefig(f"{OUT}/g7_event_study.png", dpi=130); plt.close()
    return ES

# =============================================================================================
# TAHAP 7: PERAMALAN, VaR, BACKTEST
# =============================================================================================
def tq(p, nu): return stats.t.ppf(p, nu) * np.sqrt((nu - 2) / nu)

def forecast_var(R, H=20):
    m = R["model"]; th = R["th"]; ix = m.ix; per = R["persistence"]; eps_T = R["eps"][-1]; s2_T = R["s2"][-1]
    om = th[ix["omega"]]; al = th[ix["alpha"]]; ga = th[ix["gamma"]] if m.kind == "gjr" else 0.0; be = th[ix["beta"]]
    s2 = np.empty(H); s2[0] = om + (al + ga * (eps_T > 0)) * eps_T ** 2 + be * s2_T
    for h in range(1, H): s2[h] = om + per * s2[h - 1]
    return s2

def stage7(df, data, fits, best_label):
    hdr("TAHAP 7: PERAMALAN VOLATILITAS, VaR/ES, BACKTEST")
    dates = pd.DatetimeIndex(df.date.iloc[data["idx"]]); r, Z = data["r"], data["Z"]; n = len(r)
    fam = min(["GARCH(1,1)-t", "GJR-GARCH(1,1)-t"], key=lambda l: fits[l]["bic"]); R = fits[fam]
    say(f"  Model untuk peramalan & VaR: {fam} (BIC terendah di antara GARCH/GJR-t)")
    s2f = forecast_var(R, 20); lt = R["th"][R["model"].ix["omega"]] / max(1 - R["persistence"], 1e-9)
    FC = pd.DataFrame({"hari_ke": np.arange(1, 21), "vol_harian_%": np.sqrt(s2f), "vol_tahunan_%": np.sqrt(s2f * 252)})
    say(f"  Volatilitas hari terakhir: {np.sqrt(R['s2'][-1]):.3f}% harian | ramalan 1 hari {np.sqrt(s2f[0]):.3f}% | 20 hari {np.sqrt(s2f[-1]):.3f}% | jangka panjang {np.sqrt(lt):.3f}%")
    nu = R["th"][R["model"].ix["nu"]]
    # --- in-sample & out-of-sample (parameter ditetapkan dari data latih, filter satu-langkah-ke-depan)
    n_tr = n - OOS_DAYS; mo = Model(R["model"].kind, "t", r, Z, q=R["model"].q); Ro = mo.fit(n_fit=n_tr)
    eps_all, s2_all = mo.filt(Ro["th"], n); nu_o = Ro["th"][mo.ix["nu"]]; mu_all = r - eps_all
    rows = []
    for lab, sl, eps_, s2_, mu_, nuu in (("in-sample (penuh)", slice(0, n), R["eps"], R["s2"], r - R["eps"], nu),
                                        (f"OUT-OF-SAMPLE (last {OOS_DAYS})", slice(n_tr, n), eps_all[n_tr:], s2_all[n_tr:], mu_all[n_tr:], nu_o)):
        for p in (0.05, 0.01):
            q = tq(1 - p, nuu); sd = np.sqrt(s2_)
            up = eps_ > q * sd; lo = eps_ < -q * sd            # up: USD naik (rugi pada posisi short USD/utang USD); lo: USD turun (rugi long USD)
            for side, hit in (("USD naik (rugi utang/short USD)", up), ("USD turun (rugi long USD)", lo)):
                lrk, pk = kupiec(hit.sum(), len(hit), p); lrc, pc = christoffersen_ind(hit)
                rows.append(dict(sampel=lab, tingkat=f"{int((1 - p) * 100)}%", sisi=side, n=len(hit), pelanggaran=int(hit.sum()),
                                 diharapkan=round(p * len(hit), 1), rasio=hit.mean() / p, Kupiec_p=pk, Christoffersen_p=pc,
                                 lulus=bool(pk > .05 and (np.isnan(pc) or pc > .05))))
    BT = pd.DataFrame(rows); say("\n  Backtest VaR (Kupiec = frekuensi, Christoffersen = independensi pelanggaran):"); say(BT.round(4).to_string(index=False))
    VR = []
    for p in (0.05, 0.01):
        q = tq(1 - p, nu); sd1 = np.sqrt(s2f[0]); tt = stats.t.ppf(1 - p, nu)
        es = sd1 * np.sqrt((nu - 2) / nu) * stats.t.pdf(tt, nu) * (nu + tt ** 2) / ((nu - 1) * p)
        VR.append(dict(tingkat=f"{int((1 - p) * 100)}%", VaR_1hari_pct=q * sd1, ES_1hari_pct=es))
    VR = pd.DataFrame(VR); say("\n  VaR & ES 1 hari ke depan (persen dari nilai posisi, satu sisi):"); say(VR.round(3).to_string(index=False))
    fig, ax = plt.subplots(figsize=(12, 5)); tail = slice(n - OOS_DAYS * 2, n); q99 = tq(.99, nu)
    ax.plot(dates[tail], r[tail] - (r - R["eps"])[tail], lw=.7, color="grey", label="residual return (%)")
    ax.plot(dates[tail], q99 * np.sqrt(R["s2"][tail]), color="red", lw=1, label="VaR 99% (USD naik)"); ax.plot(dates[tail], -q99 * np.sqrt(R["s2"][tail]), color="orange", lw=1, label="VaR 99% (USD turun)")
    ax.legend(); ax.set_title(f"Return vs VaR 99% ({fam})"); plt.tight_layout(); plt.savefig(f"{OUT}/g11_var_backtest.png", dpi=130); plt.close()
    fig, ax = plt.subplots(figsize=(10, 4.5)); ax.plot(FC["hari_ke"], FC["vol_tahunan_%"], "o-"); ax.axhline(np.sqrt(lt * 252), color="r", ls="--", label="jangka panjang")
    ax.set_xlabel("hari ke depan"); ax.set_ylabel("vol tahunan (%)"); ax.set_title("Ramalan volatilitas 20 hari"); ax.legend(); plt.tight_layout()
    plt.savefig(f"{OUT}/g10_forecast_vol.png", dpi=130); plt.close()
    return FC, BT, VR, fam

# =============================================================================================
# TAHAP 8: GRAFIK AKHIR, EXCEL, RINGKASAN
# =============================================================================================
def stage8(df, data, fits, T, best, S2, S4, X5, PR, ES, FC, BT, VR, fam, fed, bi):
    hdr("TAHAP 8: EKSPOR & RINGKASAN")
    dates = pd.DatetimeIndex(df.date.iloc[data["idx"]]); R = fits[fam]
    fig, ax = plt.subplots(figsize=(13, 5)); vol = np.sqrt(R["s2"] * 252)
    ax.plot(dates, vol, lw=.8, color="navy", label=f"vol kondisional tahunan ({fam})")
    for nm, ev, col in (("FOMC", fed, "red"), ("BI", bi, "green")):
        for i, x in enumerate(ev.jkt_day0.dropna()):
            if dates[0] <= x <= dates[-1]: ax.axvline(x, color=col, alpha=.15, lw=.7, label=nm if i == 0 else None)
    ax.legend(); ax.set_ylabel("%"); ax.set_title("Volatilitas kondisional USD/IDR dan hari event"); plt.tight_layout()
    plt.savefig(f"{OUT}/g5_vol_kondisional.png", dpi=130); plt.close()
    fig, ax = plt.subplots(figsize=(8, 5)); e = np.linspace(-2.5, 2.5, 400)
    mg = fits["GJR-GARCH(1,1)-t"]; th = mg["th"]; ix = mg["model"].ix; sbar = th[ix["omega"]] / max(1 - mg["persistence"], 1e-9)
    ax.plot(e, th[ix["omega"]] + (th[ix["alpha"]] + th[ix["gamma"]] * (e > 0)) * e ** 2 + th[ix["beta"]] * sbar, label="GJR-GARCH-t")
    me = fits["EGARCH(1,1)-t"]; t2 = me["th"]; i2 = me["model"].ix; ez = e_abs_z("t", t2[i2["nu"]]); lsb = t2[i2["omega"]] / (1 - t2[i2["beta"]]); z = e / np.exp(.5 * lsb)
    ax.plot(e, np.exp(t2[i2["omega"]] + t2[i2["alpha"]] * (np.abs(z) - ez) + t2[i2["gamma"]] * z + t2[i2["beta"]] * lsb), label="EGARCH-t")
    ax.axvline(0, color="grey", ls=":"); ax.set_xlabel("kejutan kemarin (eps, + = USD/IDR naik = rupiah melemah)"); ax.set_ylabel("varians hari ini")
    ax.set_title("News impact curve"); ax.legend(); plt.tight_layout(); plt.savefig(f"{OUT}/g6_news_impact.png", dpi=130); plt.close()

    # ---------- insight otomatis
    eg = X5["egarch|Semua"]; tb = eg["table"].set_index("param"); gj = fits["GJR-GARCH(1,1)-t"]["table"].set_index("param"); ege = fits["EGARCH(1,1)-t"]["table"].set_index("param")
    def eff(name):
        b, p = tb.loc[name, "estimate"], tb.loc[name, "p"]
        return f"{name}: koef = {b:.3f} (p = {p:.3f}) -> varians {'naik' if b > 0 else 'turun'} sekitar {abs(np.exp(b) - 1) * 100:.0f}% per 1 unit; {'SIGNIFIKAN' if p < .05 else 'tidak signifikan'}"
    L = []
    L.append("RINGKASAN INSIGHT (dihasilkan otomatis dari angka estimasi; baca bersama tabel lengkap)")
    L.append(f"Sampel: {dates[0].date()} s/d {dates[-1].date()}, N = {len(dates)}. Model dasar terbaik (BIC): {best}.")
    L.append("\n[1] Apakah volatilitas mengelompok?")
    L.append(f"    ARCH-LM signifikan di semua lag (p < 0,05): {S2['has_arch']}. GARCH(1,1)-t: persistensi = {fits['GARCH(1,1)-t']['persistence']:.3f}, "
             f"half-life = {fits['GARCH(1,1)-t']['halflife']:.1f} hari perdagangan.")
    L.append(f"    Derajat kebebasan t: nu = {fits['GARCH(1,1)-t']['th'][fits['GARCH(1,1)-t']['model'].ix['nu']]:.2f} (makin kecil = ekor makin gemuk).")
    L.append("\n[2] Faktor global (EGARCH-X-t, semua regresor):")
    L.append("    " + eff("dlnVIX_l1") + "   (satuan: kenaikan VIX 10%)"); L.append("    " + eff("absDXY_l1") + "   (satuan: 1 poin persen |return DXY|)")
    lr = eg["lr"]; L.append(f"    Uji LR seluruh X vs model dasar: LR = {lr[0]:.2f}, df = {lr[1]}, p = {lr[2]:.4f} -> {'X meningkatkan fit secara signifikan' if lr[2] < .05 else 'X tidak meningkatkan fit secara signifikan'}")
    L.append("\n[3] Event kebijakan (koefisien pada log-varians; d0 = hari reaksi Jakarta):")
    for nm in ("FOMC_d0", "FOMC_d1", "FOMC_d2", "BI_d0", "BI_d1", "BI_d2"): L.append("    " + eff(nm))
    s = ES[(ES.jenis == "semua") & (ES.hari == 0)]
    for _, rw in s.iterrows(): L.append(f"    Event study {rw.event}: rata-rata z^2 hari-0 = {rw.mean_z2:.2f} (1 = normal), p = {rw.p:.3f}, n = {int(rw.n)}")
    L.append("\n[4] Asimetri (apakah pelemahan rupiah memicu volatilitas lebih besar?):")
    L.append(f"    GJR-t gamma = {gj.loc['gamma', 'estimate']:.4f} (p = {gj.loc['gamma', 'p']:.3f}); EGARCH-t gamma = {ege.loc['gamma', 'estimate']:.4f} (p = {ege.loc['gamma', 'p']:.3f}). "
             f"Positif signifikan = pelemahan rupiah (USD/IDR naik) menaikkan volatilitas lebih besar daripada penguatan.")
    L.append("\n[5] Apakah persistensi turun setelah X dimasukkan?")
    for _, rw in PR.iterrows(): L.append(f"    {rw.Keluarga:7s} X={rw.Set_X:17s}: {rw.Persist_dasar:.4f} -> {rw.Persist_X:.4f} (selisih {rw.Selisih:+.4f})")
    L.append("\n[6] Risiko ke depan & backtest:")
    L.append(f"    VaR 99% 1 hari = {VR.loc[1, 'VaR_1hari_pct']:.2f}%, ES 99% = {VR.loc[1, 'ES_1hari_pct']:.2f}% (satu sisi). Model {fam}.")
    oos = BT[BT.sampel.str.startswith("OUT")]; L.append(f"    Backtest out-of-sample lulus {int(oos.lulus.sum())} dari {len(oos)} uji (Kupiec & Christoffersen, 5%).")
    L.append("\nCATATAN & BATASAN")
    L.append("    - Hubungan statistik, bukan kausalitas murni; VIX dan DXY saling berkorelasi sehingga tiap koefisien perlu dibaca hati-hati.")
    L.append("    - Intervensi BI di pasar spot tidak tercatat di data. Return nol (kuotasi basi) = " + f"{(df.r == 0).mean():.1%} hari.")
    L.append("    - Rezim 2026 (pengetatan Fed & BI) hanya tercakup jika data USD/IDR dan VIX 2026 lengkap; lihat bagian TAHAP 1.")
    txt = "\n".join(L); say("\n" + txt); open(f"{OUT}/ringkasan_insight.txt", "w", encoding="utf-8").write(txt)
    with pd.ExcelWriter(f"{OUT}/hasil_model_volatilitas.xlsx", engine="openpyxl") as xw:
        S2["D"].round(4).to_excel(xw, sheet_name="Deskriptif"); S2["ST"].round(4).to_excel(xw, sheet_name="Stasioneritas", index=False)
        S2["MEAN"].round(4).to_excel(xw, sheet_name="Pers_Rata2", index=False); S2["LB"].round(4).to_excel(xw, sheet_name="LjungBox_awal", index=False); S2["AL"].round(4).to_excel(xw, sheet_name="ARCH_LM_awal", index=False)
        T.round(4).to_excel(xw, sheet_name="Seleksi_Model", index=False)
        for lab in ("GARCH(1,1)-t", "GARCH(1,1)-n", "ARCH(5)-t", "GJR-GARCH(1,1)-t", "EGARCH(1,1)-t"):
            fits[lab]["table"].round(5).to_excel(xw, sheet_name=lab.replace("(", "").replace(")", "").replace(",", "")[:31], index=False)
        S4["LB"].round(4).to_excel(xw, sheet_name="Diag_LB", index=False); S4["AL"].round(4).to_excel(xw, sheet_name="Diag_ARCHLM", index=False); S4["SB"].round(4).to_excel(xw, sheet_name="Diag_SignBias", index=False)
        for k_, R_ in X5.items(): R_["table"].round(5).to_excel(xw, sheet_name=("X_" + k_.replace("|", "_").replace(" ", "").replace("(", "").replace(")", "").replace(",", ""))[:31], index=False)
        pd.DataFrame([dict(model=R_["label"], set=R_["set"], LR=R_["lr"][0], df=R_["lr"][1], p=R_["lr"][2], persist=R_["persistence"]) for R_ in X5.values()]).round(4).to_excel(xw, sheet_name="Uji_LR_X", index=False)
        PR.round(4).to_excel(xw, sheet_name="Persistensi", index=False); ES.round(4).to_excel(xw, sheet_name="Event_Study", index=False)
        FC.round(4).to_excel(xw, sheet_name="Forecast", index=False); BT.round(4).to_excel(xw, sheet_name="Backtest_VaR", index=False); VR.round(4).to_excel(xw, sheet_name="VaR_ES", index=False)
        pd.DataFrame({"date": dates.date, "r": data["r"], "sigma_%": np.sqrt(R["s2"]), "vol_tahunan_%": np.sqrt(R["s2"] * 252), "z": R["z"]}).to_excel(xw, sheet_name="Vol_Kondisional", index=False)
        pd.DataFrame({"log": LOG}).to_excel(xw, sheet_name="Log", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns: ws.column_dimensions[col[0].column_letter].width = min(42, max(10, max(len(str(c.value or "")) for c in col[:60]) + 2))
    say(f"\n  Tersimpan di {OUT}: hasil_model_volatilitas.xlsx, ringkasan_insight.txt, g1..g11 (.png), data_gabungan.csv")

# =============================================================================================
# VALIDASI ESTIMATOR (data simulasi dengan parameter diketahui)
# =============================================================================================
def validate():
    hdr("VALIDASI ESTIMATOR dengan data simulasi GJR-GARCH-t")
    rng = np.random.default_rng(7); n = 4000; mu, om, al, ga, be, nu = 0.01, 0.02, 0.05, 0.08, 0.88, 6.0
    z = rng.standard_t(nu, n) * np.sqrt((nu - 2) / nu); s2 = np.empty(n); e = np.empty(n); s2[0] = om / (1 - al - ga / 2 - be)
    for t in range(n):
        if t: s2[t] = om + (al + ga * (e[t - 1] > 0)) * e[t - 1] ** 2 + be * s2[t - 1]
        e[t] = np.sqrt(s2[t]) * z[t]
    r = mu + e; true = dict(mu=mu, omega=om, alpha=al, gamma=ga, beta=be, nu=nu)
    for kind in ("gjr", "garch", "egarch"):
        R = Model(kind, "t", r, np.zeros((n, 0))).fit()
        tb = R["table"].set_index("param"); say(f"  {R['label']:18s} LL={R['ll']:.1f} BIC={R['bic']:.1f}")
        if kind == "gjr":
            for k_, v in true.items(): say(f"     {k_:6s} benar={v:.3f}  estimasi={tb.loc[k_, 'estimate']:.3f}  (SE {tb.loc[k_, 'se_robust']:.3f})")
    # uji X: regresor tidak berpengaruh -> koefisien ~ 0
    x = rng.normal(size=n)
    R = Model("egarch", "t", r, np.zeros((n, 0)), X=x[:, None], xnames=["xdummy"]).fit(); tb = R["table"].set_index("param")
    say(f"  EGARCH-X dengan regresor acak: koef = {tb.loc['xdummy', 'estimate']:.4f}, p = {tb.loc['xdummy', 'p']:.3f} (harus tidak signifikan)")

# =============================================================================================
def main():
    if "--validate" in sys.argv: validate(); return
    df, fed, bi, sample_end = stage1()
    S2 = stage2(df, fed, bi)
    if not S2["has_arch"]: say("Tidak ada efek ARCH; berhenti."); return
    fits, T, best, data = stage3(df, S2["p"])
    S4 = stage4(fits, "GARCH(1,1)-t", df.date.iloc[data["idx"]])
    X5, PR = stage5(df, data, fits, S2["p"])
    ES = stage6(df, data, fits["GJR-GARCH(1,1)-t"], fed, bi)
    FC, BT, VR, fam = stage7(df, data, fits, best)
    stage8(df, data, fits, T, best, S2, S4, X5, PR, ES, FC, BT, VR, fam, fed, bi)

if __name__ == "__main__":
    main()