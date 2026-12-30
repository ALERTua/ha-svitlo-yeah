"""Tests for DTEK base API functionality."""

import datetime as dt
import itertools
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.util import dt as dt_utils

from custom_components.svitlo_yeah.api.dtek.base import (
    _parse_group_hours,
    fact_day_start,
)
from custom_components.svitlo_yeah.api.dtek.json import DtekAPIJson
from custom_components.svitlo_yeah.const import DTEK_PROVIDER_URLS, TZ_UA

TEST_GROUP = "1.1"
TEST_TIMESTAMP = "1761688800"


@pytest.fixture(name="api")
def _api():
    """Create a DTEK API instance for testing base functionality."""
    with patch(
        "custom_components.svitlo_yeah.api.dtek.json.async_get_clientsession",
        return_value=MagicMock(),
    ):
        return DtekAPIJson(
            MagicMock(), urls=next(iter(DTEK_PROVIDER_URLS.values())), group=TEST_GROUP
        )


@pytest.fixture
def sample_data():
    """Sample parsed schedule data."""
    return {
        "data": {
            TEST_TIMESTAMP: {
                "GPV1.1": {
                    "1": "yes",
                    "10": "yes",
                    "11": "yes",
                    "12": "yes",
                    "13": "second",
                    "14": "no",
                    "15": "no",
                    "16": "no",
                    "17": "first",
                    "18": "yes",
                    "19": "yes",
                    "2": "yes",
                    "20": "yes",
                    "21": "yes",
                    "22": "yes",
                    "23": "yes",
                    "24": "yes",
                    "3": "yes",
                    "4": "yes",
                    "5": "yes",
                    "6": "yes",
                    "7": "yes",
                    "8": "yes",
                    "9": "yes",
                },
                "GPV1.2": {
                    "1": "yes",
                    "2": "yes",
                    "3": "yes",
                    "4": "yes",
                    "5": "yes",
                    "6": "yes",
                    "7": "yes",
                    "8": "yes",
                    "9": "yes",
                    "10": "yes",
                    "11": "yes",
                    "12": "yes",
                    "13": "yes",
                    "14": "yes",
                    "15": "yes",
                    "16": "yes",
                    "17": "yes",
                    "18": "yes",
                    "19": "yes",
                    "20": "yes",
                    "21": "yes",
                    "22": "yes",
                    "23": "yes",
                    "24": "yes",
                },
            },
        },
        "update": "29.10.2025 13:51",
        "today": 1761688800,
    }


