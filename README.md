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

Requires `pip install pydantic` (v2).
