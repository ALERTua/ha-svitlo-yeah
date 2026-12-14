"""
The schedule of tomorrow: not published yet, without outages, or with outages.

Both days have no events, so only the source tells them apart.
"""

from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.svitlo_yeah.api.dtek.base import DtekAPIBase
from custom_components.svitlo_yeah.api.yasno import YasnoApi
from custom_components.svitlo_yeah.const import DOMAIN, YASNO_REGIONS_ENDPOINT
from custom_components.svitlo_yeah.models import TomorrowSchedule
from tests.helpers import (
    DTEK_KYIV_REGION_1_1,
    YASNO_KYIV,
    YASNO_KYIV_1_1,
    YASNO_PLANNED_URL,
    dtek_answers,
    kyiv_midnight,
)

pytestmark = pytest.mark.usefixtures("empty_yasno_region_cache")

NO_OUTAGE = {str(hour): "yes" for hour in range(1, 25)}
# No power from 10:00 to 12:00
AN_OUTAGE = {**NO_OUTAGE, "11": "no", "12": "no"}
# A Yasno outage from 10:00 to 12:00, in minutes of the day
YASNO_OUTAGE = [{"start": 600, "end": 720, "type": "Definite"}]


def _fact(*days: dict, group: str = "GPV1.1") -> dict:
    """Build a DTEK fact schedule: one hour map of the group for each day from today."""
    today = kyiv_midnight()
    data = {
        str(int((today + timedelta(days=offset)).timestamp())): {
            group: hours,
            "GPV9.9": NO_OUTAGE,
        }
        for offset, hours in enumerate(days)
    }
    return {
        "data": data,
        "update": datetime.now(UTC).strftime("%d.%m.%Y %H:%M"),
        "today": int(today.timestamp()),
    }


def _yasno(tomorrow_status: str | None = None, tomorrow_slots: list | None = None):
    """Build a Yasno answer of group 1.1: today without outages, and tomorrow."""
    today = kyiv_midnight()
    group = {
        "today": {"slots": [], "date": today.isoformat(), "status": "ScheduleApplies"},
        "updatedOn": today.isoformat(),
    }
    if tomorrow_status is not None:
        group["tomorrow"] = {
            "slots": tomorrow_slots or [],
            "date": (today + timedelta(days=1)).isoformat(),
            "status": tomorrow_status,
        }
    return {"1.1": group}


def _serve_dtek(aioclient_mock, fact: dict) -> None:
    aioclient_mock.clear_requests()
    dtek_answers(aioclient_mock, fact)


def _serve_yasno(aioclient_mock, answer: dict) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(YASNO_REGIONS_ENDPOINT, json=[YASNO_KYIV])
    aioclient_mock.get(YASNO_PLANNED_URL, json=answer)


async def _set_up(hass, data: dict) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _refresh(hass, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def _unload(hass, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _state(hass, entry: MockConfigEntry) -> str | None:
    """Return the schedule of tomorrow, an attribute of the electricity sensor."""
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_electricity"
    )
    return hass.states.get(entity_id).attributes["tomorrow_schedule"]


def test_dtek_day_of_the_fact_is_published():
    """A feed adds a day only when the provider publishes it, also without outages."""
    api = DtekAPIBase("1.1")
    api.data = _fact(AN_OUTAGE, NO_OUTAGE)
    today = kyiv_midnight().date()

    assert api.is_day_published(today) is True
    assert api.is_day_published(today + timedelta(days=1)) is True
    assert api.is_day_published(today + timedelta(days=2)) is False


@pytest.mark.parametrize(
    ("data", "group"),
    [
        (lambda: None, "1.1"),
        (lambda: {"data": []}, "1.1"),
        (lambda: _fact(NO_OUTAGE, NO_OUTAGE), None),
        # Tomorrow lists only other groups
        (lambda: _fact(NO_OUTAGE, NO_OUTAGE, group="GPV1.2"), "1.1"),
    ],
    ids=["no_data", "no_fact_days", "no_group", "day_without_the_group"],
)
def test_dtek_cannot_tell_without_the_day_of_the_group(data, group):
    """Without fact days, a group, or the group in the day, the answer is None."""
    api = DtekAPIBase(group)
    # Built in the test, so that its days are the days of the test
    api.data = data()

    assert api.is_day_published(kyiv_midnight().date() + timedelta(days=1)) is None


@pytest.mark.parametrize(
    ("status", "published"),
    [
        ("WaitingForSchedule", False),
        ("ScheduleApplies", True),
        ("EmergencyShutdowns", True),
        ("SomethingNew", None),
        (None, False),
    ],
    ids=["waiting", "applies", "emergency", "unknown_status", "no_tomorrow"],
)
async def test_yasno_status_of_the_day_tells_whether_published(hass, status, published):
    """Yasno waits for the schedule, gives it, or says nothing of the day."""
    api = YasnoApi(hass, 25, 902, "1.1")
    api.planned_outage_data = _yasno(status)

    assert api.is_day_published(kyiv_midnight().date() + timedelta(days=1)) is published


async def test_yasno_cannot_tell_without_the_group(hass):
    """Without the data of the group, the answer is None."""
    api = YasnoApi(hass, 25, 902, "1.1")
    assert api.is_day_published(kyiv_midnight().date()) is None
    api.planned_outage_data = {"2.1": _yasno("ScheduleApplies")["1.1"]}
    assert api.is_day_published(kyiv_midnight().date()) is None


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        ((NO_OUTAGE,), TomorrowSchedule.NOT_PUBLISHED),
        ((AN_OUTAGE, NO_OUTAGE), TomorrowSchedule.NO_OUTAGES),
        ((NO_OUTAGE, AN_OUTAGE), TomorrowSchedule.OUTAGES),
    ],
    ids=["not_published", "no_outages", "outages"],
)
async def test_dtek_shows_the_schedule_of_tomorrow(
    hass, aioclient_mock, freezer, days, expected
):
    """An outage of today is no outage of tomorrow."""
    freezer.move_to(kyiv_midnight() + timedelta(hours=9))
    _serve_dtek(aioclient_mock, _fact(*days))
    entry = await _set_up(hass, DTEK_KYIV_REGION_1_1)

    assert _state(hass, entry) == expected
    await _unload(hass, entry)


