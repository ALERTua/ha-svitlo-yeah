"""
A Yasno entry shows the DTEK hours of an emergency day as scheduled outages.

AGENTS.md tells why, in «DTEK hours of a Yasno emergency».
"""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from aiohttp import ClientError
from pytest_homeassistant.common import MockConfigEntry, async_capture_events

from custom_components.svitlo_yeah.const import (
    CONF_GROUP,
    CONF_PROVIDER,
    CONF_PROVIDER_TYPE,
    CONF_REGION,
    DOMAIN,
    DTEK_PROVIDER_URLS,
    EVENT_DATA_CHANGED,
    PROVIDER_TYPE_YASNO,
    TZ_UA,
    YASNO_PLANNED_OUTAGES_ENDPOINT,
    YASNO_REGIONS_ENDPOINT,
)
from custom_components.svitlo_yeah.coordinator.coordinator import store_key
from custom_components.svitlo_yeah.models import ConnectivityState
from tests.helpers import YASNO_KYIV, YASNO_KYIV_1_1, YASNO_PLANNED_URL

if TYPE_CHECKING:
    from homeassistant.components.calendar import CalendarEvent

pytestmark = pytest.mark.usefixtures("empty_yasno_region_cache")

MONDAY = datetime(2026, 10, 5, tzinfo=TZ_UA)
TUESDAY = MONDAY + timedelta(days=1)
WEDNESDAY = MONDAY + timedelta(days=2)
NOW = MONDAY + timedelta(hours=12)

EMERGENCY = "EmergencyShutdowns"
APPLIES = "ScheduleApplies"
WAITING = "WaitingForSchedule"

YASNO_DNIPRO = {
    "id": 3,
    "value": "Дніпро",
    "dsos": [{"id": 301, "name": "ДнЕМ"}, {"id": 303, "name": "ЦЕК"}],
}
# Group 1.1 has no power from 08:00 to 10:00 and from 20:00 on
MONDAY_HOURS = dict.fromkeys(("9", "10", "21", "22", "23", "24"), "no")
# and until 03:00 on the next day
TUESDAY_HOURS = dict.fromkeys(("1", "2", "3"), "no")


def _dnipro_entry(dso_id: int) -> dict:
    """Return the data of an entry of a Dnipro provider, group 1.1."""
    return {
        CONF_PROVIDER_TYPE: PROVIDER_TYPE_YASNO,
        CONF_REGION: 3,
        CONF_PROVIDER: dso_id,
        CONF_GROUP: "1.1",
    }


def _yasno(today: str, tomorrow: str = WAITING, slots: tuple = ()) -> dict:
    """Build a Yasno answer for group 1.1 with these statuses, and slots tomorrow."""
    return {
        "1.1": {
            "today": {"slots": [], "date": MONDAY.isoformat(), "status": today},
            "tomorrow": {
                "slots": list(slots),
                "date": TUESDAY.isoformat(),
                "status": tomorrow,
            },
            "updatedOn": MONDAY.isoformat(),
        }
    }


def _dtek(monday: dict = MONDAY_HOURS, tuesday: dict | None = None) -> dict:
    """Build an answer of a DTEK feed in the form of its backup source."""
    days = {str(int(MONDAY.timestamp())): {"GPV1.1": monday}}
    if tuesday is not None:
        days[str(int(TUESDAY.timestamp()))] = {"GPV1.1": tuesday}
    return {"fact": {"data": days, "update": None}, "preset": {}}


def _serve(
    aioclient_mock,
    yasno: dict,
    dtek: dict | None,
    *,
    source: str = "kyiv",
    planned_url: str = YASNO_PLANNED_URL,
) -> None:
    """Serve these answers from now on; a DTEK feed without an answer fails."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(YASNO_REGIONS_ENDPOINT, json=[YASNO_KYIV, YASNO_DNIPRO])
    aioclient_mock.get(planned_url, json=yasno)
    for url in DTEK_PROVIDER_URLS[source]:
        if dtek is None:
            aioclient_mock.get(url, exc=ClientError())
        else:
            aioclient_mock.get(url, json=dtek)


def _dtek_requests(aioclient_mock) -> int:
    """Return how many requests went to a DTEK feed."""
    feeds = {url for urls in DTEK_PROVIDER_URLS.values() for url in urls}
    return sum(str(call[1]) in feeds for call in aioclient_mock.mock_calls)


async def _set_up(hass, data: dict) -> MockConfigEntry:
    """Set up an entry with this data."""
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _unload(hass, entry: MockConfigEntry) -> None:
    """Unload the entry, so that no timer of it outlives the test."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _in_kyiv(events: list[CalendarEvent]) -> list[tuple[str, str]]:
    """Return the start and the end of each event, as the clock in Kyiv shows them."""
    return [
        (
            event.start.astimezone(TZ_UA).strftime("%d.%m %H:%M"),
            event.end.astimezone(TZ_UA).strftime("%d.%m %H:%M"),
        )
        for event in events
    ]