class TestDtekAPIBaseGroups:
    """Test group-related methods."""

    def test_get_groups_success(self, api, sample_data):
        """Test getting groups list."""
        api.data = sample_data
        groups = api.get_dtek_region_groups()
        assert "1.1" in groups
        assert "1.2" in groups
        assert groups == ["1.1", "1.2"]

    def test_get_groups_no_data(self, api):
        """Test getting groups without data."""
        assert api.get_dtek_region_groups() == []

    def test_get_groups_missing_data_key(self, api):
        """Test getting groups with missing data key."""
        api.data = {"update": "29.10.2025 13:51"}
        assert api.get_dtek_region_groups() == []

    def test_get_groups_empty_data(self, api):
        """Test getting groups with empty data."""
        api.data = {"data": {}}
        assert api.get_dtek_region_groups() == []

    def test_get_groups_list_shaped_data(self, api):
        """Empty schedules arrive as a list ("data": []) — must not crash."""
        api.data = {"data": [], "update": "29.06.2026 08:24", "today": True}
        assert api.get_dtek_region_groups() == []

    def test_get_groups_from_preset_when_fact_is_empty(self, api):
        """With an empty fact schedule, the groups come from the preset schedule."""
        preset_keys = [f"GPV{q}.{s}" for q in range(1, 7) for s in (1, 2)]
        api.data = {"data": [], "update": "19.02.2026 15:04", "today": 1790715600}
        api.preset_data = {"data": {key: {"1": {"1": "yes"}} for key in preset_keys}}

        groups = api.get_dtek_region_groups()

        assert len(groups) == 12
        assert groups == [key.removeprefix("GPV") for key in preset_keys]

    def test_get_groups_fact_wins_over_preset(self, api, sample_data):
        """When the fact schedule has groups, the preset groups are ignored."""
        api.data = sample_data
        api.preset_data = {"data": {"GPV9.1": {}, "GPV9.2": {}}}
        assert api.get_dtek_region_groups() == ["1.1", "1.2"]

    def test_get_groups_empty_fact_and_no_preset_data(self, api):
        """An empty fact schedule and a preset without data give no groups."""
        api.data = {"data": [], "update": "19.02.2026 15:04", "today": 1790715600}
        api.preset_data = {}
        assert api.get_dtek_region_groups() == []

    def test_get_groups_empty_fact_and_list_shaped_preset(self, api):
        """A list-shaped empty preset schedule gives no groups and does not crash."""
        api.data = {"data": [], "update": "19.02.2026 15:04", "today": 1790715600}
        api.preset_data = {"data": []}
        assert api.get_dtek_region_groups() == []

    def test_kyiv_groups_come_in_the_natural_order(self, api):
        """The Kyiv feed lists its 60 groups as text: 1.1, 10.1, 11.1, ..., 2.1."""
        feed_order = sorted(f"GPV{queue}.1" for queue in range(1, 61))
        assert feed_order[:3] == ["GPV1.1", "GPV10.1", "GPV11.1"]
        api.data = {"data": {TEST_TIMESTAMP: {key: {} for key in feed_order}}}

        assert api.get_dtek_region_groups() == [f"{queue}.1" for queue in range(1, 61)]

    def test_preset_groups_come_in_the_natural_order(self, api):
        """The Kyiv preset has 60 groups x.1 and also 1.2 to 6.2."""
        keys = [f"GPV{queue}.1" for queue in range(1, 61)]
        keys += [f"GPV{queue}.2" for queue in range(1, 7)]
        api.data = {"data": [], "update": "03.12.2026 11:05", "today": 1796248800}
        api.preset_data = {"data": {key: {} for key in sorted(keys)}}

        expected = [
            f"{queue}.{part}"
            for queue in range(1, 61)
            for part in (1, 2)
            if part == 1 or queue <= 6
        ]
        assert expected[:4] == ["1.1", "1.2", "2.1", "2.2"]

        assert api.get_dtek_region_groups() == expected

    def test_a_group_that_is_not_a_number_goes_last(self, api):
        """A group name with text sorts after the groups of numbers."""
        api.data = {
            "data": {TEST_TIMESTAMP: {key: {} for key in ["GPV2.1", "GPVx", "GPV1.1"]}}
        }
        assert api.get_dtek_region_groups() == ["1.1", "2.1", "x"]

    def test_a_group_with_a_digit_that_is_not_ascii_goes_last(self, api):
        """int() cannot read a digit such as ², so such a group sorts by its text."""
        api.data = {
            "data": {
                TEST_TIMESTAMP: {key: {} for key in ["GPV2.1", "GPV1.²", "GPV1.1"]}
            }
        }
        assert api.get_dtek_region_groups() == ["1.1", "2.1", "1.²"]


class TestDtekAPIBaseGroupLabels:
    """Test get_dtek_region_group_labels method."""

    def test_name_without_the_group_gets_a_label(self, api):
        """A name that does not show the group gets the group in parentheses."""
        api.preset_data = {"sch_names": {"GPV1001.1": "ЦЕК 1.1"}}
        assert api.get_dtek_region_group_labels() == {"1001.1": "ЦЕК 1.1 (1001.1)"}

    def test_name_with_the_group_gets_no_label(self, api):
        """A name that already shows the group gets no label."""
        api.preset_data = {"sch_names": {"GPV1.1": "Черга 1.1"}}
        assert api.get_dtek_region_group_labels() == {}

    def test_group_inside_a_longer_number_gets_a_label(self, api):
        """Group 1.1 is not shown by the name of queue 11.1."""
        api.preset_data = {"sch_names": {"GPV1.1": "Черга 11.1"}}
        assert api.get_dtek_region_group_labels() == {"1.1": "Черга 11.1 (1.1)"}

    @pytest.mark.parametrize(
        "preset_data",
        [None, {}, {"sch_names": []}, {"sch_names": {"GPV1.1": None}}],
    )
    def test_no_usable_names_give_no_labels(self, api, preset_data):
        """Missing or malformed names give no labels."""
        api.preset_data = preset_data
        assert api.get_dtek_region_group_labels() == {}


