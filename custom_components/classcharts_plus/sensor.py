from __future__ import annotations
import logging
from datetime import date, datetime, timedelta
import re
from html import unescape

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util
from .const import DOMAIN
from .detentions import parse_detentions

_LOGGER = logging.getLogger(__name__)

class CCHomeworkSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, name, key):
        super().__init__(coordinator)
        self._key = key
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_hw_{key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)}, 
            "name": f"Class Charts ({student_label})"
        }

    @property
    def native_value(self):
        if not self.coordinator.data or not isinstance(self.coordinator.data, dict):
            return 0
        homework = self.coordinator.data.get("homework", {})
        
        # Calculate total unticked items dynamically across the expanded list
        if self._key == "total_outstanding_count":
            raw_list = homework.get("data", [])
            count = 0
            for item in raw_list[:40]:
                status_obj = item.get("status") or {}
                if status_obj.get("ticked", "no") != "yes":
                    count += 1
            return count

        # The API's own meta counts use the school's calendar week, so homework
        # set this week but due next week (e.g. issued Wed, due next Thu) was
        # missed. Count from the list instead, over a rolling 7-day window.
        if self._key in (
            "this_week_outstanding_count",
            "this_week_due_count",
            "this_week_completed_count",
        ):
            today = date.today()
            window_end = today + timedelta(days=7)
            count = 0
            for item in homework.get("data", []):
                try:
                    due = datetime.strptime(str(item.get("due_date", ""))[:10], "%Y-%m-%d").date()
                except (ValueError, TypeError):
                    continue
                if due > window_end:
                    continue
                ticked = (item.get("status") or {}).get("ticked", "no") == "yes"
                if self._key == "this_week_due_count":
                    count += 1
                elif self._key == "this_week_completed_count" and ticked:
                    count += 1
                elif self._key == "this_week_outstanding_count" and not ticked:
                    count += 1
            return count

        meta = homework.get("meta", {})
        return meta.get(self._key, 0)
        
    @property
    def extra_state_attributes(self):
        """Clean and trim homework list attributes with a short text snippet."""
        if self._key not in ("this_week_outstanding_count", "total_outstanding_count"):
            return {}

        if not self.coordinator.data or not isinstance(self.coordinator.data, dict):
            return {}

        hw = self.coordinator.data.get("homework", {})
        raw_list = hw.get("data", [])

        cleaned_list = []
        for item in raw_list[:40]:
            raw_desc = item.get("description", "") or ""
            clean_text = re.sub('<[^<]+?>', '', raw_desc)
            clean_text = unescape(clean_text).strip()
            clean_text = re.sub(r'\s+', ' ', clean_text)
            
            description_snippet = (clean_text[:147] + "...") if len(clean_text) > 150 else clean_text

            raw_due = item.get("due_date", "") or ""
            raw_issue = item.get("issue_date", "") or ""

            # Format helpers
            def format_date(date_str):
                try:
                    ds = str(date_str)
                    if len(ds) >= 10:
                        dt = datetime.strptime(ds[:10], "%Y-%m-%d")
                        return dt.strftime("%Y-%m-%d"), dt.strftime("%d/%m/%Y")
                except (ValueError, TypeError):
                    pass
                return date_str, date_str

            due_iso, due_disp = format_date(raw_due)
            issue_iso, issue_disp = format_date(raw_issue)

            status_obj = item.get("status") or {}
            ticked_val = status_obj.get("ticked", "no")

            cleaned_list.append({
                "id": item.get("id"),
                "subject": item.get("subject"),
                "title": item.get("title"),
                "teacher": item.get("teacher"),
                "homework_type": item.get("homework_type"),
                "issue_date": issue_iso,
                "issue_date_formatted": issue_disp,
                "due_date": due_iso,           
                "due_date_formatted": due_disp,     
                "description_snippet": description_snippet,
                "ticked": ticked_val,
                "status_id": status_obj.get("id"),
                "completed": ticked_val == "yes",
            })

        return {"homework_list": cleaned_list}

class CCLessonSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, lesson_type):
        super().__init__(coordinator)
        self._lesson_type = lesson_type
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_name = f"{lesson_type.capitalize()} Lesson"
        self._attr_unique_id = f"{entry.entry_id}_lesson_{lesson_type}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)}, 
            "name": f"Class Charts ({student_label})"
        }
        self._attr_icon = "mdi:book-education"

    def _get_target_lesson(self):
        """Helper to find current or next lesson, safely parsing various time formats."""
        if not self.coordinator.data or not isinstance(self.coordinator.data, dict):
            return None

        timetable = self.coordinator.data.get("timetable", {})
        if not timetable:
            return None

        now = datetime.now()
        current_time = now.time()
        today_str = now.strftime("%Y-%m-%d")

        def extract_time(time_val):
            """Safely pull a time object out of a string whether it's HH:MM or ISO datetime."""
            if not time_val:
                return None
            val_str = str(time_val)
            
            if "T" in val_str:
                try:
                    return datetime.fromisoformat(val_str).time()
                except ValueError:
                    pass
                    
            try:
                if " " in val_str:
                    val_str = val_str.split(" ")[-1]
                return datetime.strptime(val_str[:5], "%H:%M").time()
            except (ValueError, TypeError):
                return None

        if self._lesson_type == "current":
            lessons = timetable.get(today_str, [])
            if not lessons or not isinstance(lessons, list):
                return None

            for lesson in lessons:
                start_val = lesson.get("start_time") or lesson.get("start")
                end_val = lesson.get("end_time") or lesson.get("end")
                
                start_time = extract_time(start_val)
                end_time = extract_time(end_val)
                
                if start_time and end_time and start_time <= current_time <= end_time:
                    return lesson
            return None

        sorted_dates = sorted([d for d in timetable.keys() if d >= today_str])
        
        for date_str in sorted_dates:
            lessons = timetable.get(date_str, [])
            if not lessons or not isinstance(lessons, list):
                continue

            for lesson in lessons:
                start_val = lesson.get("start_time") or lesson.get("start")
                start_time = extract_time(start_val)
                
                if not start_time:
                    continue

                if date_str == today_str:
                    if start_time > current_time:
                        return lesson
                elif date_str > today_str:
                    return lesson

        return None

    @property
    def native_value(self):
        target_lesson = self._get_target_lesson()
        if not target_lesson:
            return "No Lessons"

        return (
            target_lesson.get("subject_name") 
            or target_lesson.get("name") 
            or target_lesson.get("lesson_name") 
            or "Unknown Lesson"
        )

    @property
    def extra_state_attributes(self) -> dict:
        target_lesson = self._get_target_lesson()
        if not target_lesson:
            return {}

        return {
            "teacher": target_lesson.get("teacher_name") or target_lesson.get("teacher"),
            "room": target_lesson.get("room_name") or target_lesson.get("room"),
            "start_time": target_lesson.get("start_time") or target_lesson.get("start"),
            "end_time": target_lesson.get("end_time") or target_lesson.get("end"),
            "subject": target_lesson.get("subject_name") or target_lesson.get("name"),
        }


class CCBehaviourSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, name, sensor_type) -> None:
        super().__init__(coordinator)
        self._sensor_type = sensor_type
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_behaviour_{sensor_type}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)}, 
            "name": f"Class Charts ({student_label})"
        }
        self._attr_native_unit_of_measurement = "pts"
        self._attr_state_class = "measurement"

        if sensor_type == "positive":
            self._attr_icon = "mdi:thumb-up"
        elif sensor_type == "negative":
            self._attr_icon = "mdi:thumb-down"
        else:
            self._attr_icon = "mdi:star-circle"

    @property
    def native_value(self):
        """Sums values from the pre-scoped academic year timeline payload."""
        if not self.coordinator.data or not isinstance(self.coordinator.data, dict):
            return 0

        data = self.coordinator.data.get("behaviour_data", {}).get("data", {})
        timeline = data.get("timeline", [])
        
        total_pos = sum(item.get("positive", 0) for item in timeline)
        total_neg = sum(item.get("negative", 0) for item in timeline)
        
        if self._sensor_type == "balance":
            return (total_pos - abs(total_neg))
        elif self._sensor_type == "positive":
            return total_pos
        elif self._sensor_type == "negative":
            return total_neg
        else:
            return total_pos

    @property
    def extra_state_attributes(self) -> dict:
        """Pulls detailed logs from /activity and summary reasons."""
        if not self.coordinator.data or not isinstance(self.coordinator.data, dict):
            return {}

        activity_list = self.coordinator.data.get("activity_data", {}).get("data", {})
        behaviour_data = self.coordinator.data.get("behaviour_data", {}).get("data", {})

        recent_log = [
            {
                "reason": item.get("reason"),
                "points": item.get("score"),
                "teacher": item.get("teacher_name"),
                "date": item.get("timestamp"),
                "lesson_name": item.get("lesson_name"),
                "note": item.get("note"),
            } for item in activity_list[:20]
        ]

        return {
            "recent_activity": recent_log,
            "positive_reasons": behaviour_data.get("positive_reasons", {}),
            "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M")
        }


def _clean_html(text) -> str:
    """HTML to plain text: keep paragraph and line breaks, drop the source's hard wraps."""
    # A blank line is a paragraph break even in plain text; other newlines are wraps.
    text = re.sub(r"\n[ \t\xa0]*\n\s*", "</p>", str(text or ""))
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"</p>|</div>|</h\d>", "\n\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>|</li>", "\n", text, flags=re.I)
    text = re.sub("<[^<]+?>", "", text)
    text = unescape(text).replace("\xa0", " ")
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r" {2,}", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class CCAnnouncementsSensor(CoordinatorEntity, SensorEntity):
    """School announcements from the parent app. State is how many there are."""

    _attr_has_entity_name = True
    _attr_name = "Announcements"
    _attr_icon = "mdi:bullhorn"
    # Announcement text can be long: keep it out of the recorder database.
    _unrecorded_attributes = frozenset({"announcements"})

    MAX_ITEMS = 15
    MAX_TEXT = 1500

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_unique_id = f"{entry.entry_id}_announcements"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": f"Class Charts ({student_label})",
        }

    def _raw(self) -> list[dict]:
        payload = (self.coordinator.data or {}).get("announcements") or {}
        items = payload.get("data") if isinstance(payload, dict) else payload
        return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []

    @property
    def native_value(self):
        return len(self._raw())

    @property
    def extra_state_attributes(self) -> dict:
        items = []
        for a in self._raw():
            attachments = [
                {"filename": f.get("filename") or f.get("name"), "url": f.get("url")}
                for f in (a.get("attachments") or [])
                if isinstance(f, dict) and f.get("url")
            ]
            items.append({
                "id": a.get("id"),
                "title": _clean_html(a.get("title")),
                "text": _clean_html(a.get("description") or a.get("text"))[: self.MAX_TEXT],
                "teacher": a.get("teacher_name"),
                "school": a.get("school_name"),
                "date": a.get("timestamp") or a.get("date"),
                "pinned": str(a.get("priority_pinned") or a.get("sticky") or "no").lower() in ("yes", "true", "1"),
                "attachments": attachments,
            })
        # Pinned first, then newest first.
        items.sort(key=lambda i: str(i["date"] or ""), reverse=True)
        items.sort(key=lambda i: not i["pinned"])
        return {"announcements": items[: self.MAX_ITEMS]}


