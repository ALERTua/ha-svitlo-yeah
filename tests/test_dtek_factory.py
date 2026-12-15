"""Tests for DTEK API factory function and region selection."""

from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

from custom_components.svitlo_yeah.api.dtek.json import DtekAPIJson
from custom_components.svitlo_yeah.const import (
    DTEK_GROUP_PAGE_URLS,
    DTEK_PROVIDER_URLS,
)

TEST_GROUP = "1.1"


def _make_api(*args: object, **kwargs: object) -> DtekAPIJson:
    """Create a DtekAPIJson with the HA shared session mocked out."""
    with patch(
        "custom_components.svitlo_yeah.api.dtek.json.async_get_clientsession",
        return_value=MagicMock(),
    ):
        return DtekAPIJson(MagicMock(), *args, **kwargs)


class TestCreateDtekApi:
    """Test the create_dtek_api factory function."""

    def test_create_json_api_with_region(self):
        """Test creating JSON API when region is specified."""
        provider_key = "kyiv_region"
        api = _make_api(urls=next(iter(DTEK_PROVIDER_URLS.values())), group=TEST_GROUP)
        assert isinstance(api, DtekAPIJson)
        assert api.group == TEST_GROUP
        assert api.urls == DTEK_PROVIDER_URLS[provider_key]

    def test_create_api_for_all_regions(self):
        """Test factory can create JSON APIs for all regions."""
        for provider_key in DTEK_PROVIDER_URLS:
            api = _make_api(DTEK_PROVIDER_URLS[provider_key], TEST_GROUP)
            assert isinstance(api, DtekAPIJson)
            assert api.urls == DTEK_PROVIDER_URLS[provider_key]


def test_no_url_redirects_through_github_com():
    """
    Each URL names the raw host, not the github.com redirect to it.

    The redirect has a header that is too long for aiohttp (issue #71).
    """
    hosts = {
        urlsplit(url).hostname for urls in DTEK_PROVIDER_URLS.values() for url in urls
    }
    assert "github.com" not in hosts


def test_each_region_has_its_group_page():
    """The group step of each region links a page of the company of that region."""
    assert DTEK_GROUP_PAGE_URLS.keys() == DTEK_PROVIDER_URLS.keys()
    # Each region has its own company, so no two regions share a page
    assert len(set(DTEK_GROUP_PAGE_URLS.values())) == len(DTEK_GROUP_PAGE_URLS)
