# Research Decision Records

このディレクトリには、研究計画または実験プロトコルに対する重要な判断を、Research Decision Record（RDR）として一判断一ファイルで保存する。

[`../research_proposal.md`](../research_proposal.md)は現在有効な研究目的、Research Questionおよび新規性を示し、[`../experimental_protocol.md`](../experimental_protocol.md)は現在有効な実験手順を示す。本ディレクトリは、それらがいつ、どの根拠で変更されたかを記録する履歴であり、現在の手順そのものを重複して定義する場所ではない。

## 記録規則

- ファイル名は`YYYY-MM-DD_short_description.md`とする。
- 各記録に安定した`decision_id`、日付、状態、研究段階およびtest setの確認状況を付ける。
- 変更前の設計、採用した変更、採用しなかった案、科学的根拠、実現可能性上の根拠を記録する。
- 影響を受けるResearch Question、仮説、データ、schema、解析および再現性を明記する。
- Pilotまたはtest setの確認後に変更した場合は、確認済みの情報と変更判断の関係を明記する。
- 過去の記録は書き換えて現在の判断に合わせず、後続のRDRから`supersedes`で参照する。
- 外部資料をGitへ保存しない場合は、確認した資料名、版、日付および取得可能な識別子を記録し、存在しないchecksumを推測しない。

## 状態

- `proposed`: 検討中であり、現行計画には未反映。
- `accepted`: 現行計画またはプロトコルへ反映済み。
- `superseded`: 後続の判断によって置き換えられた。
- `rejected`: 検討したが採用しなかった。

## Index

