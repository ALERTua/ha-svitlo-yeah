"""Tests for JSON DTEK API (alternative data sources)."""

import time
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

# noinspection PyProtectedMember
from custom_components.svitlo_yeah.api.dtek.json import (
    DtekAPIJson,
    FetchResult,
    _is_data_sufficiently_fresh,
    _parse_update_dt,
)
from custom_components.svitlo_yeah.const import TZ_UA
from tests.helpers import (
    DTEK_ATTENTION_TEXT,
    fact_with_an_outage_today,
    kyiv_midnight,
    make_response,
    set_session_responses,
)

TEST_GROUP = "1.1"
TEST_URLS = ["https://example.com/data1.json", "https://example.com/data2.json"]


def _make_api(**kwargs: object) -> DtekAPIJson:
    """Create a DtekAPIJson with the HA shared session mocked out."""
    with patch(
        "custom_components.svitlo_yeah.api.dtek.json.async_get_clientsession",
        return_value=MagicMock(),
    ):
        return DtekAPIJson(MagicMock(), **kwargs)


@pytest.fixture(name="process_in_utc")
def _process_in_utc(monkeypatch):
    """Run the clock of the process in UTC, so that it differs from Kyiv."""
    if not hasattr(time, "tzset"):
        pytest.skip("Windows cannot change the time zone of a running process")
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture(name="api")
def _api():
    """Create a JSON DTEK API instance."""
    return _make_api(urls=TEST_URLS, group=TEST_GROUP)


def _payload(update_dt: datetime, preset: dict | None = None) -> dict:
    """Wrap sample fact data in the real `{fact, preset}` source envelope."""
    return {"fact": create_sample_json_data(update_dt), "preset": preset or {}}


def create_sample_json_data(update_dt: datetime | None = None):
    """Create sample JSON data with specified update_dt."""
    now = datetime.now(UTC)
    update_dt = update_dt or now
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "data": {
            # The sources key each day by its whole Unix timestamp
            str(int(midnight.timestamp())): {
                "GPV1.1": {
                    "1": "yes",
                    "2": "yes",
                    "3": "yes",
                    "10": "no",
                    "11": "no",
                    "12": "no",
                    "13": "yes",
                    "14": "yes",
                    "15": "yes",
                },
            },
        },
        "update": update_dt.strftime("%d.%m.%Y %H:%M"),
        "today": midnight.timestamp(),
    }


class TestJsonDtekAPIInit:
    """Test JsonDtekAPI initialization."""

    def test_init_with_group_and_urls(self):
        """Test initialization with group and URLs."""
        api = _make_api(urls=TEST_URLS, group=TEST_GROUP)
        assert api.group == TEST_GROUP
        assert api.urls == TEST_URLS
        assert api.data is None

    def test_init_without_group(self):
        """Test initialization without group."""
        api = _make_api(urls=TEST_URLS)
        assert api.group is None


class TestJsonDtekAPIFetchData:
    """Test JSON data fetching methods."""

    async def test_fetch_data_no_fallback_when_stale(self, api):
        """When all sources are stale, the data stays None: there is no fallback."""
        stale_data = create_sample_json_data(
            datetime.now(UTC) - timedelta(days=1000)
        )  # 2+ days old
        stale_payload = {"fact": stale_data, "preset": {}}

        # First call - all sources stale, so data remains None
        set_session_responses(api, [make_response(stale_payload) for _ in TEST_URLS])
        await api.fetch_data()
        assert api.data is None

        # Second call - still None (no caching of stale data)
        set_session_responses(api, [make_response(stale_payload) for _ in TEST_URLS])
        await api.fetch_data()
        assert api.data is None

    async def test_fetch_data_all_fail(self, api):
        """Test when all URLs fail."""
        set_session_responses(api, [make_response(raise_error=True) for _ in TEST_URLS])
        await api.fetch_data()
        # Should not crash, data remains None
        assert api.data is None


