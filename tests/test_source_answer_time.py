"""
The time of the last answer of the source, and its diagnostic sensor.

The entities keep the old schedule while the source does not answer, as AGENTS.md
tells in «Old states until new data». This time shows how long the source is silent.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNKNOWN, EntityCategory, Platform
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import storage
from homeassistant.util import dt as dt_utils
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.svitlo_yeah.const import DOMAIN
from custom_components.svitlo_yeah.coordinator.coordinator import (
    LAST_SOURCE_ANSWER,
    STORE_VERSION,
    store_key,
)
from custom_components.svitlo_yeah.entity import registry_entity_id
from tests.helpers import (
    DTEK_KYIV_REGION_1_1,
    dtek_answers,
    fact_with_an_outage_today,
)

pytestmark = pytest.mark.usefixtures("empty_yasno_region_cache")


def _entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    return entry


async def _set_up(hass, entry: MockConfigEntry):
    """Set up the entry and return its coordinator."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry.runtime_data


def _entity_id(hass, entry: MockConfigEntry) -> str:
    entity_id = registry_entity_id(
        er.async_get(hass), Platform.SENSOR, entry.entry_id, LAST_SOURCE_ANSWER
    )
    assert entity_id
    return entity_id


def _kept(entry: MockConfigEntry, fact: dict, **fields) -> dict:
    """Wrap the kept data of an entry in the envelope of the store."""
    return {
        "version": STORE_VERSION,
        "minor_version": 1,
        "key": store_key(entry.entry_id),
        "data": {
            "source": {"fact": fact, "preset": {}},
            "group": "1.1",
            "group_listed": True,
            "outage_data_last_changed": None,
            **fields,
        },
    }


async def test_an_answer_sets_the_time(hass, aioclient_mock, freezer):
    """The sensor shows the time of the answer, as a diagnostic timestamp."""
    now = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    freezer.move_to(now)
    dtek_answers(aioclient_mock, fact_with_an_outage_today(now))
    entry = _entry(hass)

    coordinator = await _set_up(hass, entry)

    assert coordinator.last_source_answer == now
    entity_id = _entity_id(hass, entry)
    state = hass.states.get(entity_id)
    assert dt_utils.parse_datetime(state.state) == now
    assert state.attributes["device_class"] == "timestamp"
    entity = er.async_get(hass).async_get(entity_id)
    assert entity.entity_category is EntityCategory.DIAGNOSTIC
    assert entity.disabled_by is None
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("answer", ["none", "stale"])
async def test_the_time_moves_only_with_an_answer(
    hass, aioclient_mock, freezer, answer
):
    """A failed fetch keeps the time. A stale DTEK schedule is an answer."""
    start = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    freezer.move_to(start)
    dtek_answers(aioclient_mock, fact_with_an_outage_today(start))
    entry = _entry(hass)
    coordinator = await _set_up(hass, entry)

    later = start + timedelta(minutes=15)
    freezer.move_to(later)
    aioclient_mock.clear_requests()
    stale = fact_with_an_outage_today(start - timedelta(days=30))
    dtek_answers(aioclient_mock, stale if answer == "stale" else None)
    await coordinator.async_refresh()

    assert coordinator.last_source_answer == (later if answer == "stale" else start)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("kept", "expected"),
    [
        (
            {LAST_SOURCE_ANSWER: "2026-12-03T07:00:00+00:00"},
            "2026-12-03T07:00:00+00:00",
        ),
        ({}, STATE_UNKNOWN),
    ],
    ids=["kept", "older-store"],
)
async def test_restart_without_an_answer_shows_the_kept_time(
    hass, aioclient_mock, hass_storage, freezer, kept, expected
):
    """After a restart, the sensor shows the kept time until the source answers."""
    freezer.move_to(datetime(2026, 12, 3, 9, 0, tzinfo=UTC))
    dtek_answers(aioclient_mock)
    entry = _entry(hass)
    fact = fact_with_an_outage_today(datetime(2026, 12, 3, 6, 0, tzinfo=UTC))
    hass_storage[store_key(entry.entry_id)] = _kept(entry, fact, **kept)

    await _set_up(hass, entry)

    state = hass.states.get(_entity_id(hass, entry)).state
    if expected == STATE_UNKNOWN:
        assert state == STATE_UNKNOWN
    else:
        assert dt_utils.parse_datetime(state) == dt_utils.parse_datetime(expected)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_new_time_alone_waits_and_the_unload_writes_it(
    hass, aioclient_mock, hass_storage, freezer
):
    """A poll that moves only the time saves later. The unload writes it at once."""
    start = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    freezer.move_to(start)
    dtek_answers(aioclient_mock, fact_with_an_outage_today(start))
    entry = _entry(hass)
    coordinator = await _set_up(hass, entry)
    key = store_key(entry.entry_id)
    # The first answer of a new entry is a change, so it saves at once
    assert hass_storage[key]["data"][LAST_SOURCE_ANSWER] == start.isoformat()

    later = start + timedelta(minutes=15)
    freezer.move_to(later)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass_storage[key]["data"][LAST_SOURCE_ANSWER] == start.isoformat()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[key]["data"][LAST_SOURCE_ANSWER] == later.isoformat()