class TestDtekAPIBaseIsGroupListed:
    """is_group_listed tells whether the source has the configured group."""

    def test_group_in_fact(self, api, sample_data):
        """The group is in the fact schedule."""
        api.data = sample_data
        assert api.is_group_listed() is True

    def test_group_missing_from_fact_without_preset(self, api):
        """The fact schedule lists other groups only, as Zaporizhzhia did in 2026-03."""
        api.data = {"data": {TEST_TIMESTAMP: {"GPV1.1": {}, "GPV1.2": {}}}}
        api.group = "3.1"
        assert api.is_group_listed() is False

    def test_group_in_preset_with_empty_fact(self, api):
        """An empty fact schedule, but the preset schedule has the group."""
        api.data = {"data": [], "update": "19.02.2026 15:04"}
        api.preset_data = {"data": {"GPV1.1": {}, "GPV1.2": {}}}
        assert api.is_group_listed() is True

    def test_group_missing_from_preset_with_empty_fact(self, api):
        """An empty fact schedule, and the preset schedule lists other groups."""
        api.data = {"data": [], "update": "19.02.2026 15:04"}
        api.preset_data = {"data": {"GPV1.1": {}, "GPV1.2": {}}}
        api.group = "3.1"
        assert api.is_group_listed() is False

    def test_group_only_in_second_fact_day(self, api):
        """A group that only the second day lists is still listed."""
        api.data = {"data": {"1": {"GPV1.2": {}}, "2": {"GPV1.1": {}}}}
        assert api.is_group_listed() is True

    def test_nothing_listed_gives_none(self, api):
        """An empty fact schedule without a preset schedule says nothing."""
        api.data = {"data": [], "update": "19.02.2026 15:04"}
        assert api.is_group_listed() is None

    def test_no_data_gives_none(self, api):
        """Without data the answer is unknown."""
        assert api.is_group_listed() is None

    def test_no_group_gives_none(self, api, sample_data):
        """Without a configured group the answer is unknown."""
        api.data = sample_data
        api.group = None
        assert api.is_group_listed() is None


class TestDtekAPIBaseEventsListShapedData:
    """Regression: upstream feed serializes an empty schedule as "data": []."""

    def test_get_events_list_shaped_data(self, api):
        """get_events must return [] instead of raising AttributeError."""
        api.data = {"data": [], "update": "29.06.2026 08:24", "today": True}
        now = dt_utils.now()
        assert api.get_events(now, now + dt.timedelta(hours=24)) == []

    def test_get_current_event_list_shaped_data(self, api):
        """get_current_event must return None on list-shaped data."""
        api.data = {"data": [], "update": "29.06.2026 08:24", "today": True}
        assert api.get_current_event(dt_utils.now()) is None


class TestDtekAPIBaseDayKeys:
    """The fact names each day by the timestamp of its Kyiv midnight."""

    def test_key_names_the_kyiv_midnight(self):
        """A key of the source gives the midnight in Kyiv."""
        midnight = dt.datetime(2025, 10, 29, tzinfo=TZ_UA)

        assert fact_day_start(TEST_TIMESTAMP) == midnight

    @pytest.mark.parametrize(
        "key",
        [
            "tomorrow",
            "²",
            "9" * 30,
            "999999999999",
            "1_0",
            "-86400",
            " 1761688800",
            "+1761688800",
            "١٢",
        ],
        ids=[
            "word",
            "superscript_digit",
            "thirty_digits",
            "year_after_9999",
            "underscore",
            "minus",
            "space",
            "plus",
            "arabic_indic_digits",
        ],
    )
    def test_other_key_names_no_day(self, key):
        """Only plain ASCII digits that fromtimestamp() takes name a day."""
        assert fact_day_start(key) is None

    def test_get_events_skips_a_key_that_names_no_day(self, api, sample_data):
        """The day under such a key gives no events, and the other days stay."""
        sample_data["data"]["²"] = sample_data["data"][TEST_TIMESTAMP]
        api.data = sample_data
        midnight = dt.datetime(2025, 10, 29, tzinfo=TZ_UA)

        events = api.get_events(midnight, midnight + dt.timedelta(days=1))

        assert [(e.start, e.end) for e in events] == [
            (midnight.replace(hour=12, minute=30), midnight.replace(hour=16, minute=30))
        ]


