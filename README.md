# Urgency Model & Service Slot Booking

`urgency_model.py` defines a Pydantic (v2) model, `UrgencyRecord`, for classifying vehicle alert messages, `classify.py` classifies incoming fault batches using OpenRouter, and `book.py` schedules classified faults into available service slots and generates a validation report.

## Fields

| Field | Type | Allowed values |
|---|---|---|
| `message_id` | text | any string |
| `vehicle_alert_code` | text | any string (e.g. `BRK_w003`, `NONE`) |
| `urgency_tag` | choice | `safety_urgent`, `soon`, `routine` |
| `fix_path` | choice | `stop_driving_same_day_inspection`, `inspect_within_2_weeks`, `add_to_next_visit`, `no_action` |

Any other value for `urgency_tag` or `fix_path` is rejected, and unknown extra fields are rejected too.

## Rules

1. **Safety codes.** `SAFETY_CODES` = `ABS_w002`, `BRK_w003`, `BRK_a001`, `ESP_w003`, `EPAS_w202`, `EPAS_a191`. A record with one of these codes is always `safety_urgent` (the model upgrades the tag automatically).
2. **Safety symptoms override everything.** Any brake, ABS, stability control or steering symptom is `safety_urgent`, even with code `NONE` or a calm, polite tone. The model cannot read message text, so this is enforced by the classifier through the prompt below and documented as a hidden-rule comment in the code.
3. **Fixed fix path.** A `safety_urgent` record must have `fix_path = stop_driving_same_day_inspection`; any other combination is rejected.

## Key prompt

```text
Any brake, ABS, stability control or steering symptom is safety_urgent, even with code NONE or a calm, polite tone, and this overrides everything else.
```

This is stored as `SAFETY_OVERRIDE_PROMPT` in `urgency_model.py`.

## Quick test

```python
from urgency_model import UrgencyRecord

UrgencyRecord(message_id="m1", vehicle_alert_code="NONE",
              urgency_tag="routine", fix_path="no_action")        # OK

UrgencyRecord(message_id="m2", vehicle_alert_code="EPAS_a191",
              urgency_tag="soon", fix_path="inspect_within_2_weeks")  # rejected: safety_urgent needs stop_driving_same_day_inspection
```

## Project structure

```text
fault-urgency-rules/
├── data/
│   ├── default/ # standalone CLI inputs and outputs (classify.py / book.py)
│   ├── acceptance/
│   │   ├── results/
│   │   └── Acceptance Test Messages for the Morning Queue Page.csv
│   ├── overnight/
│   │   ├── results/
│   │   └── Overnight Fault Message Batch (16 November 2026).csv
│   └── Open Service Slots, Week of 16-21 November 2026.csv
├── docs/
│   └── hidden_brakes.png
├── app.py
├── urgency_model.py
├── classify.py
├── book.py
├── .env            # your key, not committed
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

### Setup

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your OpenRouter key in .env
```

Requires Python 3.10+.

## Classifying messages with OpenRouter

`classify.py` reads the input CSV, sends each message to a free OpenRouter model with `SAFETY_OVERRIDE_PROMPT` in the instructions, validates every answer with `UrgencyRecord`, and writes `data/classified_messages.csv` (`message_id, urgency_tag, fix_path`, sorted by message text).

```bash
python classify.py
```

Options: 
- `--model <id>` (default `openrouter/free`)
- `--delay <seconds>` (default `3.0`)
- `--limit N` for a quick test
- `--input` / `--output` for other paths

### Notes

- Only `vehicle_alert_code`, `message_subject` and `message_text` are sent to the model; the hand-checked label columns are not.
- Invalid answers (bad tag, bad fix path, safety_urgent without the stop-driving path, non-JSON) are retried, then written to `classify_errors.csv`. Re-running skips finished messages and retries only the failures.
- Free models are rate limited and daily request caps may stop a full run; just run it again later to continue.
- Validation catches malformed answers, not wrong ones. A missed brake or steering symptom with code `NONE` still passes, so spot-check results against the hand-checked column.

## Booking service slots with OpenRouter

`book.py` schedules classified faults into free service slots using `openrouter/free` and generates a safety-tag validation report.

```bash
python book.py
python book.py --delay 5
python book.py --slots "data/your_slots_file.csv"
```

Options:
- `--classified <path>` (default `data/classified.csv`)
- `--messages <path>` (default `data/Overnight Fault Message Batch (16 November 2026).csv`)
- `--slots <path>` (default `data/Open Service Slots, Week of 16-21 November 2026.csv`)
- `--results <path>` (default `data/slot_results.csv`)
- `--report <path>` (default `data/validation_report.md`)
- `--delay <seconds>` (default `3.0`)

### Booking rules & behavior

- **Priority order:** Messages are processed by urgency (`safety_urgent`, then `soon`, then `routine`), preserving input order within each tier.
- **Slot matching:**
  - `safety_urgent` faults are restricted to `service_center_bay` slots on the earliest available day.
  - Soft/software issues (alert codes starting with `UI_` or subjects/messages mentioning keywords like `screen`, `app`, `software`, `update`, `reboot`, `phone key`, `login`, `camera`, `connectivity`, `bluetooth`, `navigation`, `question`, `account`, or `subscription`) are routed to `remote` or `callback` slots.
  - All other faults are routed to `service_center_bay` slots.
- **Single-attempt API & fallback:** Makes one `temperature=0` OpenRouter request per unbooked message (up to 8 candidate slots). If the request fails or returns an invalid `slot_id`, it automatically falls back to the earliest eligible slot. If no eligible slot remains, the message is recorded as `no_slot_available`.
- **Safe reruns & double-booking protection:** Writes `slot_results.csv` (`message_id, slot_id, status`) after every message and restores prior `booked` rows on startup so interrupted runs can resume without double-booking any `slot_id`.
- **Validation report:** Compares `urgency_tag` against `hand_checked_safety_fault` in the batch CSV and writes a match/miss summary table to `data/validation_report.md`.

## Morning fault queue web app (`app.py`)

`app.py` provides a Streamlit interface for managing, classifying, and booking incoming fault batches and manually pasted messages.

```bash
streamlit run app.py
```

### Folder layout & inputs

- `data/acceptance/*.csv` — acceptance test batches (slots booked here are isolated and do not consume live capacity).
- `data/overnight/*.csv` — live morning fault batches (bookings deduct available `(slot_id, slot_date)` slots across overnight runs and `data/slot_results.csv`).
- `data/*Slots*.csv` — open service slots file.
- `data/<queue>/results/<csv_name>/` — per-batch output folder storing `input.csv`, `classified_messages.csv`, `slot_results.csv`, and (when applicable) `classify_errors.csv` and `pasted_messages.csv`.

### Features & workflow

- **Queue & file selection:** Choose `acceptance` or `overnight`, a message CSV, and a slots CSV from the sidebar, then click **Process queue** to run `classify.py` and `book.py`.
- **Manual message intake:** Paste a fault message directly in the UI with automatic alert-code detection (prioritizing `SAFETY_CODES` if multiple codes appear) and service center selection. Submitting appends to `pasted_messages.csv` and immediately classifies and books the queue.
- **Validation & safety checks:** Validates all classified rows through `UrgencyRecord` (leaving invalid rows as `UNCLASSIFIED` at the top of the table for manual review) and flags any booking scheduled earlier than the message's `received_at` timestamp.