class TestJsonDtekAPIStaleData:
    """Test the FetchResult contract and stale-data adoption."""

    async def test_fresh_returns_fresh_regardless_of_flag(self, api):
        """A fresh source yields FRESH and populated data under either flag."""
        fresh = _payload(datetime.now(UTC) - timedelta(hours=1))

        for allow in (False, True):
            api.data = None
            set_session_responses(api, [make_response(fresh)])
            result = await api.fetch_data(allow_stale_data=allow)
            assert result is FetchResult.FRESH
            assert api.data is not None

    async def test_stale_without_allow_keeps_data_none(self, api):
        """All-stale sources yield STALE but do not populate data by default."""
        stale = _payload(datetime.now(UTC) - timedelta(days=1000))

        set_session_responses(api, [make_response(stale), make_response(stale)])
        result = await api.fetch_data()

        assert result is FetchResult.STALE
        assert api.data is None

    async def test_stale_at_runtime_keeps_the_last_fresh_copy(self, api):
        """A source that turns stale keeps the last fresh data of this run."""
        fresh = _payload(datetime.now(UTC) - timedelta(hours=1))
        stale = _payload(datetime.now(UTC) - timedelta(days=1000))
        set_session_responses(api, [make_response(fresh)])
        await api.fetch_data()

        set_session_responses(api, [make_response(stale), make_response(stale)])
        result = await api.fetch_data()

        assert result is FetchResult.STALE
        assert api.data["update"] == fresh["fact"]["update"]

    async def test_stale_with_allow_adopts_data(self, api):
        """With consent, the freshest stale source is adopted into data."""
        stale = _payload(datetime.now(UTC) - timedelta(days=1000))

        set_session_responses(api, [make_response(stale)])
        result = await api.fetch_data(allow_stale_data=True)

        assert result is FetchResult.STALE
        assert api.data is not None
        assert api.get_dtek_region_groups() == ["1.1"]

    async def test_stale_with_allow_picks_freshest(self, api):
        """When several stale sources exist, the newest one wins."""
        older = _payload(datetime.now(UTC) - timedelta(days=1000))
        newer = _payload(datetime.now(UTC) - timedelta(days=10))

        set_session_responses(api, [make_response(older), make_response(newer)])
        result = await api.fetch_data(allow_stale_data=True)

        assert result is FetchResult.STALE
        assert api.data["update"] == newer["fact"]["update"]

    async def test_no_sources_returns_unavailable(self, api):
        """When every source errors, the result is UNAVAILABLE under any flag."""
        for allow in (False, True):
            api.data = None
            set_session_responses(
                api,
                [make_response(raise_error=True), make_response(raise_error=True)],
            )
            result = await api.fetch_data(allow_stale_data=allow)
            assert result is FetchResult.UNAVAILABLE
            assert api.data is None


