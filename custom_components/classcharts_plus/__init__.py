"""The Class Charts integration."""
from __future__ import annotations

import logging
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
import homeassistant.helpers.config_validation as cv
from homeassistant.exceptions import ConfigEntryNotReady

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .coordinator import ClassChartsCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR, Platform.BINARY_SENSOR, Platform.CALENDAR, Platform.TODO, Platform.EVENT
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_SET_HOMEWORK_DONE = "set_homework_done"
SET_DONE_SCHEMA = vol.Schema({
    vol.Required("status_id"): cv.string,
    vol.Optional("done", default=True): cv.boolean,
})


CARD_FILE = "classcharts-homework-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILE}"


async def _async_register_card(hass: HomeAssistant) -> None:
    """Serve the homework card and load it on every dashboard.

    The integration's version is added to the URL so browsers fetch the new
    card after an update instead of a cached copy.
    """
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(Path(__file__).parent / "frontend" / CARD_FILE), False)]
    )
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")


async def async_setup(hass: HomeAssistant, config) -> bool:
    """Register the homework card, and the set_homework_done action once for all pupils."""
    await _async_register_card(hass)

    async def _set_done(call: ServiceCall) -> None:
        status_id = str(call.data["status_id"])
        want_done = call.data["done"]
        for coordinator in hass.data.get(DOMAIN, {}).values():
            for hw in ((coordinator.data or {}).get("homework") or {}).get("data", []) or []:
                status = hw.get("status") or {}
                if str(status.get("id")) == status_id:
                    if (status.get("ticked") == "yes") != want_done:
                        await coordinator.async_toggle_homework(status_id)
                    return
        raise ServiceValidationError(f"No Class Charts homework with status_id {status_id}")

    hass.services.async_register(DOMAIN, SERVICE_SET_HOMEWORK_DONE, _set_done, schema=SET_DONE_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Class Charts from a config entry."""
    
    
    if not entry.options:
        _LOGGER.info("First-run initialization: Migrating default setup variables to options.")
        new_options = {
            "refresh_interval": entry.data.get("refresh_interval", 24),
            "days_to_fetch": entry.data.get("days_to_fetch", 14),
            "show_no_school": entry.data.get("show_no_school", True),
            "show_completed_homework": entry.data.get("show_completed_homework", True),
        }
        hass.config_entries.async_update_entry(entry, options=new_options)
    
    # 1. Initialize the coordinator
    coordinator = ClassChartsCoordinator(hass, entry)
    
    # 2. Get initial data (with error handling)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception as err:
        raise ConfigEntryNotReady(f"Error communicating with Class Charts: {err}") from err

    # 3. Store coordinator for use in sensors/calendars
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    # 4. Register the listener for Option Flow changes
    entry.async_on_unload(entry.add_update_listener(async_update_options))

    # 5. Load the sensors and calendars
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True

async def async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update and reload integration immediately."""
    await hass.config_entries.async_reload(entry.entry_id)

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        # Clean up stored data and close the kept Class Charts session
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_shutdown()
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN)

    return unload_ok
