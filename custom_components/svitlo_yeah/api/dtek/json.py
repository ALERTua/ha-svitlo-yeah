"""JSON-based DTEK API implementation using alternative data sources."""

import json
import logging
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import aiohttp
from homeassistant.helpers.aiohttp_client import async_get_clientsession

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

from custom_components.svitlo_yeah.const import DTEK_FRESH_DATA_DAYS, TZ_UA

from .base import DtekAPIBase, FetchResult, fact_day_start

LOGGER = logging.getLogger(__name__)

# The key of the warning of the DTEK site in the answer of a feed
ATTENTION_KEY = "attention"


_UPDATE_DATE_FORMATS = (
    "%d.%m.%Y %H:%M",  # DD.MM.YYYY HH:MM
    "%H:%M %d.%m.%Y",  # HH:MM DD.MM.YYYY
)


def _parse_update_dt(update_dt: str | None) -> datetime | None:
    """Parse the ``update`` field, a time in Kyiv, into an aware UTC datetime."""
    if not update_dt:
        return None
    for fmt in _UPDATE_DATE_FORMATS:
        try:
            return (
                datetime.strptime(update_dt, fmt).replace(tzinfo=TZ_UA).astimezone(UTC)
            )
        except ValueError:
            continue
    return None


def _is_hours(hours: object) -> bool:
    """Return whether a value maps the hours of a day to status strings."""
    return isinstance(hours, dict) and all(isinstance(_, str) for _ in hours.values())


def is_fact_schedule(fact: object) -> bool:
    """Return whether a fact schedule has the shape that the parsers read."""
    if not isinstance(fact, dict):
        return False
    days = fact.get("data")
    if isinstance(days, list):
        # "data": [] while the source publishes no outages
        return not days
    return isinstance(days, dict) and all(
        fact_day_start(key) is not None
        and isinstance(groups, dict)
        and all(map(_is_hours, groups.values()))
        for key, groups in days.items()
    )


def usable_preset(preset: object) -> dict:
    """Return the weekly preset, or no preset when its shape is another one."""
    if not isinstance(preset, dict):
        return {}
    groups = preset.get("data")
    if isinstance(groups, dict) and not all(
        isinstance(days, dict) and all(map(_is_hours, days.values()))
        for days in groups.values()
    ):
        return {}
    return preset


def _has_hours(preset: dict) -> bool:
    """Return whether a weekly preset has the hours of at least one day."""
    groups = preset.get("data")
    return isinstance(groups, dict) and any(
        any(days.values()) for days in groups.values()
    )


def attention_text(value: object) -> str | None:
    """
    Return the text of the «Шановні клієнти!» window of the DTEK site, or None.

    The feed gives it as {"text": "..."}, or null while the site shows no window.
    """
    if isinstance(value, dict) and isinstance(text := value.get("text"), str):
        return text.strip() or None
    return None


def _last_day(fact: dict) -> date | None:
    """Return the last day in Kyiv of a fact schedule, or None without days."""
    starts = filter(None, map(fact_day_start, fact.get("data", ())))
    return max((start.date() for start in starts), default=None)


def _reaches_today(fact: dict) -> bool:
    """Return whether a fact schedule has the current day in Kyiv or a later one."""
    last_day = _last_day(fact)
    return last_day is not None and last_day >= datetime.now(TZ_UA).date()


def _with_later_days(fact: dict, last: dict) -> dict:
    """Return a fact schedule with the days of the last one that come after it."""
    last_day = _last_day(fact)
    if last_day is None:
        return fact
    later = {
        key: groups
        for key, groups in dict(last["data"]).items()
        if (start := fact_day_start(key)) and start.date() > last_day
    }
    return fact | {"data": fact["data"] | later}


def _is_data_sufficiently_fresh(json_data: dict) -> bool:
    """
    Check if update_dt is within DTEK_FRESH_DATA_DAYS days.

    A source can give a schedule without its update time. Then the days decide.
    """
    parsed_dt = _parse_update_dt(json_data.get("update"))
    if parsed_dt is None:
        return _reaches_today(json_data)
    age_days = (datetime.now(UTC) - parsed_dt).days
    return age_days <= DTEK_FRESH_DATA_DAYS


