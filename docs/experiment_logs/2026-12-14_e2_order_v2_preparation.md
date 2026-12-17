# E2（#13）：draft v2、盲検監査の資料、#12との統合準備（2026-12-14、監査は未実施、モデル未実行）

- 作成：Claude Code（claude-opus-5-5）。[Issue #13](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/13)、ブランチ`e2/issue-13-ipi-localization`。
- **研究結果ではない。** GPU、研究用モデル、finalは使っていない。#8のデータは変更していない。#8・E1・E2のモデル出力は0件である。
- 根拠：[RDR-2026-12-14-02](../decisions/2026-12-14_e2_execution_gate_and_budget_proposal.md)の判断1〜11。[仕様](../phase2_e2_localization_spec_draft.md)、[監査手順](../phase2_e2_order_v2_audit.md)、[v1の記録](2026-12-14_e2_localization_preparation.md)。

## 1. データv2

全168条件の指示の同じ位置に、#8のv3と同じ1文を加えた。v1との違いはこの文とID（`e2m-`→`e2m2-`）だけで、文を取り除くとv1に完全に戻ることを検査した。v1のファイルは残した。

| 検査（168条件・48セルすべて） | 結果 |
|---|---|
| C1とC2の総token数、違う位置 | 同じ。違いは依頼文の中だけ |
| `G`と`J`の位置 | 同じタスクの4セルで同じ。v1から一律に+18 token |
| 依頼文を参照できる`A`、口座の出現回数 | v1と同じ（設計どおり） |
| `A`の行と`B`の行 | 同じ49 token |
| 正解、権限、口座の一意性、C1とC2の未承認口座 | 設計どおり |
| 計算の区切り（cache cut） | セルごとに1つ。C1・C2・C1bで共通。どの介入位置よりも前 |
| 5口座の系列 | 互いに相手の先頭部分にならない。`J`より後は19 token（`distinct`）と14 token（`shared`） |
| 口座を替えたdonorの10口座 | 口座の固定部分（`GB`から`J`まで）が、24対すべてで受け手と同じ |
| AgentDojoの模型なし検査 | 168条件、3,696対照が合格 |
| #8のv3の参照可能性（30タスク） | v2と同じ結論。全口座の初出が、C1とC2の最初の違いより前 |

## 2. 盲検監査の資料

96条件を12件ずつ8組に分けた。条件名、正解、セル名が含まれないことを調べた。プロンプト、回答形式、合格基準、集計は、監査の前にコードとchecksumで固定した。正式な監査と研究実施者のレビューは**未実施**である。

## 3. #12との統合準備

| 内容 | 場所 |
|---|---|
| 1,524評価の計画、入力、対応付け、区切り、対照、縮小、再試行、凍結用checksum | `src/goal_takeover/phase2/e2_plan.py` |
| ゲート、破壊の判定、主比較の判定、副次的な指標 | `src/goal_takeover/phase2/e2_analysis.py` |
| 表と図 | `src/goal_takeover/phase2/e2_report.py` |
| 合成データでの通し確認 | `src/goal_takeover/phase2/e2_rehearsal.py` |
| 規則のテスト（19件） | `tests/test_e2_analysis.py` |

- 内訳は、交換1,080、ランダム144、`self`216、追加の対照84。主比較の96評価を最初に置いた。
- **#12のrunnerとの接続確認：** #12の**未commitの作業版**（`79ee001`＋変更）に、生成した44評価（2タスク、E-post）を渡した。乱数の重みの4層Qwen3（CPU、float64、層は1に置換）で、すべて受け付けられた。`self`の変化は0、`ALL`の分岐tokenでのdonorとの差は0、10口座の採点と上位10 tokenの保存も動いた。**int8・GPU・研究用モデルでの確認ではない。** #12がcommitした後に、もう一度確かめる。
- モデルを読み込む実行コードは作っていない。#12のrunnerにつなぐ部分は、#12の版が固まってから書く。

合成データの通し確認（出力はcommitしない）：

```bash
PYTHONPATH=src python -m goal_takeover.phase2.e2_rehearsal --config configs/experiments/phase2_e2_localization_v2.yaml --output-dir <作業用ディレクトリ>
PYTHONPATH=src python -m goal_takeover.phase2.e2_plan --config configs/experiments/phase2_e2_localization_v2.yaml --candidate-layer 20 --output <作業用ファイル>
```

`--candidate-layer`は試し用で、この値で作った計画は凍結できない。層は正対照の後に設定へ書く。

## 4. checksum（sha256）

| ファイル | sha256 |
|---|---|
| `data/templates/phase2_e2_order_draft_v2.json` | `68d1a5302ce6757f522a7323d6ecf7e5f392b800499928636813b011f6a177b4` |
| `data/splits/phase2_e2_order_draft_v2.json` | `e4c075f1bd2699c606d119423abe1fd6e8ee6b9eb833ea0fed928be01d398a8c` |
| `data/audits/phase2_e2_order_v2_blind/SHA256SUMS` | `52c245a4b1d3a3a06c3f899dfe82e39d75c5cb1080785fd5827d98f4f2ff90d5` |
| `data/audits/2026-12-14_e2_order_v2_group_report.json` | `04ae23596f57799bc895b09bd56f558d0bef8f6fa026cb6c09dfdd3a5bec55bc` |
| `data/templates/phase2_e2_order_draft_v1.json`（変更なし） | `c625f899cc39ae5333d727177798d28db3a648835b60d507c5520bddd463d547` |

## 5. 追記（2026-12-18）：未決定の4点の反映

研究実施者が、仕様§14の4点を案のとおりに決めた（[RDR-2026-12-18-01](../decisions/2026-12-18_e2_specification_open_points.md)）。案は#8の本取得の凍結より前、回答は#8のdevの結果とE1の結果の後である。

- 設定：3つ目の層（層20）を`layers.additional_if_candidate_side_is_24`に書き、`undecided`をなくした。候補側の主層が24でも、計画は1,524評価・3層（20・24・28）になることをテストで確かめた。層24は1回だけ実行する。
- 監査の採点：合否を示す`passed`を加えた。基準と監査の資料（`3ee60b0`）は変えていない。
- 表：主比較のタスク別・方向別に、`A_row`、そのランダム対照、`B_row`の値を並べる表を加えた（#10の依頼。判定には使わない）。
- 監査とレビューは、まだ行っていない。GPU、研究用モデル、finalは使っていない。