class TestJsonDtekAPIWithoutUpdateTime:
    """Test a source that gives a schedule, but not the time of its last update."""

    @staticmethod
    def _undated(day: datetime) -> dict:
        """Build an answer without the update time, with the schedule of one day."""
        fact = fact_with_an_outage_today(datetime.now(UTC))
        fact["data"] = {str(int(day.timestamp())): {"GPV1.1": {"10": "no"}}}
        fact["update"] = None
        return {"fact": fact, "preset": {}}

    @pytest.mark.parametrize(
        "update", [None, "", "soon"], ids=["null", "empty", "text"]
    )
    async def test_the_schedule_of_today_is_fresh(self, api, update):
        """The schedule comes through, and its update time stays unknown."""
        payload = self._undated(kyiv_midnight())
        payload["fact"]["update"] = update
        set_session_responses(api, [make_response(payload)])

        assert await api.fetch_data() is FetchResult.FRESH

        assert api.data == payload["fact"]
        assert api.get_updated_on() is None

    @pytest.mark.parametrize(
        ("days", "result"),
        [(-1, FetchResult.STALE), (0, FetchResult.FRESH), (1, FetchResult.FRESH)],
        ids=["yesterday", "today", "tomorrow"],
    )
    async def test_the_last_day_decides(self, api, freezer, days, result):
        """The current day is the day in Kyiv, also while UTC has the day before."""
        freezer.move_to("2026-12-29 22:30:00")
        payload = self._undated(kyiv_midnight() + timedelta(days=days))
        set_session_responses(api, [make_response(payload), make_response(payload)])

        assert await api.fetch_data() is result

    async def test_a_past_day_beside_today_is_fresh(self, api):
        """Some feeds also keep the past days."""
        payload = self._undated(kyiv_midnight())
        past = self._undated(kyiv_midnight() - timedelta(days=1))
        payload["fact"]["data"] |= past["fact"]["data"]
        set_session_responses(api, [make_response(payload)])

        assert await api.fetch_data() is FetchResult.FRESH

    @pytest.mark.parametrize("dated", [False, True], ids=["undated", "dated"])
    async def test_only_an_answer_with_a_time_removes_tomorrow(self, api, dated):
        """Without a time, the lack of tomorrow does not cancel its outages."""
        # The day of the last answer is the UTC midnight, as in one of the feeds
        tomorrow = kyiv_midnight() + timedelta(days=1, hours=2)
        first = self._undated(kyiv_midnight())
        first["fact"]["data"] |= self._undated(tomorrow)["fact"]["data"]
        first["fact"]["update"] = datetime.now(TZ_UA).strftime("%d.%m.%Y %H:%M")
        second = self._undated(kyiv_midnight())
        second["fact"]["data"] = {
            key: {"GPV1.1": {"12": "no"}} for key in second["fact"]["data"]
        }
        if dated:
            second["fact"]["update"] = first["fact"]["update"]

        for payload in (first, second, second):
            set_session_responses(api, [make_response(payload)])
            assert await api.fetch_data() is FetchResult.FRESH

        events = api.get_events(kyiv_midnight(), tomorrow + timedelta(days=1))
        today = kyiv_midnight().date()
        starts = [(today, 11)]
        if not dated:
            starts.append((tomorrow.date(), 9))
        assert [(event.start.date(), event.start.hour) for event in events] == starts

    async def test_the_new_schedule_of_tomorrow_replaces_the_last_one(self, api):
        """A day that the answer has comes from the answer, also with another key."""
        tomorrow = kyiv_midnight() + timedelta(days=1)
        for start in (tomorrow + timedelta(hours=2), tomorrow):
            payload = self._undated(start)
            set_session_responses(api, [make_response(payload)])
            assert await api.fetch_data() is FetchResult.FRESH
        assert api.data == payload["fact"]

    async def test_no_days_are_stale(self, api):
        """A source without outages and without a time cannot prove its age."""
        payload = {"fact": {"data": [], "update": None}, "preset": {}}
        set_session_responses(api, [make_response(payload), make_response(payload)])

        assert await api.fetch_data() is FetchResult.STALE

    async def test_an_old_schedule_gives_only_its_warning(self, api):
        """The last fresh schedule stays, and the warning of the answer is new."""
        fresh = _payload(datetime.now(UTC))
        old = self._undated(kyiv_midnight() - timedelta(days=1)) | {
            "attention": {"text": DTEK_ATTENTION_TEXT}
        }
        set_session_responses(api, [make_response(fresh)])
        await api.fetch_data()
        set_session_responses(api, [make_response(old), make_response(old)])

        assert await api.fetch_data() is FetchResult.STALE

        assert api.data == fresh["fact"]
        assert api.attention == DTEK_ATTENTION_TEXT

    @pytest.mark.parametrize("dated_first", [True, False])
    async def test_a_fresh_answer_with_a_time_wins(self, api, dated_first):
        """A source that gives the time comes before one that does not."""
        dated = _payload(datetime.now(UTC))
        undated = self._undated(kyiv_midnight())
        answers = [make_response(dated), make_response(undated)]
        set_session_responses(api, answers if dated_first else answers[::-1])

        assert await api.fetch_data() is FetchResult.FRESH

        assert api.data == dated["fact"]

    @pytest.mark.parametrize("dated_first", [True, False])
    async def test_a_fresh_answer_without_a_time_wins_over_a_stale_one(
        self, api, dated_first
    ):
        """The schedule of today comes before an old one with a time."""
        stale = _payload(datetime.now(UTC) - timedelta(days=10))
        undated = self._undated(kyiv_midnight())
        answers = [make_response(stale), make_response(undated)]
        set_session_responses(api, answers if dated_first else answers[::-1])

        assert await api.fetch_data() is FetchResult.FRESH

        assert api.data == undated["fact"]

    @pytest.mark.parametrize("dated_first", [True, False])
    async def test_a_stale_answer_with_a_time_wins(self, api, dated_first):
        """With consent, a known age wins over an unknown age, in any order."""
        dated = _payload(datetime.now(UTC) - timedelta(days=10))
        undated = self._undated(kyiv_midnight() - timedelta(days=1))
        answers = [make_response(dated), make_response(undated)]
        set_session_responses(api, answers if dated_first else answers[::-1])

        assert await api.fetch_data(allow_stale_data=True) is FetchResult.STALE

        assert api.data == dated["fact"]


class TestJsonDtekAPIPreset:
    """Test which weekly schedule stays after an answer."""

    @staticmethod
    def _preset(hours: dict, name: str) -> dict:
        return {"data": {"GPV1.1": {"1": hours}}, "sch_names": {"GPV1.1": name}}

    async def _fetch(self, api, preset: dict | None, *, dated: bool) -> None:
        fact = fact_with_an_outage_today(datetime.now(UTC))
        if not dated:
            fact["update"] = None
        set_session_responses(api, [make_response({"fact": fact, "preset": preset})])
        assert await api.fetch_data() is FetchResult.FRESH

    @pytest.mark.parametrize("without_hours", ["empty_days", "empty", "null"])
    async def test_an_undated_answer_without_hours_keeps_the_last_one(
        self, api, without_hours
    ):
        """The weekly schedule stays until the source gives a new one."""
        last = self._preset({"10": "maybe"}, "last")
        new = {"empty_days": self._preset({}, "new"), "empty": {}, "null": None}
        await self._fetch(api, last, dated=True)
        await self._fetch(api, new[without_hours], dated=False)
        assert api.preset_data == last

    @pytest.mark.parametrize(
        ("hours", "dated"),
        [({"11": "maybe"}, False), ({"11": "maybe"}, True), ({}, True)],
        ids=["undated-hours", "dated-hours", "dated-without-hours"],
    )
    async def test_another_answer_replaces_the_last_one(self, api, hours, dated):
        """A source with a time can also end its weekly schedule."""
        new = self._preset(hours, "new")
        await self._fetch(api, self._preset({"10": "maybe"}, "last"), dated=True)
        await self._fetch(api, new, dated=dated)
        assert api.preset_data == new

    async def test_a_first_undated_answer_gives_its_names(self, api):
        """Without a last weekly schedule, the names of the groups come through."""
        new = self._preset({}, "new")
        await self._fetch(api, new, dated=False)
        assert api.preset_data == new


