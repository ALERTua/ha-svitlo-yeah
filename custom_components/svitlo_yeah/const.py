"""Constants for the Svitlo Yeah integration."""

from typing import Final
from zoneinfo import ZoneInfo

DOMAIN: Final = "svitlo_yeah"
NAME: Final = "Svitlo Yeah | Світло Є"

# Configuration option
CONF_REGION: Final = "region"
CONF_PROVIDER: Final = "provider"
CONF_GROUP: Final = "group"
CONF_PROVIDER_TYPE: Final = "provider_type"
# The optional keys of a Yasno entry with an address. Each holds the text that Yasno
# writes, never an id, because Yasno changes its ids. A group entry has none of them.
# The city of the address, only in a region with cities, for example «м. Дніпро»
CONF_CITY: Final = "city"
# The street of the address, for example «вул. Сверстюка Євгена»
CONF_STREET: Final = "street"
# The house of the address, with its letter if it has one, for example «12Б»
CONF_HOUSE: Final = "house"
# The keys of an entry that name the address of a person, so no log line shows them
ADDRESS_KEYS: Final = (CONF_CITY, CONF_STREET, CONF_HOUSE)

# Provider types
PROVIDER_TYPE_YASNO: Final = "yasno"
PROVIDER_TYPE_DTEK_JSON: Final = "dtek_json"
# The provider types that release 0.11.0 removed, with the name that the texts show
REMOVED_PROVIDERS: Final[dict[str, str]] = {"e-svitlo": "E-Svitlo", "soe": "SOE"}

# Provider name simplification
PROVIDER_DTEK_FULL: Final = "ДТЕК КИЇВСЬКІ ЕЛЕКТРОМЕРЕЖІ"
PROVIDER_DTEK_SHORT: Final = "ДТЕК"

TZ_UA = ZoneInfo("Europe/Kyiv")

# Costants
UPDATE_INTERVAL: Final = 15
DTEK_FRESH_DATA_DAYS: Final = 2

# The schedules count the hours of one day; 23:59 stands for the end of a day
HOURS_IN_DAY: Final = 24
MINUTES_IN_DAY: Final = HOURS_IN_DAY * 60
LAST_HOUR: Final = 23
LAST_MINUTE: Final = 59

# API Endpoints
# The base of the address endpoints of Yasno: regions, cities, streets, houses, group
YASNO_ADDRESSES_ENDPOINT: Final = (
    "https://app.yasno.ua/api/blackout-service/public/shutdowns/addresses/v2/"
)
YASNO_REGIONS_ENDPOINT: Final = YASNO_ADDRESSES_ENDPOINT + "regions"
YASNO_PLANNED_OUTAGES_ENDPOINT: Final = "https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/{region_id}/dsos/{dso_id}/planned-outages"
# The Yasno page of each region, by the region id, as the page script of Yasno has them
YASNO_REGION_PAGES: Final[dict[int, str]] = {
    25: "https://static.yasno.ua/kyiv/outages",
    3: "https://static.yasno.ua/dnipro/outages",
}


def yasno_region_page(region_id: int | None) -> str:
    """Return the Yasno page of the region, or the page of Київ for another region."""
    return YASNO_REGION_PAGES.get(region_id, YASNO_REGION_PAGES[25])


# Yasno gives at most this many matches of one search of an address
YASNO_ADDRESS_MATCHES_CAP: Final = 20
# Yasno finds a street only from this many letters
YASNO_STREET_QUERY_MIN: Final = 3
# Stops a list of houses that does not end. A usual street takes 10 requests, and a
# long one about 80.
YASNO_HOUSE_LIST_REQUESTS_MAX: Final = 300

# API Block names
BLOCK_KEY_STATUS: Final = "status"

# Translation Keys
DEVICE_NAME_YASNO_TRANSLATION_KEY = "device_name_yasno"
DEVICE_NAME_DTEK_TRANSLATION_KEY = "device_name_dtek"
DEVICE_MANUFACTURER = NAME
PROVIDER_TO_DEVICE_NAME_MAP: Final = {
    PROVIDER_TYPE_YASNO: DEVICE_NAME_YASNO_TRANSLATION_KEY,
    PROVIDER_TYPE_DTEK_JSON: DEVICE_NAME_DTEK_TRANSLATION_KEY,
}


def common_translation_key(name: str) -> str:
    """Return the key of a text of the common section, for example a region name."""
    return f"component.{DOMAIN}.common.{name}"


TRANSLATION_KEY_EVENT_PLANNED_OUTAGE: Final = common_translation_key(
    "event_name_planned_outage"
)
TRANSLATION_KEY_EVENT_SCHEDULED_OUTAGE: Final = common_translation_key(
    "event_name_scheduled_outage"
)
TRANSLATION_KEY_EVENT_EMERGENCY_OUTAGE: Final = common_translation_key(
    "event_name_emergency_outage"
)
# The note of the group step: a DTEK JSON source gives no emergency state
TRANSLATION_KEY_DTEK_JSON_NO_EMERGENCY: Final = common_translation_key(
    "dtek_json_no_emergency"
)
# Repair issues: the translation key, and the prefix of the issue id
ISSUE_GROUP_NOT_LISTED: Final = "group_not_listed"
ISSUE_ADDRESS_NOT_FOUND: Final = "address_not_found"
ISSUE_PROVIDER_REMOVED: Final = "provider_removed"


EVENT_DATA_CHANGED: Final = f"{DOMAIN}_data_changed"
# The check of an address gave the entry a new group. Also the prefix of the id of
# its notification, one for each entry.
EVENT_GROUP_CHANGED: Final = f"{DOMAIN}_group_changed"
TRANSLATION_KEY_GROUP_CHANGED_TITLE: Final = common_translation_key(
    "group_changed_title"
)
TRANSLATION_KEY_GROUP_CHANGED_MESSAGE: Final = common_translation_key(
    "group_changed_message"
)