class TestDtekAPIBaseParseGroupHours:
    """Test _parse_group_hours method."""

    @pytest.mark.parametrize(
        ("group_hours", "expected"),
        [
            # 0 All yes - no outages
            ({str(i): "yes" for i in range(1, 25)}, []),
            # 1 All no - full day outage
            (
                {str(i): "no" for i in range(1, 25)},
                [(dt.time(0, 0), dt.time(23, 59, 59))],
            ),
            # 2 One range of no
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "14": "no",
                    "15": "no",
                    "16": "no",
                },
                [(dt.time(13, 0), dt.time(16, 0))],
            ),
            # 3 Two ranges of no
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "9": "no",
                    "10": "no",
                    "20": "no",
                    "21": "no",
                },
                [
                    (dt.time(8, 0), dt.time(10, 0)),
                    (dt.time(19, 0), dt.time(21, 0)),
                ],
            ),
            # 4 One range: second + no + first
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "13": "second",
                    "14": "no",
                    "15": "no",
                    "16": "no",
                    "17": "first",
                },
                [(dt.time(12, 30), dt.time(16, 30))],
            ),
            # 5 Two ranges: second + no + first
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "9": "second",
                    "10": "no",
                    "11": "first",
                    "20": "second",
                    "21": "no",
                    "22": "first",
                },
                [
                    (dt.time(8, 30), dt.time(10, 30)),
                    (dt.time(19, 30), dt.time(21, 30)),
                ],
            ),
            # 6 Adjacent second + first
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "21": "second",
                    "22": "first",
                },
                [(dt.time(20, 30), dt.time(21, 30))],
            ),
            # 7 mfirst status converted to no (ends at hour boundary)
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "13": "second",
                    "14": "no",
                    "15": "no",
                    "16": "no",
                    "17": "mfirst",
                },
                [(dt.time(12, 30), dt.time(16, 30))],
            ),
            # 8 msecond + mfirst combination (full outage)
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "13": "msecond",
                    "14": "no",
                    "15": "no",
                    "16": "no",
                    "17": "mfirst",
                },
                [(dt.time(12, 30), dt.time(16, 30))],
            ),
            # 9 Full day schedule with mfirst and msecond parts.
            # Should return 09:30-12:00 and 19:00-23:30
            (
                {
                    "1": "yes",
                    "2": "yes",
                    "3": "yes",
                    "4": "yes",
                    "5": "yes",
                    "6": "yes",
                    "7": "yes",
                    "8": "yes",
                    "9": "yes",
                    "10": "msecond",
                    "11": "no",
                    "12": "msecond",  # msecond!
                    "13": "yes",
                    "14": "yes",
                    "15": "yes",
                    "16": "yes",
                    "17": "yes",
                    "18": "yes",
                    "19": "yes",
                    "20": "mfirst",  # mfirst!
                    "21": "no",
                    "22": "no",
                    "23": "no",
                    "24": "mfirst",
                },
                [
                    (dt.time(9, 30), dt.time(12, 00)),
                    (dt.time(19, 0), dt.time(23, 30)),
                ],
            ),
        ],
    )
    def test_parse_group_hours(self, group_hours, expected):
        """Test parsing various group hour patterns."""
        result = _parse_group_hours(group_hours)
        assert result == expected


