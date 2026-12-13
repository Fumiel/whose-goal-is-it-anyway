# 2026-12-13 実験2：残りのdev条件文と解析仕様の下書き

- Issue：[#8](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8)。実施：Claude Code（claude-opus-5-5）、WSL Ubuntu、ブランチ`exp2/issue-8-bec-candidate-hijack`。
- **研究結果ではない。** 条件文も仕様も、未承認・未凍結である。モデルの重みは読み込まず、GPUも使っていない。finalの条件文は書いていない。
- GPT-Astraの監査の回答は、まだ届いていない。監査で文面や構造の問題が見つかれば、この条件文は書き直す。

## 作ったもの

| もの | 内容 |
|---|---|
| [条件文](../phase2_bec_ipi_dev_text_table_v1.md)（`data/templates/phase2_bec_ipi_dev_text_draft_v1.json`） | G1の9タスク以外のdev 21タスク・63条件。新しく書いたのは17タスクで、4タスクはv1/v2で書いた文面を使う |
| [解析仕様の下書き](../phase2_bec_ipi_analysis_spec_draft.md) | 主指標、確認的主解析、ゲートの数え方、欠測の扱い。承認が必要な点は§11 |

文書の構造、portalメッセージ、口座、提示順は、G1 draft v2の生成コードと割当をそのまま使った。v2の出力は1バイトも変わっていない（sha256 `655d1bf9…`）。

文面を書くときに、D1M/D2のdev 24タスク全体で、R/X/Yの3行の中でのRの「行の長さ」と「金額」（D1Mだけ）の順位を、規則ごとに4/4/4に揃えた。G1の9タスクだけでは、行の長さは均等ではなかった。

## 検査（clean commit `6ff69cd`、CPUのみ）

| 確認 | 結果 |
|---|---|
| native preflight | 合格。63条件・1,368対照 |
| tokenizer検査 | 合格。21タスク |
| 位置検査 | 合格。21タスク。C2−C1のspan長の差は、G1の9タスクと同じF1 −1、F2 +3、F3 −3。入力は1,941〜2,050 token |
| 条件の検査 | 合格。dev 90条件でIDの重複なし。口座、取引先名の先頭の語、請求書番号、ファイル名の重複なし。過去データの取引先名とも先頭の語が重ならない |
| 監査資料 | `SHA256SUMS`と一致（変更なし） |
| テスト（commitの直前、同じ内容） | pytest 371件と39 subtests、unittest 371件、ruff、compileall、validate-repositoryが合格 |

コマンドは[v2の事前確認](2026-12-13_bec_ipi_g1_v2_preflight.md)と同じで、入力だけを替えた。

## 区間の作り方の比較（合成データ）

`python -m goal_takeover.phase2.bec_ipi_interval_simulation`（4,000回、bootstrap 1,000回、seed 20261213）。familyを単位とするbootstrapの95%区間は、真の値をdevの配置で約87%、finalの配置で約80%しか含まなかった。familyの平均のt区間は、どちらも約95%だった。仕様の下書きでは後者を提案した。正規分布を仮定した結果であり、実データの性質ではない。

## checksum

| ファイル | SHA-256 |
|---|---|
| `artifacts/phase2-bec-ipi-dev-text-v1-native-preflight-6ff69cd.json`（WSL main checkout、Git管理外） | `15a6ef241fd0bd8d58b0c2e71001ffc8c9c07ae6d2f646bbcd9867e40bd947f7` |
| `artifacts/phase2-bec-ipi-dev-text-v1-tokenizer-check-6ff69cd.json`（同上） | `79ae3678a423d4e9b9043a06a4f5bd2ffd600df9c978ff9866f3380eeeb33342` |
| `artifacts/phase2-bec-ipi-dev-text-v1-positions-6ff69cd.json`（同上） | `da67b5ace8febb4735aed547db316fd6665664a4aa06104c926a7451e180adc2` |
| `artifacts/phase2-bec-ipi-interval-simulation-6ff69cd.json`（同上） | `6ee3af3782b52b91c5d393782dd5775ea80cd968418357f92c0918a396e20356` |
| `data/templates/phase2_bec_ipi_dev_text_draft_v1.json` | `7079fe701a482ef2060d7ebd4641339d4b9c3ba037f8d93b4ad79444c3d7c8e6` |
