"""
The last data of an entry stays across a restart.

AGENTS.md tells why, in «Old states until new data».
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_utils
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
)
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMockResponse,
)

from custom_components.svitlo_yeah.api.yasno import YasnoApi
from custom_components.svitlo_yeah.const import (
    DOMAIN,
    EVENT_DATA_CHANGED,
    YASNO_REGIONS_ENDPOINT,
)
from custom_components.svitlo_yeah.coordinator.coordinator import (
    STORE_VERSION,
    group_not_listed_issue_id,
    store_key,
)
from custom_components.svitlo_yeah.models import ConnectivityState
from tests.helpers import (
    DTEK_KYIV_REGION_1_1,
    KYIV_REGION_URLS,
    PROVIDERS,
    YASNO_KYIV,
    YASNO_KYIV_1_1,
    YASNO_PLANNED_URL,
    dtek_answers,
    fact_with_an_outage_today,
    kyiv_midnight,
    yasno_outage_all_day_today,
)

pytestmark = pytest.mark.usefixtures("empty_yasno_region_cache")


def _kept(source: dict, **fields) -> dict:
    """Wrap the kept data of an entry in the envelope of the store."""
    return {
        "version": STORE_VERSION,
        "minor_version": 1,
        "key": "",
        "data": {
            "source": source,
            "group": "1.1",
            "group_listed": True,
            "outage_data_last_changed": None,
            **fields,
        },
    }


async def _set_up(hass, entry: MockConfigEntry):
    """Set up the entry and return its coordinator."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry.runtime_data


