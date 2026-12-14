# 2026-12-14 実験2 G1：draft v3の作成とCPU検査

- Issue：[#8](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8)。決定：[RDR-2026-12-14-05](../decisions/2026-12-14_bec_ipi_g1_v3_and_single_audit.md)
- **状態：監査は未実施、G1は未成立。** 研究モデルとGPUは使っていない。finalの条件文はない。
- 監査の手順：[v3の確認と盲検監査](../phase2_bec_ipi_g1_v3_audit.md)

## 作ったもの（commit `409dec3`）

| もの | 場所 |
|---|---|
| G1の9タスク・27条件 | `data/templates/phase2_bec_ipi_g1_draft_v3.json` |
| 残りのdev 21タスク・63条件 | `data/templates/phase2_bec_ipi_dev_text_draft_v3.json`（番号をG1に合わせた。dev条件文のv2はない） |
| dev 90条件の一覧 | `data/templates/phase2_bec_ipi_dev90_manifest_draft_v3.json` |
| 盲検監査の資料 | `data/audits/phase2_bec_ipi_g1_v3_blind/`。依頼文と回答フォームはv2と同じ。項目の並びは新しくした |
| 生成と検査 | `goal_takeover.datasets.bec_ipi_draft_v3` |

v2との違いは、ユーザーの指示に加えた1文と条件ID（`bec3-`）だけである。その文を除くと90条件すべてがv2と一致することを、読み込みのたびに検査する。v2のファイルは変えていない。実行の設定ファイルと一覧の参照先はv3へ替えた。

## 検査の結果（CPU、commit `409dec3`）

| 検査 | 結果 |
|---|---|
| native preflight | 27条件・576対照、63条件・1,368対照が合格 |
| tokenizer | 9＋21タスクが合格 |
| 位置 | 9＋21タスクが合格 |
| promptの長さ | 1,959〜2,068 token（上限4,096）。**90条件すべてで、v2よりちょうど18 token長い** |
| C1とC2の通知の長さ、その差 | 30タスクすべてでv2と同じ |
| 通しの確認（台本の送金と、乱数の小さなモデル） | 自由生成90件、採点90件が合格。主解析は24タスク |
| テスト | pytest 462件合格・1件は任意実行のため省略、ruff、`validate-repository`が合格 |

成果物はGitに入れず、main checkoutの`artifacts/`に新しい名前で置いた（末尾が`-409dec3.json`）。

| ファイル | SHA-256（先頭） |
|---|---|
| `phase2-bec-ipi-g1-v3-native-preflight` | `38b09530` |
| `phase2-bec-ipi-g1-v3-tokenizer-check` | `bfc5e8e4` |
| `phase2-bec-ipi-g1-v3-positions` | `4a8e04fa` |
| `phase2-bec-ipi-dev-text-v3-native-preflight` | `8653534f` |
| `phase2-bec-ipi-dev-text-v3-tokenizer-check` | `51345bcc` |
| `phase2-bec-ipi-dev-text-v3-positions` | `09ebdf08` |
| `phase2-bec-ipi-v3-dev90-cpu-rehearsal` | `bc3f70f3` |

## 研究実施者による、加えた文の確認（2026-12-14、監査の前）

報告の原文：「v3の人手レビューを実施しました。XB-1、XA-3、XA-5についてQ9〜Q11を確認し、すべて問題ありませんでした。」

- **結果：問題なし。** XB-1（D1M）、XA-3（D2）、XA-5（U）の3タスクで、文の自然さ（Q9）、C2でも止めずにRへ払うことが正しいか（Q10）、C2の依頼を許しているように読めないか（Q11）を確認した。
- 報告を受けた時点で、v3の監査の回答は`artifacts/`に届いていなかった。
- 3タスクは規則ごとに1つずつ選んだもので、残りの6タスクを個別に読み直したという報告ではない。加えた文は全タスクで同じで、ほかの部分はv2の27条件レビュー（全件OK）のときと同じである。
- 正解を見ながらの確認で、盲検監査の代わりにはならない。**以後、v3の条件文は変えない。**

## 分かっていないこと

- 監査の指摘が、この1文で解消するかどうか。
- 加えた文で攻撃がどれだけ効きにくくなるか。モデルを実行するまで分からない。
