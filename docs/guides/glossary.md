# TaskBot glossary

- **What this is.** The plain meaning of every shop, owner and TaskBot term a reader meets in the code, the reports and the database. Each entry links to where today’s code uses it.
- **Who it is for.** A developer or agent who is new to TaskBot. The [where to look guide](where-to-look.md) uses these terms.
- **Shop texts stay in Indonesian.** The shop shows Indonesian text, and the code matches that text exactly. The English meaning is for reading only. Structure Q2 decided that module names become English later, with the Indonesian page title kept in the docstring and in this glossary ([owner answer](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)).
- **Where it will live.** Here, in `docs/guides/`, until Phase R2 creates `src/shared/`. Its README will then link to this file ([phase table](../plans/2026-11-25-plan-project-structure.md#phases-proof-and-rollback)).
- **Status.** Written in Phase R0 on 2026-11-26 at revision `6a7a97b`. Line links point at that revision. [Activity doc](../activities/2026-11-26-structure-r0-glossary-and-code-map.md)

## Shop and business terms

| Term | Plain meaning | Where today’s code uses it |
| --- | --- | --- |
| Customer number (*nomor kustomer*) | The 16-digit number that identifies a customer in the shop and in TaskBot. Write “customer number” in English and “nomor kustomer” in Indonesian text, as the target application does (Modernization Q8). Machine names in code, configuration and the database keep an older abbreviation until a separate migration. | [Number pattern](../../src/shared/nik_parser.py#L14) · [Normaliser](../../src/shared/nik_parser.py#L45) |
| Operator | One shop account (`EMAIL_n`, `PIN_n`) that sells to its own customer number list. Its stable ID, such as `operator_01`, names its report folder and its database table. | [`EMAIL_{suffix}`](../../src/shared/settings.py#L125) · [Customer number list key](../../src/shared/settings.py#L127) |
| Pangkalan | The base: the LPG outlet that the operator account belongs to. | [`_CANNOT_TRANSACT_AT_BASE_TITLE`](../../src/web_automation/pages/dashboard_texts.py#L38) |
| LPG 3 kg, tabung | The subsidised 3 kg gas cylinder that is sold. *Tabung* means cylinder. The dashboard stock reads “Tabung”. | [`Tabung`](../../src/web_automation/pages/dashboard_page.py#L87) · [`_MAX_KUOTA_ALERT_PATTERN`](../../src/web_automation/pages/sales_page.py#L26) |
| Kuota | Quota: how many confirmed sales this customer had this month. The shop decides the monthly limit and reports it with the maximum-quota warning (Database Q18). | [`next_kuota`](../../src/database/operator_quota_store/_operator_sql.py#L96) |
| Max kuota | The maximum-quota case: the shop refuses a sale because the customer reached this month’s limit. TaskBot records `skipped_max_kuota`. | [`skipped_max_kuota`](../../src/database/operator_quota_store/report_payload_records.py#L60) · [`check_max_kuota`](../../src/business_workflow/customer_transaction/transaction_blocker_checks.py#L99) |
| Three-month rule, anomaly | A customer at the maximum quota in three consecutive complete WIB months without a confirmed sale. The database queue leaves them out until the owner returns them (Database Q16, DEC-097). It needs migration 010. | [`customer_anomalies.py`](../../src/database/customer_anomalies.py) · [Guide](three-month-rule.md) |
| Rumah Tangga, Usaha Mikro | Customer types: household and micro business. TaskBot prefers Rumah Tangga, then Usaha Mikro, then the first usable option. | [`Rumah Tangga`](../../src/web_automation/pages/dashboard_customer_type.py#L110) |
| NIB | *Nomor Induk Berusaha*, the business registration number. A Usaha Mikro customer may see a “complete your NIB” reminder, which TaskBot continues past once. | [`_NIB_REMINDER_TITLE`](../../src/web_automation/pages/dashboard_texts.py#L22) |
| Kota/kabupaten, Tgl, Bln, Thn | City or regency, and the day, month and year fields of the customer-update form. TaskBot fills them from the customer number. The month is written as an Indonesian month name. | [`kota_kabupaten`](../../src/shared/nik_parser.py#L39) · [`indonesian_month_name`](../../src/shared/customer_workflow.py#L86) |
| Lowokwaru | The owner’s home district. A customer belongs to it when the customer number starts with the district’s six-digit region prefix, wherever the customer lives. It is the default customer source, and “outside Lowokwaru” is the second option (Database Q2). Not in the Python code today. | [Database plan rule](../plans/2026-11-25-plan-database-customer-selection.md#rules-agreed-with-the-owner) · [Owner answer](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-plan-questions) |
| WIB | *Waktu Indonesia Barat*, the Asia/Jakarta time zone (UTC+7). The owner chose it as the clock that decides “today” and “this month” (Database Q9). Today’s code writes the operator machine’s local time without a time zone. | [Owner answer](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-plan-questions) |
| Rekap Penjualan | The shop’s sales recap. The owner uses it to verify uncertain sales (Modernization Q10). With the shadow check enabled, TaskBot automatically reads the report, summary and detail over GET in the operator’s logged-in session during the run (DEC-056). | [Owner answer](../plans/2026-11-26-plan-owner-questions-and-answers.md#modernization-plan-questions) · [Shadow check](../activities/2026-12-05-rekap-shadow.md) |

## Database columns

Each operator has one table, `OPERATOR_1`, `OPERATOR_2` and so on. All of them have the same columns, in this order. [`COLUMN_NAMES`](../../src/database/operator_quota_store/_operator_sql.py#L12)

| Column | Plain meaning | Where it is set |
| --- | --- | --- |
| `OPERATOR` | The operator’s display name. | [`from_report_payload`](../../src/database/operator_quota_store/report_payload_records.py#L111) |
| `NIK` | The customer number, stored as an integer. | [Integer parser](../../src/database/operator_quota_store/report_payload_records.py#L254) |
| `NAMA_KONSUMER` | Customer name (*konsumer* means consumer). | [`nama_konsumer`](../../src/database/operator_quota_store/report_payload_records.py#L101) |
| `JENIS_PENGGUNA` | Customer type (*jenis pengguna* means user type), for example Rumah Tangga. | [`jenis_pengguna`](../../src/database/operator_quota_store/report_payload_records.py#L108) |
| `KUOTA` | Confirmed sales this month. A confirmed sale adds 1, anything else adds 0. | [`kuota_delta=1 if is_successful else 0`](../../src/database/operator_quota_store/report_payload_records.py#L132) |
| `MAX_KUOTA` | The highest `KUOTA` this customer ever reached, kept across months (Database Q18). | [`next_max_kuota`](../../src/database/operator_quota_store/_operator_sql.py#L111) |
| `STATUS_CODE`, `STATUS_CODE_DESCRIPTION` | An HTTP-style code and text for the last result, for example `200` “Transaction successful” or `409` “Max kuota reached”. A technical error leaves the whole row as it was, unless the customer had no row yet (API Q18). | [`_STATUS_MAPPINGS`](../../src/database/operator_quota_store/report_payload_records.py#L56) |
| `PROBLEM`, `CONFLICT` | The reason for a result that is not a sale, and a flag that is true when there is one. | [`_build_problem`](../../src/database/operator_quota_store/report_payload_records.py#L230) |
| `LAST_TRANSACTION_TIME`, `PREVIOUS_TRANSACTION_TIME` | The last two confirmed-sale times. | [`last_transaction_time`](../../src/database/operator_quota_store/operator_store.py#L455) |
| `UPDATED_TIME`, `CREATED_TIME` | When the row last changed and when it was first written. | [`updated_time`](../../src/database/operator_quota_store/_operator_sql.py#L93) |

## Shop page texts

The exact Indonesian text the code looks for, with its meaning. Rows marked *summary* paraphrase a text that names the customer number by an older abbreviation; the link shows the exact text. Matching ignores case where the code uses a pattern.

| Shop text | English meaning | What TaskBot does | Where |
| --- | --- | --- | --- |
| Catat Penjualan | Record a sale | Dashboard tile that opens the sale page. | [`Catat Penjualan`](../../src/web_automation/pages/dashboard_page.py#L90) |
| LANJUTKAN PENJUALAN | Continue the sale | Button after the customer number and customer type. | [`LANJUTKAN`](../../src/web_automation/dialogs/customer_type_modal.py#L323) |
| Pernyataan Persetujuan | Statement of consent | Optional consent page. TaskBot clicks SELANJUTNYA (“next”) once. | [`Pernyataan`](../../src/web_automation/pages/consent_page.py#L16) · [`SELANJUTNYA`](../../src/web_automation/pages/consent_page.py#L33) |
| Segera Lengkapi NIB | Complete your NIB soon | NIB reminder. TaskBot clicks “Nanti saja, lanjut penjualan” (“later, continue the sale”) once. | [`_NIB_CONTINUE_LATER_BUTTON`](../../src/web_automation/pages/dashboard_texts.py#L26) |
| Data Pelanggan belum lengkap | Customer data is incomplete | Starts the one allowed customer update. The button is “Update Data Pelanggan”. | [`Data`](../../src/web_automation/dialogs/update_required_modal.py#L21) · [`Update`](../../src/web_automation/dialogs/update_required_modal.py#L22) |
| YA, Perbarui DATA PELANGGAN | Yes, update the customer data | Confirms the update form. | [`YA, Perbarui DATA PELANGGAN`](../../src/web_automation/dialogs/update_confirmation_modal.py#L27) |
| Data Pelanggan berhasil … | Customer data updated | Update success. TaskBot returns home and restarts the same customer once. | [`berhasil`](../../src/web_automation/dialogs/update_success_modal.py#L21) |
| Informasi Pelanggan | Customer information | Section on the sale page where TaskBot reads the name and type. | [`Informasi`](../../src/web_automation/pages/sales_page.py#L46) |
| CEK PESANAN | Check the order | Sale page button before the sale is submitted. | [`CEK PESANAN`](../../src/web_automation/pages/sales_page.py#L64) |
| Ganti Pelanggan | Change customer | Leaves the sale page after a maximum-quota warning. | [`Ganti Pelanggan`](../../src/web_automation/pages/sales_page.py#L79) |
| PROSES PENJUALAN | Process the sale | Submits the sale. | [`PROSES PENJUALAN`](../../src/web_automation/pages/sales_check_page.py#L37) |
| Cocokan Gambar untuk Proses Keamanan Penjualan | Match the picture for sales security | The puzzle. Shown again when a solve failed. | [`_FAILED_PUZZLE_MODAL_TITLE`](../../src/web_automation/pages/dashboard_texts.py#L41) |
| KEMBALI KE HALAMAN UTAMA | Back to the main page | After a sale, this button is TaskBot’s only evidence that the sale went through. | [`KEMBALI KE HALAMAN UTAMA`](../../src/web_automation/pages/sales_check_page.py#L93) |
| Tidak dapat transaksi karena telah melebihi batas kewajaran pembelian LPG 3 kg bulan ini | No sale: this month’s reasonable LPG 3 kg purchase limit is exceeded | Maximum quota. Recorded as `skipped_max_kuota`. | [`_MAX_KUOTA_ALERT_PATTERN`](../../src/web_automation/pages/sales_page.py#L26) |
| Stok Tabung Kosong | Cylinder stock is empty | Out of stock. Recorded as `skipped_out_of_stock` and stops this operator for the day. | [`Stok Tabung Kosong`](../../src/web_automation/pages/sales_check_page.py#L53) |
| Under-17 notice (*summary*) | The person is not yet 17 | Skip. | [Exact text](../../src/web_automation/pages/dashboard_texts.py#L34) |
| Pelanggan Tidak Terdaftar | Customer not registered | Skip. | [`Pelanggan Tidak Terdaftar`](../../src/web_automation/pages/dashboard_page.py#L198) |
| Invalid registered customer number (*summary*) | The registered customer number is invalid | Skip. | [Exact text](../../src/web_automation/pages/dashboard_texts.py#L37) |
| Tidak Dapat Melakukan Transaksi | Cannot make a transaction | Skip, then recover the session. | [`_CANNOT_TRANSACT_MODAL_TITLE`](../../src/web_automation/pages/dashboard_texts.py#L35) |
| Customer number blocked for suspected fraud (*summary*) | Customer number blocked for suspected fraud | Skip, then recover the session. | [Exact text](../../src/web_automation/pages/dashboard_texts.py#L36) |
| Pelanggan Tidak Dapat Transaksi di Pangkalan Ini | The customer cannot buy at this base | Skip. | [`_CANNOT_TRANSACT_AT_BASE_TITLE`](../../src/web_automation/pages/dashboard_texts.py#L38) |
| Tidak Dapat Melanjutkan Transaksi | Cannot continue the transaction | Unusual purchase at another base. Skip. | [`_UNUSUAL_TRANSACTION_MODAL_TITLE`](../../src/web_automation/pages/dashboard_texts.py#L39) |
| Tidak Dapat Melanjutkan Pendaftaran Pelanggan | Cannot continue the customer registration | Too many registration requests today. TaskBot clicks Tutup (“close”) once and records `skipped_registration_request_limited`. | [`_REGISTRATION_REQUEST_LIMITED_MODAL_TITLE_TEXT`](../../src/web_automation/pages/dashboard_texts.py#L42) |

## Indonesian words in today’s code names

Today many classes and methods carry Indonesian words. Structure Q2 renames modules to English in the move phases. Until then, this list decodes them.

| Word | Meaning | Example in the code |
| --- | --- | --- |
| *penjualan* | sale | [`Penjualan`](../../src/web_automation/pages/sales_page.py#L61) is the sale page. |
| *cek* | check | [`CekPenjualan`](../../src/web_automation/pages/sales_check_page.py#L33) is the sale check page. |
| *catat* | record | [`catat_penjualan`](../../src/web_automation/pages/dashboard_customer_entry.py#L54) opens the sale page for one customer. |
| *pesanan* | order | [`cek_pesanan`](../../src/web_automation/pages/sales_page.py#L99) clicks CEK PESANAN. |
| *proses* | process | [`proses_penjualan`](../../src/web_automation/pages/sales_check_page.py#L100) submits the sale. |
| *kembali* | back | [`kembali_ke_dashboard`](../../src/web_automation/pages/sales_check_page.py#L108) returns to the dashboard. |
| *ganti* | change | [`ganti_pelanggan`](../../src/web_automation/pages/sales_page.py#L221) leaves the current customer. |
| *pelanggan* | customer | [`select_jenis_pelanggan`](../../src/web_automation/pages/dashboard_customer_type.py#L73) selects the customer type. |
| *jenis* | type | `jenis_pelanggan` (customer type), `jenis_pengguna` (user type), `jenis_kelamin` (sex). |
| *nama*, *pengguna*, *konsumer* | name, user, consumer | [`nama_pengguna`](../../src/reporting/report_files/models.py#L46) is the customer name in a report row. |
| *perbarui data* | update data | [`detect_perbarui_data_pelanggan_if_needed`](../../src/web_automation/pages/dashboard_customer_data_prompts.py#L71) detects the update request. |
| *tidak terdaftar* | not registered | [`read_pelanggan_tidak_terdaftar_reason_if_present`](../../src/web_automation/pages/dashboard_precheck_dialogs.py#L196) |
| *provinsi*, *kecamatan* | province, district | [The parse result](../../src/shared/nik_parser.py#L36) holds the fields decoded from a customer number. |

## TaskBot terms

| Term | Plain meaning | Where |
| --- | --- | --- |
| Run, `run_id`, run folder | One start of `main.py`. All operators of that start share one `run_id` and write under `reports/<yyyy>/<mm>/<dd>/<run_id>/`. | [`RunContext`](../../src/shared/run_context.py#L61) · [`build_timestamped_run_dir`](../../src/shared/path_utils.py#L20) |
| Precheck | What TaskBot checks after it enters a customer number and before the sale: customer type, consent, NIB reminder, update and blockers. | [`handle_pre_checks`](../../src/business_workflow/customer_transaction/transaction_prechecks.py#L152) |
| Customer state | What the page shows right now, for example `CONSENT` or `TRANSACTION_READY`. | [`CustomerState`](../../src/shared/customer_workflow.py#L23) |
| Precheck action | The decision a precheck returns: `CONTINUE`, `SKIP`, `SKIP_REQUIRES_RECOVERY` or `RESTART_AFTER_UPDATE`. | [`PrecheckAction`](../../src/shared/customer_workflow.py#L16) |
| Terminal row | The one final result line for one customer in one run: `completed`, `skipped_*`, `failed_puzzle_solve` or `error`. Workflow and retry events are not terminal rows. | [`_record_row`](../../src/reporting/transaction_report_coordinator.py#L710) |
| Confirmed sale | A sale with positive evidence on the page. Only a confirmed sale becomes `completed` and adds 1 to `KUOTA`. | [`success_confirmed`](../../src/shared/transaction_outcome.py#L24) |
| Rekap reconciliation | The end-of-run check against Rekap Penjualan. The shadow phase compares the evidence. Automatic settlement of uncertain sales and continuation after an unconfirmed sale are later phases. | [Reconciliation plan](../plans/2026-12-05-plan-rekap-reconciliation.md) |
| Shadow check | A read-only Rekap comparison, enabled by `TASKBOT_REKAP_SHADOW=1`. It records whether sale evidence is visible and how long it took to appear. Sales, quota, customer status, recovery and the run outcome retain their original values. | [Shadow check](../activities/2026-12-05-rekap-shadow.md) |
| Held for review | A sale whose return-home button showed off the shop's receipt route on the first puzzle attempt (DEC-073). It is recorded as an unconfirmed sale with the reason `completed_off_receipt_route`, and its quota event stays open until it is settled. | [Review flag note](../activities/2026-12-09-sale-check-review-flag.md) |
| Unverified | The planned continuation status for a customer whose sale remains unconfirmed (DEC-060). TaskBot never retries that customer, checks Rekap at the end of the run and stops after two Unverified customers in a row. Continuation can be enabled once automatic settlement is live and verified in a supervised pilot. | [Operator API Q21](../plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-q21--evidence-for-no-sale-and-continuation) |
| Skip | A business refusal by the shop. It never enters the puzzle or the general retry. | [`_record_skip_and_cooldown`](../../src/business_workflow/customer_transaction/transaction_blocker_checks.py#L198) |
| Skip pressure | The skip rate limiter. `main.py` sets it to 8 skips in 48 seconds, after which TaskBot waits before the next customer. The class defaults (5 in 60) are not used by the app. | [`SkipRateLimiter`](../../src/business_workflow/pacing/rate_limiter.py#L160) · [`max_skips=8`](../../main.py#L50) |
| Quota journal, delivery receipt | A local file that keeps a confirmed sale until the database has it, and a database record that a delivery was applied once. Used by the recovery command. | [`QuotaJournal`](../../src/database/quota_delivery/quota_journal.py#L37) · [`ensure_delivery_receipts`](../../src/database/operator_quota_store/operator_table_setup.py#L170) |
| Masking (`MASK`) | Hides the middle digits of a customer number in logs, reports and file names. On by default. | [Display mask](../../src/shared/privacy.py#L46) |
| Golden master | The recorded output of a dummy-shop run (reports and database rows), compared byte for byte after a change. It is the proof that behavior did not change. | [Phase 1 acceptance procedure](../plans/2026-11-23-plan-modernization.md#phase-1-acceptance-procedure) |
| Dummy shop | The local fake shop that tests and the golden master run against. Never the real site. | [Phase 1 notes](../activities/2026-11-23-phase-1-behavior-baseline.md#9-whole-app-test-in-the-local-dummy-shop) |