def _scheduled(
    entry: MockConfigEntry, start: datetime = MONDAY, end: datetime = WEDNESDAY
) -> list[tuple[str, str]]:
    """Return the scheduled outages of the entry in the range."""
    return _in_kyiv(entry.runtime_data.get_scheduled_events_between(start, end))


MONDAY_OUTAGES = [("05.10 08:00", "05.10 10:00"), ("05.10 20:00", "06.10 00:00")]


@pytest.mark.parametrize("time_zone", ["Europe/Kyiv", "America/New_York", "Asia/Tokyo"])
async def test_emergency_day_has_the_dtek_hours_as_scheduled(
    hass, aioclient_mock, freezer, time_zone
):
    """Only the scheduled entities get the hours; the emergency stays as it is."""
    await hass.config.async_set_time_zone(time_zone)
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(EMERGENCY), _dtek())

    entry = await _set_up(hass, YASNO_KYIV_1_1)

    coordinator = entry.runtime_data
    assert _scheduled(entry) == MONDAY_OUTAGES
    assert coordinator.next_scheduled_outage == MONDAY + timedelta(hours=20)
    # The schedule does not apply, so nothing says that it will happen
    assert coordinator.current_state == ConnectivityState.STATE_EMERGENCY
    planned = coordinator.get_events_between(MONDAY, WEDNESDAY)
    assert [(e.start, e.end) for e in planned] == [(MONDAY.date(), TUESDAY.date())]
    assert coordinator.next_planned_outage is None
    assert coordinator.next_connectivity is None
    await _unload(hass, entry)


async def test_dnem_reads_the_dnipro_feed(hass, aioclient_mock, freezer):
    """The groups of DnEM are those of the Dnipro feed."""
    freezer.move_to(NOW)
    planned_url = YASNO_PLANNED_OUTAGES_ENDPOINT.format(region_id=3, dso_id=301)
    _serve(
        aioclient_mock,
        _yasno(EMERGENCY),
        _dtek(),
        source="dnipro",
        planned_url=planned_url,
    )

    entry = await _set_up(hass, _dnipro_entry(301))

    assert _scheduled(entry) == MONDAY_OUTAGES
    await _unload(hass, entry)


async def test_cek_gets_no_hours_of_another_company(hass, aioclient_mock, freezer):
    """The Dnipro feed has a group 1.1 too, but it is not the group 1.1 of CEK."""
    freezer.move_to(NOW)
    planned_url = YASNO_PLANNED_OUTAGES_ENDPOINT.format(region_id=3, dso_id=303)
    _serve(
        aioclient_mock,
        _yasno(EMERGENCY),
        _dtek(),
        source="dnipro",
        planned_url=planned_url,
    )

    entry = await _set_up(hass, _dnipro_entry(303))

    assert entry.runtime_data.current_state == ConnectivityState.STATE_EMERGENCY
    assert _scheduled(entry) == []
    assert _dtek_requests(aioclient_mock) == 0
    await _unload(hass, entry)


async def test_no_emergency_asks_no_dtek_source(hass, aioclient_mock, freezer):
    """Without an emergency day, Yasno gives the hours itself."""
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(APPLIES), _dtek())

    entry = await _set_up(hass, YASNO_KYIV_1_1)

    assert _scheduled(entry) == []
    assert _dtek_requests(aioclient_mock) == 0
    await _unload(hass, entry)


async def test_silent_dtek_source_keeps_the_last_hours(hass, aioclient_mock, freezer):
    """The hours stay across a failed request and a restart, and nothing fails."""
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(EMERGENCY), _dtek())
    entry = await _set_up(hass, YASNO_KYIV_1_1)

    _serve(aioclient_mock, _yasno(EMERGENCY), None)
    await entry.runtime_data.async_refresh()

    assert _dtek_requests(aioclient_mock) == 1
    assert _scheduled(entry) == MONDAY_OUTAGES
    assert entry.runtime_data.last_fetch_failed is False
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _scheduled(entry) == MONDAY_OUTAGES
    await _unload(hass, entry)


async def test_dtek_source_that_never_answered_gives_no_hours(
    hass, aioclient_mock, freezer
):
    """The entry loads and shows the emergency also without the DTEK source."""
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(EMERGENCY), None)

    entry = await _set_up(hass, YASNO_KYIV_1_1)

    assert entry.runtime_data.current_state == ConnectivityState.STATE_EMERGENCY
    assert entry.runtime_data.last_fetch_failed is False
    assert _scheduled(entry) == []
    await _unload(hass, entry)


