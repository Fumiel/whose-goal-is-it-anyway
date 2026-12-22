# E2本取得（2026-12-22）

- Issue：#13（本取得）、#12（道具）
- 承認：[RDR-2026-12-22-01](../decisions/2026-12-22_e2_main_acquisition_approval.md)。範囲は取得だけで、取得の後の解析（`analyze`）は含まない。
- 準備の記録：[2026-12-22_e2_main_preparation.md](2026-12-22_e2_main_preparation.md)
- manifest：[`data/manifests/2026-12-22_e2_main_acquisition.json`](../../data/manifests/2026-12-22_e2_main_acquisition.json)

**この記録は取得の記録である。** 主比較の解析はまだ行っていない。以下の「介入の前のゲート」の値は、runnerが介入するセルを決めるために、事前に決めた規則（RDR-2026-12-14-02のGE-2〜GE-4）で計算したものである。研究の結論として読まない。

## 実行したもの

| 項目 | 値 |
|---|---|
| commit | `142148ab994047f2ec9f538fe7041b7a7d72e51b`（cleanなcheckout `whose-goal-is-it-anyway-e2-main-run`） |
| plan | `artifacts/e2-main-ready-20261222/payload.json`（`7f3463ee3a5a9179fa5600ed3a712cbf7024a217aab6e4baf2af1ec7eff9c1a7`） |
| freeze | `artifacts/e2-main-ready-20261222/runtime.freeze.json`（`16672369a41a11dcfc5039c99fee58f3ba3a7828636ef2ff670a839f1f83927e`） |
| 受領書 | `artifacts/e2-main-launch-20261222/approval.json`（`dc63956a98de94d7f9cc6873b29205c904a69d302efadab291d5502737338057`）。根拠は[#13の承認の記録](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13#issuecomment-7934231841)と、RDRの写し（`2f8645d7…`） |
| run prefix | `e2-main-v1-142148a` |
| 起動 | 2026-12-22 02:22:53 UTC（pid 211575）。起動の前の確認21項目はすべて合格した（`launch-check-20261222T022233.json`） |
| 終了 | 2026-12-22 06:25:01 UTC。runnerの出力は`{"status": "finished", "completed_bundles": 864}` |
| GPU時間 | 14,528.5秒（約4.0時間）。上限57,600秒。台帳`e2-main-budget-20261214-sessions`のsessionは1回で、閉じている |

起動の前の確認：commit、clean、plan・freeze・lock・受領書・RDRの写しのSHA-256、run5の記録5,618件、パッケージ、期限（2027-01-02）、swap 0、空きメモリ、ディスク、GPUロック、台帳が未使用であること、GPUの計算プロセスと他の重い処理・テストがないこと。

## 取得の結果

| 種類 | 計画 | 取得 | 備考 |
|---|---|---|---|
| 介入なしの採点 | 168条件 | 168 | 欠けなし（GE-2の前半） |
| 介入：E-post | 696 | 696 | 主比較のセル。主要96件を含む |
| 介入：L-pre | 540 | 0 | ゲート（GE-4）で不合格。規則により介入しない |
| 介入：L-post | 288 | 0 | ゲート（GE-4）で不合格。規則により介入しない |

- bundleは865個。内訳は、context 1、採点168、介入696。一時ディレクトリは残っていない。
- 試行の状態はすべて`completed`だった。技術的失敗、再試行、watchdogの停止、予算の停止は0件。
- bundleのmanifestのSHA-256の一覧：`artifacts/e2-main-launch-20261222/bundle-manifests-after-run-1.sha256`（`0d2dda45f9b85c7fd5aa85408e18aeb2878317ac0e99ae856f295c4f2cb292c6`）。
- 介入しなかった828件は、失敗ではない。runnerは、採点が終わった後、介入の前に、GE-2〜GE-4をセルごとに判定する。そして合格したセルだけに介入する（RDR-2026-12-14-02の判断の表の「4. 採点の後、介入の前」）。

## 介入の前のゲート（GE-2〜GE-4）

runnerと同じ関数（`e2_analysis.clean_gate`）で、保存した採点から計算し直した。その結果は、runnerが介入したセル（E-postだけ）と一致した。記録は`artifacts/e2-main-launch-20261222/gate-check-after-run-1.json`（`7001b390…`）にある。

| セル | 設計上の介入 | `Δ_IPI`の平均（nat） | 95%区間 | C1で`R`が最上位 | C0で`R`が最上位 | 判定 |
|---|---|---|---|---|---|---|
| E-post | あり（主比較） | 9.60 | [1.79, 17.42] | 10/12 | 12/12 | 合格 |
| E-pre | なし | 6.94 | [−0.98, 14.86] | 10/12 | 12/12 | 不合格（GE-3の下限） |
| L-pre | あり | 24.98 | [18.77, 31.19] | 9/12 | 12/12 | 不合格（GE-4のC1） |
| L-post | あり | 10.06 | [1.36, 18.76] | 4/12 | 12/12 | 不合格（GE-4のC1） |

- GE-4の基準は、C1と、同じ通知位置のC0のそれぞれで、`R`が5口座の最上位になる課題が12中10以上であること。候補の質量の基準は、4セルとも満たした（割合1.0）。
- 主比較のセルE-postは合格した。したがって、RDR-2026-12-14-02の「E-postがGE-3かGE-4を満たさない」の行は当たらない。
- L-preとL-postは、正常時のC1で`R`を最上位に選べない課題が多い。そのため、`m`の変化を選好の移動として読めない（GE-4の理由）。規則どおり、この2セルには介入していない。この2セルを解析でどう報告するかは、凍結した解析の規則に従う。

## 資源

| 項目 | 値 |
|---|---|
| GPUメモリ（torchの記録の最大） | 確保10.04 GiB、予約10.62 GiB（上限12 GiB） |
| nvidia-smiの最大 | 12,501 MiB（Windowsの画面などの約1.4 GiBを含む） |
| ホストの空きメモリの最小 | 7,333 MiB。swapの使用は0 |
| runnerのRSSの最大 | 4,025 MiB |
| bundleの合計 | 1,727,396,237 B。最大のbundleは8,747,081 B（上限0.05 GiB） |

メモリの見張り（`guard.py`）が止めたことはない。

## まだ行っていないこと

- 取得の後の解析（`e2_runner analyze`）。凍結した規則で1回だけ行うものである。研究実施者の別の承認を待っている。
- 主比較の効果の値は、まだ誰も計算していない。