async def test_answers_every_poll_still_write_the_time_after_the_delay(
    hass, aioclient_mock, hass_storage, freezer
):
    """Answers that keep coming do not move the waiting save later and later."""
    start = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    freezer.move_to(start)
    dtek_answers(aioclient_mock, fact_with_an_outage_today(start))
    entry = _entry(hass)
    coordinator = await _set_up(hass, entry)
    key = store_key(entry.entry_id)

    for poll in range(1, 9):
        freezer.move_to(start + timedelta(minutes=15 * poll))
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    kept = dt_utils.parse_datetime(hass_storage[key]["data"][LAST_SOURCE_ANSWER])
    assert kept >= start + timedelta(hours=1)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_an_unload_during_a_save_keeps_the_new_schedule(
    hass, aioclient_mock, hass_storage, freezer, monkeypatch
):
    """An unload while a new schedule writes does not write the older data after it."""
    start = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    freezer.move_to(start)
    dtek_answers(aioclient_mock, fact_with_an_outage_today(start))
    entry = _entry(hass)
    coordinator = await _set_up(hass, entry)
    # An answer that moves only the time leaves a waiting save
    freezer.move_to(start + timedelta(minutes=15))
    await coordinator.async_refresh()

    io_class = storage._FileStoreIO
    write = io_class.async_write
    writing = asyncio.Event()
    release = asyncio.Event()

    async def slow_write(self, mode, json_data):
        writing.set()
        await release.wait()
        await write(self, mode, json_data)

    monkeypatch.setattr(io_class, "async_write", slow_write)
    freezer.move_to(start + timedelta(minutes=30))
    new_fact = fact_with_an_outage_today(start + timedelta(minutes=30))
    aioclient_mock.clear_requests()
    dtek_answers(aioclient_mock, new_fact)
    poll = hass.async_create_task(coordinator.async_refresh())
    # The frozen clock stops each timer, so the test lets the loop run step by step
    for _ in range(100):
        if writing.is_set():
            break
        await asyncio.sleep(0)
    assert writing.is_set()

    unload = hass.async_create_task(hass.config_entries.async_unload(entry.entry_id))
    for _ in range(100):
        await asyncio.sleep(0)
    release.set()
    await poll
    assert await unload
    await hass.async_block_till_done()

    assert hass_storage[store_key(entry.entry_id)]["data"]["source"]["fact"] == new_fact


async def test_a_waiting_time_does_not_bring_back_a_removed_store(
    hass, aioclient_mock, hass_storage, freezer
):
    """The removal of an entry leaves no store, also with a waiting save."""
    start = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    freezer.move_to(start)
    dtek_answers(aioclient_mock, fact_with_an_outage_today(start))
    entry = _entry(hass)
    coordinator = await _set_up(hass, entry)
    freezer.move_to(start + timedelta(minutes=15))
    await coordinator.async_refresh()

    assert await hass.config_entries.async_remove(entry.entry_id)
    # Past the delay of a waiting save, which would write the store again
    async_fire_time_changed(hass, start + timedelta(hours=2))
    await hass.async_block_till_done()

    assert store_key(entry.entry_id) not in hass_storage
