"""Base coordinator for Svitlo Yeah integration."""

import datetime as dt
import logging
from typing import TYPE_CHECKING, Any, override

from homeassistant.components.calendar import CalendarEvent
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_utils

if TYPE_CHECKING:
    from collections.abc import Sequence

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

from custom_components.svitlo_yeah.api.common_tools import OutageApi, start_moment
from custom_components.svitlo_yeah.const import (
    DOMAIN,
    EVENT_DATA_CHANGED,
    ISSUE_GROUP_NOT_LISTED,
    ISSUE_PROVIDER_REMOVED,
    NAME,
    TRANSLATION_KEY_EVENT_SCHEDULED_OUTAGE,
    TZ_UA,
    UPDATE_INTERVAL,
)
from custom_components.svitlo_yeah.models import (
    ConnectivityState,
    PlannedOutageEvent,
    PlannedOutageEventType,
    TomorrowSchedule,
)

if TYPE_CHECKING:
    from custom_components.svitlo_yeah.models.providers import BaseProvider

LOGGER = logging.getLogger(__name__)

# How far ahead the next-outage sensors and the diagnostics look
TIMEFRAME_TO_CHECK = dt.timedelta(hours=24)
# Longer than the schedule of any source, so the change check sees each future outage
CHANGE_CHECK_WINDOW = dt.timedelta(days=7)

# The version of the store that keeps the last data of an entry across a restart
STORE_VERSION = 1
# A save of only a new answer time waits this long, in seconds. A normal stop writes
# it, and after a crash the kept time is about this much older than the real one.
ANSWER_TIME_SAVE_DELAY = 3600
LAST_SOURCE_ANSWER = "last_source_answer"
# While the source lacks the group, the store keeps the outages from before, so that a
# restart in the gap does not take the empty schedule of the gap as the last one
OUTAGES_BEFORE_GAP = "outages_before_gap"


def group_not_listed_issue_id(entry_id: str) -> str:
    """Return the id of the repair issue about a group that the source lacks."""
    return f"{ISSUE_GROUP_NOT_LISTED}_{entry_id}"


def provider_removed_issue_id(entry_id: str) -> str:
    """Return the id of the repair issue about an entry of a removed provider."""
    return f"{ISSUE_PROVIDER_REMOVED}_{entry_id}"


async def async_integration_title(hass: HomeAssistant) -> str:
    """
    Return the integration name that the list of integrations shows.

    A repair issue names it, because the way to an entry goes through that list.
    """
    titles = await async_get_translations(hass, hass.config.language, "title", [DOMAIN])
    return titles.get(f"component.{DOMAIN}.title", NAME)


def _ends_after(event: PlannedOutageEvent, now: dt.datetime) -> bool:
    """Return whether the event ends after now (an all-day one at its end date)."""
    if isinstance(event.end, dt.datetime):
        return event.end > now
    # The date of an all-day event is a day in Kyiv
    return event.end > now.astimezone(TZ_UA).date()


def _overlaps_day(event: PlannedOutageEvent, day: dt.date) -> bool:
    """Return whether the event takes a part of the day in Kyiv."""
    if not isinstance(event.start, dt.datetime):
        return event.start <= day < event.end
    day_start = dt.datetime.combine(day, dt.time.min, tzinfo=TZ_UA)
    return event.start < day_start + dt.timedelta(days=1) and event.end > day_start


def _without_answer_time(data: dict | None) -> dict | None:
    """Return the kept data without the time of the last answer of the source."""
    if data is None:
        return None
    return {key: value for key, value in data.items() if key != LAST_SOURCE_ANSWER}


def store_key(entry_id: str) -> str:
    """Return the key of the store that keeps the last data of an entry."""
    return f"{DOMAIN}.{entry_id}"


# A config entry of this integration, with its coordinator in runtime_data
type SvitloYeahConfigEntry = ConfigEntry[IntegrationCoordinator]


