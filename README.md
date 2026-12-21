# MT5 統計計測サービス (mt5-metrics)

MT5 バックテスト仮説バッチの判定結果を、統計量として常時表示する小さな Web サービス。
Python 標準ライブラリのみで動作し、認証情報は一切含まない（公開計測データのみ）。

## 何を測っているか

`data/` 内の仮説バッチ結果 JSON（`hypothesis_batch_*.json`、トレード列を含む）を読み、
アクセスのたびにトレード列から統計量を再計算する。

- 仮説ごと（H1 / H2 / H3、および H1 から XAU/USD を除いた参考系列）の
  n・平均純損益 (ATR)・標準偏差・標準誤差・t値・95% 信頼区間・勝率・最大ドローダウン
- H1 の実測 σ に対する「必要サンプル数」曲線:
  エッジ δ を両側 5%・検出力 80% で検出するには
  `ceil(((1.96 + 0.84) × σ ÷ δ)²)` 件のトレードが必要

現データでの判定は正直に「採用 0 件・全仮説とも信頼区間がゼロを跨ぐ」と表示する。

## エンドポイント

- `GET /` — チャート（信頼区間 whisker / 必要サンプル数曲線、いずれもサーバー側 SVG）と統計テーブル
- `GET /api/stats` — 同じ統計量の JSON
- `GET /health` — `{"ok": true}`

## データの更新方法

1. 新しい仮説バッチの結果 JSON を `data/` に追加する
   （形式: `{batch, cost_atr_roundtrip, hypotheses: {H1: {trade_list: [{pnl_atr_net, symbol, ...}]}, ...}}`。
   `data/` 内でファイル名が辞書順で最後のものが使われる）
2. git にコミットして GitHub へ push する
3. Railway が自動で再デプロイし、ページと `/api/stats` の数値が新しいバッチに切り替わる

## ローカル実行

```bash
python3 app.py            # PORT 環境変数があればそれ、無ければ 8000 で待ち受け
# http://localhost:8000/ , http://localhost:8000/api/stats
```

Docker でも同じ:

```bash
docker build -t mt5-metrics .
docker run -e PORT=8000 -p 8000:8000 mt5-metrics
```

## デプロイ

Railway プロジェクト `mt5-metrics` のサービスがこのリポジトリに接続されており、
main ブランチへの push で自動デプロイされる。待ち受けポートは Railway が
`$PORT` で渡すため、環境変数の設定は不要。
