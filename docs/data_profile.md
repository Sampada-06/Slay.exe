# Raw Dataset Profile (`data/raw/`)

Profiled directly from the unmodified CSV files in `data/raw/`.

---

## 1. `grievance_category_master.csv`
- **Row count**: 30
- **Column count**: 12
- **Nulls**: 0 across all columns

| Column | Nulls | Unique | Notes / Distinct Values |
| --- | ---: | ---: | --- |
| `category_id` | 0 | 30 | `C001` – `C030` |
| `category` | 0 | 19 | High-level domain (e.g., `Roads and Infrastructure`, `Education`, `Agriculture`) |
| `subcategory` | 0 | 30 | Specific issue type |
| `responsible_department_id` | 0 | 19 | Foreign key to `department_directory.department_id` (all 19 valid) |
| `responsible_department` | 0 | 19 | Department display name |
| `default_assignee` | 0 | 19 | Placeholder demo duty officer string |
| `sla_days` | 0 | 8 | Integer string: `1, 2, 3, 4, 5, 7, 10, 15` |
| `sensitive` | 0 | 2 | `False` (25), `True` (5) |
| `identity_hiding` | 0 | 2 | `False` (25), `True` (5) |
| `default_priority` | 0 | 4 | `CRITICAL` (5), `HIGH` (8), `MEDIUM` (14), `LOW` (3) |
| `auto_resolution_allowed` | 0 | 2 | `True` (25), `False` (5) |
| `policy_note` | 0 | 2 | Standard routing note (25) vs. `Mandatory human review; never auto-close.` (5) |

**Flag cross-tab**:
- `(sensitive=False, identity_hiding=False, auto_resolution_allowed=True)`: 25 categories
- `(sensitive=True, identity_hiding=True, auto_resolution_allowed=False)`: 5 categories

---

## 2. `department_directory.csv`
- **Row count**: 20
- **Column count**: 10
- **Nulls**: 0 across all columns

| Column | Nulls | Unique | Notes / Distinct Values |
| --- | ---: | ---: | --- |
| `department_id` | 0 | 20 | `D001` – `D020` (`D009` has no category in `grievance_category_master.csv`) |
| `department_name` | 0 | 20 | Unique department name |
| `service_scope` | 0 | 20 | Scope description |
| `jurisdiction_type` | 0 | 1 | `District-wide` (20) |
| `jurisdiction_mapping` | 0 | 1 | `All 16 sample talukas: Nanded; Ardhapur; Mudkhed; Bhokar; Biloli; Degloor; Kandhar; Loha; Naigaon; Hadgaon; Kinwat; Mahur; Dharmabad; Umri; Himayatnagar; Mukhed` |
| `contact_email_demo` | 0 | 20 | Synthetic non-operational placeholder email |
| `contact_channel` | 0 | 1 | `Mock email + mock webhook` (20) |
| `mock_webhook_id` | 0 | 20 | Synthetic placeholder webhook ID |
| `is_real_contact` | 0 | 1 | `False` (20) — **never contact** |
| `notes` | 0 | 1 | `Synthetic demo routing entry; not an official government contact or directory.` |

---

## 3. `mock_grievance_history.csv`
- **Row count**: 800
- **Column count**: 20
- **Date format**: ISO `YYYY-MM-DD` (100% compliant across all non-null dates)
  - `submission_date`: `2024-01-06` to `2026-10-30` (0 nulls)
  - `resolution_date`: `2024-01-16` to `2026-11-09` (304 nulls — exact match for unresolved rows)

| Column | Nulls | Unique | Notes / Distinct Values |
| --- | ---: | ---: | --- |
| `grievance_id` | 0 | 800 | `GRV-00001` – `GRV-00800` |
| `complaint_text` | 0 | 690 | Synthetic English complaint text |
| `category_id` | 0 | 30 | `C001` – `C030` |
| `category` | 0 | 19 | Matches category master |
| `subcategory` | 0 | 30 | Matches category master |
| `department_id` | 0 | 19 | Matches department directory |
| `broad_location_taluka` | 0 | 16 | All 16 talukas (listed below) |
| `broad_location_locality` | 0 | 51 | Localities / towns within talukas |
| `submission_date` | 0 | 559 | `YYYY-MM-DD` |
| `resolution_date` | 304 | 402 | `YYYY-MM-DD` or empty |
| `status` | 0 | 4 | `Closed` (294), `In Progress` (220), `Resolved` (202), `Submitted` (84) |
| `resolution_text` | 304 | 38 | Resolution note or empty (matches `resolution_date` nulls) |
| `citizen_feedback` | 0 | 5 | `Not yet provided` (304), `Partially satisfied` (146), `No feedback received` (125), `Not satisfied` (124), `Satisfied` (101) |
| `priority` | 0 | 4 | `MEDIUM` (379), `HIGH` (199), `CRITICAL` (132), `LOW` (90) |
| `sla_days` | 0 | 8 | `1, 2, 3, 4, 5, 7, 10, 15` |
| `sensitive` | 0 | 2 | `False` (673), `True` (127) |
| `identity_hiding` | 0 | 2 | `False` (673), `True` (127) |
| `resolution_actor` | 0 | 3 | `HUMAN_OFFICER` (403), `NOT_RESOLVED` (304), `AI_SYSTEM_DEMO` (93) |
| `ai_auto_closed` | 0 | 2 | `False` (707), `True` (93) |
| `data_origin` | 0 | 1 | `SYNTHETIC_DEMO` (800) |

### Taluka List (16)
`Ardhapur`, `Bhokar`, `Biloli`, `Degloor`, `Dharmabad`, `Hadgaon`, `Himayatnagar`, `Kandhar`, `Kinwat`, `Loha`, `Mahur`, `Mudkhed`, `Mukhed`, `Naigaon`, `Nanded`, `Umri`