class IntegrationCoordinator[ApiT: OutageApi, ProviderIdT: str | int](
    DataUpdateCoordinator[None]
):
    """
    Base class to manage fetching outages data.

    The coordinator keeps no data of its own: the API client of each provider
    holds the schedule, so the data of the coordinator is None. Each provider
    names the type of its API client and of its provider id. The API client
    has the methods of OutageApi, which the base class calls.
    """

    config_entry: SvitloYeahConfigEntry
    api: ApiT
    # The DTEK source key or the Yasno dso id
    provider_id: ProviderIdT

    def __init__(
        self, hass: HomeAssistant, config_entry: SvitloYeahConfigEntry
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            name=DOMAIN,
            update_interval=dt.timedelta(minutes=UPDATE_INTERVAL),
            config_entry=config_entry,
        )
        self.translations = {}
        self._previous_outage_events: list[PlannedOutageEvent] | None = None
        self.outage_data_last_changed: dt.datetime | None = None
        self.group: str | None = None
        # Whether the source lists the group, or None until data that can tell arrives
        self.group_listed: bool | None = None
        # Whether the last fetch got no answer, for the refresh button and the log
        self.last_fetch_failed = False
        # When the source answered last, so that a user sees a silent source
        self.last_source_answer: dt.datetime | None = None
        self._store: Store[dict] | None = None
        self._stored: dict | None = None
        # Whether a save that changes only the time of the last answer waits
        self._save_waits = False
        # The newest data for the waiting save, which takes it when it writes
        self._waiting: dict = {}

    def _required_setting(self, key: str, *, translation_key: str) -> Any:
        """
        Return a setting of the entry data, or stop the setup with this error.

        The config flow always writes the setting, so an entry without it
        cannot load until the user adds it again.
        """
        value = self.config_entry.data.get(key)
        if not value:
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key=translation_key
            )
        return value

    @override
    async def _async_setup(self) -> None:
        """
        Start with the data that the last run kept, until the source answers.

        Thus after a restart the entities show the old states, also while the
        source does not answer.
        """
        self._store = Store(
            self.hass, STORE_VERSION, store_key(self.config_entry.entry_id)
        )
        try:
            stored = await self._store.async_load()
            if stored:
                await self._async_restore(stored)
        except Exception:  # a store that this version cannot read
            self._stored = None
            LOGGER.warning(
                "The kept data of entry %s cannot be read, so the entry starts "
                "without it",
                self.config_entry.entry_id,
            )
            LOGGER.debug("The kept data cannot be read", exc_info=True)

    async def _async_restore(self, stored: dict) -> None:
        """Give the kept data back to the coordinator and its API."""
        self._stored = stored
        self._restore_source_data(stored["source"])
        # The first answer is a change only if it differs from the kept schedule
        now = dt_utils.now()
        events = self.api.get_events(now, now + CHANGE_CHECK_WINDOW)
        # After a Reconfigure, the kept outages are of another group
        kept_events = stored.get(OUTAGES_BEFORE_GAP)
        if kept_events is not None and stored.get("group") == self.group:
            events = [PlannedOutageEvent.from_dict(event) for event in kept_events]
        self.initialize_outage_data_tracking(events)
        if changed := stored.get("outage_data_last_changed"):
            self.outage_data_last_changed = dt_utils.parse_datetime(changed)
        # A store of an older version has no such time
        if answered := stored.get(LAST_SOURCE_ANSWER):
            self.last_source_answer = dt_utils.parse_datetime(answered)
        # After a Reconfigure, the kept answer is about another group
        if stored.get("group") == self.group:
            await self.async_fetch_translations()  # the repair issue names the provider
            await self._async_update_group_listed(listed=stored.get("group_listed"))

    @override
    async def _async_update_data(self) -> None:
        """Ask the source, and use its answer while the entry still exists."""
        await self.async_fetch_translations()
        answer = await self._async_fetch()
        # The entry can be unloaded or removed while the source answers
        if self._shutdown_requested:
            return
        await self._async_use_answer(answer)

        # A source that dropped the group, often for one commit of a feed, has no
        # events for it: no change of the schedule until the group comes back
        if self.group_listed is not False:
            now = dt_utils.now()
            self.check_outage_data_changed(
                self.api.get_events(now, now + CHANGE_CHECK_WINDOW), now
            )
        await self._async_store_last_data()
        await self._async_after_update()

    async def _async_after_update(self) -> None:
        """
        Do more work at the end of a poll. Nothing by default.

        An unload or a removal can come while the last data saves, so a hook that
        writes checks _shutdown_requested first.
        """

    async def _async_fetch(self) -> Any:
        """Ask the source, and return its answer for _async_use_answer."""
        raise NotImplementedError

    async def _async_use_answer(self, answer: Any) -> None:
        """Keep whether the source answered, and what the answer says."""
        raise NotImplementedError

    def _source_data(self) -> dict | None:
        """Return the data of the source to keep across a restart, or None."""
        raise NotImplementedError

    def _restore_source_data(self, source: dict) -> None:
        """Give the kept data of the source back to the API client."""
        raise NotImplementedError

    def _last_data(self) -> dict | None:
        """Return the data to keep across a restart, or None without data to keep."""
        if (source := self._source_data()) is None:
            return None
        data = {
            "source": source,
            "group": self.group,
            "group_listed": self.group_listed,
            "outage_data_last_changed": (
                self.outage_data_last_changed.isoformat()
                if self.outage_data_last_changed
                else None
            ),
            LAST_SOURCE_ANSWER: (
                self.last_source_answer.isoformat() if self.last_source_answer else None
            ),
        }
        if self.group_listed is False and self._previous_outage_events is not None:
            data[OUTAGES_BEFORE_GAP] = [
                event.as_dict() for event in self._previous_outage_events
            ]
        return data

    async def _async_store_last_data(self, data: dict | None = None) -> None:
        """
        Keep the data, when it changed after the last save.

        Without data, the coordinator keeps its last data, as _last_data gives it.
        """
        if self._store is None:
            return
        if data is None:
            data = self._last_data()
        if data is None or data == self._stored:
            return
        if _without_answer_time(data) == _without_answer_time(self._stored):
            # Each call of async_delay_save moves the save later, so only one call waits
            self._waiting = data
            self._stored = data
            if not self._save_waits:
                self._save_waits = True
                self._store.async_delay_save(self._take_waiting, ANSWER_TIME_SAVE_DELAY)
            return
        # Before the write, so that an unload meanwhile does not write older data
        self._stored = data
        self._save_waits = False
        await self._store.async_save(data)

    def _take_waiting(self) -> dict:
        """Give the waiting save its data, at the moment when it writes."""
        self._save_waits = False
        return self._waiting

    @override
    async def async_shutdown(self) -> None:
        """Write a waiting save at unload, before a reload or a removal of the store."""
        await super().async_shutdown()
        if self._store is not None and self._save_waits and self._stored is not None:
            await self._store.async_save(self._stored)
            self._save_waits = False

    def _set_last_fetch_failed(self, *, failed: bool) -> None:
        """
        Keep whether the last fetch got no answer, and log each change once.

        The entities keep the last data meanwhile, so these two info lines
        tell when the source stopped answering and when it answered again.
        """
        if not failed:
            self.last_source_answer = dt_utils.utcnow()
        if failed == self.last_fetch_failed:
            return
        if failed:
            LOGGER.info(
                "The source of provider %s does not answer for group %s, "
                "so the entities keep the last schedule",
                self.provider_id,
                self.group,
            )
        else:
            LOGGER.info(
                "The source of provider %s answers again for group %s",
                self.provider_id,
                self.group,
            )
        self.last_fetch_failed = failed

    async def _async_update_group_listed(self, *, listed: bool | None) -> None:
        """
        Keep the last known answer whether the source lists the group.

        None keeps the last answer. A change logs one warning when the group goes,
        or one info when it comes back. A repair issue shows the missing group.
        """
        if listed is None or listed == self.group_listed:
            return

        provider = self.provider_id
        issue_id = group_not_listed_issue_id(self.config_entry.entry_id)
        if listed is False:
            LOGGER.warning(
                "The source of provider %s has no schedule for group %s, "
                "so the integration shows no outages for this group",
                provider,
                self.group,
            )
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_GROUP_NOT_LISTED,
                translation_placeholders={
                    "group": str(self.group),
                    "provider": " ".join(
                        filter(None, (self.region_name, self.provider_name))
                    ),
                    # The way to Reconfigure goes through the list of integrations
                    "integration": await async_integration_title(self.hass),
                },
            )
        elif self.group_listed is False:
            LOGGER.info(
                "The source of provider %s lists group %s again", provider, self.group
            )
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self.group_listed = listed

    async def async_fetch_translations(self) -> None:
        """Fetch translations."""
        self.translations = await async_get_translations(
            self.hass,
            self.hass.config.language,
            "common",
            [DOMAIN],
        )

    @property
    def event_name_map(self) -> dict:
        """Return a mapping of event names to translations."""
        raise NotImplementedError

    def _get_first_future_start(
        self,
        events: Sequence[PlannedOutageEvent | CalendarEvent],
    ) -> dt.date | dt.datetime | None:
        """Get the start time of the first future event."""
        now = dt_utils.as_local(dt_utils.now())
        # The date of an all-day event is a day in Kyiv
        now_date = now.astimezone(TZ_UA).date()
        # A date and a datetime cannot be compared, so the sort uses moments
        for event in sorted(events, key=start_moment):
            comparison_time = now_date if event.all_day else now
            if event.start > comparison_time:
                return event.start
        return None

    def _get_earliest_start_time(
        self,
        candidates: list[dt.date | dt.datetime | None],
    ) -> dt.date | dt.datetime | None:
        """Get the earliest start time from candidates, ignoring None values."""
        valid_candidates = [c for c in candidates if c is not None]
        return min(valid_candidates) if valid_candidates else None

    def _get_next_event_of_type(
        self, state_type: ConnectivityState | None = None
    ) -> CalendarEvent | None:
        """Get the next event of a specific type."""
        now = dt_utils.as_local(dt_utils.now())
        events = self.get_events_between(now, now + TIMEFRAME_TO_CHECK)

        # Filter by state type if specified
        if state_type is not None:
            events = [_ for _ in events if self._event_to_state(_) == state_type]

        # Find first future event
        start_time = self._get_first_future_start(events)
        if start_time is None:
            return None

        # Return the event with that start time
        for event in events:
            if event.start == start_time:
                return event
        return None

    @property
    def next_planned_outage(self) -> dt.date | dt.datetime | None:
        """Get the next planned outage time."""
        event = self._get_next_event_of_type(ConnectivityState.STATE_PLANNED_OUTAGE)
        return event.start if event else None

    @property
    def next_event(self) -> CalendarEvent | None:
        """Get the next event of any type."""
        return self._get_next_event_of_type(None)

    @property
    def next_connectivity(self) -> dt.date | dt.datetime | None:
        """Get next connectivity time."""
        current_event = self.get_current_event()
        current_state = self._event_to_state(current_event)

        # If currently in outage state, return when it ends
        if current_state == ConnectivityState.STATE_PLANNED_OUTAGE:
            return current_event.end if current_event else None

        # Otherwise, return the end of the next outage
        event = self._get_next_event_of_type(ConnectivityState.STATE_PLANNED_OUTAGE)
        return event.end if event else None

    @property
    def next_scheduled_outage(self) -> dt.date | dt.datetime | None:
        """Get the next scheduled or planned outage time, whichever is nearest."""
        now = dt_utils.as_local(dt_utils.now())

        # Get next scheduled outage using helper
        scheduled_events = self.get_scheduled_events_between(
            now, now + TIMEFRAME_TO_CHECK
        )
        next_scheduled = self._get_first_future_start(scheduled_events)

        # Get next planned outage
        next_planned = self.next_planned_outage

        # Return the earliest one using helper
        return self._get_earliest_start_time([next_scheduled, next_planned])

    @property
    def current_state(self) -> str | None:
        """
        Get the state, or None (unknown) while the source lists only other groups.

        Without a schedule, "normal" would claim that the power is on. Only data with
        groups, and for DTEK only fresh data, can tell that the group is missing.
        """
        if self.group_listed is False:
            return None
        event = self.get_current_event()
        return self._event_to_state(event)

    def tomorrow_schedule_at(self, now: dt.datetime) -> TomorrowSchedule | None:
        """
        Return the schedule of the day after now in Kyiv, or None without an answer.

        Only the source tells a day without outages from a day that it did not
        publish yet, because both days have no events.
        """
        day = now.astimezone(TZ_UA).date() + dt.timedelta(days=1)
        published = self.api.is_day_published(day)
        if published is None:
            return None
        if not published:
            return TomorrowSchedule.NOT_PUBLISHED
        day_start = dt.datetime.combine(day, dt.time.min, tzinfo=TZ_UA)
        types = {
            event.event_type
            for event in self.api.get_events(
                day_start, day_start + dt.timedelta(days=1)
            )
            if _overlaps_day(event, day)
        }
        if PlannedOutageEventType.EMERGENCY in types:
            return TomorrowSchedule.EMERGENCY
        if PlannedOutageEventType.DEFINITE in types:
            return TomorrowSchedule.OUTAGES
        return TomorrowSchedule.NO_OUTAGES

    @property
    def tomorrow_schedule(self) -> str | None:
        """Get the schedule of tomorrow, or None while the source lists other groups."""
        if self.group_listed is False:
            return None
        return self.tomorrow_schedule_at(dt_utils.now())

    @property
    def electricity_attributes(self) -> dict[str, str | None]:
        """Return the attributes of the electricity sensor that some sources give."""
        return {}

    @property
    def schedule_updated_on(self) -> dt.datetime | None:
        """Get the schedule last updated timestamp."""
        return self.api.get_updated_on()

    @property
    def region_name(self) -> str:
        """Get the configured region name."""
        raise NotImplementedError

    @property
    def provider_name(self) -> str:
        """Get the configured provider name."""
        raise NotImplementedError

    @property
    def provider(self) -> BaseProvider | None:
        """Get the configured provider; a Yasno entry has none without its region."""
        raise NotImplementedError

    def get_current_event(self) -> CalendarEvent | None:
        """Get the event at the present time."""
        return self.get_event_at(dt_utils.now())

    def get_event_at(self, at: dt.datetime) -> CalendarEvent | None:
        """Get the event at a given time."""
        event = self.api.get_current_event(at)
        return self._get_calendar_event(event)

    def get_events_between(
        self,
        start_date: dt.datetime,
        end_date: dt.datetime,
    ) -> list[CalendarEvent]:
        """Get all events."""
        events = self.api.get_events(start_date, end_date)
        output = [self._get_calendar_event(_) for _ in events]
        return [_ for _ in output if _]

    def get_scheduled_events_between(
        self,
        start_date: dt.datetime,
        end_date: dt.datetime,
    ) -> list[CalendarEvent]:
        """Get the scheduled outage events that overlap the range."""
        raise NotImplementedError

    def _get_calendar_event(
        self, event: PlannedOutageEvent | None
    ) -> CalendarEvent | None:
        """Transform a regular event into a CalendarEvent."""
        if not event:
            return None

        summary: str | None = self.event_name_map.get(event.event_type)
        if not summary:
            LOGGER.warning(
                "Couldn't get %s from %s. Please report this.",
                event.event_type,
                self.event_name_map,
            )
            # CalendarEvent refuses an event without a name
            summary = event.event_type.value

        # noinspection PyTypeChecker
        return CalendarEvent(
            summary=summary,
            start=event.start,
            end=event.end,
            description=event.event_type.value,
            uid=event.event_type.value,
        )

    def _get_scheduled_calendar_event(
        self, event: PlannedOutageEvent | None, *, rrule: str | None = None
    ) -> CalendarEvent | None:
        """Transform a scheduled event into a CalendarEvent."""
        if not event:
            return None

        # Use scheduled outage translation for scheduled events
        summary: str = (
            f"{self.translations.get(TRANSLATION_KEY_EVENT_SCHEDULED_OUTAGE, '')}"
            f"{self._group_str}"
        )
        summary = summary.strip()

        # noinspection PyTypeChecker
        return CalendarEvent(
            summary=summary,
            start=event.start,
            end=event.end,
            description=PlannedOutageEventType.SCHEDULED.value,
            uid=PlannedOutageEventType.SCHEDULED.value,
            rrule=rrule,  # Configurable recurrence rule
        )

    def _event_to_state(self, event: CalendarEvent | None) -> ConnectivityState | None:
        """Map event to connectivity state."""
        raise NotImplementedError

    def initialize_outage_data_tracking(
        self, current_events: list[PlannedOutageEvent]
    ) -> None:
        """
        Initialize outage tracking with current events.

        The time of the last change stays as it is: None, or the time that the
        store kept from the last run.
        """
        # Sort events for comparison. isoformat due to datetime and date objects
        sorted_current = sorted(
            current_events,
            key=lambda e: (e.start.isoformat(), e.end.isoformat(), e.event_type.value),
        )
        self._previous_outage_events = sorted_current

    def fire_event(self) -> None:
        """Fire event for data change."""
        # A Yasno entry has no provider while the regions request fails
        event_data = {
            "region_name": getattr(self.provider, "region_name", None),
            "region_id": getattr(self.provider, "region_id", None),
            "provider_id": getattr(self.provider, "id", None),
            "provider_name": getattr(self.provider, "name", None),
            "group": self.group,
            "last_data_change": self.outage_data_last_changed,
            "config_entry_id": self.config_entry.entry_id,
        }

        self.hass.bus.async_fire(EVENT_DATA_CHANGED, event_data)
        LOGGER.debug("Fired %s event for %s", EVENT_DATA_CHANGED, self.group)

    def check_outage_data_changed(
        self, current_events: list[PlannedOutageEvent], now: dt.datetime
    ) -> bool:
        """
        Check whether the outages that end after now changed, and record the time.

        An outage that ended since the last check is no change of the schedule.
        """
        # Sort events for comparison. isoformat due to datetime and date objects
        sorted_current = sorted(
            current_events,
            key=lambda e: (e.start.isoformat(), e.end.isoformat(), e.event_type.value),
        )

        if self._previous_outage_events is None:
            # First run - initialize tracking
            self.initialize_outage_data_tracking(sorted_current)
            return False

        previous = [e for e in self._previous_outage_events if _ends_after(e, now)]
        if sorted_current != previous:
            self._previous_outage_events = sorted_current
            self.outage_data_last_changed = dt_utils.now()
            LOGGER.debug("Outage data changed at %s", self.outage_data_last_changed)
            self.fire_event()
            return True

        return False

    @property
    def _group_str(self) -> str:
        """
        Postfix for CalendarEvent summaries.

        e.g. Scheduled Outage 3.1
        """
        return f" {self.group}"