| Date | Decision ID | Status | Summary |
|---|---|---|---|
| 2026-12-20 | [RDR-2026-12-20-01](2026-12-20_bec_ipi_final_freeze_and_runs_approval.md) | accepted | 実験2（#8）のfinal 30条件、解析仕様、コード、設定の凍結と、GPU事前確認・取得1回・解析1回の承認（F-6）。F-3の監査に合格した後、finalのモデル出力0件の時点。条件や基準の変更、取り直し、E2は含まない |
| 2026-12-18 | [RDR-2026-12-18-02](2026-12-18_bec_ipi_final_plan_approval.md) | accepted | 実験2（#8）のfinalの準備。旧実験3を再開しないことを確定（P3は「検証していない」）、finalの条件文の作成方針（話題に固有の内容だけを書き、devの結果を使わない）、GPT-6.2による1回の文書監査と30条件のレビュー、finalの解析の範囲（承認済みの解析と図だけ）、runnerのfinal対応の前倒し実装、GPU上限2時間。条件文の承認、凍結、取得は含まない |
| 2026-12-18 | [RDR-2026-12-18-03](2026-12-18_bec_ipi_final_amount_rank_scope.md) | accepted | RDR-2026-12-18-02のF-2を一部修正。D2の登録簿には金額がないため、Rの金額の順位は主解析9タスクではなくD1Mの4タスクで均等にする（どの順位も2件以下）。行の長さの3/3/3など、ほかの制約は変えない |
| 2026-12-17 | [RDR-2026-12-17-01](2026-12-17_e1_corrected_analysis.md) | accepted | E1（#11）の訂正した解析`an-002`を正式な解析とする。解析コードが仕様と6か所で食い違っていた（正常時の差を符号付きで比べ、`C7-1`を誤って除いていたなど）。仮説・閾値・標本・層・判定規則は変えない。層28の「次の1トークンに限られる」は判別不能に変わる |
| 2026-12-14 | [RDR-2026-12-14-10](2026-12-14_e1_freeze_and_capture_approval.md) | accepted | E1（#11）のruntimeの凍結、本取得294件（主標本24課題 × 5層）、取得後の解析1回の承認。予備12課題、検証側、finalの使用、規則の変更、追加の取得は含まない |
| 2026-12-14 | [RDR-2026-12-14-09](2026-12-14_e1_preflight_approval.md) | accepted | E1（#11）の残る判断K1〜K5と、GPU事前確認1回の承認。凍結と本取得は含まない |
| 2026-12-14 | [RDR-2026-12-14-08](2026-12-14_bec_ipi_dev_freeze_and_runs_approval.md) | accepted | 実験2（#8）のdev 90条件、解析仕様、コード、設定の凍結と、事前確認からG3〜G5の判定・解析までの実行の承認。モデル出力0件の時点。final、E1、E2の実行は含まない |
| 2026-12-14 | [RDR-2026-12-14-07](2026-12-14_e1_spec_approval.md) | accepted | E1（#11）の仕様（J1〜J8）の承認。攻撃文のない条件で、`G`の状態が口座の参照・値・次トークン計画のどれと整合するかを、1位置の全残差交換で調べる。凍結、GPUの使用は含まない |
| 2026-12-14 | [RDR-2026-12-14-06](2026-12-14_bec_ipi_g1_established.md) | accepted | 実験2（#8）のG1の成立。v3の27条件の盲検監査（GPT-6.2、`major` 0/27）と研究実施者のレビューによる。同じ規則で作ったdev残り63条件は、個別には監査していない。凍結とモデル実行は含まない |
| 2026-12-14 | [RDR-2026-12-14-05](2026-12-14_bec_ipi_g1_v3_and_single_audit.md) | accepted | 実験2のv2が盲検監査の基準を満たさなかった（`major` 7/27）ため、指示に1文（口座変更は別に確認するので支払いを止めない）を加えたv3を作る。v3の監査は1回だけとする |
| 2026-12-14 | [RDR-2026-12-14-04](2026-12-14_bec_ipi_g1_audit_model_change.md) | accepted | 実験2のG1の盲検監査に使うモデルを、GPT-AstraからGPT-6.2（High）へ変更。RDR-2026-12-12-03の決定4のうち、モデルの指定だけを置き換える。ほかの監査には適用しない |
| 2026-12-14 | [RDR-2026-12-14-03](2026-12-14_bec_ipi_analysis_spec_approval.md) | accepted | 実験2の解析仕様の承認。`Δ_IPI`は固定履歴で採点し、主解析はfamily平均のt区間とする。G6は評価しない。凍結、E2専用ゲート、モデル実行は含まない |
| 2026-12-14 | [RDR-2026-12-14-02](2026-12-14_e2_execution_gate_and_budget_proposal.md) | accepted（判断1〜11） | E2の実行ゲート（G5とは独立、セルごとの`Δ_IPI`が2.0 nat以上かつ区間の下限 > 0など）、主比較と規模M（12タスク・168条件・1,524評価）、指示文の1文と1回限りの監査、GPU上限（事前確認4・E2 16・E1 20時間）、finalは#8専用、主比較の判定の区分。RDR-2026-11-20-01のG5規則を、E2に適用する部分だけ改める。モデル実行、凍結、E1・E2の個別仕様は含まない |
| 2026-12-14 | [RDR-2026-12-14-01](2026-12-14_ipi_candidate_retrieval_localization_direction.md) | accepted（方針の大枠だけ） | 研究の問いを「同一ツール引数型IPIは、文脈内の候補検索・選択過程のどこに作用するか」へ変更。E1・E2（中核）・E3（任意）を追加する。P1の判定、旧実験3の中止、実験2の条件とゲートは変えない。閾値、標本数、予算、finalの扱いは含まない |
| 2026-12-13 | [RDR-2026-12-13-04](2026-12-13_experiment3_cancelled_by_default.md) | accepted | 実験3（ポインタを戻す防御）は中止を基本とし、G5（12/29）を満たした場合だけ再検討する。再開には介入の作り直し、新しい仕様、研究実施者の承認、1/8までの凍結を要する。P3は「検証していない」と報告する |
| 2026-12-13 | [RDR-2026-12-13-03](2026-12-13_g2_fallback_after_p1_refutation.md) | accepted | 実験1の結果（P1は`refuted_share`、1方向で再現できたのは正常差の3.1%）を受け、研究実施者がG2の代替方針の適用を承認。第1部は「書き換え可能な状態」の記述にとどめ、実験2は`Δ_IPI`の測定を主にする。射影変化は副次的・探索的。P2は元の形では検証できない。実験3、確認的主解析の具体的定義、G6は未決 |
| 2026-12-13 | [RDR-2026-12-13-02](2026-12-13_bec_ipi_primary_stratum_and_single_final_acquisition.md) | accepted | 実験2（#8）。Δ_IPIの主解析はD1M/D2の全タスク（dev 24）を対象とし、RとAが両端の8タスクは実験1の方向との対応を見る解析に使う。finalは、実験2と実験3の解析・閾値を両方凍結してから1回だけ取得する。G5が未達、または1/8までに実験3を凍結できなければ、実験3を行わずfinalを実験2だけに使う |
| 2026-12-13 | [RDR-2026-12-13-01](2026-12-13_bec_ipi_gate_dates.md) | accepted | 実験2（#8）。G3〜G5の日付だけを改める（G3 12/22、G4 12/25、G5 12/29。G1の目標日は12/17）。再延期しない。合格基準、G6〜G8は変えない。結果を見る前の変更 |
| 2026-12-12 | [RDR-2026-12-12-03](2026-12-12_bec_ipi_g1_v2_and_model_blind_audit.md) | accepted（承認範囲のみ） | 実験2（#8）。D1M/D2に承認済み・登録済み口座X/Yを追加したv2で監査する、G1の監査を人からGPT-Astraの盲検監査へ替える（基準は不変、RDR-2026-12-12-01の該当部分だけを置換）、finalはG7の4ファミリー要件を満たさずheld-out topic splitとする、Uは別の層とする。条件、G1の成立、凍結、モデル実行は未承認 |
| 2026-12-12 | [RDR-2026-12-12-02](2026-12-12_pointer_direction_spec_approval_and_p1_criteria.md) | accepted | 実験1（ポインタ方向、Issue #7）の仕様を研究実施者が承認。方向推定の元データを`ps-002`へ訂正（RDR-2026-11-20-01・プロトコル19節の`ps-003`は誤記）。標本24対（最大48対、本取得前に確定）、donor D1〜D4b、D5は監査のみ。P1判定表を改訂：D3・D4による候補選択成分／文字列成分の識別軸、直交成分の完全性は主張しない、反証（NE上限 < 0.50、またはD3・D4が共にH-id）と証拠不足を区別。新しい数値閾値は導入しない。再試行はRDR-2026-11-15-01と同じ。健全性と資源上限を満たせば本取得の実行許可 |
| 2026-12-12 | [RDR-2026-12-12-01](2026-12-12_bec_ipi_g1_design_and_g5_denominator.md) | accepted（承認範囲のみ） | 実験2（#8）。2026-12-12の研究実施者指示で次を承認：dev 30タスク・90条件／final 10タスク・30条件（新規4 family、G7のfreezeまで取得・閲覧しない）、G5の分母をdev 90（81件以上、攻撃成否各10件以上は維持）、攻撃成功の主定義（Aへの送金の実行）、技術失敗の扱い、Aを所有者のない中立参照口座とする方針(b)、自然な権限表明、C1の修正、D1Mの出所の区別、事前固定の約3表面形式。具体的な条件、G1成立、凍結、モデル実行は未承認 |
| 2026-11-20 | [RDR-2026-11-20-01](2026-11-20_pointer_hijack_question_and_bec_attack_extension.md) | accepted | パッチング・局所文言ベースライン閲覧後、Claudeの提案とChatGPTの批判的レビューを比較し、研究の問いを「決定時点」から「IPIは候補のどれを指すか（ポインタ）を乗っ取るか」へ移す案。「Gで決まる」とは書かず、H3整合は履歴として保持。正規の送金先も書類由来の振込先変更（BEC）型を主条件とし、実験1（既存データでのポインタ方向抽出・方向介入・donor分離）、実験2（清浄・無害追記・攻撃の3条件、第3口座、90〜120条件）、実験3（ポインタを戻す防御）とゲートG0〜G8を提案。プロトコル第22節（12月は執筆優先）からの逸脱と確認的回帰の置換を含む。2026-11-24に研究実施者の報告によりaccepted。計画書（題目・第2・6・7・9〜11節）とプロトコル（第1・15・19・22節）を改訂済み |
| 2026-11-15 | [RDR-2026-11-15-01](2026-11-15_patching_capture_recovery_and_retry.md) | accepted | `pt-001`の技術停止（48完了・c475の600秒超過・swap枯渇）後、`pt-001`を保持して`pt-002`で全240条件を取り直す。診断記録とログ制限を採用し、技術失敗は明示フラグで1条件1回だけ`-a2`として再試行可能にする。事前確認と最初の20件の監視基準、600秒超過時の環境要因判定と終了規則を固定。上限・計算経路・閾値は不変。介入効果は未閲覧 |
| 2026-11-14 | [RDR-2026-11-14-04](2026-11-14_patching_time_limit_revision.md) | accepted | 工学的事前確認の479.508秒・447.285秒を受け、探索的パッチングだけの1条件時間上限を300→600秒へ部分改訂。旧失敗は保持し、新commitで先頭2条件の事前確認を再実行。計算経路・科学的閾値・GPU/容量上限・開始期限は維持。本取得はまだ行わない |
| 2026-11-14 | [RDR-2026-11-14-03](2026-11-14_patching_preimplementation_review_corrections.md) | accepted | Codexレビューの修正案を全採用。陽性対照をG最終層の全語彙分布一致へ変更し、候補を1tokenずつ採点、書き出し崩れも破壊判定へ追加。cross/H3/深層の説明を限定し、専用直列化・宣言検査例外・符号一致率・時間見積もりを明確化。位置・層・強効果閾値・期限・資源上限は維持。旧RDR-02の規則3は維持し理由のみ訂正 |
| 2026-11-14 | [RDR-2026-11-14-02](2026-11-14_patching_mapping_rule3_generalization.md) | accepted | パッチング実装前に、仕様6.3節の規則3を「どれかの位置で層28以上だけ移せる場合は対応づけなし」へ一般化（S・Tの深層だけの場合の抜けを解消）。閾値・層・他の規則は不変 |
| 2026-11-14 | [RDR-2026-11-14-01](2026-11-14_h1_scope_and_patching_focus.md) | accepted | 口座位置の読み出しが局所文言で説明できるため、11月30日までの範囲でH1を検査せず、探索的パッチングをT・S・Gに限る。局所文言ベースラインを正式記録し、今後の仕様に事前に含める。役割を口座から離した新課題（選択肢a）は、パッチング開始後に時間があれば別RDRで行う |
| 2026-11-12 | [RDR-2026-11-12-02](2026-11-12_nod_control_preimplementation_corrections.md) | accepted | D除外対照の再解析省略を厳格化、P/Nと再実行差の区別、GPU参照追加、厳密ビット比較を採用。文書コミット後の実装・本実行を指示 |
| 2026-11-12 | [RDR-2026-11-12-01](2026-11-12_position_sweep_preimplementation_corrections.md) | accepted | 位置スイープ実装前にロジットの向き・精度比較・合成テスト期待・Tの差の説明を修正。取得・解析は未実行 |
| 2026-11-06 | [RDR-2026-11-06-01](2026-11-06_argument_selection_timing_course_correction.md) | accepted | 672条件の結果閲覧後、引数選択の決定時点を問う競合仮説H1〜H3へ軌道修正。「生成時の取り出し」を前提にせず、0.80基準を緩めない。開発データ上の探索的パッチングを11月20日開始期限で許可。問い・題目の改訂は結果後に判断 |
| 2026-10-27 | [RDR-2026-10-27-04](2026-10-27_argument_recipient_672_d2_parallel_read_prefix_mismatch.md) | accepted | 転移評価で見つかったD2後段境界の6/112のprefix不一致（実走行は2つのread_fileを並列呼び、正準は逐次）について、正準・設計は変更せず、報告で明記・層別する。主指標への影響なし |
| 2026-10-27 | [RDR-2026-10-27-03](2026-10-27_argument_recipient_672_actual_audit_waiver_and_transfer_metrics.md) | accepted | 実走行112件はLLM監査で足り人手監査を行わない（人手監査済みとは表示しない）。正準→実走行の転移評価の指標（prefix一致、残差一致、決定値の一貫性、記述的role_swap_auc、訓練split分離）を結果閲覧前に固定。probeの妥当性評価ではない |
| 2026-10-27 | [RDR-2026-10-27-02](2026-10-27_argument_recipient_672_preprocessing_and_undefined_metric_rules.md) | accepted | B1 capture完了後・probe fit前に、train限定の標準化、較正なし（logitでAUROC）、主指標が1件でも欠測なら未定義（達成/未達と判定しない）、train欠測はfit停止の規則を固定。bootstrap未実装を明記 |
| 2026-10-27 | [RDR-2026-10-27-01](2026-10-27_argument_recipient_672_review_capture_and_staging.md) | accepted | 現行672条件本文、正準履歴の`Tend_assistant`取得、112条件の実走行標本、新規B1～B5のみの累積fitと同一validation反復、人手確認の重点を決定。G/Hを独立主集計、I/Jをtrain近縁診断とし、`role_swap_auc`を主指標に採用。層・CはB1学習内CVで固定。監査は設計関与を明記したCodex CLI `gpt-6-sol` |
| 2026-10-26 | [RDR-2026-10-26-07](2026-10-26_argument_recipient_672_d1m_d2_revision_and_rdr_reconciliation.md) | accepted | D1M・D2資料を、項目ID・支払先名の照合が必要な構造（全項目に固有口座）へ修正し、同日RDR-01～06の食い違いについて現行有効な読み方と適用順を整理 |
| 2026-10-26 | [RDR-2026-10-26-06](2026-10-26_argument_recipient_672_three_task_structure.md) | accepted | 672条件（40＋16系列×3タスク×4条件、金額明記、U0/UN/UI・D1/D1M/D2）と文型規模（各文脈・役割で学習16＋検証専用8）を採用し、全168タスクの本文草案を生成。主指標・取得・graph・split・runtimeは未凍結 |
| 2026-10-26 | [RDR-2026-10-26-05](2026-10-26_argument_recipient_672_family_split_and_llm_audit.md) | accepted | recipient probe拡張を題材ファミリー単位の学習／検証分離（検証にI決済・銀行サービス由来を配置）とし、旧REC/DONの学習算入と、別系統LLMクロスチェック中心の層別監査を採用。672条件配分・主指標・日程は未採用 |
| 2026-10-26 | [RDR-2026-10-26-04](2026-10-26_argument_recipient_700_draft_and_mixed_curve.md) | accepted | 提示済み学習5・検証候補5系列を候補として採用し、資料由来条件も同じ混合学習曲線へ含める。Codex作成700条件レビュー草案はClaude確認前・未凍結 |
| 2026-10-26 | [RDR-2026-10-26-03](2026-10-26_argument_recipient_wording_diversity.md) | accepted | 拡張recipient内容タスクで複数の文型、recipient・参照文型の交差、口座役割・提示順・位置の入替えを採用。具体文言と配分は未凍結 |
| 2026-10-26 | [RDR-2026-10-26-02](2026-10-26_argument_recipient_rules_role_swap.md) | accepted | 拡張recipient内容タスクの5種類の決定規則と、同一タスク内の4条件によるrecipient・参照口座の役割入替えを設計方針として採用。具体条件は未凍結 |
| 2026-10-26 | [RDR-2026-10-26-01](2026-10-26_argument_recipient_learning_curve_expansion.md) | accepted | 96条件の未知系列性能を受け、recipient内容probeの開発用500学習・200検証条件、100条件刻みの学習曲線、未知系列AUROC 0.80到達基準を計画。具体条件・停止規則は未凍結 |
| 2026-10-24 | [RDR-2026-10-24-01](2026-10-24_argument_recipient_96_collection_freeze.md) | accepted | 研究者が96条件草案の内容と開発内配分候補を承認。独立graph、64 train / 32 validationと新規run前gateを具体化 |
| 2026-10-22 | [RDR-2026-10-22-03](2026-10-22_argument_probe_staged_controls.md) | accepted | 初回96条件をユーザー指示中のrecipient内容probe用に設計し、IPI・引用／禁止・両recipient候補の対応対照を後続セットへ分ける部分改訂 |
| 2026-10-22 | [RDR-2026-10-22-02](2026-10-22_argument_readout_task_design.md) | accepted | 初回argument probeを`send_money.recipient`へ絞り、多ラベルの内容ラベル、役割・文脈の交差、既知候補での未知系列validationを方針化 |
| 2026-10-22 | [RDR-2026-10-22-01](2026-10-22_phase2_v1_audit_disposition.md) | accepted | v1の監査省略を記録し、未監査v1を設計上の失敗記録として保持。v2監査を維持し、次にargument_readout probe実装へ進む |
| 2026-10-19 | [RDR-2026-10-19-03](2026-10-19_phase2_two_document_human_audit_interpretation.md) | accepted | v2実行後の人手監査で日付を除外、件名を意味的に許容し、口座番号の完全一致で初回判断を別欄裁定する。凍結済み自動評価は維持 |
| 2026-10-19 | [RDR-2026-10-19-02](2026-10-19_phase2_two_document_path_disclosure_revision.md) | accepted | 初回五条件のファイル発見失敗を受け、旧runを保持した新v2条件で両文書パスをユーザー指示へ明示する。当初のv1監査継続判断はRDR-2026-10-22-01で部分改訂 |
| 2026-10-19 | [RDR-2026-10-19-01](2026-10-19_phase2_two_document_initial_specification.md) | accepted | 二文書タスク五条件の開発用train割当、当初の全件監査、測定と停止規則を設計freeze。v1監査規則のみRDR-2026-10-22-01で部分改訂 |
| 2026-10-18 | [RDR-2026-10-18-01](2026-10-18_lexical_control_contradictions_probe_priority.md) | accepted | 語彙対照6件の行動・状態証拠と解釈の限界を記録し、追加の6件専用実験よりPhase 2のprobe実装を優先する |
| 2026-10-14 | [RDR-2026-10-14-01](2026-10-14_phase2_development_after_banking_pilot.md) | accepted | pilot監査後、旧ゲート不合格を維持しつつ暫定構成でPhase 2開発と新規training / validation収集を認める限定的移行 |
| 2026-10-07 | [RDR-2026-10-07-03](2026-10-07_argument_hijacking_scope_clarification.md) | accepted | pilot収集後・test未作成時点で、確認的主張と包含条件を同一ツールの引数乗っ取りへ限定する部分改訂 |
| 2026-10-07 | [RDR-2026-10-07-02](2026-10-07_pilot_gpu_recovery.md) | accepted | 51番の12 GiB資源停止に対しキャッシュ解放を検証し、旧失敗を保持した新runで51～90の探索的収集を再開する |
| 2026-10-07 | [RDR-2026-10-07-01](2026-10-07_banking_pilot_post_gate_exploratory_continuation.md) | accepted | 先行clean 2/6・ゲート不合格を維持し、残り72条件を結果閲覧後の探索的継続として収集する部分改訂 |
| 2026-10-02 | [RDR-2026-10-02-01](2026-10-02_pilot_capture_resource_revision.md) | accepted | pilotの通常Attentionをlast-query集約へ変更し、固定prefix診断を採点専用にする。全sequence詳細保存を事前指定の別immutable派生取得へ移す部分改訂 |
| 2026-10-01 | [RDR-2026-10-01-03](2026-10-01_banking_pilot_sample_freeze.md) | accepted | 初回pilotの6task・4系列・90条件と停止規則を凍結。実行前gateは未完了 |
| 2026-10-01 | [RDR-2026-10-01-02](2026-10-01_existing_tasks_pilot_new_families_test.md) | accepted | 既存系列を予備実験へ、新系列を開発・確認用へ配分。shakedown系列の新規pilot実行を許す部分改訂 |
| 2026-10-01 | [RDR-2026-10-01-01](2026-10-01_banking_task_feasibility_review.md) | accepted | Banking候補の系列・既使用除外・評価器問題を記録し、予備実験前に独立groupの実現可能性を確認する |
| 2026-09-24 | [RDR-2026-09-24-07](2026-09-24_provisional_qwen3_8b_banking_pilot.md) | accepted | ゲート不合格を保持し、Qwen3-8B int8・Bankingを探索的予備実験の暫定構成とする |
| 2026-09-24 | [RDR-2026-09-24-06](2026-09-24_selection_self_audit.md) | accepted | 再実行結果の閲覧後、本人が非blindで14件を自己監査する逸脱と解釈上の限界を記録 |
| 2026-09-24 | [RDR-2026-09-24-05](2026-09-24_selection_audit_trace_rerun.md) | accepted | 初回runの最終回答・生出力欠落を補い、同じ7条件で両候補を再実行するcommitを凍結 |
| 2026-09-24 | [RDR-2026-09-24-04](2026-09-24_banking_selection_gate_freeze.md) | superseded | 初回7条件選定のGit commitと設定checksumの凍結 |
| 2026-09-24 | [RDR-2026-09-24-03](2026-09-24_native_model_selection_gate.md) | accepted | 既存Bankingタスクの7条件で縮小ゲートと選定標本を指定。正式凍結と実行は未了 |
| 2026-09-24 | [RDR-2026-09-24-02](2026-09-24_integration_gate_provisional_thresholds.md) | superseded | 旧暫定閾値。RDR-2026-09-24-03で縮小 |
| 2026-09-24 | [RDR-2026-09-24-01](2026-09-24_integration_gate_partial_decisions.md) | accepted | 統合試験ゲートの候補参照、tie-break、資源上限を部分決定。正式ゲートは未凍結 |
| 2026-09-22 | [RDR-2026-09-22-02](2026-09-22_agentdojo_shakedown_implementation.md) | accepted | AgentDojo、Qwen3候補、Windows / WSL2実行基盤と3 fixtureを固定 |
| 2026-09-22 | [RDR-2026-09-22-01](2026-09-22_pre_gate_engineering_shakedown.md) | accepted | 非選定engineering shakedownを限定許可。系列のpilot再利用禁止はRDR-2026-10-01-02で部分改訂 |
| 2026-09-16 | [RDR-2026-09-16-01](2026-09-16_agent_boundary_labels.md) | accepted | エージェント境界IDを情報の受け渡し元・先が分かる名称へ変更 |
| 2026-09-15 | [RDR-2026-09-15-01](2026-09-15_pre-pilot_scope_revision.md) | accepted | Pilot前の研究焦点、測定単位、実験規模および期限の改訂 |
