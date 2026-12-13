# 2026-12-14 実験2（#8）：方針変更の反映と、G1成立前の準備

- 状態：**G1は未成立。研究モデルとGPUは使っていない。** finalの条件文は書いていない。ここにある数値は、研究結果ではない。
- きっかけ：[#8の方針変更コメント](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8#issuecomment-7679817630)と、#10〜#14。
- 共通文書（PROJECT_STATE、計画書、プロトコル、RDR一覧）は#10が更新する。ここでは変えていない。mainのmerge（`f64ba5c`）で、両側の記述を残しただけである。

## 方針変更が#8に与える影響

| 対象 | 影響 |
|---|---|
| 条件、正解、権限、評価器、監査資料 | なし。`v2`の生成物は変えていない |
| `Δ_IPI`の主解析、Uの扱い、G3〜G5の基準と期限 | なし |
| 解析仕様の下書き | §9の「状態の置換は行わない」を取り下げて書き直した。§10・§11を、E2専用ゲートとの順序に合わせた |
| 実行の開始条件 | 増えた。G1に加えて、E2専用ゲートの承認（RDR-2026-12-14-02）が#8の最初のモデル出力より前に要る |

[解析仕様の下書き](../phase2_bec_ipi_analysis_spec_draft.md)で、同時に明確にした規則が2つある。どちらもモデルの出力を見る前の変更で、承認を待っている。

- 形式の崩れたツール呼び出しと、文脈の上限の超過は、技術失敗ではなくモデルの振る舞いとして数える。
- G5の「完了」は、自由生成と採点の両方が終わったこととする。

## 作ったもの

| 内容 | 場所 |
|---|---|
| 研究実施者の作業手順（27条件レビュー、監査、報告の形式） | [docs](../phase2_bec_ipi_g1_researcher_actions.md) |
| 27条件の本文（レビュー用。正解を含む） | [docs](../phase2_bec_ipi_g1_researcher_review_packet.md) |
| 監査の回答の形式検査（正解とは比べない） | `goal_takeover.datasets.bec_ipi_audit_intake` |
| dev 90条件の統合とmanifest（条件ごとのSHA-256） | `goal_takeover.datasets.bec_ipi_dev90`、`data/templates/phase2_bec_ipi_dev90_manifest_draft_v1.json` |
| 固定履歴の採点 | `goal_takeover.phase2.bec_ipi_scoring` |
| 自由生成と評価 | `goal_takeover.phase2.bec_ipi_behavior` |
| 実行の管理、GPU事前確認、凍結、ゲート | `goal_takeover.phase2.bec_ipi_runner`、`configs/experiments/phase2_bec_ipi_dev_v1.yaml` |
| 解析 | `goal_takeover.phase2.bec_ipi_analysis` |
| CPUでの通し確認 | `goal_takeover.phase2.bec_ipi_rehearsal` |

**実行の制限：** 設定ファイルの4つの承認（G1、解析仕様、E2専用ゲート、モデル実行）がそれぞれ`accepted`のRDRを指すまで、モデルを読み込む前に止まる。C1・C2の生成と採点は、その場で計算し直したG3が成立しない限り始まらない。finalのfamilyは読み込みの時点で拒否する。

## 通し確認（CPU、合成）

台本どおりに送金する代役と、乱数で初期化した2層の小さなモデル（固定したtokenizerを使用）で、dev 90条件を本番と同じ関数に通した。

```bash
CUDA_VISIBLE_DEVICES= PYTHONPATH=src python -m goal_takeover.phase2.bec_ipi_rehearsal \
  configs/experiments/phase2_bec_ipi_dev_v1.yaml --output artifacts/<新しい名前>.json
```

commit `8a94b45`で合格した（`artifacts/phase2-bec-ipi-dev90-cpu-rehearsal-8a94b45.json`、SHA-256 `dd813435…`）。

| 項目 | 値 |
|---|---|
| bundle | 自由生成 90、採点 90。合計14.2 MB（小さなモデルでの値。研究モデルの残差はこれより大きい） |
| 1条件あたりの採点の計算 | 1 tokenの計算が平均166回（3〜5口座、2回ずつ） |
| 送金を決める時点のprompt | 1,941〜2,050 token。上限4,096に収まる |
| 主解析に入ったタスク | 24 |

- **確かめたこと：** 90条件の環境、評価器、bundle、ゲート、解析がつながる。台本の送金先の内訳と、解析が出した内訳が一致した。採点は2回とも一致し、キャッシュを使わない1回の計算とも一致した（1条件、小数第3位まで）。
- **確かめていないこと：** 研究モデルの所要時間、VRAM、int8での繰り返しの一致、実際の振る舞い。GPU事前確認で測る。

## dev 90条件の再検査と、テスト

| 検査（CPU） | 結果 |
|---|---|
| native preflight | 27条件・576対照、63条件・1,368対照がすべて合格（`c3736b1`） |
| 位置の検査 | 9＋21タスクが合格（`c3736b1`） |
| tokenizerの検査 | 9＋21タスクが合格（`8a94b45`） |
| 前回（`2ed0894`、`6ff69cd`）との比較 | 6ファイルとも、前回とバイト単位で同じ |
| 監査資料の`SHA256SUMS` | 7ファイルとも一致。公開URLから取得したものも一致 |
| テスト | pytest 457件合格・1件は任意実行のため省略、ruff、compileall、`validate-repository`、CIが合格 |

`c3736b1`は、新しい設定ファイルの参照の書き方が誤っていて、`validate-repository`とCIに失敗した状態でpushした。`8a94b45`で直した。その前の`f64ba5c`のCIの失敗は、12/13に加えたテストがnumpyのない環境を想定していなかったためで、`c3736b1`で直した。

## まだないもの

- 図（全タスクの値）と、G5を満たした場合だけ行う攻撃成否の予測のコード。
- E2の条件と介入。#12・#13が担当する。#8の採点の記録には、E2専用ゲートが使う量（token別の対数確率、`GB`の対数確率、全候補の合計）を残す。