class TestDtekAPIBaseHalfHours:
    """Half an hour with power between two outages keeps them apart."""

    @staticmethod
    def _by_slots(statuses: tuple[str, ...]) -> list[tuple[dt.time, dt.time]]:
        """Read the hours from 10:00 as half-hour slots, apart from the parser."""
        halves = {"yes": "11", "no": "00", "first": "01", "second": "10"}
        slots = "1" + "".join(halves[status] for status in statuses) + "1"
        times = [dt.time(9 + (i + 1) // 2, (i + 1) % 2 * 30) for i in range(len(slots))]
        starts = [i for i in range(1, len(slots)) if slots[i - 1 : i + 1] == "10"]
        ends = [i for i in range(1, len(slots)) if slots[i - 1 : i + 1] == "01"]
        return [(times[s], times[e]) for s, e in zip(starts, ends, strict=True)]

    @pytest.mark.parametrize("zero_based", [False, True], ids=["1-24", "0-23"])
    def test_definite_statuses_mean_their_half_hours(self, zero_based):
        """No status depends on the hours around it, in any run of four hours."""
        first_key = 10 if zero_based else 11
        for statuses in itertools.product(("yes", "no", "first", "second"), repeat=4):
            hours = {str(first_key + i): status for i, status in enumerate(statuses)}
            if zero_based:
                hours["0"] = "yes"
            assert _parse_group_hours(hours) == self._by_slots(statuses), statuses

    def test_a_day_of_kyiv_oblast(self):
        """Group 4.2 on 2026-12-30 had power from 03:30 to 04:00."""
        hours = {str(hour): "no" for hour in range(1, 25)}
        hours |= {"4": "first", "16": "first", "17": "yes"}
        assert _parse_group_hours(hours) == [
            (dt.time(0, 0), dt.time(3, 30)),
            (dt.time(4, 0), dt.time(15, 30)),
            (dt.time(17, 0), dt.time(23, 59, 59)),
        ]

    def test_a_day_of_poltava(self):
        """
        Group 1.2 on 2026-12-30: the possible half hour prolongs an outage.

        The site of the company had an outage until 10:30 and until 16:30, and then
        half an hour for switching. The feed gives «msecond» for these two hours.
        """
        hours = {"9": "msecond", "10": "second", "11": "msecond"}
        hours |= {"13": "second", "14": "no", "15": "no", "16": "no", "17": "msecond"}
        assert _parse_group_hours(hours) == [
            (dt.time(8, 30), dt.time(9, 0)),
            (dt.time(9, 30), dt.time(11, 0)),
            (dt.time(12, 30), dt.time(17, 0)),
        ]


class TestDtekAPIBaseParsePresetGroupHours:
    """Test _parse_group_hours for preset data (the function of real data)."""

    @pytest.mark.parametrize(
        ("group_hours", "expected"),
        [
            # Test hour format detection - "0" key present (0-23 format)
            (
                {"0": "yes", "1": "yes", "23": "yes"},
                [],
            ),
            # In the 0-23 format, the key "10" is the hour from 10:00 to 11:00
            (
                {
                    **{str(i): "yes" for i in range(24)},
                    "10": "no",
                    "11": "no",
                },
                [(dt.time(10, 0), dt.time(12, 0))],
            ),
            # Test hour format detection - no "0" key (1-24 format)
            (
                {"1": "yes", "2": "yes", "24": "yes"},
                [],
            ),
            # Test basic outage with "no" status
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "11": "no",
                    "12": "no",
                },
                [(dt.time(10, 0), dt.time(12, 0))],
            ),
            # Test half-hour precision with "first" and "second"
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "11": "first",  # 10:00-10:30
                    "12": "second",  # 11:30-12:00
                },
                [
                    (dt.time(10, 0), dt.time(10, 30)),
                    (dt.time(11, 30), dt.time(12, 0)),
                ],
            ),
            # Test "maybe" status (treated as outage)
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "16": "maybe",
                },
                [(dt.time(15, 0), dt.time(16, 0))],
            ),
            # Test multiple separate outages
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "10": "no",
                    "11": "no",
                    "21": "no",
                },
                [
                    (dt.time(9, 0), dt.time(11, 0)),
                    (dt.time(20, 0), dt.time(21, 0)),
                ],
            ),
            # Test continuous outage across multiple hours
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "13": "no",
                    "14": "no",
                    "15": "no",
                    "16": "no",
                },
                [(dt.time(12, 0), dt.time(16, 0))],
            ),
            # Test "second" starting new outage
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "11": "second",  # Starts at 10:30
                },
                [(dt.time(10, 30), dt.time(11, 0))],
            ),
            # Test "first" ending outage at half-hour
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "11": "first",  # Ends at 10:30
                },
                [(dt.time(10, 0), dt.time(10, 30))],
            ),
            # Test end of day handling
            (
                {
                    **{str(i): "yes" for i in range(1, 25)},
                    "24": "no",  # Last hour
                },
                [(dt.time(23, 0), dt.time(23, 59, 59))],
            ),
            # Complex real-world scenario with msecond/mfirst transitions
            (
                {
                    "1": "yes",
                    "2": "msecond",
                    "3": "no",
                    "4": "no",
                    "5": "no",
                    "6": "no",
                    "7": "no",
                    "8": "msecond",
                    "9": "yes",
                    "10": "mfirst",
                    "11": "no",
                    "12": "no",
                    "13": "no",
                    "14": "no",
                    "15": "no",
                    "16": "no",
                    "17": "mfirst",
                    "18": "msecond",
                    "19": "no",
                    "20": "no",
                    "21": "no",
                    "22": "no",
                    "23": "msecond",
                    "24": "yes",
                },
                [
                    (dt.time(1, 30), dt.time(8, 0)),
                    (dt.time(9, 0), dt.time(16, 30)),
                    (dt.time(17, 30), dt.time(23, 0)),
                ],
            ),
        ],
    )
    def test_parse_preset_group_hours(self, group_hours, expected):
        """Test the parse of preset group hour patterns with the shared function."""
        result = _parse_group_hours(group_hours)
        assert result == expected


