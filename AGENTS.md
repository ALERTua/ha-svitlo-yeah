# AGENTS.md

Guidance for AI coding agents working in this repository. Keep changes minimal,
verify against the actual code, and follow the boundaries below.

## Project overview

Svitlo Yeah (Світло Є) is a [Home Assistant](https://www.home-assistant.io/)
custom integration (HACS) that tracks electricity-outage schedules from Ukrainian
energy providers. It exposes outage calendars, an `Electricity` status sensor,
"next outage / next connectivity" timestamp sensors, a force-refresh button, and
a `svitlo_yeah_data_changed` event. It supports many regions/providers (DTEK,
Yasno, and community JSON feeds) with per-group configuration, all set
up through the Home Assistant UI. See `README.md` for the full region list and
entity reference.

This is a HACS integration, **not** a standalone Python library — the API classes
require a running Home Assistant instance (`hass`).

## Repository layout

- `custom_components/svitlo_yeah/` — the integration package (domain: `svitlo_yeah`).
  - `api/` — provider clients that fetch and parse raw outage data
    (`yasno.py`, `dtek/`), plus `common_tools.py`.
  - `coordinator/` — `DataUpdateCoordinator` subclasses per provider that own
    fetch/refresh scheduling and expose events to the entities.
  - `entity.py`, `sensor.py`, `calendar.py`, `button.py` — HA entity platforms.
  - `config_flow.py` — UI setup/options flow.
  - `models/`, `const.py`, `manifest.json`, `translations/`, `icons.json`.
  - `quality_scale.yaml` — the status of each rule of the [integration quality scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/), in the format of Home Assistant core. hassfest skips this file for a custom integration, so no tool checks it. When a change makes a rule done, or breaks a done rule, change its status in the same commit.
  - `brand/` — the icon and the logo that Home Assistant and HACS show. They are copies of `icons/*.png`, which the README uses. If you change an image, change both copies: `tests/test_icons.py` makes sure that they are equal.
- `blueprints/automation/svitlo_yeah/yasno_group_changed.yaml`: the blueprint that pushes the `svitlo_yeah_group_changed` event to a phone. The README has its import button, and `tests/test_blueprint.py` checks it.
- `tests/` — pytest suite (`pytest-asyncio`, `freezegun`, `pytest-homeassistant`).
  - `tests/e2e/` — e2e tests with real network access (see "Testing").
- `conftest.py` — loads the Home Assistant test plugin, also on Windows (see "Testing").
- `script/update_version.py` — bumps the version (see gotcha below).
- `justfile` — canonical task runner. `.ruff.toml`, `.pre-commit-config.yaml`,
  `pyproject.toml` — tooling config.

## Dev environment & commands

The project uses **[uv](https://docs.astral.sh/uv/)**. Run everything through
`uv run` so the project virtualenv is used. Do **not** `cd` into subdirectories
before running commands — run them from the repo root.

Use the `just` recipes. The `justfile` shows what each recipe runs.

- `just install`: after a clone, and after a change of the dependencies.
- `just upgrade`: when you upgrade all dependencies.
- `just lint`: after each code change.
- `just test`: after each change.
- `just test_e2e`: after a change of the code that reads a real source, and before a release. It needs network access.
- `just test_min_ha`: before a release, and after a change of the minimum in `hacs.json`. It runs the tests against that minimum Home Assistant release in `.cache/min-ha/`, and it takes a few minutes, so pre-commit does not run it. It uses the `pytest-homeassistant` release of the minimum, so the minimum cannot be older than 2026.11.0, the first release of that package.
- `just cov`: when you add or change tests, to see the lines of each module that no test runs. Keep each module above 95% (Silver rule `test-coverage`). The recipe fails when the total is below 95%, but it does not check each module, so read the table. `[tool.coverage.report]` in `pyproject.toml` excludes the same lines as Home Assistant core, for example `raise NotImplementedError`.
- `just pre`: before you finish a change.
- `just pre-update`: when you update the versions of the pre-commit hooks.
- `just version X.Y.Z`: when you change the version.

Run any ad-hoc Python via `uv run python ...`.

The pre-commit hooks also run the full test suite, so each commit runs it. They also run the `ty` type checker on the files of `[tool.ty.src]` in `pyproject.toml`, which is `custom_components` only, because the tests use mocks and wrong values on purpose. Fix a type error instead of adding a `ty:ignore` comment.

## Local test Home Assistant (optional)

You need a local Home Assistant only to see the integration work in a real Home Assistant. The test suite does not use it. An agent drives it through the [REST API](https://developers.home-assistant.io/docs/api/rest/) of Home Assistant, and drives the UI through Playwright MCP (see "UI checks with Playwright MCP").

To set it up:

1. Link `custom_components/svitlo_yeah` into the `custom_components` folder of the local Home Assistant configuration.
2. In the local Home Assistant, open your user profile, open the Security tab, and create a long-lived access token.
3. Put the token into the `.env` file in the repository root, on its own line: `HA_TEST_TOKEN=<token>`. Git ignores `.env`.

A script sends the token in the `Authorization: Bearer` header. For example, `POST /api/config/config_entries/flow` starts a config flow, and `GET /api/states/<entity_id>` gives the state of an entity. Read the token from `.env` inside the script, and never put the token on a command line or into output.

Home Assistant loads a code change only after a restart. If the local Home Assistant runs `python -m homeassistant` without a loop that starts it again, the `homeassistant.restart` service stops the server. In that case, ask the user to restart Home Assistant.

### UI checks with Playwright MCP (optional)

The Home Assistant frontend is built from Lit web components with open shadow roots. A browser tool that reads only the light DOM finds an empty page there. The [Playwright MCP](https://github.com/microsoft/playwright-mcp) server gives an accessibility snapshot that includes the shadow DOM, with a `ref` for each element. Thus an agent can walk a check scenario step by step, for example a config flow or a Reconfigure, and click and type by `ref`, without a script and without screenshots.

To set it up:

1. Add a stdio MCP server to your MCP client that runs `npx -y @playwright/mcp@latest --browser firefox --headless --user-data-dir <profile folder> --output-dir <output folder>`. Give both folders a place outside the repository where the server can write. Some MCP hubs start a server in a folder without write access, and then each call fails with `EPERM`.
2. If a call fails with `Browser "firefox" is not installed`, run `npx -y @playwright/mcp@latest install-browser firefox`. A new release of the package can need a new browser build.
3. Sign in to the local Home Assistant once. Start the same server without `--headless`, open `http://127.0.0.1:8123` in its window, and sign in yourself. The profile folder keeps the sign-in for the headless server. Do not let an agent type the password.

Keep `--headless` for the checks. A browser with a window draws no frames while the window is minimized or covered, and then each click waits until it times out. Two browsers cannot use one profile folder at the same time, so close the headless browser before you start the one with a window.

## Code style & conventions

- **Python 3.14+ only.** `requires-python = ">=3.14.2"` (tracking Home Assistant
  core), and ruff `target-version = "py314"`. You may freely use the newest idioms.
- **No `from __future__ import annotations`.** Annotations are deferred by default
  on 3.14; the import is redundant and must not be added.
- **Modern typing:** use PEP 604 unions (`str | None`) and PEP 585 builtins
  (`list[...]`, `dict[...]`) — not `Optional`, `Union`, `List`, `Dict`.
- **`TYPE_CHECKING` guards:** import types used only in annotations under
  `if TYPE_CHECKING:` (see `api/dtek/json.py`). Deferred annotations make this safe.
- **Ruff with `select = ALL`** and `max-complexity = 25`. The `ignore` list of `.ruff.toml` has only the rules that conflict with the formatter, `ANN401` and `CPY001`. The tests skip only the rules that a test has no reason to follow, and `.ruff.toml` gives the reason of each. A module in a subpackage imports a parent module by its absolute name, for example `from custom_components.svitlo_yeah.const import DOMAIN`, because `TID252` forbids `from ..const import DOMAIN`. A method that overrides a method of Home Assistant gets `@override` from `typing`, so that ruff does not report the arguments that it does not use. Prefer a narrowly-scoped `# noqa: RULE  # reason` over broadening the global ignores.
- **Timezone-aware datetimes everywhere.** This is an invariant: HA's
  `calendar.async_get_events` passes tz-aware datetimes, so
  `coordinator.get_events_between` and `api.get_events` datetimes are tz-aware
  too. Never introduce naive datetimes in production paths; parse to aware
  (usually via `homeassistant.util.dt`), and treat provider-local times as
  Europe/Kyiv. `DTZ*` ruff rules enforce this.
- **`# fmt: skip  # remove in 2027` on multi-line `except (...)` tuples**: these
  exist in `api/common_tools.py` and `api/dtek/base.py` to stop the formatter from
  reflowing the exception tuple onto one line. Keep the comment intact when you
  touch those lines; the marker signals it can be revisited in 2027.

## Testing

- A test with the `e2e` marker runs only with `just test_e2e`, not with `just test`.
- Put each test that needs real network access into `tests/e2e/`. `tests/e2e/conftest.py` adds the `e2e` marker to each test in that folder, so a test there needs no marker of its own.
- The tests run with [pytest-homeassistant](https://github.com/home-assistant/core/tree/dev/packages/pytest-homeassistant), the test package of Home Assistant core. It gives the fixtures of the Home Assistant core tests, for example `hass` and `aioclient_mock`. Each release of the package pins one `homeassistant` release, so the two packages move together. For a test that runs the config flow or sets up the integration, use the `hass` fixture.
- Put the shared entry data and the fake answers of the sources into `tests/helpers.py`, and the shared fixtures into `tests/conftest.py`. A test module never imports another test module. A module that sets up an entry or runs the config flow declares `pytestmark = pytest.mark.usefixtures("empty_yasno_region_cache")`. The `hass` fixture enables the custom integrations, so a test does not need the fixture `enable_custom_integrations`.
- The plugin blocks sockets and DNS in each test. `tests/e2e/conftest.py` gives the tests in that folder the real network back.
- Home Assistant does not run on Windows, and the plugin does not load there on its own. The root `conftest.py` makes it load. Its docstring tells why `addopts` in `pyproject.toml` has `-p no:pytest_homeassistant`, and a comment in `pyproject.toml` tells why each test gets a new event loop. Read both before you change these settings.
- **Tests work around the code, not the reverse.** Do **not** compromise or add
  logic to production code merely to satisfy tests. When the test/non-production
  environment differs, absorb that difference inside the test code.
- Async tests use `asyncio_mode = "auto"` with a new event loop for each test; time is
  controlled with `freezegun`.

## Domain knowledge

### Providers & data sources

Outage data comes from two providers, each with its own `api/` client and `coordinator/`: Yasno and DTEK. DTEK and several oblasts are served by **JSON feeds** (community GitHub raw files) via `api/dtek/json.py`. All HTTP uses `aiohttp` through the shared session of `async_get_clientsession(hass)` (rule `inject-websession`), and there is no bespoke HTTP stack. See `README.md` for the authoritative region → provider → source table.

Release 0.11.0 removed E-Svitlo and SOE, the two sources of Sumy and Oblast. `REMOVED_PROVIDERS` in `const.py` maps each removed provider type to the name that the texts show. An entry of such a type does not load: `async_setup_entry` creates the repair issue `provider_removed` for the entry and raises a translated `ConfigEntryError`. The issue asks the user to delete the entry, and `async_remove_entry` deletes the issue. The integration never deletes an entry itself. Reconfigure of such an entry aborts with `provider_removed`.

### Old states until new data

The entities must not become unavailable without need. Until a coordinator gets new data, the entities keep their old states. Thus a coordinator never raises `UpdateFailed` or `ConfigEntryNotReady` when a source does not answer, and a failed fetch keeps the last data. The Bronze rule `test-before-setup` of the integration quality scale conflicts with this requirement, because Home Assistant shows each entity of an entry that retries its setup as unavailable after a restart. The integration does not follow that rule on purpose. For the same reason, it does not follow the Silver rule `entity-unavailable`.

After each fetch, each coordinator calls `_set_last_fetch_failed`, which keeps `last_fetch_failed`. An outdated DTEK schedule is an answer, not a failure. The method writes one `info` line when the source stops answering, and one when it answers again (Silver rule `log-when-unavailable`). Thus the API clients log a failed request only at the debug level. The refresh button reads this flag and then raises a translated `HomeAssistantError`, so that the user sees the failure (Silver rule `action-exceptions`). The button never sets `last_update_success` to `False`, because that makes each entity of the entry unavailable.

When the source answers, `_set_last_fetch_failed` also sets `last_source_answer`, the time of the answer. The diagnostic sensor `last_source_answer` shows it, so that a user and an automation see how long the source is silent. A DTEK source that gives an outdated schedule also answers, so the age of the schedule itself is `schedule_updated_on`. The dev branch of Home Assistant core adds `RestoreDataUpdateCoordinator`, which keeps restored data only until the first failed refresh. This integration keeps the old states instead.

The old states also stay across a restart. `IntegrationCoordinator` keeps the last data of the source in a `Store` with the key `svitlo_yeah.<entry_id>`. `_async_setup` loads it before the first fetch, `_async_store_last_data` saves it when it changed, and `async_remove_entry` in `__init__.py` deletes it. Each provider coordinator implements `_source_data` and `_restore_source_data`. DTEK keeps `fact`, `preset` and the `attention` text of a feed that has it, and Yasno keeps the planned outages and the region of the entry, and during emergency outages the DTEK schedule (see «DTEK hours of a Yasno emergency»). A Yasno entry with an address also keeps the state of the check of its address (see «Yasno address»). A kept Yasno region only names the device: the client still asks the source for the regions, so that a change at the source comes through. The kept answer about the group (`group_listed`) counts only when the kept group is the configured group, because a Reconfigure changes the group. While the source lacks the group, the coordinator fires no `svitlo_yeah_data_changed`, and the store also keeps the outages from before the gap (`outages_before_gap`). Thus after a restart in the gap, the coordinator compares the returned schedule with these outages, not with the empty schedule of the gap. The store also keeps `last_source_answer`. A poll that changes only that time saves with `async_delay_save` and `ANSWER_TIME_SAVE_DELAY`, because each answer moves the time. Each call of `async_delay_save` moves the waiting save later, so only the first such poll starts it, and the save takes the newest data from `_take_waiting` when it writes. A save of changed data marks the data as kept before its write, so that an unload during the write does not write older data after it. `async_shutdown` writes a waiting save at once, so that it does not come after the save of a reloaded entry or after the removal of the store.

### Yasno address

A Yasno entry has an address when its data has `street` and `house`, and `city` in a region with cities. `YasnoAddress.from_entry_data` reads them, and `YasnoAddress.text` is the name of the entry and of its device. An address entry and a group entry are two kinds of entry. Thus `_async_abort_if_repeated` compares addresses with addresses and groups with groups. The keys `city`, `street` and `house` are optional, so they need no new `VERSION` (see the comment above `VERSION` in `config_flow.py`).

The entry keeps the names of the address as Yasno writes them, and the group. It never keeps the ids of Yasno, because Yasno changes its ids every few days. `YasnoApi.resolve_address` searches the city, the street and the house by their names, level by level, and then asks for the group of the house. `_one_match` takes the one item that has the name. The search has three results (`AddressResult`):

- `FOUND`: Yasno gives a group.
- `NOT_FOUND`: a 404 whose body is a JSON object with `"code": "EntryNotFound"`, or a list of fewer than 20 items (`YASNO_ADDRESS_MATCHES_CAP`) without an exact match.
- `UNKNOWN`: no connection, a 5xx, another 404, an answer of another shape, or two exact matches. Another 404 can come from an endpoint that Yasno moved, so it says nothing about the address. A list of 20 items without an exact match is `UNKNOWN` too, because the cap cut the list and the name can be missing. When the direct query of the stored house is cut at 20 without the house, the result stays `UNKNOWN`, because each other query that can find the house gives a longer list.

Yasno lists some houses of Dnipro only as their inputs, for example «1 ввод 1» and «1 ввод 2», and each input has its own group. A stored house «1» then has no exact match, and `_resolve_inputs` looks for its inputs. A list that is not cut holds them already. A cut list asks the query «1 ввод», and a cut answer to that query is `UNKNOWN`. All inputs in one group give `FOUND` with that group. Inputs in two groups give `NOT_FOUND`, because the stored house does not tell its input. Thus the repair issue `address_not_found` asks the user to select the input with a Reconfigure. An input without a sure answer and no second group gives `UNKNOWN`.

`YasnoCoordinator._async_after_update` runs the check once a week (`ADDRESS_CHECK_INTERVAL`), after the fetch of the schedule. When that fetch failed (`last_fetch_failed`), a due check waits for the next poll, because Yasno does not answer. A forced check runs anyway. The check never runs in the first refresh, where the entry state is `SETUP_IN_PROGRESS`. The update listener that reloads the entry with a new group comes only after the first refresh. Also the first refresh holds up the start of Home Assistant. An entry without a state starts the clock and runs no check, so a restart and a new address start no check at once. `AddressCheck` is the state: the address, `next_check`, `pending_group` and `not_found_count`. It lives under the key `address_check` in the `source` data of the store of the entry. A kept state of another address counts as no state, because a Reconfigure can change the address.

What a result does:

- `FOUND` with the group of the entry: the next check is in a week, and the repair issue goes away.
- `FOUND` with another group that the planned outages list: the first check sets `pending_group`, sets `not_found_count` to 0 and plans the next check in one hour (`ADDRESS_RETRY_INTERVAL`). The entry switches when a check finds the same group again, or at once when the check is forced by the button.
- `NOT_FOUND`: the result sets `pending_group` to None, because two checks with no `NOT_FOUND` between them must find a new group. The first result plans a retry in one hour. After `NOT_FOUND_IN_A_ROW` (2) results with no `FOUND` result between them, the coordinator writes one warning and creates the repair issue `address_not_found`. The group stays, and the next check is in a week.
- `UNKNOWN`, or `FOUND` with a group that the planned outages lack: the next try is in one hour. Only these results keep `not_found_count` and `pending_group` as they are. Thus an `UNKNOWN` between two `NOT_FOUND` results does not reset the count.
- An exception of the Yasno requests of a check (`resolve_address`) becomes `UNKNOWN`. The code after the answer catches no exception. A check never fails the poll, makes no entity unavailable and changes no schedule.

A check waits for Yasno, so the entry can change meanwhile. `_async_check_address` drops its answer in three cases. The coordinator shut down, the entry has another address, or `_address_check` is not the state that the check started with. The last case is a Reconfigure that found the address meanwhile. That Reconfigure wins through `async_address_found`, which starts the clock again, deletes the repair issue and saves the store. `_async_create_address_issue` waits for the texts and then reads the state again. The issue shows only while the state counts `NOT_FOUND_IN_A_ROW` results.

`_async_switch_group` saves the store first, with the clock restarted, because the coordinator of the reloaded entry reads the store. Then it updates the entry, and the update listener reloads it. Then `_notify_group_changed` fires the event `svitlo_yeah_group_changed` (`config_entry_id`, `old_group`, `new_group`) and creates the notification `svitlo_yeah_group_changed_<entry_id>`. No await comes between the check of the entry and `async_update_entry`. `async_remove_entry` dismisses the notification, and an unload keeps it, because the new group itself reloads the entry.

The address never goes into a log line of the integration, the diagnostics or the event. The title of an address entry is the address, and the repr of an entry holds its title. Thus a log line names `entry.entry_id`, never the entry, and an error gives its type only. Home Assistant core still logs the title of an entry when its setup or its unload fails (`config_entries.py`), and the integration cannot change that. The diagnostics redact `city`, `street` and `house`, and the state of the check in them has no address.

The button `check_group` exists only on an address entry: `async_check_address_now` forces one check inside a poll, and the button platform removes the button when the entry has no address. The sensor `group` exists on each Yasno entry. Home Assistant reads `entity_registry_enabled_default` only when the registry adds the entity the first time. Thus `_enable_group_sensor` enables a sensor that the integration disabled, when a Reconfigure gives the entry an address. Home Assistant then reloads the entry once more, 30 seconds later. A sensor that the user disabled stays disabled. When the system option «Enable newly added entities» of the entry is off (`pref_disable_new_entities`), `_enable_group_sensor` does nothing.

### DTEK hours of a Yasno emergency

For a day of emergency outages, Yasno gives the status `EmergencyShutdowns` and no slots. The outage-data-ua feeds still give hours for that day, although their schedule does not apply. `YASNO_DTEK_SOURCES` in `const.py` maps a Yasno provider (region id, dso id) to the DTEK source with the same groups. The Yasno and the DTEK schedules of each group of Kyiv (902) and of DnEM (301) were equal on days without an emergency. CEK (303) is not in the map: the Dnipro feed has the groups of DnEM, and the same group number there is another schedule. `tests/e2e/test_yasno_dtek_groups.py` makes sure that each source of the map still lists the groups of Yasno.

`YasnoCoordinator` has a `DtekAPIJson` of its own for such a provider. It asks the feed only while the group has an emergency day. `_emergency_day_outages` cuts the hours to the emergency days, because Yasno gives the hours of each other day itself. `get_scheduled_events_between` then merges the parts of an outage that touch at midnight.

- The hours are scheduled outages (MAY happen), never planned ones (WILL happen). Thus `current_state`, `next_planned_outage`, `next_connectivity` and the planned calendar show only the emergency, and an automation on them does not announce a schedule that does not apply.
- The feed is not the source of the entry. Its failure does not change `last_fetch_failed` or `last_source_answer`, and its last hours stay. A change of its hours fires no `svitlo_yeah_data_changed`.
- The store keeps the schedule of the feed under the key `dtek_fact`, only while the group has an emergency day.

### DTEK JSON freshness

`api/dtek/json.py` fetches JSON with a `fact` (and optional `preset`) structure and checks an `update` timestamp against `DTEK_FRESH_DATA_DAYS`. `fetch_data` returns a `FetchResult` enum — `FRESH`, `STALE`, or `UNAVAILABLE`. Newly fetched stale data is only adopted during setup with explicit user consent (`allow_stale_data=True`). At runtime, `STALE` leaves `self.data` as it is. Thus the coordinator keeps serving the last fresh copy, also after that copy is older than `DTEK_FRESH_DATA_DAYS`. The store of the entry keeps that copy across a restart (see «Old states until new data»). `test_stale_at_runtime_keeps_the_last_fresh_copy` pins this behavior. The `update` field uses `DD.MM.YYYY HH:MM` (or `HH:MM DD.MM.YYYY`).

A source can give a schedule without a readable `update`. For example, the outage-data-ua feeds give `"update": null` while they take the schedule from their backup source (`meta.fallback`). Then `_reaches_today` decides: the schedule is `FRESH` when `fact.data` has the current day in Kyiv or a later one, else `STALE`. When a region has two sources, a fresh answer with a time wins over a fresh one without it. `schedule_updated_on` is unknown while the source gives no time. The integration does not use `lastUpdated` of the feed in its place, because that time moves at each run of the feed, also without a change of the schedule.

Without a readable `update`, a part that the answer lacks is no news. Thus `_adopt` keeps the days after the last day of the answer, for example the schedule of tomorrow, so that they do not look like cancelled outages. It also keeps the last weekly preset when the new one has no hours, as in the answers from the backup source. An answer with a readable `update` always replaces both.

The outage-data-ua feeds also give `attention`: `{"text": ...}` with the text of the «Шановні клієнти!» window of the DTEK site, or `null`. `DtekAPIJson` keeps `has_attention` (the answer has the key) and `attention` (the text or None). The feed reads the warning at each run, but the schedule keeps its own `update` date. Thus a `STALE` answer at runtime still gives its warning, while `self.data` keeps the last fresh schedule. The electricity sensor shows the attribute `attention` only when the feed has the key, through `electricity_attributes` of the coordinator. The text is free text of DTEK, so an empty text does not mean that no emergency outage happens. No DTEK JSON source gives an emergency state, and the group step of such an entry says so (`dtek_json_no_emergency`).

### Hour-status grid (DTEK schedule encoding)

Per-day schedules are a map of hour-index → status string (parsed in
`api/dtek/base.py`). Status values:

- `"yes"` — no outage (ends any open outage).
- `"no"` — full-hour outage (continues an existing outage).
- `"second"` — outage in the **second** half hour (`hh:30`–`hh+1:00`); typically the
  **start** of a range. The first half hour has power, so it ends an open outage at `hh:00`.
- `"first"` — outage in the **first** half hour (`hh:00`–`hh:30`); typically the
  **end** of a range, and always closes at `hh:30`.
- Maybe/possible-outage variants also exist: `"maybe"`, `"msecond"`, `"mfirst"`
  (and `"?"`). They are less exact than their definite counterparts: `"msecond"` does not end
  an open outage, and `"mfirst"` before `"no"` does not end its own. The Poltava feed gives `"msecond"`
  for an hour whose first half has no power and whose second half is possible, because no status
  names that pair. A literal reading would show power there.

`"first"`/`"second"` appear at range boundaries; `"no"`/`"maybe"` fill the interior.
Example: `13:"second", 14:"no", 15:"no", 16:"no", 17:"first"` → a single outage
range `12:30`–`16:30`. Consult `base.py` for the exact merging logic and the
`Scheduled` (may happen) vs `Planned` (will happen) distinction.

## Agent workflow & boundaries

- **Raise open questions before implementing.** If requirements are ambiguous or a
  change risks the invariants above, ask first.
- **Use a markdown checklist for multi-step work.** For any multi-stage
  implementation, write a checklist, tick items off as you complete them, and
  return the updated list.
- **Never touch git history or the index.** You are **not** allowed to run
  `git add`, `git commit`, `git rm`, or anything that stages or commits. Producing
  a diff or a commit message does not imply permission to commit.
- **Version-sync gotcha:** the version lives in **both** `pyproject.toml` (`version = "..."`) and `custom_components/svitlo_yeah/manifest.json` (`"version"`). They must match. Use `just version X.Y.Z` rather than editing either by hand.
