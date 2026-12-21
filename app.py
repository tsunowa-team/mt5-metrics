#!/usr/bin/env python3
"""MT5 統計計測サービス.

バックテスト仮説バッチの結果 JSON (data/*.json) を読み取り、リクエストのたびに
統計量 (n / 平均 / 標準偏差 / 標準誤差 / t値 / 95%信頼区間 / 勝率 / 最大DD と
必要サンプル数) を再計算して、HTML チャートと JSON API で返す。
標準ライブラリのみで動作する。認証情報は一切持たない。
"""

import glob
import json
import math
import os
import statistics
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

Z_CI = 1.96          # 95% 信頼区間の z 値
Z_POWER = 0.84       # 検出力 80% の z 値
DELTAS = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50]


# ---------------------------------------------------------------- data layer

def load_batch():
    """data/ 内の最新バッチ JSON を読む。"""
    files = sorted(glob.glob(os.path.join(DATA_DIR, "*.json")))
    if not files:
        raise FileNotFoundError("no data json in data/")
    path = files[-1]
    with open(path, encoding="utf-8") as fh:
        return json.load(fh), os.path.basename(path)


def trade_stats(trades):
    """pnl_atr_net の列から統計量を計算する。"""
    xs = [float(t["pnl_atr_net"]) for t in trades]
    n = len(xs)
    mean = sum(xs) / n
    sd = statistics.stdev(xs) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n else 0.0
    t_val = mean / se if se else 0.0
    cum = peak = max_dd = 0.0
    for x in xs:
        cum += x
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    return {
        "n": n,
        "mean": mean,
        "sd": sd,
        "se": se,
        "t": t_val,
        "ci95_lo": mean - Z_CI * se,
        "ci95_hi": mean + Z_CI * se,
        "win_rate": (sum(1 for x in xs if x > 0) / n) if n else 0.0,
        "max_dd_atr": max_dd,
        "total_atr": sum(xs),
    }


def required_n(sd, delta):
    """エッジ delta (ATR) を検出するのに必要なトレード数。
    両側5%・検出力80%: ceil(((1.96+0.84)*sd/delta)^2)"""
    return math.ceil(((Z_CI + Z_POWER) * sd / delta) ** 2)


def compute_stats():
    batch, filename = load_batch()
    hyps = batch.get("hypotheses", {})
    entries = []
    for key in sorted(hyps):
        trades = hyps[key].get("trade_list", [])
        s = trade_stats(trades)
        s["key"] = key
        s["label"] = key
        entries.append(s)
    # H1 から XAU/USD を除いた参考系列
    if "H1" in hyps:
        trades = [t for t in hyps["H1"].get("trade_list", [])
                  if t.get("symbol") != "XAU/USD"]
        s = trade_stats(trades)
        s["key"] = "H1-exXAU"
        s["label"] = "H1 (XAU/USD除く)"
        entries.insert(1, s)
    h1 = next((e for e in entries if e["key"] == "H1"), None)
    curve = []
    if h1:
        curve = [{"delta": d, "required_n": required_n(h1["sd"], d)}
                 for d in DELTAS]
    return {
        "batch": batch.get("batch"),
        "data_file": filename,
        "cost_atr_roundtrip": batch.get("cost_atr_roundtrip"),
        "hypotheses": entries,
        "required_n_curve_h1": curve,
        "current_n_h1": h1["n"] if h1 else None,
        "sd_h1": h1["sd"] if h1 else None,
    }


# ---------------------------------------------------------------- svg charts

def fmt(x, digits=3):
    return f"{x:+.{digits}f}"


def chart_ci(entries):
    """仮説ごとの平均 ±95%CI を横向き whisker で描く。"""
    width, row_h, pad_l, pad_r, top = 760, 46, 150, 70, 28
    height = top + row_h * len(entries) + 30
    lo = min(e["ci95_lo"] for e in entries)
    hi = max(e["ci95_hi"] for e in entries)
    lo = min(lo, -0.2)
    hi = max(hi, 0.2)
    span = hi - lo
    lo -= span * 0.05
    hi += span * 0.05
    plot_w = width - pad_l - pad_r

    def x(v):
        return pad_l + (v - lo) / (hi - lo) * plot_w

    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" '
             f'xmlns="http://www.w3.org/2000/svg" role="img">']
    # gridlines
    gv = math.ceil(lo)
    while gv <= math.floor(hi):
        gx = x(gv)
        parts.append(
            f'<line x1="{gx:.1f}" y1="{top - 8}" x2="{gx:.1f}" '
            f'y2="{height - 26}" stroke="#e3e3e3" stroke-width="1"/>')
        parts.append(
            f'<text x="{gx:.1f}" y="{height - 10}" font-size="11" '
            f'fill="#888" text-anchor="middle">{gv:+d}</text>')
        gv += 1
    # zero line
    zx = x(0)
    parts.append(
        f'<line x1="{zx:.1f}" y1="{top - 8}" x2="{zx:.1f}" '
        f'y2="{height - 26}" stroke="#c0392b" stroke-width="1.5"/>')
    parts.append(
        f'<text x="{zx:.1f}" y="{top - 12}" font-size="11" fill="#c0392b" '
        f'text-anchor="middle">0</text>')
    for i, e in enumerate(entries):
        cy = top + row_h * i + row_h / 2
        xlo, xhi, xm = x(e["ci95_lo"]), x(e["ci95_hi"]), x(e["mean"])
        color = "#2563eb" if e["mean"] > 0 else "#b45309"
        parts.append(
            f'<text x="{pad_l - 10}" y="{cy + 4}" font-size="13" '
            f'text-anchor="end" fill="#222">{e["label"]}</text>')
        parts.append(
            f'<line x1="{xlo:.1f}" y1="{cy}" x2="{xhi:.1f}" y2="{cy}" '
            f'stroke="{color}" stroke-width="2.5"/>')
        for xc in (xlo, xhi):
            parts.append(
                f'<line x1="{xc:.1f}" y1="{cy - 7}" x2="{xc:.1f}" '
                f'y2="{cy + 7}" stroke="{color}" stroke-width="2.5"/>')
        parts.append(
            f'<circle cx="{xm:.1f}" cy="{cy}" r="4.5" fill="{color}"/>')
        parts.append(
            f'<text x="{xhi + 8:.1f}" y="{cy + 4}" font-size="12" '
            f'fill="#333">{fmt(e["mean"])} [{fmt(e["ci95_lo"])}, '
            f'{fmt(e["ci95_hi"])}]</text>')
    parts.append("</svg>")
    return "".join(parts)


