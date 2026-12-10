"""Homework to-do list for Class Charts Plus: tick an item to mark it done in Class Charts."""
from __future__ import annotations

from datetime import datetime
import re
from html import unescape

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


def _clean(text: str) -> str:
    text = re.sub("<[^<]+?>", " ", text or "")
    return re.sub(r"\s+", " ", unescape(text)).strip()


class ClassChartsHomeworkTodo(CoordinatorEntity, TodoListEntity):
    """Homework from Class Charts as a to-do list. Ticking toggles it in Class Charts."""

    _attr_has_entity_name = True
    _attr_name = "Homework"
    _attr_icon = "mdi:notebook-check"
    _attr_supported_features = (
        TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        student_label = entry.data.get("student_name") or entry.data.get("pupil_id")
        self._attr_unique_id = f"{entry.entry_id}_homework_todo"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": f"Class Charts ({student_label})",
        }

    def _raw_items(self) -> list[dict]:
        data = self.coordinator.data or {}
        return (data.get("homework") or {}).get("data", []) or []

    @property
    def todo_items(self) -> list[TodoItem]:
        items = []
        for hw in self._raw_items():
            status = hw.get("status") or {}
            status_id = status.get("id")
            if status_id is None:
                continue
            due = None
            try:
                due = datetime.strptime(str(hw.get("due_date", ""))[:10], "%Y-%m-%d").date()
            except (ValueError, TypeError):
                pass
            subject = hw.get("subject") or "General"
            items.append(
                TodoItem(
                    uid=str(status_id),
                    summary=f"{subject}: {_clean(hw.get('title', ''))}",
                    status=TodoItemStatus.COMPLETED
                    if status.get("ticked") == "yes"
                    else TodoItemStatus.NEEDS_ACTION,
                    due=due,
                    description=_clean(hw.get("description", ""))[:500] or None,
                )
            )
        items.sort(key=lambda i: (i.status == TodoItemStatus.COMPLETED, i.due or datetime.max.date()))
        return items

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Only the completed tick is sent to Class Charts; other edits are ignored."""
        current = next((i for i in self.todo_items if i.uid == item.uid), None)
        if current is None:
            raise HomeAssistantError("That homework is no longer in Class Charts.")
        if item.status is None or item.status == current.status:
            return
        await self.coordinator.async_toggle_homework(item.uid)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ClassChartsHomeworkTodo(coordinator, entry)])
