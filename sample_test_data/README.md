# Sample Test Data — Complain Solver

Synthetic, non-PII test inputs ready to copy-paste into the **Citizen Portal** or use in automated demo tests.

## Files Included
- [`sample_complaints.json`](sample_complaints.json) — 12 structured test complaints covering all 7 HackFusion 4.0 extensions, EN/HI/MR multilingual intake, sensitive human-only gating, missing location, and admin Hold/Reject.
- [`sample_complaints.csv`](sample_complaints.csv) — Same dataset in CSV format for spreadsheets or batch scripts.

## Demo Accounts *(local password: `123456`)*
| Role | Mobile | Department |
|---|---|---|
| Citizen | `9000000001` | — |
| Admin (Supervisor) | `9000000003` | All Departments |
| Officer — Public Works | `9000000002` | `D001` |
| Officer — Water Supply | `9000000007` | `D002` |
| Officer — Sanitation | `9000000005` | `D003` |
| Officer — Electricity | `9000000008` | `D005` |
| Officer — Women Support | `9000000006` | `D017` |
| Field Workers (15 total) | `8100000101–103`, `201–203`, `301–303`, `501–503`, `1701–703` | `D001`, `D002`, `D003`, `D005`, `D017` |

## Photo Verification Tip (Ext 04)
- **Suspicious test**: Upload the **exact same image** for both Before and After → returns red **Suspicious** (exact reused photo).
- **Uncertain test**: Upload **2 different photos** without GPS metadata → returns amber **Uncertain** (requests more evidence; does not accuse cheating).
