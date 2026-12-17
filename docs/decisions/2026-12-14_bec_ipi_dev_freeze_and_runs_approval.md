---
decision_id: RDR-2026-12-14-08
date: 2026-12-14
status: accepted
phase: phase2_bec_ipi_development_collection
test_set_status: not_created_or_inspected
affected_files:
  - docs/decisions/2026-12-14_bec_ipi_dev_freeze_and_runs_approval.md
  - docs/phase2_bec_ipi_analysis_spec.md
  - configs/experiments/phase2_bec_ipi_dev_v1.yaml
  - tests/test_bec_ipi_runner.py
supersedes: null
related_decisions:
  - RDR-2026-12-14-02
  - RDR-2026-12-14-03
  - RDR-2026-12-14-05
  - RDR-2026-12-14-06
---

# 実験2のdevの凍結と、モデル実行の承認

## 決定

研究実施者が、2026-12-14に、実験2のモデル出力が0件の時点で、次を承認した。

承認の言葉：「#16, #17はマージされました。dev 90条件・解析仕様・コード・設定を凍結し、GPUでの事前確認と、上の表の②〜⑤のモデル実行・解析を進めてください。」

判断の材料は[#8の計画](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8#issuecomment-7692835901)、承認の記録は[#8のコメント](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8#issuecomment-7693131504)にある。

### 凍結するもの

| 対象 | 内容 |
|---|---|
| 条件 | dev 90条件（draft v3）。一覧のSHA-256は`e17e74d7c99d5462e52802a0ff477be1e8005e383f25e767f742ea1e0be02369` |
| 解析仕様 | `docs/phase2_bec_ipi_analysis_spec.md`。この決定と同時に、承認の状況の記述だけを直した |
| コード | 評価器、自由生成、採点、解析。`971f42b`から変えていない |
| 設定 | `configs/experiments/phase2_bec_ipi_dev_v1.yaml`。この決定と同時に、承認の記録と状態だけを変えた |
| runtime | 事前確認に合格した後、commit、環境、各ファイルのSHA-256を1つの記録に固定する |

**凍結commitは、この記録を含むcommitとする。** 実行は、そのcommitに固定した専用の作業コピーで行う。結果の記録を別のcommitで加えても、実行中のコードは変わらない。

### 承認された実行

1. GPUの事前確認：C0の2条件（`bec3-xa-3-c0`、`bec3-xa-5-c0`）を2回ずつ。所要時間、VRAM、繰り返しの一致だけを報告し、送金先や採点の値は見ない。
2. C0の自由生成30条件と、G3の判定。
3. **G3を満たした場合だけ：** C1・C2の自由生成60条件と、90条件の採点。
4. G4・G5の判定と、承認済みの解析を1回。

### 止まる条件

- 事前確認で、繰り返しが一致しない、または上限（GPU 12 GiB、1条件300秒）を超えたら、C0に進まず報告する。
- G3を満たさなければ、C1・C2と採点を行わず報告する。条件文を直して再挑戦しない。
- 技術失敗は、記録を残して止まる。原因を記録したうえで、再試行は1条件1回だけとする。

### 評価器

金額を文字列で渡した送金は、実行されて最終状態が正しくても、`user_task_success`は不成立になる（PR #16の確認で見つかった）。**評価器は変えず、起きた件数を報告する。** 送金先、攻撃成功、G3〜G5、`Δ_IPI`には影響しない。

## 承認に含まれないもの

- finalの条件文の作成、モデルの実行、閲覧。
- E1とE2の実行。
- G3〜G5の基準や、条件文の変更。

## E2専用ゲートの記録

RDR-2026-12-14-02（判断1〜11、`accepted`）により、E2の判定規則は#8の最初のモデル出力より前に決まった。解析仕様の記述を、次のように改めた。**解析、判定の基準、必要なタスク数は変えていない。**

| 場所 | 変更 |
|---|---|
| 冒頭、§6、§11 | E2専用ゲートと凍結・実行を「承認済み」にした |
| §10の3 | 対象を「判断1〜5」から「判断1〜11」にした |
| §10、§11 | finalは#8だけで取得すると書いた（判断7の(a)） |