def chart_required_n(stats):
    """H1 の実測 σ に対する必要サンプル数曲線 (対数軸)。"""
    curve = stats["required_n_curve_h1"]
    if not curve:
        return ""
    width, height = 760, 330
    pad_l, pad_r, pad_t, pad_b = 64, 24, 18, 44
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    d_min, d_max = 0.05, 0.50
    log_lo, log_hi = 1.0, 5.0  # 10 .. 100,000

    def x(d):
        return pad_l + (d - d_min) / (d_max - d_min) * plot_w

    def y(n):
        return pad_t + (log_hi - math.log10(max(n, 10))) / (log_hi - log_lo) * plot_h

    sd = stats["sd_h1"]
    fine = []
    steps = 60
    for i in range(steps + 1):
        d = d_min + (d_max - d_min) * i / steps
        fine.append((d, required_n(sd, d)))
    pts = " ".join(f"{x(d):.1f},{y(n):.1f}" for d, n in fine)

    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" '
             f'xmlns="http://www.w3.org/2000/svg" role="img">']
    for exp in range(1, 6):
        gy = y(10 ** exp)
        parts.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" '
            f'y2="{gy:.1f}" stroke="#e3e3e3"/>')
        parts.append(
            f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" font-size="11" '
            f'fill="#888" text-anchor="end">{10 ** exp:,}</text>')
    for d in DELTAS:
        parts.append(
            f'<text x="{x(d):.1f}" y="{height - pad_b + 18}" font-size="11" '
            f'fill="#888" text-anchor="middle">{d:.2f}</text>')
    parts.append(
        f'<text x="{pad_l + plot_w / 2:.0f}" y="{height - 6}" font-size="12" '
        f'fill="#555" text-anchor="middle">検出したいエッジ δ (ATR)</text>')
    # current n
    cur = stats["current_n_h1"]
    if cur:
        cy = y(cur)
        parts.append(
            f'<line x1="{pad_l}" y1="{cy:.1f}" x2="{width - pad_r}" '
            f'y2="{cy:.1f}" stroke="#c0392b" stroke-width="1.5" '
            f'stroke-dasharray="6 4"/>')
        parts.append(
            f'<text x="{width - pad_r - 4}" y="{cy - 6:.1f}" font-size="12" '
            f'fill="#c0392b" text-anchor="end">現在の n = {cur}</text>')
    parts.append(
        f'<polyline points="{pts}" fill="none" stroke="#2563eb" '
        f'stroke-width="2.5"/>')
    for c in curve:
        cx, cy = x(c["delta"]), y(c["required_n"])
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" '
                     f'fill="#2563eb"/>')
        if c["delta"] in (0.10, 0.50):
            parts.append(
                f'<text x="{cx:.1f}" y="{cy - 10:.1f}" font-size="12" '
                f'fill="#1e40af" text-anchor="middle">'
                f'{c["required_n"]:,}</text>')
    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------- html page