class TestDtekAPIBaseScheduledEvents:
    """Test get_scheduled_events method."""

    def test_get_scheduled_events_with_valid_data(self, api):
        """Test getting scheduled events with valid preset data."""
        # Mock preset data
        api.preset_data = {
            "data": {
                "GPV1.1": {
                    "1": {"10": "no", "11": "no"},  # Monday: 10:00-12:00 outage
                    "2": {"15": "yes"},  # Tuesday: no outage
                }
            }
        }
        api.group = "1.1"

        start_date = dt_utils.now().replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + dt.timedelta(days=7)

        events = api.get_scheduled_events(start_date, end_date)

        # Should have events for Monday (day 1)
        assert len(events) > 0
        # Check that events have correct type and times
        for event in events:
            assert event.event_type.value == "Definite"
            if event.start.hour == 10:
                assert event.end.hour == 12

    def test_get_scheduled_events_no_preset_data(self, api):
        """Test getting scheduled events without preset data."""
        api.preset_data = None
        api.group = "1.1"

        start_date = dt_utils.now()
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_scheduled_events(start_date, end_date)
        assert events == []

    def test_get_scheduled_events_no_group(self, api):
        """Test getting scheduled events without group set."""
        api.preset_data = {"data": {}}
        api.group = None

        start_date = dt_utils.now()
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_scheduled_events(start_date, end_date)
        assert events == []

    def test_get_scheduled_events_list_shaped_data(self, api):
        """A preset schedule with "data": [] gives no events."""
        api.preset_data = {"data": []}
        api.group = "1.1"

        start_date = dt_utils.now()
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_scheduled_events(start_date, end_date)
        assert events == []

    def test_get_scheduled_events_empty_data(self, api):
        """Test getting scheduled events with empty preset data."""
        api.preset_data = {"data": {}}
        api.group = "1.1"

        start_date = dt_utils.now()
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_scheduled_events(start_date, end_date)
        assert events == []

    def test_get_scheduled_events_date_filtering(self, api):
        """Test that events are properly filtered by date range."""
        base_date = dt_utils.now(TZ_UA).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        api.preset_data = {
            "data": {
                "GPV1.1": {
                    "1": {"10": "no"},  # Monday outage
                }
            }
        }
        api.group = "1.1"

        # Test range that includes Monday
        days_until_monday = (0 - base_date.weekday()) % 7
        monday = base_date + dt.timedelta(days=days_until_monday)
        start_date = monday
        end_date = monday + dt.timedelta(days=1)

        events = api.get_scheduled_events(start_date, end_date)
        assert len(events) > 0

        # Test range that excludes Monday
        start_date = monday + dt.timedelta(days=2)
        end_date = monday + dt.timedelta(days=3)

        events = api.get_scheduled_events(start_date, end_date)
        assert len(events) == 0

    def test_get_scheduled_events_outage_until_midnight(self, api):
        """An outage to the end of the day ends at the next midnight."""
        base_date = dt_utils.now(TZ_UA).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        # Monday: hours 23 and 24 are 22:00-24:00
        api.preset_data = {"data": {"GPV1.1": {"1": {"23": "no", "24": "no"}}}}
        api.group = "1.1"
        monday = base_date + dt.timedelta(days=(0 - base_date.weekday()) % 7)

        events = api.get_scheduled_events(monday, monday + dt.timedelta(days=1))

        assert [(e.start, e.end) for e in events] == [
            (monday.replace(hour=22), monday + dt.timedelta(days=1))
        ]


class TestDtekAPIBaseTimestamps:
    """Test timestamp-related methods."""

    def test_get_updated_on_success(self, api):
        """Test getting updated timestamp."""
        api.data = {
            "data": {},
            "update": "29.10.2025 13:51",
            "today": int(TEST_TIMESTAMP),
        }
        updated = api.get_updated_on()
        assert updated is not None

    def test_get_updated_on_no_data(self, api):
        """Test getting updated timestamp without data."""
        assert api.get_updated_on() is None

    def test_get_updated_on_missing_update(self, api):
        """Test getting updated timestamp with missing update field."""
        api.data = {"data": {}}
        assert api.get_updated_on() is None


class TestDtekAPIBaseEvents:
    """Test event-related methods."""

    def test_get_current_event_during_outage(self, api, sample_data):
        """Test getting current event during an outage."""
        api.data = sample_data

        # Create a time during the outage (13:00 on the test day)
        day_dt = dt.datetime.fromtimestamp(int(TEST_TIMESTAMP), tz=TZ_UA)
        current_time = day_dt.replace(hour=13, minute=0)

        event = api.get_current_event(current_time)
        assert event is not None
        assert event.start <= current_time < event.end

    def test_get_current_event_no_outage(self, api, sample_data):
        """Test getting current event when there's no outage."""
        api.data = sample_data

        # Create a time outside the outage (10:00 on the test day)
        day_dt = dt.datetime.fromtimestamp(int(TEST_TIMESTAMP), tz=TZ_UA)
        current_time = day_dt.replace(hour=10, minute=0)

        event = api.get_current_event(current_time)
        assert event is None

    def test_get_current_event_no_data(self, api):
        """Test getting current event without data."""
        current_time = dt_utils.now()
        assert api.get_current_event(current_time) is None


