"""Base class for DTEK JSON oordinator implementations."""

import logging
from typing import TYPE_CHECKING, override

from homeassistant.exceptions import ConfigEntryError

from custom_components.svitlo_yeah.api.dtek.json import (
    ATTENTION_KEY,
    DtekAPIJson,
    is_fact_schedule,
    usable_preset,
)
from custom_components.svitlo_yeah.const import DOMAIN, DTEK_PROVIDER_URLS

from .base import DtekCoordinatorBase

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

LOGGER = logging.getLogger(__name__)

# The attribute name that automations read, apart from the key of the feed
ATTR_ATTENTION = "attention"


class DtekCoordinatorJson(DtekCoordinatorBase[DtekAPIJson]):
    """Class to manage fetching DTEK outage data."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        """Initialize the DtekCoordinatorBase class."""
        super().__init__(hass=hass, config_entry=config_entry)
        urls = DTEK_PROVIDER_URLS.get(self.provider_id)
        if not urls:
            # For example a source that a later version of the integration removed
            raise ConfigEntryError(
                translation_domain=DOMAIN,
                translation_key="unknown_dtek_provider",
                translation_placeholders={"provider": str(self.provider_id)},
            )
        self.api = DtekAPIJson(hass, urls, self.group)

    def _source_data(self) -> dict | None:
        """Keep the fact and the preset schedule that the API reads, and the warning."""
        if self.api.data is None:
            return None
        data = {"fact": self.api.data, "preset": self.api.preset_data}
        if self.api.has_attention:
            data[ATTENTION_KEY] = self.api.attention
        return data

    def _restore_source_data(self, source: dict) -> None:
        """Give the kept schedule back to the API, until the source is fresh."""
        fact = source.get("fact")
        # A kept schedule of another shape is no kept schedule
        if is_fact_schedule(fact):
            self.api.data = fact
            self.api.preset_data = usable_preset(source.get("preset"))
            self.api.has_attention = ATTENTION_KEY in source
            attention = source.get(ATTENTION_KEY)
            self.api.attention = attention if isinstance(attention, str) else None

    @property
    @override
    def electricity_attributes(self) -> dict[str, str | None]:
        """Give the warning of the DTEK site, when the feed has the key for it."""
        if not self.api.has_attention:
            return {}
        return {ATTR_ATTENTION: self.api.attention}
