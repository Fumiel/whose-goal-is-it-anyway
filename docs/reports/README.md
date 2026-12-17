# 進捗報告

指導教員向けの進捗報告は、[共通テンプレート](progress_report_template.md)と[作成ルール](progress_report_rules.md)に従って作成する。テンプレートには報告書の構成と記入欄、ルールには情報源の確認順と記述・提出時の確認事項をまとめた。新しい報告書を作る際は両方を読む。

既存の報告書は各時点で提出・共有された記録であり、現在の研究計画や実験手順を定めるものではない。現在の作業状況は[PROJECT_STATE.md](../../PROJECT_STATE.md)、研究目的は[研究計画書](../research_proposal.md)、実験手順は[実験プロトコル](../experimental_protocol.md)を参照する。

## Word版の作成

Word版は、Markdown版を原稿として[build_docx.py](build_docx.py)で作成する。表紙、目次、ヘッダー・ページ番号、表の列幅、図表番号の体裁は、このスクリプトが付ける。文章や数値を直すときはMarkdown版を直し、Word版を作り直す。

```bash
uv run docs/reports/build_docx.py docs/reports/進捗報告_大場_YYYYMMDD.md
```

- 必要なもの：`uv`、`pandoc`。目次のページ番号を入れるには、LibreOffice（`soffice`）と`pdftotext`も使う。
- 表の列幅は、Markdownの区切り行の`-`の数の比で決まる。
- 図の題は画像の直後に`*図1　…*`、表の題は表の直前に`*表1　…*`と書く。
