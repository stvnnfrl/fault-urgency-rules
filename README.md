# Urgency Model

`urgency_model.py` defines a Pydantic (v2) model, `UrgencyRecord`, for classifying vehicle alert messages.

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

## Classifying messages with OpenRouter

`classify.py` reads the input CSV, sends each message to a free OpenRouter model with `SAFETY_OVERRIDE_PROMPT` in the instructions, validates every answer with `UrgencyRecord`, and writes `data/classified_messages.csv` (`message_id, urgency_tag, fix_path`, sorted by message text).

```text
fault-urgency-rules/
├── data/
│   ├── tesla_fault_messages_overnight_2026-11-16.csv
│   ├── classified_messages.csv
│   └── classify_errors.csv   # only if some messages fail
├── urgency_model.py
├── classify.py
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
python classify.py
```

Options: `--model <id>` (default `openrouter/free`), `--delay <seconds>`, `--limit N` for a quick test, `--input` / `--output` for other paths.

### Notes

- Only `vehicle_alert_code`, `message_subject` and `message_text` are sent to the model; the hand-checked label columns are not.
- Invalid answers (bad tag, bad fix path, safety_urgent without the stop-driving path, non-JSON) are retried, then written to `classify_errors.csv`. Re-running skips finished messages and retries only the failures.
- Free models are rate limited and daily request caps may stop a full run; just run it again later to continue.
- Validation catches malformed answers, not wrong ones. A missed brake or steering symptom with code `NONE` still passes, so spot-check results against the hand-checked column.

Requires Python 3.10+.