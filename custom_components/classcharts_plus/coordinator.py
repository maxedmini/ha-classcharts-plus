"""DataUpdateCoordinator for the Class Charts integration."""
import logging
import datetime
import threading
import time
import requests
import json
import urllib.parse
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DOMAIN,
    CONF_PUPIL_ID,
    CONF_DAYS_TO_FETCH,
    HOMEWORK_URL,
    BEHAVIOUR_URL
)

_LOGGER = logging.getLogger(__name__)


class ClassChartsAuthError(Exception):
    """Raised only when Class Charts rejects the stored credentials.

    Kept distinct from UpdateFailed so a genuine bad/changed password triggers
    Home Assistant's re-authentication prompt, while transient problems (server
    outages, timeouts, bad responses) stay as UpdateFailed and simply retry.
    """

class ClassChartsRateLimited(UpdateFailed):
    """Class Charts answered a login with "Too many attempts"."""


# Wait this long after a "too many attempts" answer before logging in again,
# so Home Assistant's retries don't keep the lockout going.
# Kept per account at module level because Home Assistant creates a new
# coordinator on every setup retry.
LOGIN_BACKOFF_SECONDS = 15 * 60
_login_blocked_until: dict[str, float] = {}

# Direct, authenticated V2 endpoints
LOGIN_URL = "https://www.classcharts.com/parent/login"
V2_BASE_URL = "https://www.classcharts.com/apiv2parent"

def _open_session(email, password):
    """Log in to the Class Charts parent API and return an authenticated session."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": "https://www.classcharts.com",
        "Referer": "https://www.classcharts.com/",
    })
    try:
        session.headers.update({"Content-Type": "application/x-www-form-urlencoded"})
        login_payload = {
            "_method": "POST",
            "email": email,
            "logintype": "existing",
            "password": password,
            "recaptcha-token": "no-token-available"
        }
        encoded_login = urllib.parse.urlencode(login_payload)

        login_resp = session.post(
            LOGIN_URL,
            data=encoded_login,
            allow_redirects=True,
            timeout=15
        )

        # Class Charts rate-limits logins per IP address and answers with its
        # login page carrying this message. It is not a credentials problem.
        if "too many attempts" in (login_resp.text or "").lower():
            raise ClassChartsRateLimited(
                "Class Charts is limiting logins from this network (too many attempts). "
                "Will try again in 15 minutes."
            )

        # 2. Extract Authenticated V2 Token from Session Cookies
        cookies_dict = session.cookies.get_dict()
        session_token = None

        raw_cookie_data = cookies_dict.get("parent_session_credentials")
        if raw_cookie_data:
            try:
                decoded_cookie_str = urllib.parse.unquote(raw_cookie_data)
                cookie_json = json.loads(decoded_cookie_str)
                session_token = cookie_json.get("session_id")
            except Exception:
                pass

        # Safe fallback back into the direct cc-session key
        if not session_token:
            session_token = cookies_dict.get("cc-session")

        if not session_token:
            # A successful handshake with no session cookie is Class Charts'
            # "bad credentials" response, so treat it as an auth failure. This
            # lets Home Assistant raise a re-authentication prompt (e.g. after a
            # password change) instead of silently retrying a dead login.
            raise ClassChartsAuthError("Failed to authenticate with Class Charts.")

        # Update core global headers for the modern AJAX interface
        session.headers.update({
            "Authorization": f"Basic {session_token}",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://www.classcharts.com/mobile/parent"
        })
        if "Content-Type" in session.headers:
            del session.headers["Content-Type"]

        # 3. Crucial V2 Ping Handshake Initialization
        ping_resp = session.post(f"{V2_BASE_URL}/ping", data="{}", timeout=10)

        if ping_resp.status_code != 200:
            raise UpdateFailed(f"V2 backend gatekeeper rejected API initialization footprint. Code: {ping_resp.status_code}")

        # Check if ping returns token errors
        try:
            ping_json = ping_resp.json()
            if ping_json.get("success") == 0 or ping_json.get("success") is False:
                raise UpdateFailed(f"V2 API authentication handshake failed: {ping_json.get('error')}")
        except ValueError:
            pass

        return session
    except Exception:
        session.close()
        raise


def _session_alive(session) -> bool:
    """Check a logged-in session still works, using the cheap ping call."""
    try:
        resp = session.post(f"{V2_BASE_URL}/ping", data="{}", timeout=10)
        if resp.status_code != 200:
            return False
        payload = resp.json()
    except (requests.RequestException, ValueError):
        return False
    return not (isinstance(payload, dict) and payload.get("success") in (0, False))


def sync_toggle_homework(session, pupil_id, status_id):
    """Toggle a homework item's completed tick (same call the parent web app makes)."""
    resp = session.get(
        f"{V2_BASE_URL}/homeworkticked/{status_id}",
        params={"pupil_id": pupil_id},
        timeout=10,
    )
    if resp.status_code != 200:
        raise UpdateFailed(f"Class Charts refused the homework tick. Code: {resp.status_code}")
    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    if isinstance(payload, dict) and payload.get("success") in (0, False):
        raise UpdateFailed(f"Class Charts refused the homework tick: {payload.get('error')}")