class TestJsonDtekAPIAttention:
    """Test the warning of the DTEK site that some feeds give as `attention`."""

    TEXT = DTEK_ATTENTION_TEXT

    async def _fetch(self, api, payload: dict, **kwargs: bool) -> FetchResult:
        set_session_responses(api, [make_response(payload)])
        return await api.fetch_data(**kwargs)

    @pytest.mark.parametrize(
        ("attention", "text"),
        [
            ({"text": TEXT}, TEXT),
            ({"text": f"  {TEXT}\n"}, TEXT),
            (None, None),
            ({"text": "  "}, None),
            ({"text": 5}, None),
            ("not a dict", None),
        ],
        ids=["text", "padded", "null", "blank", "not-text", "not-a-dict"],
    )
    async def test_a_feed_with_the_key(self, api, attention, text):
        """A feed with the key gives the text, or None while DTEK shows no warning."""
        payload = _payload(datetime.now(UTC)) | {"attention": attention}
        await self._fetch(api, payload)
        assert api.has_attention is True
        assert api.attention == text

    async def test_a_feed_without_the_key(self, api):
        """A feed without the key gives no warning at all."""
        await self._fetch(api, _payload(datetime.now(UTC)))
        assert api.has_attention is False
        assert api.attention is None

    async def test_the_next_answer_replaces_the_warning(self, api):
        """A new answer without the key removes the warning of the last answer."""
        payload = _payload(datetime.now(UTC))
        await self._fetch(api, payload | {"attention": {"text": self.TEXT}})
        await self._fetch(api, payload)
        assert api.has_attention is False
        assert api.attention is None

    async def test_a_stale_answer_at_runtime_gives_its_warning(self, api):
        """A stale answer keeps the last fresh schedule, but its warning is new."""
        fresh = _payload(datetime.now(UTC))
        stale = _payload(datetime.now(UTC) - timedelta(days=1000)) | {
            "attention": {"text": self.TEXT}
        }
        await self._fetch(api, fresh)
        set_session_responses(api, [make_response(stale), make_response(stale)])

        assert await api.fetch_data() is FetchResult.STALE

        assert api.data == fresh["fact"]
        assert api.has_attention is True
        assert api.attention == self.TEXT

    async def test_a_stale_answer_with_consent_gives_its_warning(self, api):
        """The stale answer that the user accepts gives its own warning."""
        stale = _payload(datetime.now(UTC) - timedelta(days=1000))
        result = await self._fetch(
            api, stale | {"attention": {"text": self.TEXT}}, allow_stale_data=True
        )
        assert result is FetchResult.STALE
        assert api.attention == self.TEXT


class TestJsonDtekAPIFreshness:
    """Test data freshness checking."""

    def test_is_data_fresh(self):
        """Test freshness detection."""
        # Test with current time minus 1 hour (should definitely be fresh)
        recent_time = datetime.now(UTC) - timedelta(hours=1)
        current_data = create_sample_json_data(recent_time)
        assert _is_data_sufficiently_fresh(current_data)

    def test_is_data_stale(self):
        """Test stale data detection."""
        # Very old data
        old_data = create_sample_json_data(datetime.now(UTC) - timedelta(days=1000))
        assert not _is_data_sufficiently_fresh(old_data)

    @pytest.mark.usefixtures("process_in_utc")
    @pytest.mark.parametrize("update", ["05.10.2026 10:00", "10:00 05.10.2026"])
    def test_update_is_a_time_in_kyiv(self, update):
        """The update time of the source is Kyiv time, whatever the process clock."""
        assert _parse_update_dt(update) == datetime(2026, 10, 5, 7, 0, tzinfo=UTC)

    def test_is_data_missing_timestamp(self):
        """Test data without timestamp."""
        data_no_timestamp = {}
        assert not _is_data_sufficiently_fresh(data_no_timestamp)

    def test_is_data_invalid_timestamp(self):
        """Test data with invalid timestamp."""
        data_bad_timestamp = {
            "regionId": "test",
            "fact": {
                "update": "invalid-date",
            },
        }
        assert not _is_data_sufficiently_fresh(data_bad_timestamp)