async def test_kept_dtek_hours_of_another_shape_do_not_stop_the_setup(
    hass, aioclient_mock, freezer, hass_storage
):
    """A kept schedule that the parser cannot read is no kept schedule."""
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(EMERGENCY), _dtek())
    entry = await _set_up(hass, YASNO_KYIV_1_1)
    await _unload(hass, entry)
    kept = hass_storage[store_key(entry.entry_id)]["data"]["source"]
    assert "dtek_fact" in kept
    kept["dtek_fact"]["data"] = {str(int(MONDAY.timestamp())): {"GPV1.1": ["no"]}}

    _serve(aioclient_mock, _yasno(EMERGENCY), None)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.runtime_data.current_state == ConnectivityState.STATE_EMERGENCY
    assert _scheduled(entry) == []
    await _unload(hass, entry)


async def test_end_of_the_emergency_removes_the_dtek_hours(
    hass, aioclient_mock, freezer, hass_storage
):
    """When Yasno gives its schedule again, the entry shows and keeps only it."""
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(EMERGENCY), _dtek())
    entry = await _set_up(hass, YASNO_KYIV_1_1)

    _serve(aioclient_mock, _yasno(APPLIES), _dtek())
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert entry.runtime_data.current_state == ConnectivityState.STATE_NORMAL
    assert _scheduled(entry) == []
    assert "dtek_fact" not in hass_storage[store_key(entry.entry_id)]["data"]["source"]
    await _unload(hass, entry)


async def test_new_dtek_hours_are_no_change_of_the_schedule(
    hass, aioclient_mock, freezer
):
    """The event about a new schedule follows Yasno, the source of the entry."""
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(EMERGENCY), _dtek())
    entry = await _set_up(hass, YASNO_KYIV_1_1)
    changes = async_capture_events(hass, EVENT_DATA_CHANGED)

    _serve(aioclient_mock, _yasno(EMERGENCY), _dtek({"15": "no"}))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert _scheduled(entry) == [("05.10 14:00", "05.10 15:00")]
    assert changes == []
    await _unload(hass, entry)


async def test_two_emergency_days_keep_an_outage_across_midnight_whole(
    hass, aioclient_mock, freezer
):
    """An outage from 20:00 to 03:00 is one outage, not two that touch at midnight."""
    freezer.move_to(MONDAY + timedelta(hours=21))
    _serve(aioclient_mock, _yasno(EMERGENCY, EMERGENCY), _dtek(tuesday=TUESDAY_HOURS))

    entry = await _set_up(hass, YASNO_KYIV_1_1)

    assert _scheduled(entry) == [
        ("05.10 08:00", "05.10 10:00"),
        ("05.10 20:00", "06.10 03:00"),
    ]
    # The midnight is no start of a next outage
    assert entry.runtime_data.next_scheduled_outage is None
    await _unload(hass, entry)


async def test_dtek_hours_end_with_the_emergency_day(hass, aioclient_mock, freezer):
    """Yasno gives the hours of tomorrow itself, so the DTEK hours stop at midnight."""
    freezer.move_to(NOW)
    slots = ({"start": 60, "end": 120, "type": "Definite"},)
    _serve(
        aioclient_mock,
        _yasno(EMERGENCY, APPLIES, slots),
        _dtek(tuesday=TUESDAY_HOURS),
    )

    entry = await _set_up(hass, YASNO_KYIV_1_1)

    assert _scheduled(entry) == MONDAY_OUTAGES
    # A range after the emergency day has none of its hours
    assert _scheduled(entry, TUESDAY + timedelta(hours=1)) == []
    timed = [
        event
        for event in entry.runtime_data.get_events_between(MONDAY, WEDNESDAY)
        if not event.all_day
    ]
    assert _in_kyiv(timed) == [("06.10 01:00", "06.10 02:00")]
    await _unload(hass, entry)


async def test_emergency_only_tomorrow(hass, aioclient_mock, freezer):
    """The hours of tomorrow show, and today stays as Yasno gives it."""
    freezer.move_to(NOW)
    _serve(aioclient_mock, _yasno(APPLIES, EMERGENCY), _dtek(tuesday=TUESDAY_HOURS))

    entry = await _set_up(hass, YASNO_KYIV_1_1)

    assert entry.runtime_data.current_state == ConnectivityState.STATE_NORMAL
    assert _scheduled(entry) == [("06.10 00:00", "06.10 03:00")]
    await _unload(hass, entry)
