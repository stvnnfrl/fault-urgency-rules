"""Urgency classification record for vehicle alert messages (Pydantic v2)."""

from enum import Enum
from pydantic import BaseModel, ConfigDict, model_validator


class UrgencyTag(str, Enum):
    SAFETY_URGENT = "safety_urgent"
    SOON = "soon"
    ROUTINE = "routine"


class FixPath(str, Enum):
    STOP_DRIVING_SAME_DAY_INSPECTION = "stop_driving_same_day_inspection"
    INSPECT_WITHIN_2_WEEKS = "inspect_within_2_weeks"
    ADD_TO_NEXT_VISIT = "add_to_next_visit"
    NO_ACTION = "no_action"


# any message carrying one of these alert codes is safety_urgent.
SAFETY_CODES = [
    "ABS_w002",
    "BRK_w003",
    "BRK_a001",
    "ESP_w003",
    "EPAS_w202",
    "EPAS_a191",
]

# HIDDEN SAFETY RULE (do not expose to end users):
# Any brake, ABS, stability control or steering symptom is safety_urgent,
# even when the alert code is "NONE" or the tone of the message is calm or
# polite. This rule overrides every other rule, tag, or classifier output.
# The code-based check below only covers known codes; symptom-based detection
# must be done by the classifier using SAFETY_OVERRIDE_PROMPT.

SAFETY_OVERRIDE_PROMPT = (
    "Any brake, ABS, stability control or steering symptom is safety_urgent, "
    "even with code NONE or a calm, polite tone, and this overrides everything else."
)


class UrgencyRecord(BaseModel):
    # enums reject any value outside the allowed choices; extra fields are rejected too.
    model_config = ConfigDict(extra="forbid")

    message_id: str
    vehicle_alert_code: str
    urgency_tag: UrgencyTag
    fix_path: FixPath
    reason: str = ""  # one line from the classifier; empty for older results

    @model_validator(mode="after")
    def enforce_safety_rules(self) -> "UrgencyRecord":
        # rule 1: a safety code always means safety_urgent (overrides the given tag).
        if self.vehicle_alert_code.strip() in SAFETY_CODES:
            self.urgency_tag = UrgencyTag.SAFETY_URGENT

        # rule 2: safety_urgent always requires the stop-driving fix path.
        if (
            self.urgency_tag is UrgencyTag.SAFETY_URGENT
            and self.fix_path is not FixPath.STOP_DRIVING_SAME_DAY_INSPECTION
        ):
            raise ValueError(
                "safety_urgent records must have fix_path "
                "'stop_driving_same_day_inspection'"
            )
        return self


if __name__ == "__main__":
    ok = UrgencyRecord(
        message_id="m1",
        vehicle_alert_code="BRK_w003",
        urgency_tag="soon",  # escalated automatically because of the safety code
        fix_path="stop_driving_same_day_inspection",
    )
    print(ok)