class CCHomeworkDueTomorrowSensor(CoordinatorEntity, SensorEntity):
    """Homework due tomorrow that isn't ticked yet, for an evening reminder.

    Tomorrow is worked out from Home Assistant's time zone each time the state
    is read, and the state is re-written at midnight so it rolls over to the
    next day even without a Class Charts refresh.
    """

    _attr_has_entity_name = True
    _attr_name = "Homework due tomorrow"
    _attr_icon = "mdi:calendar-alert"

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_unique_id = f"{entry.entry_id}_hw_due_tomorrow"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": f"Class Charts ({student_label})",
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(
                self.hass, self._midnight, hour=0, minute=0, second=5
            )
        )

    @callback
    def _midnight(self, _now) -> None:
        self.async_write_ha_state()

    def _due_tomorrow(self) -> list[dict]:
        tomorrow = (dt_util.now() + timedelta(days=1)).date()
        homework = (self.coordinator.data or {}).get("homework") or {}
        out = []
        for hw in homework.get("data", []) if isinstance(homework, dict) else []:
            if (hw.get("status") or {}).get("ticked") == "yes":
                continue
            try:
                due = datetime.strptime(str(hw.get("due_date", ""))[:10], "%Y-%m-%d").date()
            except (ValueError, TypeError):
                continue
            if due == tomorrow:
                title = re.sub(r"\s+", " ", unescape(re.sub("<[^<]+?>", " ", hw.get("title") or ""))).strip()
                out.append({
                    "subject": hw.get("subject") or "General",
                    "title": title,
                    "status_id": (hw.get("status") or {}).get("id"),
                })
        return out

    @property
    def native_value(self):
        return len(self._due_tomorrow())

    @property
    def extra_state_attributes(self) -> dict:
        items = self._due_tomorrow()
        return {
            "homework": items,
            "summary": "; ".join(f"{i['subject']}: {i['title']}" for i in items),
        }


class CCDetentionsSensor(CoordinatorEntity, SensorEntity):
    """Upcoming detentions (today or later, not yet attended), with the full list and counts."""

    _attr_has_entity_name = True
    _attr_name = "Detentions"
    _attr_icon = "mdi:account-clock"
    _unrecorded_attributes = frozenset({"detentions"})

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_unique_id = f"{entry.entry_id}_detentions"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": f"Class Charts ({student_label})",
        }

    def _upcoming(self, items):
        today = dt_util.now().date().isoformat()
        return [d for d in items if (d["date"] or "") >= today and d["status"] in ("pending", None)]

    @property
    def native_value(self):
        return len(self._upcoming(parse_detentions(self.coordinator.data)))

    @property
    def extra_state_attributes(self) -> dict:
        items = parse_detentions(self.coordinator.data)
        pupil = (self.coordinator.data or {}).get("pupil") or {}
        upcoming = self._upcoming(items)
        return {
            "next": upcoming[0] if upcoming else None,
            "attended": pupil.get("detention_yes_count"),
            "not_attended": pupil.get("detention_no_count"),
            "pending": pupil.get("detention_pending_count"),
            "upscaled": pupil.get("detention_upscaled_count"),
            "detentions": list(reversed(items))[:15],
        }


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Class Charts sensors cleanly using the unified CC class."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    
    async_add_entities([
        CCHomeworkSensor(coordinator, entry, "Outstanding Homework", "this_week_outstanding_count"),
        CCHomeworkSensor(coordinator, entry, "Total Outstanding Homework", "total_outstanding_count"),
        CCHomeworkSensor(coordinator, entry, "Homework Due", "this_week_due_count"),
        CCHomeworkSensor(coordinator, entry, "Completed Homework", "this_week_completed_count"),
        CCLessonSensor(coordinator, entry, "current"),
        CCLessonSensor(coordinator, entry, "next"),
        CCBehaviourSensor(coordinator, entry, "Behaviour Balance", "balance"),
        CCBehaviourSensor(coordinator, entry, "Behaviour Positive", "positive"),
        CCBehaviourSensor(coordinator, entry, "Behaviour Negative", "negative"),
        CCAnnouncementsSensor(coordinator, entry),
        CCHomeworkDueTomorrowSensor(coordinator, entry),
        CCDetentionsSensor(coordinator, entry),
    ], update_before_add=True)