class DtekAPIJson(DtekAPIBase):
    """DTEK API for JSON sources (GitHub raw files, etc.)."""

    def __init__(
        self, hass: HomeAssistant, urls: list[str], group: str | None = None
    ) -> None:
        """Initialize the JSON DTEK API."""
        super().__init__(group)
        self.hass = hass
        self.session: aiohttp.ClientSession = async_get_clientsession(hass)
        self.urls = urls
        self.preset_data = None
        # Only some feeds have the key, and a feed without it never shows the warning
        self.has_attention = False
        self.attention: str | None = None

    def _adopt(self, json_data: dict) -> None:
        """Take the schedule and the DTEK warning of one answer."""
        fact = json_data["fact"]
        preset = usable_preset(json_data.get("preset"))
        if _parse_update_dt(fact.get("update")) is None:
            # Without a time, a part that the answer lacks is no news, so it stays
            if self.data:
                fact = _with_later_days(fact, self.data)
            if self.preset_data and not _has_hours(preset):
                preset = self.preset_data
        self.data = fact
        self.preset_data = preset
        self._take_attention(json_data)

    def _take_attention(self, json_data: dict) -> None:
        """Take the DTEK warning of one answer."""
        self.has_attention = ATTENTION_KEY in json_data
        self.attention = attention_text(json_data.get(ATTENTION_KEY))

    async def fetch_data(self, *, allow_stale_data: bool = False) -> FetchResult:
        """
        Fetch the sources, and return FRESH, STALE or UNAVAILABLE (nothing readable).

        Fresh data goes into self.data. The freshest stale data goes there only with
        allow_stale_data, else self.data keeps the last fresh copy of this run.
        """
        undated_answer: dict | None = None
        stale_answer: dict | None = None
        stale_update_dt: datetime | None = None

        for url in self.urls:
            try:
                async with self.session.get(
                    url, timeout=aiohttp.ClientTimeout(total=10)
                ) as response:
                    response.raise_for_status()
                    json_data = await response.text()
                json_data = json.loads(json_data)

                fact = json_data["fact"]
                if not is_fact_schedule(fact):
                    # A schedule of another shape is no answer of this source
                    LOGGER.debug("Data from %s has another shape", url)
                    continue
                candidate_dt = _parse_update_dt(fact.get("update"))
                if _is_data_sufficiently_fresh(fact):
                    if candidate_dt is None:
                        # Another source can still give a schedule with a time
                        undated_answer = undated_answer or json_data
                        LOGGER.debug("Fresh data from %s has no update time", url)
                        continue
                    self._adopt(json_data)
                    LOGGER.debug("Successfully fetched fresh data from %s", url)
                    return FetchResult.FRESH

                # An answer without a time counts only until one with a time comes
                if stale_answer is None or (
                    candidate_dt is not None
                    and (stale_update_dt is None or candidate_dt > stale_update_dt)
                ):
                    stale_answer = json_data
                    stale_update_dt = candidate_dt
                LOGGER.debug(
                    "Data from %s is stale (updated %s), trying next source",
                    url,
                    candidate_dt,
                )

            except Exception as e:  # noqa: BLE001
                LOGGER.debug("Failed to fetch from %s: %s", url, e)
                continue

        if undated_answer is not None:
            self._adopt(undated_answer)
            return FetchResult.FRESH

        if stale_answer is None:
            LOGGER.debug("All JSON sources failed or were unreachable")
            return FetchResult.UNAVAILABLE

        if allow_stale_data:
            self._adopt(stale_answer)
            LOGGER.debug(
                "Adopted stale data (updated %s) under explicit consent",
                stale_update_dt,
            )
        else:
            # The feed reads the warning at each run, also while the schedule is old
            self._take_attention(stale_answer)
            LOGGER.debug("All JSON sources returned stale data; not adopting")
        return FetchResult.STALE
