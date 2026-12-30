"""End-to-end test of the DTEK sources that a Yasno emergency uses (real network)."""

from unittest.mock import MagicMock, patch

import aiohttp
import pytest

from custom_components.svitlo_yeah.api.dtek.json import DtekAPIJson
from custom_components.svitlo_yeah.api.yasno import YasnoApi
from custom_components.svitlo_yeah.const import DTEK_PROVIDER_URLS, YASNO_DTEK_SOURCES


@pytest.mark.parametrize(
    ("provider", "source"), YASNO_DTEK_SOURCES.items(), ids=YASNO_DTEK_SOURCES.values()
)
async def test_dtek_source_lists_each_yasno_group(provider, source):
    """
    The DTEK source has each group of the Yasno provider.

    Only the real sources show that one of them renumbered its groups. Then the
    hours of an emergency day are missing, or they are those of another group.
    """
    region_id, dso_id = provider
    session = aiohttp.ClientSession()
    try:
        with (
            patch(
                "custom_components.svitlo_yeah.api.yasno.async_get_clientsession",
                return_value=session,
            ),
            patch(
                "custom_components.svitlo_yeah.api.dtek.json.async_get_clientsession",
                return_value=session,
            ),
        ):
            yasno = YasnoApi(MagicMock(), region_id=region_id, provider_id=dso_id)
            dtek = DtekAPIJson(MagicMock(), DTEK_PROVIDER_URLS[source])
        await yasno.fetch_planned_outage_data()
        await dtek.fetch_data(allow_stale_data=True)
    finally:
        await session.close()

    yasno_groups, dtek_groups = yasno.get_yasno_groups(), dtek.get_dtek_region_groups()
    if not yasno_groups or not dtek_groups:
        pytest.skip("a source lists no groups now")
    missing = set(yasno_groups) - set(dtek_groups)
    assert not missing, f"the DTEK source {source} lacks the Yasno groups {missing}"