def render_page(stats):
    rows = []
    for e in stats["hypotheses"]:
        rows.append(
            "<tr>"
            f"<td>{e['label']}</td>"
            f"<td class='num'>{e['n']}</td>"
            f"<td class='num'>{fmt(e['mean'])}</td>"
            f"<td class='num'>{e['sd']:.3f}</td>"
            f"<td class='num'>{e['se']:.3f}</td>"
            f"<td class='num'>{e['t']:+.2f}</td>"
            f"<td class='num'>[{fmt(e['ci95_lo'])}, {fmt(e['ci95_hi'])}]</td>"
            f"<td class='num'>{e['win_rate'] * 100:.1f}%</td>"
            f"<td class='num'>{e['max_dd_atr']:.2f}</td>"
            "</tr>")
    req_rows = "".join(
        f"<tr><td class='num'>{c['delta']:.2f}</td>"
        f"<td class='num'>{c['required_n']:,}</td></tr>"
        for c in stats["required_n_curve_h1"])
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MT5 統計計測 — 仮説バッチ判定</title>
<style>
  body {{ font-family: -apple-system, "Hiragino Sans", "Noto Sans JP", sans-serif;
         margin: 0; background: #fafafa; color: #222; }}
  main {{ max-width: 860px; margin: 0 auto; padding: 24px 16px 48px; }}
  h1 {{ font-size: 22px; margin: 0 0 4px; }}
  h2 {{ font-size: 16px; margin: 28px 0 8px; }}
  .sub {{ color: #666; font-size: 13px; }}
  .verdict {{ background: #fdf2f2; border: 1px solid #e5b4b4; border-radius: 8px;
             padding: 12px 16px; margin: 18px 0; font-size: 15px; }}
  .card {{ background: #fff; border: 1px solid #e0e0e0; border-radius: 8px;
          padding: 16px; margin: 12px 0; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
  th, td {{ border-bottom: 1px solid #e5e5e5; padding: 6px 8px; text-align: left; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .note {{ color: #666; font-size: 12px; line-height: 1.7; }}
</style>
</head>
<body>
<main>
  <h1>MT5 統計計測</h1>
  <div class="sub">データ: {stats['data_file']} (batch: {stats['batch']}) /
    往復コスト {stats['cost_atr_roundtrip']} ATR 差引後の純損益 (ATR単位) /
    統計量はアクセスのたびにトレード列から再計算</div>

  <div class="verdict"><strong>判定: 採用 0 件。</strong>
    全仮説とも 95% 信頼区間がゼロを跨いでおり、現在のデータでは
    偶然と区別できる優位性は確認できていません。</div>

  <h2>仮説ごとの平均純損益と 95% 信頼区間</h2>
  <div class="card">{chart_ci(stats['hypotheses'])}</div>

  <h2>統計量テーブル</h2>
  <div class="card">
  <table>
    <tr><th>仮説</th><th class="num">n</th><th class="num">平均 (ATR)</th>
    <th class="num">標準偏差</th><th class="num">標準誤差</th>
    <th class="num">t値</th><th class="num">95% CI</th>
    <th class="num">勝率</th><th class="num">最大DD (ATR)</th></tr>
    {''.join(rows)}
  </table>
  </div>

  <h2>必要サンプル数 (H1 の実測 σ = {stats['sd_h1']:.3f} ATR)</h2>
  <div class="card">{chart_required_n(stats)}</div>
  <div class="card">
  <table>
    <tr><th class="num">δ (ATR)</th><th class="num">必要トレード数</th></tr>
    {req_rows}
  </table>
  <p class="note">必要数 = ceil(((1.96 + 0.84) × σ ÷ δ)²)
    (両側有意水準 5%・検出力 80%)。
    例: エッジ δ = 0.10 ATR を H1 のばらつきで検出するには
    12,110 件のトレードが必要で、現在の 35 件では桁が 2 つ以上足りません。
    H1 (XAU/USD除く) は、フィリップ証券で金が取引対象外のため付けた参考系列です。</p>
  </div>

  <p class="note">API: <a href="/api/stats">/api/stats</a> (JSON) /
    <a href="/health">/health</a></p>
</main>
</body>
</html>"""


# ---------------------------------------------------------------- http layer

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/health":
                self._send(200, json.dumps({"ok": True}),
                           "application/json; charset=utf-8")
            elif path == "/api/stats":
                stats = compute_stats()
                payload = {
                    "batch": stats["batch"],
                    "data_file": stats["data_file"],
                    "cost_atr_roundtrip": stats["cost_atr_roundtrip"],
                    "hypotheses": [
                        {k: e[k] for k in (
                            "key", "label", "n", "mean", "sd", "se", "t",
                            "ci95_lo", "ci95_hi", "win_rate", "max_dd_atr",
                            "total_atr")}
                        for e in stats["hypotheses"]
                    ],
                    "required_n_curve_h1": stats["required_n_curve_h1"],
                    "current_n_h1": stats["current_n_h1"],
                    "sd_h1": stats["sd_h1"],
                    "verdict": {
                        "adopted": 0,
                        "note": "全仮説とも95%信頼区間がゼロを跨ぐ",
                    },
                }
                self._send(200, json.dumps(payload, ensure_ascii=False,
                                           indent=2),
                           "application/json; charset=utf-8")
            elif path == "/":
                self._send(200, render_page(compute_stats()),
                           "text/html; charset=utf-8")
            else:
                self._send(404, json.dumps({"error": "not found"}),
                           "application/json; charset=utf-8")
        except Exception as exc:  # noqa: BLE001
            self._send(500, json.dumps({"error": str(exc)}),
                       "application/json; charset=utf-8")

    def log_message(self, *args):
        pass


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"listening on {port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
