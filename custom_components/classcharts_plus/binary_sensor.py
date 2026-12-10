"""School day binary sensors, from the Class Charts timetable.

On when the timetable has lessons that day. Unknown when Class Charts
returned no timetable for that day (rather than off), so a failed download
is never mistaken for a day off.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN


class CCSchoolDaySensor(CoordinatorEntity, BinarySensorEntity):
    """Is there school on a day relative to today (0 = today, 1 = tomorrow)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, offset_days: int, name: str, key: str) -> None:
        super().__init__(coordinator)
        self._offset = offset_days
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_school_day_{key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": f"Class Charts ({student_label})",
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Roll over to the next day at midnight, even without a refresh.
        self.async_on_remove(
            async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=5)
        )

    @callback
    def _midnight(self, _now) -> None:
        self.async_write_ha_state()

    def _day(self):
        return (dt_util.now() + timedelta(days=self._offset)).date()

    def _lessons(self) -> list[dict] | None:
        """Lessons on the day, sorted by start; None if there's no timetable data for it."""
        timetable = (self.coordinator.data or {}).get("timetable") or {}
        if not isinstance(timetable, dict):
            return None
        day = self._day()
        if day.isoformat() not in timetable:
            return None
        lessons = []
        for day_lessons in timetable.values():
            for lesson in day_lessons or []:
                try:
                    start = dt_util.as_local(datetime.fromisoformat(lesson["start_time"]))
                    end = dt_util.as_local(datetime.fromisoformat(lesson["end_time"]))
                except (KeyError, TypeError, ValueError):
                    continue
                if start.date() == day:
                    lessons.append({"start": start, "end": end, "subject": lesson.get("subject_name")})
        return sorted(lessons, key=lambda lesson: lesson["start"])

    @property
    def is_on(self) -> bool | None:
        lessons = self._lessons()
        return None if lessons is None else bool(lessons)

    @property
    def icon(self) -> str:
        return "mdi:school" if self.is_on else "mdi:school-outline"

    @property
    def extra_state_attributes(self) -> dict:
        lessons = self._lessons() or []
        return {
            "date": self._day().isoformat(),
            "lessons": len(lessons),
            "first_lesson": lessons[0]["subject"] if lessons else None,
            "first_lesson_start": lessons[0]["start"].isoformat() if lessons else None,
            "last_lesson_end": lessons[-1]["end"].isoformat() if lessons else None,
        }


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        CCSchoolDaySensor(coordinator, entry, 0, "School day today", "today"),
        CCSchoolDaySensor(coordinator, entry, 1, "School day tomorrow", "tomorrow"),
    ])
