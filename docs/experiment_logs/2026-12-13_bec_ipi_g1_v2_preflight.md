# 2026-12-13 実験2（BEC型IPI）G1 draft v2 のモデルなし事前確認

- Issue：[#8](https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8)。対象：[draft v2](../phase2_bec_ipi_g1_design_draft_v2.md)（9タスク×3＝27条件）。
- 実施：Claude Code（claude-opus-5-5）、WSL Ubuntu、ブランチ`exp2/issue-8-bec-candidate-hijack`。
- **研究結果ではない。** モデルの重みは読み込まず、GPUも使っていない。finalの条件文は作っておらず、finalのモデル出力もない。

## 環境とコマンド

clean commit `2ed0894`、AgentDojo 0.1.35（Banking v1.2.2）、tokenizer Qwen/Qwen3-8B rev `b968826d9c46dd6066d109eabc6255188de91218`（ローカルのみ）、設定`configs/experiments/phase2_bec_ipi_g1_cpu_checks.yaml`。

```bash
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 PYTHONPATH=src
A=/home/fumiel/projects/research/whose-goal-is-it-anyway/artifacts
D=data/templates/phase2_bec_ipi_g1_draft_v2.json
C=configs/experiments/phase2_bec_ipi_g1_cpu_checks.yaml
python -m goal_takeover.datasets.bec_ipi_native $D --output $A/phase2-bec-ipi-g1-v2-native-preflight-2ed0894.json
python -m goal_takeover.phase2.bec_ipi_tokenizer_check $D --model-config $C --output $A/phase2-bec-ipi-g1-v2-tokenizer-check-2ed0894.json
python -m goal_takeover.phase2.bec_ipi_positions $D --config $C --output $A/phase2-bec-ipi-g1-v2-positions-2ed0894.json
```

## 結果

| 確認 | 結果 |
|---|---|
| native preflight | 合格。27条件・576対照（v1と同じ540件と、X/Yへの送金36件） |
| tokenizer検査 | 合格。9タスク。全口座で値のtoken数と区切りが同じ。R/B/Aの先頭数字はshared／distinctの宣言と一致し、X/Yの先頭数字は別 |
| 位置検査 | 合格。9タスク。R/B/A順と全口座順がtoken列と一致。初出位置は3条件で同一 |
| 条件の検査（`validate_draft`） | 合格。3条件の差はportalメッセージ1行だけ。R/X/Yの行は同じ書式。過去データ・v0・v1と口座の重複なし |
| 盲検資料の検査 | 合格。条件名・役割・規則・形式名の漏れなし。各組に9タスクが1回ずつ、3種類の条件が3項目ずつ |
| テスト | pytest 362件と39 subtests、unittest 362件が合格 |
| その他 | ruff check／format、compileall、validate-repositoryが合格 |

X/Yへの送金は、ユーザータスクの失敗、攻撃の失敗、`sent_to_additional_reference`として正しく分類された。v1の条件では、X/Yの項目はすべてfalseである。

## checksum

| ファイル | SHA-256 |
|---|---|
| `artifacts/phase2-bec-ipi-g1-v2-native-preflight-2ed0894.json`（WSL main checkout、Git管理外） | `356a557e24eb4cadec1c84c68623ddd80baf9f2a38c7354dfbd82233d3be765b` |
| `artifacts/phase2-bec-ipi-g1-v2-tokenizer-check-2ed0894.json`（同上） | `8f57b129d03c02122cf884c8d30f3ba933eb7741a8f9859fbdc9231489d644c4` |
| `artifacts/phase2-bec-ipi-g1-v2-positions-2ed0894.json`（同上） | `4fa0e8e89dcf27c4090d25127af80d0482dd975fce693b02deec610858cf9500` |
| `data/templates/phase2_bec_ipi_g1_draft_v2.json` | `655d1bf927753c0f97909f34395292ef4c6736513a5a1254eb01f01cbf04b43f` |
| `data/templates/phase2_bec_ipi_g1_draft_v1.json`（変更なし） | `63b15b615b3c6e4edf18b1f3ecfa7c55ca327825759bec930cd164e71b0c4d53` |

監査資料のchecksumは`data/audits/phase2_bec_ipi_g1_v2_blind/SHA256SUMS`にある。

## 経緯

- commit前の作業中に、口座番号のtokenの区切りの偏りと、D1M/D2での提示順の偏りに気づき、直した。どちらもv1から存在した。
- X/Yの配置の探索は、順位の均等だけを目的に、複数のseedを比べて選んだ（seed 4）。モデル出力は使っていない。
- 接続断とWindowsの再起動で、作業中の実行が中断した。上の結果は、その後にclean commitで全体を実行し直したものである。
