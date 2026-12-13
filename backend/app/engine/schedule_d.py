"""Stage 3E: Schedule-D approved deviation mapping and statutory exemption checker."""

from typing import Optional
from app.models.core import ScheduleDeviation
from app.engine.rules_loader import evaluate_operator


def find_applicable_deviation(
    deviations: list[ScheduleDeviation],
    *,
    track: str,
    chainage_m: Optional[float],
    parameter: str,
) -> Optional[ScheduleDeviation]:
    """Return a valid approved Schedule-D deviation covering the entity track, chainage, and parameter."""
    if chainage_m is None:
        return None
    for dev in deviations:
        if not dev.is_valid:
            continue
        if dev.track != track:
            continue
        if dev.parameter.lower() != parameter.lower():
            continue
        if dev.start_chainage_m <= chainage_m <= dev.end_chainage_m:
            return dev
    return None


def check_with_schedule_d(
    deviations: list[ScheduleDeviation],
    *,
    track: str,
    chainage_m: Optional[float],
    parameter: str,
    actual_value: float,
    operator: str,
    base_threshold: float,
) -> dict:
    """Check compliance considering Schedule-D approved relaxations first.

    Returns dict:
      - compliant_base: bool
      - deviation: Optional[ScheduleDeviation]
      - compliant_with_deviation: bool
      - suppressed: bool
    """
    compliant_base = evaluate_operator(actual_value, operator, base_threshold)
    if compliant_base:
        return {
            "compliant_base": True,
            "deviation": None,
            "compliant_with_deviation": True,
            "suppressed": False,
        }

    dev = find_applicable_deviation(
        deviations,
        track=track,
        chainage_m=chainage_m,
        parameter=parameter,
    )
    if dev is None:
        return {
            "compliant_base": False,
            "deviation": None,
            "compliant_with_deviation": False,
            "suppressed": False,
        }

    compliant_dev = evaluate_operator(actual_value, operator, float(dev.approved_value))
    return {
        "compliant_base": False,
        "deviation": dev,
        "compliant_with_deviation": compliant_dev,
        "suppressed": compliant_dev,
    }
