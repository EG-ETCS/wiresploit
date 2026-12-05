"""DUT (Device Under Test): its models, the voltage rule and its index schema.

DutInput is what the user sends (validated strictly). Dut is what is stored
and returned; it is read back without re-validating, so a DUT saved under
older rules still loads, and the Session Service re-checks its voltage
before sending it to any node.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import VOLTAGE_MAX_V, VOLTAGE_MIN_V, VOLTAGE_STEP_V

NAME_MAX = 100
NOTES_MAX = 1000

# Elasticsearch index and its schema.
DUT_INDEX = "wiresploit-dut"
DUT_MAPPINGS = {
    "dynamic": "strict",   # a DUT document holds exactly these fields
    "properties": {
        "dut_id": {"type": "keyword"},
        "name": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 256}}},
        "model": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 256}}},
        "voltage_v": {"type": "float"},
        "notes": {"type": "text"},
        "created_at": {"type": "date"},
        "updated_at": {"type": "date"},
    },
}


def check_voltage(value: float) -> float:
    """Inside the protection circuit's range and in whole steps. Returns it rounded to the step."""
    if not VOLTAGE_MIN_V <= value <= VOLTAGE_MAX_V:
        raise ValueError(
            f"voltage must be between {VOLTAGE_MIN_V} and {VOLTAGE_MAX_V} V, got {value}"
        )
    steps = value / VOLTAGE_STEP_V
    if abs(steps - round(steps)) > 1e-6:
        raise ValueError(f"voltage must be in {VOLTAGE_STEP_V} V steps (e.g. 3.3), got {value}")
    return round(round(steps) * VOLTAGE_STEP_V, 6)


class DutInput(BaseModel):
    """Body of POST /duts. The Core makes the dut_id. A saved DUT is never edited."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=NAME_MAX)
    model: str | None = Field(default=None, max_length=NAME_MAX)
    # strict: a number only, never "3.3" or true
    voltage_v: float = Field(strict=True, allow_inf_nan=False)
    notes: str | None = Field(default=None, max_length=NOTES_MAX)

    @field_validator("model", "notes")
    @classmethod
    def blank_is_none(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("voltage_v")
    @classmethod
    def voltage_in_range(cls, value: float) -> float:
        return check_voltage(value)


class Dut(BaseModel):
    dut_id: str
    name: str
    model: str | None = None
    voltage_v: float
    notes: str | None = None
    created_at: datetime
    updated_at: datetime

    def node_payload(self) -> dict:
        """The DUT block of the JSON sent to every node."""
        return {
            "dut_id": self.dut_id,
            "name": self.name,
            "model": self.model,
            "voltage_v": self.voltage_v,
            "notes": self.notes,
        }