async def test_dtek_outage_over_midnight_is_an_outage_of_tomorrow(
    hass, aioclient_mock, freezer
):
    """An outage from 23:00 that goes on after midnight takes a part of tomorrow."""
    freezer.move_to(kyiv_midnight() + timedelta(hours=9))
    _serve_dtek(
        aioclient_mock, _fact({**NO_OUTAGE, "24": "no"}, {**NO_OUTAGE, "1": "no"})
    )
    entry = await _set_up(hass, DTEK_KYIV_REGION_1_1)

    assert _state(hass, entry) == TomorrowSchedule.OUTAGES
    await _unload(hass, entry)


@pytest.mark.parametrize(
    ("status", "slots", "expected"),
    [
        # The slots of a day that waits are the weekly schedule, not outages
        ("WaitingForSchedule", YASNO_OUTAGE, TomorrowSchedule.NOT_PUBLISHED),
        ("ScheduleApplies", [], TomorrowSchedule.NO_OUTAGES),
        (
            "ScheduleApplies",
            [{"start": 0, "end": 1440, "type": "NotPlanned"}],
            TomorrowSchedule.NO_OUTAGES,
        ),
        ("ScheduleApplies", YASNO_OUTAGE, TomorrowSchedule.OUTAGES),
        ("EmergencyShutdowns", [], TomorrowSchedule.EMERGENCY),
    ],
    ids=["waiting", "no_slots", "not_planned", "outage", "emergency"],
)
async def test_yasno_shows_the_schedule_of_tomorrow(
    hass, aioclient_mock, freezer, status, slots, expected
):
    """Each status of tomorrow gives its state."""
    freezer.move_to(kyiv_midnight() + timedelta(hours=9))
    _serve_yasno(aioclient_mock, _yasno(status, slots))
    entry = await _set_up(hass, YASNO_KYIV_1_1)

    assert _state(hass, entry) == expected
    await _unload(hass, entry)


async def test_none_while_the_source_lists_other_groups(hass, aioclient_mock):
    """Without a schedule of the group, the attribute claims nothing."""
    _serve_dtek(aioclient_mock, _fact(NO_OUTAGE, NO_OUTAGE, group="GPV1.2"))
    entry = await _set_up(hass, DTEK_KYIV_REGION_1_1)

    assert entry.runtime_data.group_listed is False
    assert _state(hass, entry) is None
    await _unload(hass, entry)


async def test_tomorrow_is_a_new_day_after_midnight(hass, aioclient_mock, freezer):
    """After midnight, tomorrow is a new day that is not published yet."""
    freezer.move_to(kyiv_midnight() + timedelta(hours=23, minutes=30))
    _serve_dtek(aioclient_mock, _fact(NO_OUTAGE, NO_OUTAGE))
    entry = await _set_up(hass, DTEK_KYIV_REGION_1_1)
    assert _state(hass, entry) == TomorrowSchedule.NO_OUTAGES

    freezer.move_to(kyiv_midnight() + timedelta(days=1, minutes=30))
    # The day that was tomorrow is today
    _serve_dtek(aioclient_mock, _fact(NO_OUTAGE))
    await _refresh(hass, entry)

    assert _state(hass, entry) == TomorrowSchedule.NOT_PUBLISHED
    await _unload(hass, entry)