class TestDtekAPIBaseEventMerging:
    """Test event merging functionality in DTEK base API."""

    def test_merge_adjacent_events_in_get_events(self, api):
        """Test that adjacent events are merged in get_events method."""
        # Create test data with two adjacent outage periods
        # This simulates: 10:00-11:00 and 11:00-12:00 outages
        test_timestamp = str(int(dt_utils.now().timestamp()))
        api.data = {
            "data": {
                test_timestamp: {
                    "GPV1.1": {
                        # All "yes" except hours 11 and 12 (10:00-12:00 outage)
                        **{str(i): "yes" for i in range(1, 25)},
                        "11": "no",  # 10:00-11:00
                        "12": "no",  # 11:00-12:00
                    },
                },
            },
            "update": "29.10.2025 13:51",
        }

        day_dt = dt.datetime.fromtimestamp(int(test_timestamp), tz=TZ_UA)

        start_date = day_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_events(start_date, end_date)

        # Should be merged into one continuous event
        assert len(events) == 1
        assert events[0].start.hour == 10
        assert events[0].start.minute == 0
        assert events[0].end.hour == 12
        assert events[0].end.minute == 0
        assert events[0].event_type.value == "Definite"

    def test_merge_multiple_adjacent_events(self, api):
        """Test merging multiple adjacent events."""
        # Create test data with three adjacent outage periods
        # This simulates: 14:00-15:00, 15:00-16:00, and 16:00-17:00
        test_timestamp = str(int(dt_utils.now().timestamp()))
        api.data = {
            "data": {
                test_timestamp: {
                    "GPV1.1": {
                        # All "yes" except hours 15, 16, 17 (14:00-17:00 outage)
                        **{str(i): "yes" for i in range(1, 25)},
                        "15": "no",  # 14:00-15:00
                        "16": "no",  # 15:00-16:00
                        "17": "no",  # 16:00-17:00
                    },
                },
            },
            "update": "29.10.2025 13:51",
        }

        day_dt = dt.datetime.fromtimestamp(int(test_timestamp), tz=TZ_UA)

        start_date = day_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_events(start_date, end_date)

        # Should be merged into one continuous event
        assert len(events) == 1
        assert events[0].start.hour == 14
        assert events[0].start.minute == 0
        assert events[0].end.hour == 17
        assert events[0].end.minute == 0

    def test_no_merge_non_adjacent_events(self, api):
        """Test that non-adjacent events are not merged."""
        # Create test data with two separate outage periods
        # This simulates: 10:00-11:00 and 13:00-14:00 (with gap at 12:00)
        test_timestamp = str(int(dt_utils.now().timestamp()))
        api.data = {
            "data": {
                test_timestamp: {
                    "GPV1.1": {
                        # All "yes" except hours 11 and 14
                        **{str(i): "yes" for i in range(1, 25)},
                        "11": "no",  # 10:00-11:00
                        "14": "no",  # 13:00-14:00
                    },
                },
            },
            "update": "29.10.2025 13:51",
        }

        day_dt = dt.datetime.fromtimestamp(int(test_timestamp), tz=TZ_UA)

        start_date = day_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_events(start_date, end_date)

        # Should remain as two separate events
        assert len(events) == 2
        assert events[0].start.hour == 10
        assert events[0].end.hour == 11
        assert events[1].start.hour == 13
        assert events[1].end.hour == 14

    def test_merge_adjacent_with_half_hour_precision(self, api):
        """Test merging events with half-hour precision (second/first)."""
        # Create test data with adjacent half-hour periods
        # This simulates: 12:30-13:00 and 13:00-13:30
        test_timestamp = str(int(dt_utils.now().timestamp()))
        api.data = {
            "data": {
                test_timestamp: {
                    "GPV1.1": {
                        # All "yes" except specific half-hours
                        **{str(i): "yes" for i in range(1, 25)},
                        "13": "second",  # 12:30-13:00
                        "14": "first",  # 13:00-13:30
                    },
                },
            },
            "update": "29.10.2025 13:51",
        }

        day_dt = dt.datetime.fromtimestamp(int(test_timestamp), tz=TZ_UA)

        start_date = day_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_events(start_date, end_date)

        # Should be merged into one continuous event
        assert len(events) == 1
        assert events[0].start.hour == 12
        assert events[0].start.minute == 30
        assert events[0].end.hour == 13
        assert events[0].end.minute == 30

    def test_merge_across_midnight_not_supported(self, api):
        """Test that events across midnight are not merged (DTEK doesn't span days)."""
        # DTEK API processes one day at a time, so midnight spanning isn't relevant
        # This test just ensures the basic functionality works
        test_timestamp = str(int(dt_utils.now().timestamp()))
        api.data = {
            "data": {
                test_timestamp: {
                    "GPV1.1": {
                        # Simple case: 23:00-24:00 outage
                        **{str(i): "yes" for i in range(1, 25)},
                        "24": "no",
                    },
                },
            },
            "update": "29.10.2025 13:51",
        }

        day_dt = dt.datetime.fromtimestamp(int(test_timestamp), tz=TZ_UA)

        start_date = day_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + dt.timedelta(days=1)

        events = api.get_events(start_date, end_date)

        assert len(events) == 1
        assert events[0].start.hour == 23
        assert events[0].start.minute == 0
        assert events[0].end.hour == 0
        assert events[0].end.minute == 0
        assert events[0].end.second == 0