def sync_get_classcharts_data(session, pupil_id, days_to_fetch):
    """Fetch timetable, homework and behaviour with an already logged-in session."""
    try:

        # 4. Fetch Updated V2 Timetable Data
        full_schedule = {}
        for i in range(days_to_fetch):
            target_date = datetime.date.today() + datetime.timedelta(days=i)
            date_str = target_date.strftime("%Y-%m-%d")

            resp = session.get(
                f"{V2_BASE_URL}/timetable/{pupil_id}",
                params={"date": date_str},
                timeout=10
            )

            if resp.status_code == 200:
                try:
                    day_data = resp.json()
                    lessons = day_data.get("data", []) if isinstance(day_data, dict) else []
                    full_schedule[date_str] = lessons if isinstance(lessons, list) else []
                except Exception as parse_err:
                    _LOGGER.error("Failed parsing V2 timetable for %s: %s", date_str, parse_err)
            else:
                _LOGGER.error("V2 Timetable query failed for %s. Code: %s", date_str, resp.status_code)

        # 5. Fetch Updated V2 Homework Data
        hw_from = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        hw_to = (datetime.date.today() + datetime.timedelta(days=30)).strftime("%Y-%m-%d")

        hw_resp = session.get(
            f"{HOMEWORK_URL}/{pupil_id}",
            params={"display_date": "due_date", "from": hw_from, "to": hw_to},
            timeout=10
        )

        homework_data = {"data": [], "meta": {}}
        if hw_resp.status_code == 200:
            try:
                hw_json = hw_resp.json()
                if isinstance(hw_json, list):
                    homework_data = {"data": hw_json, "meta": {}}
                elif isinstance(hw_json, dict):
                    if "data" in hw_json:
                        homework_data = hw_json
                    else:
                        homework_data = {"data": hw_json.get("homework", hw_json), "meta": hw_json.get("meta", {})}
            except Exception as parse_err:
                _LOGGER.error("Failed parsing V2 homework payload structural map: %s", parse_err)
        else:
            _LOGGER.error("V2 Homework data retrieval failed with code: %s", hw_resp.status_code)

        # Calculate Academic Year Date Boundaries (UK: Sept 1st start)
        now = datetime.date.today()
        acad_start_year = now.year if now.month >= 9 else now.year - 1
        acad_start_date = datetime.date(acad_start_year, 9, 1).strftime("%Y-%m-%d")
        acad_end_date = now.strftime("%Y-%m-%d")

        # 6. Fetch Updated V2 Behaviour Data scoped to the Academic Year
        behaviour_resp = session.get(
            f"https://www.classcharts.com/apiv2parent/behaviour/{pupil_id}",
            params={"from": acad_start_date, "to": acad_end_date},
            timeout=10
        )
        behaviour_data = behaviour_resp.json() if behaviour_resp.status_code == 200 else {}

        # 7. Fetch Updated V2 Activity Data (Detailed Logs) scoped to Academic Year as well
        activity_resp = session.get(
            f"https://www.classcharts.com/apiv2parent/activity/{pupil_id}",
            params={"from": acad_start_date, "to": acad_end_date},
            timeout=10
        )
        activity_data = activity_resp.json() if activity_resp.status_code == 200 else {}

        # 8. Announcements (the parent app's Announcements tab). Optional: a
        # failure here must not take the other sensors down with it.
        announcements_data = {}
        try:
            ann_resp = session.get(f"{V2_BASE_URL}/announcements/{pupil_id}", timeout=10)
            if ann_resp.status_code == 200:
                announcements_data = ann_resp.json()
                items = announcements_data.get("data") if isinstance(announcements_data, dict) else None
                if isinstance(items, list) and items and isinstance(items[0], dict):
                    _LOGGER.debug("Announcement fields: %s", sorted(items[0].keys()))
            else:
                _LOGGER.warning("Class Charts announcements request failed. Code: %s", ann_resp.status_code)
        except (requests.RequestException, ValueError) as ann_err:
            _LOGGER.warning("Couldn't fetch Class Charts announcements: %s", ann_err)

        # 9. Detentions, and the pupil record whose counts the parent dashboard
        # shows (attended / not attended / pending / upscaled). Both optional.
        detentions_data = {}
        try:
            det_resp = session.get(f"{V2_BASE_URL}/detentions/{pupil_id}", timeout=10)
            if det_resp.status_code == 200:
                detentions_data = det_resp.json()
                items = detentions_data.get("data") if isinstance(detentions_data, dict) else None
                if isinstance(items, list) and items and isinstance(items[0], dict):
                    _LOGGER.debug("Detention fields: %s", sorted(items[0].keys()))
            else:
                _LOGGER.debug("Class Charts detentions request returned code %s", det_resp.status_code)
        except (requests.RequestException, ValueError) as det_err:
            _LOGGER.warning("Couldn't fetch Class Charts detentions: %s", det_err)

        pupil_data = {}
        try:
            pupils_resp = session.post(f"{V2_BASE_URL}/pupils", data="{}", timeout=10)
            if pupils_resp.status_code == 200:
                pupils_json = pupils_resp.json()
                pupils = pupils_json.get("data") if isinstance(pupils_json, dict) else pupils_json
                for pupil in pupils if isinstance(pupils, list) else []:
                    if isinstance(pupil, dict) and str(pupil.get("id")) == str(pupil_id):
                        pupil_data = pupil
                        break
        except (requests.RequestException, ValueError) as pupil_err:
            _LOGGER.warning("Couldn't fetch the Class Charts pupil record: %s", pupil_err)

        # Return standardized dictionary for sensors
        return {
            "timetable": full_schedule,
            "homework": homework_data,
            "behaviour_data": behaviour_data,  # This is the summary JSON
            "activity_data": activity_data,    # This is the detailed list JSON
            "announcements": announcements_data,
            "detentions": detentions_data,
            "pupil": pupil_data,
        }

    except Exception as err:
        _LOGGER.error("Error fetching Class Charts data payload: %s", err)
        raise UpdateFailed(f"Error communicating with V2 API: {err}")


