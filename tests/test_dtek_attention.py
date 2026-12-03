"""The warning of the DTEK site, which some DTEK JSON feeds give as `attention`."""

from datetime import UTC, datetime, timedelta

import pytest
from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.svitlo_yeah.const import DOMAIN
from custom_components.svitlo_yeah.coordinator.coordinator import (
    STORE_VERSION,
    store_key,
)
from custom_components.svitlo_yeah.entity import registry_entity_id
from tests.helpers import (
    DTEK_ATTENTION_TEXT as TEXT,
)
from tests.helpers import (
    DTEK_KYIV_REGION_1_1,
    KYIV_REGION_URLS,
    fact_with_an_outage_today,
)

pytestmark = pytest.mark.usefixtures("empty_yasno_region_cache")


async def _set_up(hass, entry: MockConfigEntry) -> dict:
    """Set up the entry and return the attributes of its electricity sensor."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    entity_id = registry_entity_id(
        er.async_get(hass), Platform.SENSOR, entry.entry_id, "electricity"
    )
    assert entity_id
    return dict(hass.states.get(entity_id).attributes)


async def _unload(hass, entry: MockConfigEntry) -> None:
    """Unload the entry, so that no timer of it outlives the test."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=DTEK_KYIV_REGION_1_1)
    entry.add_to_hass(hass)
    return entry


@pytest.mark.parametrize(
    ("attention", "text"),
    [({"text": TEXT}, TEXT), (None, None)],
    ids=["text", "null"],
)
async def test_a_feed_with_the_key_gives_the_attribute(
    hass, aioclient_mock, hass_storage, attention, text
):
    """The electricity sensor shows the warning, and the store keeps it."""
    fact = fact_with_an_outage_today(datetime.now(UTC))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(
            url, json={"fact": fact, "preset": {}, "attention": attention}
        )
    entry = _entry(hass)

    attributes = await _set_up(hass, entry)

    assert attributes["attention"] == text
    assert (
        hass_storage[store_key(entry.entry_id)]["data"]["source"]["attention"] == text
    )
    await _unload(hass, entry)


async def test_a_feed_without_the_key_gives_no_attribute(
    hass, aioclient_mock, hass_storage
):
    """A feed that never gives the warning adds no attribute that looks empty."""
    fact = fact_with_an_outage_today(datetime.now(UTC))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(url, json={"fact": fact, "preset": {}})
    entry = _entry(hass)

    attributes = await _set_up(hass, entry)

    assert "attention" not in attributes
    assert "attention" not in hass_storage[store_key(entry.entry_id)]["data"]["source"]
    await _unload(hass, entry)


@pytest.mark.parametrize(
    ("kept", "expected"),
    [({"attention": TEXT}, TEXT), ({"attention": 5}, None), ({}, "missing")],
    ids=["text", "not-text", "no-key"],
)
async def test_restart_without_an_answer_shows_the_kept_warning(
    hass, aioclient_mock, hass_storage, kept, expected
):
    """After a restart, the kept warning stays until the source answers."""
    fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(hours=2))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(url, exc=ClientError())
    entry = _entry(hass)
    hass_storage[store_key(entry.entry_id)] = {
        "version": STORE_VERSION,
        "minor_version": 1,
        "key": store_key(entry.entry_id),
        "data": {
            "source": {"fact": fact, "preset": {}, **kept},
            "group": "1.1",
            "group_listed": True,
            "outage_data_last_changed": None,
        },
    }

    attributes = await _set_up(hass, entry)

    assert attributes.get("attention", "missing") == expected
    await _unload(hass, entry)


async def test_a_stale_answer_gives_a_new_warning(hass, aioclient_mock, hass_storage):
    """The kept schedule stays, but the warning of the stale answer shows."""
    kept_fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(hours=2))
    stale_fact = fact_with_an_outage_today(datetime.now(UTC) - timedelta(days=30))
    for url in KYIV_REGION_URLS:
        aioclient_mock.get(
            url, json={"fact": stale_fact, "preset": {}, "attention": {"text": TEXT}}
        )
    entry = _entry(hass)
    hass_storage[store_key(entry.entry_id)] = {
        "version": STORE_VERSION,
        "minor_version": 1,
        "key": store_key(entry.entry_id),
        "data": {
            "source": {"fact": kept_fact, "preset": {}},
            "group": "1.1",
            "group_listed": True,
            "outage_data_last_changed": None,
        },
    }

    attributes = await _set_up(hass, entry)

    assert attributes["attention"] == TEXT
    source = hass_storage[store_key(entry.entry_id)]["data"]["source"]
    assert source["fact"] == kept_fact
    assert source["attention"] == TEXT
    await _unload(hass, entry)
