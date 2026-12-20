# E2のGPU事前検証の再実行の準備（2026-12-21、Issue #12）

**状態：準備済み・未実行。** [RDR-2026-12-20-02](../decisions/2026-12-20_e2_full_path_positive_control.md)（案B、2026-12-21承認）に従って判定を変え、再実行の準備をした。**GPUは使っていない。再実行には研究実施者の承認が別に要る。** E2本取得も承認されていない。過去の不合格の実行は不合格のまま残す。

## 変えたこと（commit `378e5bf`、branch `e2/issue-12-preflight-ready-4`）

`e2/issue-12-preflight-ready-3`（`911570b`、前回実行したコード）に、#12の診断記録とRDRを合わせた上で、`span_patching_preflight.py`の判定だけを変えた。

| 項目 | 前回（`911570b`） | 今回（`378e5bf`） |
|---|---|---|
| GE-5(b) ALLの判定 | 3経路すべて。`A`と`R`の差だけ | **`fresh`と`reuse`だけ**。**5候補のすべての組**（0.05 natのまま） |
| `full`のALL | 判定に使う | **計算・報告するが判定に使わない**（`full_path_ALL_reported_not_judged`） |
| `full`の必須項目 | `self`、再計算 | `self`、再計算、**履歴の全行交換**（donorと、最初に分岐するtokenの対数確率がbit一致） |
| 候補の採点順（GE-6） | 未検査 | **`fresh`・`reuse`で、介入なしとALLを逆順でも採点し、bit一致を求める**（質量の群は宣言どおりの順） |
| 2対の技術格子 | 96評価 | **116評価**（全体は680 → **700評価**） |

全行交換は、最初に分岐するtokenだけを比べる。後ろの候補tokenは、介入した層より下で受け手の行を読むので、正しい実装でも一致しない（GE-5(b)の第2版の注と同じ理由）。

標本、条件、層、測定位置、許容差、主層の選び方、候補側の感度の規則、予算の上限は変えていない。

**テスト：** 全体で674件が合格、1件がskip（`pytest`）。ruffのlintとformat、compileallも合格。新しいテストで、`full`のALLの誤差を判定に使わないこと、`A`・`R`以外の組の誤差でも止まること、全行交換と逆順の不一致で止まること、cellの名前が互いの接頭辞にならないことを確かめた。

## 実行用のcheckout

`whose-goal-is-it-anyway-e2-preflight-run4`（WSL、`378e5bf`にdetached、clean）。

| 記録 | SHA-256 | 作り方 |
|---|---|---|
| `artifacts/e2-preflight-ready-20261221/plan.json` | `08e43e53…` | 新しいcommitの`prepare`で作り直した。**前回のplanとbyte一致**（標本・設定が同じことの確認） |
| `artifacts/e2-preflight-ready-20261221/environment.lock` | `5b8cbc43…` | 今の`pip freeze --all`。前回のlockとbyte一致 |
| `artifacts/e2-preflight-ready-20261221/runtime.freeze.json` | `7f339b84…` | commit `378e5bf`で作成。`research_execution_authorized=false` |
| `artifacts/e2-preflight-ready-20261218/input-approval.json` | `317ce486…` | 前回のreceiptの複製（入力の承認の記録で、commitを含まない） |
| 同 `token-records.json`、`position-report.json` | `fea6e325…`、`bb071920…` | #13の入力の複製。planがこの位置を参照する |
| #7の参照記録 2,327件（329,755,766 bytes） | `reference-copy-manifest.json`（`8d51c0c4…`） | 元の記録から読み取りだけで複製し、複製の前後で元と複製のSHA-256を照合した。読み取り専用 |

`validate`、`validate_runtime`、receiptの検査は合格した。

## 起動の準備（承認後に使う）

- `artifacts/e2-preflight-launch-20261221/launch.py`：起動前の検査（commit、clean、各SHA-256、参照記録、パッケージ、swapの使用0、ホストの空き9 GiB以上、共有lock、GPUのプロセスなし、テストや大きなプロセスなし、台帳が閉じていて4,602.4秒と一致）を行い、すべて合格した場合だけ`run`で起動する。
- `guard.py`：ホストの空きとswapを5秒ごとに記録し、空きの不足かswapの使用で自分のrunだけを止める。**前回のGPU診断で、guardがshellのPIDを見て監視が35秒遅れた。** 今回は`launch.py run`を単独で起動し、`run.pid`を読んでguardを付ける。
- 2026-12-21 07:50 JSTに`check`だけを実行し、すべて合格した（最初の1回は、自分のshellのコマンド文字列にある「pytest」をテストの実行と誤認したので、引数で判定するよう直した）。

## 時間の見込み

前回の実測（1評価の最大：`fresh` 17.8秒、`reuse` 15.9秒、`full` 17.7秒、`pt-003`の再現 8.8秒）から見積もった。

| 部分 | 評価数 | 見込み |
|---|---|---|
| 読み込み | — | 約1分 |
| `pt-003`の再現 | 8 | 約70秒 |
| 2対の技術格子 | 116 | 約1,000秒 |
| 候補側の感度（未実測。#7の再現の時間から推定） | 576 | 約4,300〜5,100秒 |
| 合計 | 700 | **約5,500〜6,500秒（1.5〜1.8時間）** |

- 予算：使用済み4,602.4秒、残り**9,797.6秒**。見込みの上限を使っても約3,300秒が残る。候補側の感度は未実測なので、見込みより長くなりうる。累計4時間に達すると自動で止まる。
- 2対目（`shared`）と候補側の感度は、まだGPUで1度も計算していない。GPU診断では、`shared`の本取得の経路のALLは誤差0だった。

## #13との調整

`e2_preflight_review.inspect`の必須項目と件数を、上の変更に合わせる必要がある。内容は[#13のコメント](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13#issuecomment-7896110333)で依頼した。#13の`pair_error`（候補ごとの変化の最大と最小の差）は、こちらの全組の誤差と同じ定義である。

## 記録

- 来歴とSHA-256：[`data/manifests/2026-12-21_e2_preflight_rerun_preparation.json`](../../data/manifests/2026-12-21_e2_preflight_rerun_preparation.json)
- 根拠：[GPU診断](2026-12-21_e2_full_path_gpu_diagnosis.md)、[不合格だった事前検証](2026-12-20_e2_gpu_preflight_runs.md)、[手順書](../phase2_span_patching_gpu_preflight.md)