# The files come from raw.githubusercontent.com directly. A github.com/.../raw/ link
# redirects there with a Content-Security-Policy header longer than 8190 bytes, and
# aiohttp refuses such a header (issue #71).
DTEK_PROVIDER_URLS: dict[str, list[str]] = {
    "kyiv_region": [
        "https://raw.githubusercontent.com/uapowerguardkit/outage-data-ua/main/data/kyiv-region.json",
    ],
    "kyiv": [
        "https://raw.githubusercontent.com/uapowerguardkit/outage-data-ua/main/data/kyiv.json",
    ],
    "dnipro": [
        "https://raw.githubusercontent.com/uapowerguardkit/outage-data-ua/main/data/dnipro.json",
    ],
    "odesa": [
        "https://raw.githubusercontent.com/uapowerguardkit/outage-data-ua/main/data/odesa.json",
    ],
    "khmelnytskyi": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Khmelnytskoblenerho.json",
    ],
    "ivano_frankivsk": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Prykarpattiaoblenerho.json",
    ],
    "uzhhorod": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Zakarpattiaoblenerho.json",
    ],
    "lviv": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Lvivoblenerho.json",
    ],
    "ternopil": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Ternopiloblenerho.json",
    ],
    "chernihiv": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Chernihivoblenergo.json",
    ],
    "zaporizhzhia": [
        "https://raw.githubusercontent.com/milkmann/gpv-zoe-zaporizhzhia/main/data/Zaporizhzhiaoblenergo.json",
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Zaporizhzhiaoblenergo.json",
    ],
    "vinnytsia": [
        "https://raw.githubusercontent.com/oldevnet/eos_ua/main/data/Vinnytsiaoblenerho.json",
        "https://raw.githubusercontent.com/vn-progr/gpv-voe-vinnytsia/main/data/Vinnytsiaoblenerho.json",
    ],
    "zhytomyr": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Zhytomyroblenergo.json",
    ],
    "poltava": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Poltavaoblenergo.json",
    ],
    "rivne": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Rivneoblenergo.json",
    ],
    "kharkiv": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Kharkivoblenerho.json",
    ],
    "cherkasy": [
        "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/Cherkasyoblenergo.json",
    ],
    "kropyvnytskyi": [
        "https://raw.githubusercontent.com/oldevnet/eos_ua/main/data/Kirovohradoblenerho.json",
    ],
    "lutsk": [
        "https://raw.githubusercontent.com/oldevnet/eos_ua/main/data/Volynoblenerho.json",
    ],
    "sumy": [
        "https://raw.githubusercontent.com/oldevnet/eos_ua/main/data/Sumyoblenerho.json",
    ],
    "mykolaiv": [
        "https://raw.githubusercontent.com/oldevnet/eos_ua/main/data/Mykolaivoblenerho.json",
    ],
    "chernivtsi": [
        "https://raw.githubusercontent.com/oldevnet/eos_ua/main/data/Chernivtsioblenerho.json",
    ],
}

# The DTEK source with the same groups as a Yasno provider, by the region id and the dso
# id. CEK (dso 303) has none: the Dnipro feed has the groups of DnEM, and the same group
# number there is another schedule.
YASNO_DTEK_SOURCES: Final[dict[tuple[int, int], str]] = {
    (25, 902): "kyiv",
    (3, 301): "dnipro",
}

# The page of each DTEK JSON region where a user finds the group, for the text under
# the group field. It is the site of the distribution company of the region. The
# Chernihiv page shows the outages but no search of the group: the site has none.
DTEK_GROUP_PAGE_URLS: Final[dict[str, str]] = {
    "kyiv_region": "https://www.dtek-krem.com.ua/ua/shutdowns",
    "kyiv": "https://www.dtek-kem.com.ua/ua/shutdowns",
    "dnipro": "https://www.dtek-dnem.com.ua/ua/shutdowns",
    "odesa": "https://www.dtek-oem.com.ua/ua/shutdowns",
    "khmelnytskyi": "https://hoe.com.ua/shutdown/new",
    "ivano_frankivsk": "https://svitlo.oe.if.ua/",
    "uzhhorod": "https://zakarpat.energy/customers/break-in-electricity-supply/schedule/",
    "lviv": "https://poweron.loe.lviv.ua/",
    "ternopil": "https://poweron.toe.com.ua/",
    "chernihiv": "https://chernihivoblenergo.com.ua/power_outages",
    "zaporizhzhia": "https://www.zoe.com.ua/outage/",
    "vinnytsia": "https://voe.com.ua/informatsiya-pro-cherhy-hrafika-pohodynnykh-vidklyuchen-hpv-1",
    "zhytomyr": "https://ztoe.com.ua/unhooking-search.php",
    "poltava": "https://www.poe.pl.ua/",
    "rivne": "https://www.roe.vsei.ua/disconnections/",
    "kharkiv": "https://oblenergo.kharkiv.ua/uk/gaoinfo",
    "cherkasy": "https://www.cherkasyoblenergo.com/vidkliuchennia?lang=uk",
    "kropyvnytskyi": "http://kiroe.com.ua/electricity-blackout",
    "lutsk": "https://energy.volyn.ua/spozhyvacham/perervy-u-elektropostachanni/hrafik-vidkliuchen/",
    "sumy": "https://www.soe.com.ua/consumers/shutdowns",
    "mykolaiv": "https://off.energy.mk.ua/",
    "chernivtsi": "https://oblenergo.cv.ua/shutdowns/",
}