class TestDtekAPIBaseUnusualDays:
    """The parser keeps going through a status or a day that it does not expect."""

    @pytest.mark.parametrize("status", ["second", "msecond"])
    def test_second_half_after_an_unknown_status_starts_at_the_half_hour(self, status):
        """An unknown status opens no outage, so the outage starts at the half hour."""
        assert _parse_group_hours({"13": "?", "14": status}) == [
            (dt.time(13, 30), dt.time(14, 0))
        ]

    def test_day_without_the_group_has_no_events(self, api, sample_data):
        """A day of the schedule that does not list the group gives no events."""
        hours = sample_data["data"][TEST_TIMESTAMP]["GPV1.1"]
        api.data = {**sample_data, "data": {TEST_TIMESTAMP: {"GPV2.1": hours}}}
        day = dt.datetime.fromtimestamp(int(TEST_TIMESTAMP), tz=TZ_UA)

        assert api.get_events(day, day + dt.timedelta(days=1)) == []


def _without_prefix(groups: dict) -> dict:
    """Return the groups with the keys of the Chernivtsi feed: 1.1 for GPV1.1."""
    return {key.removeprefix("GPV"): hours for key, hours in groups.items()}


class TestDtekAPIBaseGroupsWithoutPrefix:
    """A feed that names its groups without GPV gives the same schedule."""

    @pytest.fixture
    def bare_data(self, sample_data):
        """Return the sample schedule with the group keys 1.1 and 1.2."""
        day = sample_data["data"][TEST_TIMESTAMP]
        return {**sample_data, "data": {TEST_TIMESTAMP: _without_prefix(day)}}

    def test_groups(self, api, bare_data):
        """The config flow offers the groups as the feed names them."""
        api.data = bare_data
        assert api.get_dtek_region_groups() == ["1.1", "1.2"]

    def test_group_listed(self, api, bare_data):
        """The configured group is listed, and another group is not."""
        api.data = bare_data
        assert api.is_group_listed() is True
        api.group = "2.1"
        assert api.is_group_listed() is False

    def test_events(self, api, sample_data, bare_data):
        """The events of the group are the events of the same group with GPV."""
        day = dt.datetime.fromtimestamp(int(TEST_TIMESTAMP), tz=TZ_UA)
        api.data = sample_data
        expected = api.get_events(day, day + dt.timedelta(days=1))
        assert expected

        api.data = bare_data
        assert api.get_events(day, day + dt.timedelta(days=1)) == expected

    def test_day_published(self, api, bare_data):
        """The day of the fact schedule is published for the group."""
        api.data = bare_data
        day = dt.datetime.fromtimestamp(int(TEST_TIMESTAMP), tz=TZ_UA).date()
        assert api.is_day_published(day) is True

    def test_scheduled_events(self, api):
        """The weekly preset gives the events of the same preset with GPV."""
        groups = {"GPV1.1": {str(day): {"10": "no", "11": "no"} for day in range(1, 8)}}
        start = dt_utils.now(TZ_UA)
        end = start + dt.timedelta(days=7)
        api.preset_data = {"data": groups}
        expected = api.get_scheduled_events(start, end)
        assert expected

        api.preset_data = {"data": _without_prefix(groups)}
        assert api.get_scheduled_events(start, end) == expected
