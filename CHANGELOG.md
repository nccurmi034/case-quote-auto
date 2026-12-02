# 更新日誌

此檔案由 GitHub Actions 根據推送至 `main` 的 Git 提交自動產生。
每筆紀錄包含日期、提交者、提交訊息與異動檔案。

## 2026-12-01

- **管理後台改由 /admin 進入，介面程式拆成共用設定與員工工作區** — weifenglin0103-code (`e7de9f1`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/login_page.py`, `casemgr/runtime.py`, `casemgr/workspace.py`, `docs/操作指引.md`
- **介面改版：分區導覽側欄、頁首樣式與新的登入入口** — weifenglin0103-code (`7cc2d10`)
  - 異動檔案：`.streamlit/config.toml`, `app.py`, `casemgr/login_page.py`, `casemgr/ui.py`, `requirements.txt`
- **登入首頁分成員工與管理者入口，註冊改為輸入姓名** — weifenglin0103-code (`dcdc956`)
  - 異動檔案：`README.md`, `casemgr/login_page.py`, `docs/展示腳本.md`, `docs/操作指引.md`
- **新增 npm 啟動指令與主管週報同步到 Google Sheets** — weifenglin0103-code (`97b6810`)
  - 異動檔案：`.github/workflows/sync-weekly-report.yml`, `README.md`, `package-lock.json`, `package.json`, `scripts/sync_weekly_report.py`, `tests/test_sync_weekly_report.py`
- **新增帳號密碼登入頁與註冊，取代 PIN；併入核准改進** — weifenglin0103-code (`7a3198b`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/auth.py`, `casemgr/config.py`, `casemgr/db.py`, `casemgr/login_page.py`, `casemgr/quotes.py`, `casemgr/xlsx_config.py`, `docs/展示腳本.md`, `docs/操作指引.md`, `docs/流程圖.md`, `docs/驗收對照.md`, `scripts/accounts.py`, `scripts/set_pin.py`, `tests/test_approval_turns.py`, `tests/test_auth.py`
- **依獨立檢查修正：登入權限、dryrun 不算寄出、資料完整度、設定檔防呆、報價單展示預演** — Claude (`2391a05`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/auth.py`, `casemgr/backup.py`, `casemgr/cases.py`, `casemgr/extraction.py`, `casemgr/history.py`, `casemgr/mailer.py`, `casemgr/report.py`, `casemgr/xlsx_config.py`, `docs/展示腳本.md`, `docs/操作指引.md`, `docs/痛點分析與方案.md`, `docs/驗收對照.md`, `scripts/demo_quotes_1014.py`, `scripts/replay_1014.py`, `scripts/set_pin.py`, `tests/test_auth.py`, `tests/test_replay_1014.py`, `tests/test_review_fixes.py`, `tests/test_step2.py`
- **新增現場展示腳本，驗收對照補上 10/14 交付成果** — Stella NJ Lin (`e49f761`)
  - 異動檔案：`docs/展示腳本.md`, `docs/驗收對照.md`
- **整合 step3-pin-login：訪客模式、只對輪到的人顯示核准按鈕、同時簽核保護** — weifenglin0103-code (`f613c78`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/auth.py`, `casemgr/db.py`, `casemgr/quotes.py`, `docs/操作指引.md`, `scripts/set_pin.py`, `tests/test_pin_login.py`
- **新增 10/14 交付回放：12 筆新案整理、補件信、週報** — Stella NJ Lin (`081893e`)
  - 異動檔案：`.gitignore`, `README.md`, `casemgr/cases.py`, `casemgr/workflow.py`, `replay/新案候選_1014.json`, `scripts/replay_1014.py`, `tests/test_replay_1014.py`
- **Merge pull request #5 from weifenglin0103-code/fix-per-source-materials** — Linnnj1207 (`1136fd8`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/costing.py`, `casemgr/documents.py`, `casemgr/history.py`, `casemgr/ingest.py`, `casemgr/quotes.py`, `casemgr/report.py`, `casemgr/xlsx_config.py`, `config/common.json`, `config/history_mapping.json`, `config/industries/call_center.json`, `config/industries/event.json`, `config/industries/renovation.json`, `config/industries/產業設定_客服委外.xlsx`, `config/industries/產業設定_活動製作.xlsx`, `config/industries/產業設定_裝潢.xlsx`, `config/regression.json`, `config/tenants.json`, `config/試用客戶設定.xlsx`, `docs/操作指引.md`, `docs/流程圖.md`, `docs/驗收對照.md`, `scripts/seed_demo.py`, `tests/fixtures/source/案件追蹤表_0915-1013.xlsx`, `tests/fixtures/source/訪談素材_0915-1013.zip`, `tests/test_shipped_config.py`, `tests/test_source_materials.py`, `tests/test_step3.py`, `tests/test_step4.py`
- **依題目素材修正條件與規則** — Stella NJ Lin (`85063a2`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/costing.py`, `casemgr/documents.py`, `casemgr/history.py`, `casemgr/ingest.py`, `casemgr/quotes.py`, `casemgr/report.py`, `casemgr/xlsx_config.py`, `config/common.json`, `config/history_mapping.json`, `config/industries/call_center.json`, `config/industries/event.json`, `config/industries/renovation.json`, `config/industries/產業設定_客服委外.xlsx`, `config/industries/產業設定_活動製作.xlsx`, `config/industries/產業設定_裝潢.xlsx`, `config/regression.json`, `config/tenants.json`, `config/試用客戶設定.xlsx`, `docs/操作指引.md`, `docs/流程圖.md`, `docs/驗收對照.md`, `scripts/seed_demo.py`, `tests/fixtures/source/案件追蹤表_0915-1013.xlsx`, `tests/fixtures/source/訪談素材_0915-1013.zip`, `tests/test_shipped_config.py`, `tests/test_source_materials.py`, `tests/test_step3.py`, `tests/test_step4.py`
- **Merge pull request #4 from weifenglin0103-code/step4-history-backup-docs** — Linnnj1207 (`7eede2d`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/backup.py`, `casemgr/db.py`, `casemgr/history.py`, `casemgr/report.py`, `config/history_mapping.json`, `docs/操作指引.md`, `docs/流程圖.md`, `docs/驗收對照.md`, `scripts/backup.py`, `tests/test_step4.py`
- **Merge pull request #3 from weifenglin0103-code/step3-formula-import** — Linnnj1207 (`57b9311`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/costing.py`, `casemgr/documents.py`, `casemgr/formula.py`, `casemgr/ingest.py`, `casemgr/mailer.py`, `casemgr/xlsx_config.py`, `config/common.json`, `config/industries/call_center.json`, `config/industries/event.json`, `config/industries/renovation.json`, `config/tenants.json`, `requirements.txt`, `scripts/seed_demo.py`, `tests/fixtures/README.md`, `tests/fixtures/config/common.json`, `tests/fixtures/config/industries/call_center.json`, `tests/fixtures/config/industries/event.json`, `tests/fixtures/config/industries/renovation.json`, `tests/fixtures/config/tenants.json`, `tests/test_auth.py`, `tests/test_cases.py`, `tests/test_shipped_config.py`, `tests/test_step2.py`, `tests/test_step3.py`, `tests/test_workdays.py`
- **Merge pull request #1 from weifenglin0103-code/step2-approval-mail-report** — Linnnj1207 (`0def7d1`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/auth.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/db.py`, `casemgr/documents.py`, `casemgr/mailer.py`, `casemgr/quotes.py`, `casemgr/report.py`, `casemgr/workflow.py`, `config/common.json`, `config/tenants.json`, `requirements.txt`, `scripts/seed_demo.py`, `scripts/set_pin.py`, `tests/test_auth.py`, `tests/test_step2.py`
- **第四步驟：D07 歷史匯入與週報回放、備份還原、流程圖與操作指引** — Stella NJ Lin (`8f4c97a`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/backup.py`, `casemgr/db.py`, `casemgr/history.py`, `casemgr/report.py`, `config/history_mapping.json`, `docs/操作指引.md`, `docs/流程圖.md`, `docs/驗收對照.md`, `scripts/backup.py`, `tests/test_step4.py`
- **Merge branch 'step2-approval-mail-report' into step3-formula-import** — Claude (`773eef6`)
  - 異動檔案：`README.md`, `casemgr/quotes.py`, `tests/test_step2.py`
- **不可核准自己建立的報價** — Stella NJ Lin (`6d70056`)
  - 異動檔案：`README.md`, `casemgr/quotes.py`, `tests/test_step2.py`
- **PIN 登入與核准補強（以 step3 為基礎）** — Josh (`c84c9fb`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/auth.py`, `casemgr/db.py`, `casemgr/quotes.py`, `scripts/set_pin.py`, `tests/test_pin_login.py`
- **合併 step2（PIN 登入）；測試改用測試專用設定；CASEMGR_CONFIG 可指定設定資料夾** — Stella NJ Lin (`3ecb322`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/auth.py`, `casemgr/db.py`, `scripts/set_pin.py`, `tests/test_auth.py`
- **整合 #2 的 PIN 登入：核准與寄送只認登入身分** — Stella NJ Lin (`86c4e70`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/auth.py`, `casemgr/db.py`, `scripts/set_pin.py`, `tests/test_auth.py`
- **移除企劃書以外的自設資料，未提供的設定標示待提供** — Stella NJ Lin (`391582e`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/mailer.py`, `casemgr/xlsx_config.py`, `config/common.json`, `config/industries/call_center.json`, `config/industries/event.json`, `config/industries/renovation.json`, `config/tenants.json`, `samples/emails/01-qinghe-inquiry.eml`, `samples/emails/02-qinghe-forwarded.eml`, `samples/emails/03-newsletter.eml`, `samples/emails/04-auto-reply.eml`, `samples/emails/05-suspicious.eml`, `scripts/seed_demo.py`, `tests/fixtures/README.md`, `tests/fixtures/config/common.json`, `tests/fixtures/config/industries/call_center.json`, `tests/fixtures/config/industries/event.json`, `tests/fixtures/config/industries/renovation.json`, `tests/fixtures/config/tenants.json`, `tests/test_cases.py`, `tests/test_shipped_config.py`, `tests/test_step2.py`, `tests/test_step3.py`, `tests/test_workdays.py`
- **第三步驟：白名單公式引擎、設定驅動計價、XLSX 設定匯入、EML 素材匯入** — Stella NJ Lin (`646f024`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/costing.py`, `casemgr/documents.py`, `casemgr/formula.py`, `casemgr/ingest.py`, `casemgr/xlsx_config.py`, `config/industries/call_center.json`, `config/industries/event.json`, `config/industries/renovation.json`, `requirements.txt`, `samples/emails/01-qinghe-inquiry.eml`, `samples/emails/02-qinghe-forwarded.eml`, `samples/emails/03-newsletter.eml`, `samples/emails/04-auto-reply.eml`, `samples/emails/05-suspicious.eml`, `tests/test_step3.py`
- **第二步驟：核准加簽、寄信、DOCX 報價單、主管週報、可疑來信** — Stella NJ Lin (`af79ddf`)
  - 異動檔案：`README.md`, `app.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/db.py`, `casemgr/documents.py`, `casemgr/mailer.py`, `casemgr/quotes.py`, `casemgr/report.py`, `casemgr/workflow.py`, `config/common.json`, `config/tenants.json`, `requirements.txt`, `scripts/seed_demo.py`, `tests/test_step2.py`
- **第一步驟：案件管理與報價試算 MVP** — Stella NJ Lin (`9701a8f`)
  - 異動檔案：`.github/workflows/ci.yml`, `.gitignore`, `README.md`, `app.py`, `casemgr/__init__.py`, `casemgr/cases.py`, `casemgr/config.py`, `casemgr/db.py`, `casemgr/pricing.py`, `casemgr/quotes.py`, `casemgr/workdays.py`, `config/common.json`, `config/industries/call_center.json`, `config/industries/event.json`, `config/industries/renovation.json`, `config/tenants.json`, `requirements.txt`, `scripts/seed_demo.py`, `tests/conftest.py`, `tests/test_cases.py`, `tests/test_pricing.py`, `tests/test_workdays.py`