class ClassChartsCoordinator(DataUpdateCoordinator):
    """The wrapper class Home Assistant uses to schedule updates."""

    def __init__(self, hass: HomeAssistant, entry):
        """Initialize the coordinator class."""
        self.entry = entry

        self.email = entry.data["email"]
        self.password = entry.data["password"]
        self.pupil_id = entry.data[CONF_PUPIL_ID]

        # Default to 15 minutes if not set in options
        refresh_interval = entry.options.get("refresh_interval", 15)
        self.days_to_fetch = entry.options.get(CONF_DAYS_TO_FETCH, 14)

        # One logged-in session is kept and reused. Class Charts rate-limits
        # logins, so logging in for every refresh and every tick locks us out.
        self._session = None
        self._session_lock = threading.Lock()

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=refresh_interval),
        )

    def _close_session(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None

    def _run_with_session(self, func, *args):
        """Run func(session, *args), logging in only when there is no live session.

        Runs in the executor. The lock keeps a refresh and a tick from logging
        in twice at the same moment.
        """
        with self._session_lock:
            if self._session is not None and not _session_alive(self._session):
                _LOGGER.debug("Class Charts session expired; logging in again")
                self._close_session()
            try:
                if self._session is None:
                    wait = _login_blocked_until.get(self.email, 0.0) - time.monotonic()
                    if wait > 0:
                        raise UpdateFailed(
                            "Class Charts limited logins from this network; "
                            f"not trying again for another {int(wait // 60) + 1} min."
                        )
                    try:
                        self._session = _open_session(self.email, self.password)
                    except ClassChartsRateLimited:
                        _login_blocked_until[self.email] = time.monotonic() + LOGIN_BACKOFF_SECONDS
                        raise
                return func(self._session, *args)
            except requests.RequestException as err:
                self._close_session()
                raise UpdateFailed(f"Error communicating with Class Charts: {err}") from err
            except ClassChartsAuthError:
                self._close_session()
                raise

    async def async_shutdown(self) -> None:
        """Close the kept session when the entry unloads."""
        await super().async_shutdown()
        await self.hass.async_add_executor_job(self._close_session)

    async def async_toggle_homework(self, status_id) -> None:
        """Toggle a homework tick in Class Charts, show it at once, then refresh.

        Once Class Charts accepts the toggle, the tick is flipped in the cached
        data so the to-do list and every homework sensor update immediately.
        The full refresh (a fresh login plus ~18 requests) then runs in the
        background instead of holding up the tick.
        """
        try:
            await self.hass.async_add_executor_job(
                self._run_with_session, sync_toggle_homework, self.pupil_id, status_id
            )
        except ClassChartsAuthError:
            raise ConfigEntryAuthFailed("Class Charts credentials are no longer valid.") from None

        for hw in ((self.data or {}).get("homework") or {}).get("data", []) or []:
            status = hw.get("status") or {}
            if str(status.get("id")) == str(status_id):
                status["ticked"] = "no" if status.get("ticked") == "yes" else "yes"
                self.async_update_listeners()
                break

        self.hass.async_create_background_task(
            self.async_request_refresh(), f"{DOMAIN} refresh after homework tick"
        )

    async def _async_update_data(self):
        """Route the async coordinator request down to our sync fetch loop."""
        try:
            return await self.hass.async_add_executor_job(
                self._run_with_session,
                sync_get_classcharts_data,
                self.pupil_id,
                self.days_to_fetch,
            )
        except ClassChartsAuthError:
            # Trigger Home Assistant's re-authentication flow.
            raise ConfigEntryAuthFailed(
                "Class Charts credentials are no longer valid."
            ) from None