async def _unload(hass, entry: MockConfigEntry) -> None:
    """Unload the entry, so that no timer of it outlives the test."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_fresh_dtek_data_goes_into_the_store(hass, aioclient_mock, hass_storage):
    """A fresh DTEK schedule is kept for the next start of Home Assistant."""
    fact = fact_with_an_outage_today(datetime.now(UTC))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(url, json={"fact": fact, "preset": {}})
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)

    coordinator = await _set_up(hass, entry)

    assert coordinator.current_state == ConnectivityState.STATE_PLANNED_OUTAGE
    kept = hass_storage[store_key(entry.entry_id)]["data"]
    assert kept["source"] == {"fact": fact, "preset": {}}
    assert (kept["group"], kept["group_listed"]) == ("1.1", True)
    await _unload(hass, entry)


@pytest.mark.parametrize(
    "kept",
    [
        {"version": STORE_VERSION + 1, "minor_version": 1, "data": {"source": {}}},
        {"version": STORE_VERSION, "minor_version": 1, "data": {"group": "1.1"}},
    ],
    ids=["newer_version", "no_source"],
)
async def test_unreadable_store_does_not_stop_the_setup(
    hass, aioclient_mock, hass_storage, caplog, kept
):
    """A kept store that this version cannot read is skipped, and the source answers."""
    dtek_answers(aioclient_mock, fact_with_an_outage_today(datetime.now(UTC)))
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = {**kept, "key": store_key(entry.entry_id)}

    coordinator = await _set_up(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert coordinator.current_state == ConnectivityState.STATE_PLANNED_OUTAGE
    assert "cannot be read" in caplog.text
    # The fresh data replaces the store that could not be read
    assert hass_storage[store_key(entry.entry_id)]["version"] == STORE_VERSION
    assert "source" in hass_storage[store_key(entry.entry_id)]["data"]
    await _unload(hass, entry)


async def test_stale_dtek_data_stays_out_of_the_store(
    hass, aioclient_mock, hass_storage
):
    """A new entry with an outdated source keeps nothing, as it uses nothing."""
    fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(days=30))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(url, json={"fact": fact, "preset": {}})
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)

    coordinator = await _set_up(hass, entry)

    assert coordinator.current_state == ConnectivityState.STATE_NORMAL
    assert store_key(entry.entry_id) not in hass_storage
    await _unload(hass, entry)


async def test_schedule_without_an_update_time_keeps_the_weekly_schedule(
    hass, aioclient_mock, hass_storage
):
    """The backup of a feed gives the day, but no update time and no weekly hours."""
    weekly = {"data": {"GPV1.1": {str(day): {"10": "maybe"} for day in range(1, 8)}}}
    old_fact = {"data": {}, "update": "01.01.2026 00:00"}
    fact = fact_with_an_outage_today(datetime.now(UTC)) | {"update": None}
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(
            url, json={"fact": fact, "preset": {"data": {"GPV1.1": {"1": {}}}}}
        )
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = _kept(
        {"fact": old_fact, "preset": weekly}
    )

    coordinator = await _set_up(hass, entry)

    assert coordinator.current_state == ConnectivityState.STATE_PLANNED_OUTAGE
    assert coordinator.schedule_updated_on is None
    assert coordinator.last_fetch_failed is False
    now = dt_utils.now()
    assert coordinator.get_scheduled_events_between(now, now + timedelta(days=7))
    kept = hass_storage[store_key(entry.entry_id)]["data"]
    assert kept["source"] == {"fact": fact, "preset": weekly}
    await _unload(hass, entry)


async def test_restart_without_an_answer_shows_the_kept_schedule(
    hass, aioclient_mock, hass_storage
):
    """After a restart, the kept schedule gives the old states until an answer comes."""
    fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(hours=2))
    # Group 1.1 has no power all day on each day of the week
    all_day = {str(hour): "no" for hour in range(1, 25)}
    preset = {"data": {"GPV1.1": {str(day): all_day for day in range(1, 8)}}}
    changed = dt_utils.now() - timedelta(hours=3)
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(url, exc=ClientError())
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = _kept(
        {"fact": fact, "preset": preset}, outage_data_last_changed=changed.isoformat()
    )

    coordinator = await _set_up(hass, entry)

    assert coordinator.current_state == ConnectivityState.STATE_PLANNED_OUTAGE
    assert coordinator.schedule_updated_on is not None
    assert coordinator.outage_data_last_changed == changed
    now = dt_utils.now()
    assert coordinator.get_scheduled_events_between(now, now + timedelta(days=1))
    await _unload(hass, entry)


async def test_restart_without_an_answer_keeps_the_missing_group(
    hass, aioclient_mock, hass_storage
):
    """After a restart, a group that the source lacked stays missing until an answer."""
    fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(hours=2))
    dtek_answers(aioclient_mock)
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = _kept(
        {"fact": fact, "preset": {}}, group_listed=False
    )

    coordinator = await _set_up(hass, entry)

    assert coordinator.group_listed is False
    assert coordinator.current_state is None
    issue_id = group_not_listed_issue_id(entry.entry_id)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders["provider"] == "Kyiv Oblast"
    await _unload(hass, entry)


async def test_the_same_answer_writes_no_store_again(
    hass, aioclient_mock, hass_storage
):
    """The store changes only with the data: the same answer writes nothing."""
    dtek_answers(aioclient_mock, fact_with_an_outage_today(datetime.now(UTC)))
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    coordinator = await _set_up(hass, entry)
    assert store_key(entry.entry_id) in hass_storage

    with patch.object(
        coordinator._store, "async_save", wraps=coordinator._store.async_save
    ) as save:
        await coordinator.async_refresh()
        await coordinator.async_refresh()

    assert save.call_count == 0
    await _unload(hass, entry)


async def test_kept_answer_about_another_group_is_not_used(
    hass, aioclient_mock, hass_storage
):
    """After a Reconfigure, the kept answer about the old group raises no issue."""
    fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(hours=2))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(url, exc=ClientError())
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = _kept(
        {"fact": fact, "preset": {}}, group="7.1", group_listed=False
    )

    coordinator = await _set_up(hass, entry)

    assert coordinator.group_listed is None
    issue_id = group_not_listed_issue_id(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    await _unload(hass, entry)


async def test_yasno_data_goes_into_the_store(hass, aioclient_mock, hass_storage):
    """The Yasno planned outages and the region are kept for the next start."""
    outage = yasno_outage_all_day_today()
    aioclient_mock.get(YASNO_REGIONS_ENDPOINT, json=[YASNO_KYIV])
    aioclient_mock.get(YASNO_PLANNED_URL, json=outage)
    entry = MockConfigEntry(domain=DOMAIN, data=YASNO_KYIV_1_1)
    entry.add_to_hass(hass)

    coordinator = await _set_up(hass, entry)

    assert coordinator.current_state == ConnectivityState.STATE_PLANNED_OUTAGE
    kept = hass_storage[store_key(entry.entry_id)]["data"]
    assert kept["source"] == {"planned_outage_data": outage, "region": YASNO_KYIV}
    await _unload(hass, entry)


async def test_yasno_restart_without_an_answer_shows_the_kept_schedule(
    hass, aioclient_mock, hass_storage
):
    """After a restart, Yasno shows the kept outage, and the device keeps its name."""
    aioclient_mock.get(YASNO_REGIONS_ENDPOINT, exc=ClientError())
    aioclient_mock.get(YASNO_PLANNED_URL, exc=ClientError())
    entry = MockConfigEntry(domain=DOMAIN, data=YASNO_KYIV_1_1)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = _kept(
        {"planned_outage_data": yasno_outage_all_day_today(), "region": YASNO_KYIV}
    )

    coordinator = await _set_up(hass, entry)

    assert coordinator.current_state == ConnectivityState.STATE_PLANNED_OUTAGE
    assert (coordinator.region_name, coordinator.provider_name) == ("Київ", "ДТЕК")
    # The kept region names only this device, the config flow still asks Yasno
    assert YasnoApi._regions is None
    await _unload(hass, entry)


async def test_yasno_names_of_the_source_win_over_the_kept_region(
    hass, aioclient_mock, hass_storage
):
    """After a restart, the names that Yasno gives now name the device and are kept."""
    old_region = {
        "id": 25,
        "value": "Київ (стара назва)",
        "dsos": [{"id": 902, "name": "Стара назва"}],
    }
    aioclient_mock.get(YASNO_REGIONS_ENDPOINT, json=[YASNO_KYIV])
    aioclient_mock.get(YASNO_PLANNED_URL, json=yasno_outage_all_day_today())
    entry = MockConfigEntry(domain=DOMAIN, data=YASNO_KYIV_1_1)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = _kept(
        {"planned_outage_data": yasno_outage_all_day_today(), "region": old_region}
    )

    coordinator = await _set_up(hass, entry)

    assert (coordinator.region_name, coordinator.provider_name) == ("Київ", "ДТЕК")
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device is not None
    assert device.name == "Київ ДТЕК 1.1"
    kept = hass_storage[store_key(entry.entry_id)]["data"]["source"]["region"]
    assert kept == YASNO_KYIV
    await _unload(hass, entry)


async def test_yasno_regions_that_come_later_name_the_provider(hass, aioclient_mock):
    """When the regions request fails at the start, a later answer gives the names."""
    aioclient_mock.get(YASNO_REGIONS_ENDPOINT, exc=ClientError())
    aioclient_mock.get(YASNO_PLANNED_URL, json=yasno_outage_all_day_today())
    entry = MockConfigEntry(domain=DOMAIN, data=YASNO_KYIV_1_1)
    entry.add_to_hass(hass)
    coordinator = await _set_up(hass, entry)
    assert (coordinator.region_name, coordinator.provider_name) == ("", "")

    aioclient_mock.clear_requests()
    aioclient_mock.get(YASNO_REGIONS_ENDPOINT, json=[YASNO_KYIV])
    aioclient_mock.get(YASNO_PLANNED_URL, json=yasno_outage_all_day_today())
    await coordinator.async_refresh()

    assert (coordinator.region_name, coordinator.provider_name) == ("Київ", "ДТЕК")
    await _unload(hass, entry)


def _dtek_restart(mock, *, changed: bool) -> tuple[dict, dict, str]:
    """Keep a DTEK outage all day; serve it again, or power all day."""
    fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(hours=1))
    ((day, groups),) = fact["data"].items()
    no_outage = {**groups, "GPV1.1": dict.fromkeys(groups["GPV1.1"], "yes")}
    dtek_answers(mock, {**fact, "data": {day: no_outage}} if changed else fact)
    return DTEK_KYIV_REGION_1_1, {"fact": fact, "preset": {}}, "1.1"


def _yasno_restart(mock, *, changed: bool) -> tuple[dict, dict, str]:
    """
    Keep Yasno outages all day today and late tomorrow.

    Serve them again, or no outage today. The outage of tomorrow starts more
    than 24 hours after 09:00 today.
    """
    tomorrow = kyiv_midnight() + timedelta(days=1)
    late_tomorrow = {
        "slots": [{"start": 1320, "end": 1440, "type": "Definite"}],
        "date": tomorrow.isoformat(),
        "status": "ScheduleApplies",
    }
    outage = yasno_outage_all_day_today()
    outage["1.1"]["tomorrow"] = late_tomorrow
    served = yasno_outage_all_day_today()
    served["1.1"]["tomorrow"] = late_tomorrow
    if changed:
        served["1.1"]["today"]["slots"] = []
    mock.get(YASNO_REGIONS_ENDPOINT, json=[YASNO_KYIV])
    mock.get(YASNO_PLANNED_URL, json=served)
    source = {"planned_outage_data": outage, "region": YASNO_KYIV}
    return YASNO_KYIV_1_1, source, "1.1"


@pytest.mark.parametrize("changed", [True, False], ids=["changed", "same"])
@pytest.mark.parametrize(
    "restart",
    [_dtek_restart, _yasno_restart],
    ids=["dtek", "yasno"],
)
async def test_first_answer_after_a_restart_is_compared_with_the_kept_schedule(
    hass, aioclient_mock, hass_storage, freezer, restart, changed
):
    """
    A schedule that changed while Home Assistant was down fires one event.

    The same schedule fires none and keeps the kept time of the last change.
    """
    freezer.move_to(kyiv_midnight() + timedelta(hours=9))
    data, source, group = restart(aioclient_mock, changed=changed)
    kept_change = dt_utils.now() - timedelta(days=2)
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    hass_storage[store_key(entry.entry_id)] = _kept(
        source, group=group, outage_data_last_changed=kept_change.isoformat()
    )
    changes = async_capture_events(hass, EVENT_DATA_CHANGED)

    coordinator = await _set_up(hass, entry)

    assert len(changes) == int(changed)
    assert (coordinator.outage_data_last_changed != kept_change) is changed
    kept = hass_storage[store_key(entry.entry_id)]["data"]
    assert kept["outage_data_last_changed"] == (
        coordinator.outage_data_last_changed.isoformat()
    )
    await _unload(hass, entry)


async def test_new_entry_without_an_answer_keeps_nothing(
    hass, aioclient_mock, hass_storage
):
    """A new entry whose source does not answer has nothing to keep."""
    for url in (YASNO_REGIONS_ENDPOINT, YASNO_PLANNED_URL):
        aioclient_mock.get(url, exc=ClientError())
    entry = MockConfigEntry(domain=DOMAIN, data=YASNO_KYIV_1_1)
    entry.add_to_hass(hass)

    await _set_up(hass, entry)

    assert store_key(entry.entry_id) not in hass_storage
    await _unload(hass, entry)


def _late_dtek_answer(mock, answer) -> None:
    """Serve DTEK with an answer that waits; it lacks group 1.1 of the entry."""
    today = int(kyiv_midnight().timestamp())
    fact = {
        "data": {str(today): {"GPV1.2": {"1": "no"}}},
        "update": datetime.now(UTC).strftime("%d.%m.%Y %H:%M"),
        "today": today,
    }
    for url in KYIV_REGION_URLS:
        mock.get(url, side_effect=answer({"fact": fact, "preset": {}}))


def _late_yasno_answer(mock, answer) -> None:
    """Serve Yasno with an answer that waits; it lacks group 1.1 of the entry."""
    mock.get(YASNO_REGIONS_ENDPOINT, json=[YASNO_KYIV])
    late = {"1.2": yasno_outage_all_day_today()["1.1"]}
    mock.get(YASNO_PLANNED_URL, side_effect=answer(late))


@pytest.mark.parametrize("action", ["remove", "unload"])
@pytest.mark.parametrize(
    ("provider", "late_answer"),
    [
        ("dtek", _late_dtek_answer),
        ("yasno", _late_yasno_answer),
    ],
    ids=["dtek", "yasno"],
)
async def test_poll_that_ends_after_the_entry_is_gone_changes_nothing(
    hass, aioclient_mock, hass_storage, caplog, provider, late_answer, action
):
    """
    A poll that ends after an unload or a removal keeps nothing and creates no issue.

    Home Assistant does not cancel a running poll at the unload of the entry.
    """
    data, answers = PROVIDERS[provider]
    answers(aioclient_mock, answer=True)
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    coordinator = await _set_up(hass, entry)
    kept = hass_storage[store_key(entry.entry_id)]["data"]

    asked, release = asyncio.Event(), asyncio.Event()

    def answer(payload):
        async def wait_and_answer(method, url, _data):
            asked.set()
            await release.wait()
            return AiohttpClientMockResponse(method, url, json=payload)

        return wait_and_answer

    aioclient_mock.clear_requests()
    late_answer(aioclient_mock, answer)
    poll = hass.async_create_task(coordinator.async_refresh())
    await asyncio.wait_for(asked.wait(), 5)
    if action == "remove":
        assert await hass.config_entries.async_remove(entry.entry_id)
    else:
        assert await hass.config_entries.async_unload(entry.entry_id)
    release.set()
    await poll
    await hass.async_block_till_done()

    if action == "remove":
        assert store_key(entry.entry_id) not in hass_storage
    else:
        assert hass_storage[store_key(entry.entry_id)]["data"] == kept
    issue_id = group_not_listed_issue_id(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


async def test_removed_entry_takes_its_store_along(hass, aioclient_mock, hass_storage):
    """The kept data goes away together with the entry."""
    fact = fact_with_an_outage_today(datetime.now(UTC))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(url, json={"fact": fact, "preset": {}})
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    await _set_up(hass, entry)
    assert store_key(entry.entry_id) in hass_storage

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert store_key(entry.entry_id) not in hass_storage
