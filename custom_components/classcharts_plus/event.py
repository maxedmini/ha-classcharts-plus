"""Event entities that fire when something new appears in Class Charts.

Each entity remembers the IDs it has seen (stored on disk), so it fires only
for genuinely new items, including ones that arrived while Home Assistant was
off, and never re-announces old ones after a restart. On the very first run it
records what is already there without firing.
"""
from __future__ import annotations

import logging
import re
from html import unescape

from homeassistant.components.event import EventEntity
from homeassistant.core import callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .detentions import parse_detentions

_LOGGER = logging.getLogger(__name__)

# Upper bound on events fired by one refresh, so a backlog can't flood automations.
MAX_EVENTS_PER_UPDATE = 10
# Seen IDs kept per entity; beyond this only IDs still present are kept.
MAX_SEEN = 2000
TEXT_LIMIT = 500


def _text(value) -> str:
    text = re.sub("<[^<]+?>", " ", str(value or ""))
    return re.sub(r"\s+", " ", unescape(text)).strip()[:TEXT_LIMIT]


class _CCNewItemEvent(CoordinatorEntity, EventEntity):
    """Fires once per new item in one category of the coordinator's data."""

    _attr_has_entity_name = True
    category = ""

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_unique_id = f"{entry.entry_id}_event_{self.category}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": f"Class Charts ({student_label})",
        }
        self._store = Store(coordinator.hass, 1, f"{DOMAIN}.{entry.entry_id}.seen_{self.category}")
        self._seen: set[str] | None = None

    def _items(self) -> list[tuple[str, str, dict]]:
        """(id, event_type, event attributes) for every current item, oldest first."""
        raise NotImplementedError

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        stored = await self._store.async_load()
        if stored is None:
            # First run: what's there now is not "new".
            self._seen = {item_id for item_id, _, _ in self._items()}
            await self._store.async_save({"seen": sorted(self._seen)})
        else:
            self._seen = set(stored.get("seen", []))
            # Fire for anything that arrived while Home Assistant was off.
            self._handle_coordinator_update()

    @callback
    def _handle_coordinator_update(self) -> None:
        if self._seen is None or not self.coordinator.last_update_success:
            super()._handle_coordinator_update()
            return
        items = self._items()
        new = [item for item in items if item[0] not in self._seen]
        if new:
            if len(new) > MAX_EVENTS_PER_UPDATE:
                _LOGGER.debug(
                    "%d new %s items; firing for the newest %d",
                    len(new), self.category, MAX_EVENTS_PER_UPDATE,
                )
            for _, event_type, attributes in new[-MAX_EVENTS_PER_UPDATE:]:
                self._trigger_event(event_type, attributes)
                self.async_write_ha_state()
            self._seen.update(item_id for item_id, _, _ in new)
            if len(self._seen) > MAX_SEEN:
                self._seen = {item_id for item_id, _, _ in items}
            self._store.async_delay_save(lambda: {"seen": sorted(self._seen)}, 2)
        else:
            super()._handle_coordinator_update()


class CCNewAnnouncementEvent(_CCNewItemEvent):
    category = "announcements"
    _attr_name = "New announcement"
    _attr_icon = "mdi:bullhorn"
    _attr_event_types = ["new_announcement"]

    def _items(self):
        payload = (self.coordinator.data or {}).get("announcements") or {}
        raw = payload.get("data") if isinstance(payload, dict) else payload
        out = []
        for a in raw if isinstance(raw, list) else []:
            if not isinstance(a, dict) or a.get("id") is None:
                continue
            out.append((
                str(a["id"]),
                "new_announcement",
                {
                    "id": a.get("id"),
                    "title": _text(a.get("title")),
                    "text": _text(a.get("description")),
                    "teacher": a.get("teacher_name"),
                    "date": a.get("timestamp"),
                    "attachments": len(a.get("attachments") or []),
                },
            ))
        return sorted(out, key=lambda i: str(i[2]["date"] or ""))


class CCNewHomeworkEvent(_CCNewItemEvent):
    category = "homework"
    _attr_name = "New homework"
    _attr_icon = "mdi:notebook-plus"
    _attr_event_types = ["new_homework"]

    def _items(self):
        homework = (self.coordinator.data or {}).get("homework") or {}
        raw = homework.get("data") if isinstance(homework, dict) else []
        out = []
        for hw in raw if isinstance(raw, list) else []:
            if not isinstance(hw, dict) or hw.get("id") is None:
                continue
            out.append((
                str(hw["id"]),
                "new_homework",
                {
                    "id": hw.get("id"),
                    "status_id": (hw.get("status") or {}).get("id"),
                    "subject": hw.get("subject"),
                    "title": _text(hw.get("title")),
                    "description": _text(hw.get("description")),
                    "teacher": hw.get("teacher"),
                    "issue_date": str(hw.get("issue_date") or "")[:10] or None,
                    "due_date": str(hw.get("due_date") or "")[:10] or None,
                },
            ))
        return sorted(out, key=lambda i: (str(i[2]["issue_date"] or ""), i[0]))


class CCBehaviourPointEvent(_CCNewItemEvent):
    category = "behaviour"
    _attr_name = "Behaviour point"
    _attr_icon = "mdi:star-circle"
    _attr_event_types = ["positive", "negative"]

    def _items(self):
        activity = (self.coordinator.data or {}).get("activity_data") or {}
        raw = activity.get("data") if isinstance(activity, dict) else []
        out = []
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            try:
                score = int(item.get("score") or 0)
            except (TypeError, ValueError):
                score = 0
            polarity = str(item.get("polarity") or "").lower()
            if polarity not in ("positive", "negative"):
                polarity = "negative" if score < 0 else "positive"
            item_id = item.get("id")
            if item_id is None:
                item_id = f"{item.get('timestamp')}|{item.get('reason')}|{score}"
            out.append((
                str(item_id),
                polarity,
                {
                    "points": score,
                    "reason": item.get("reason"),
                    "teacher": item.get("teacher_name"),
                    "lesson": item.get("lesson_name"),
                    "note": _text(item.get("note")) or None,
                    "date": item.get("timestamp"),
                },
            ))
        return sorted(out, key=lambda i: str(i[2]["date"] or ""))


class CCNewDetentionEvent(_CCNewItemEvent):
    category = "detentions"
    _attr_name = "New detention"
    _attr_icon = "mdi:account-clock"
    _attr_event_types = ["new_detention"]

    def _items(self):
        return [
            (str(d["id"]), "new_detention", d)
            for d in parse_detentions(self.coordinator.data)
            if d["id"] is not None
        ]


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        CCNewAnnouncementEvent(coordinator, entry),
        CCNewHomeworkEvent(coordinator, entry),
        CCBehaviourPointEvent(coordinator, entry),
        CCNewDetentionEvent(coordinator, entry),
    ])
