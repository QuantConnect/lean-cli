# QUANTCONNECT.COM - Democratizing Finance, Empowering Individuals.
# Lean CLI v1.0. Copyright 2021 QuantConnect Corporation.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from typing import Dict, Optional, Any

from lean.components.config.lean_config_manager import LeanConfigManager
from lean.models.api import QCSecurityType
from lean.models.market_hours_database import MarketHoursDatabaseEntry


# The market hours database file LEAN reads, followed by the one versions of LEAN that came before it read.
# The first one holds the database once per version of its format, the second one is in the format that had no versions.
MARKET_HOURS_DATABASE_FILE_NAMES = ["market-hours.json", "market-hours-database.json"]

# The version of the format of market-hours.json the CLI reads
MARKET_HOURS_DATABASE_VERSION = 2


def parse_market_hours_database_entries(market_hours_database: str) -> Dict[str, Any]:
    """Parses the content of a market hours database file and returns all unparsed entries by name.

    :param market_hours_database: the content of the market hours database file
    :return: a dict containing all unparsed market hours database entries by name
    """
    from re import sub, DOTALL
    from json import loads
    market_hours_database = sub(r"(/\*.*\*/)", "", market_hours_database, flags=DOTALL)
    market_hours_database = loads(market_hours_database)

    has_versions = False
    if isinstance(market_hours_database, dict):
        # market-hours.json holds the database once per version of its format, keyed by the version number,
        # so a new version can be added without breaking who reads this one. market-hours-database.json has no versions
        versions = {int(name): value for name, value in market_hours_database.items() if name.strip().isdigit()}
        if len(versions) > 0:
            if MARKET_HOURS_DATABASE_VERSION not in versions:
                raise ValueError(f"The market hours database holds version {', '.join(map(str, versions))} of its format, "
                                 f"the supported version is {MARKET_HOURS_DATABASE_VERSION}. Please update the CLI")
            market_hours_database = versions[MARKET_HOURS_DATABASE_VERSION]
            has_versions = True

    # Same as LEAN, the names of the properties are not case sensitive
    entries = None
    if isinstance(market_hours_database, dict):
        entries = next((value for name, value in market_hours_database.items() if name.lower() == "entries"), None)
    if not isinstance(entries, dict):
        raise ValueError("The market hours database has no entries")
    if not has_versions:
        return entries

    # market-hours.json groups its entries by security type, and each entry is for a market and one or more of its tickers.
    # The entry of each ticker is named the way market-hours-database.json does, <security type>-<market>-<ticker>
    entries_by_name = {}
    for security_type, security_type_entries in entries.items():
        for entry in security_type_entries:
            properties = {name.lower(): value for name, value in entry.items()}
            if not isinstance(properties.get("market"), str) or not isinstance(properties.get("tickers"), list):
                raise ValueError(f"The market hours database has an entry of '{security_type}' without its market and tickers")
            for ticker in properties["tickers"]:
                # "*" is every ticker of the market without an entry of its own, which LEAN keys as "[*]" and reads both ways
                if isinstance(ticker, str) and ticker.strip() == "*":
                    ticker = "[*]"
                # Same as LEAN, the first entry is used when a ticker is defined more than once
                entries_by_name.setdefault(f"{security_type}-{properties['market']}-{ticker}".lower(), entry)
    return entries_by_name


class MarketHoursDatabase:
    """The MarketHoursDatabase class handles access to the market hours database file."""

    def __init__(self, lean_config_manager: LeanConfigManager) -> None:
        """Creates a new MarketHoursDatabase instance.

        :param lean_config_manager: the LeanConfigManager instance that is used when retrieving the data directory
        """
        self._lean_config_manager = lean_config_manager
        self._entries: Optional[str, Dict[str, Any]] = None

    def get_entry(self, security_type: QCSecurityType, market: str, ticker: str) -> MarketHoursDatabaseEntry:
        """Reads the market hours database and returns the entry for the given data.

        An error is raised if the market hours database does not contain an entry matching the given data.

        :param security_type: the security type of the data
        :param market: the market of the data
        :param ticker: the ticker of the data
        :return: the market hours database entry for the data
        """
        entries = self._get_all_entries()

        keys_to_check = [f"{security_type.value}-{market}-{ticker.upper()}", f"{security_type.value}-{market}-[*]"]

        # Same as LEAN, the names of the entries and of their properties are not case sensitive
        fields = {name.lower(): name for name in MarketHoursDatabaseEntry.model_fields}
        for key in keys_to_check:
            if key.lower() in entries:
                entry = entries[key.lower()]
                return MarketHoursDatabaseEntry(**{fields.get(name.lower(), name): value for name, value in entry.items()})

        raise ValueError(f"Could not find entry in market hours database, checked following keys: {keys_to_check}")

    def _get_all_entries(self) -> Dict[str, MarketHoursDatabaseEntry]:
        """Reads the market hours database and returns all unparsed entries by name in lower case.

        :return: a dict containing all unparsed market hours database entries by name in lower case
        """
        if self._entries is not None:
            return self._entries

        data_dir = self._lean_config_manager.get_data_directory()
        # Same as LEAN, the file in the format without versions is read if the other one is not there
        market_hours_database_path = data_dir / "market-hours" / MARKET_HOURS_DATABASE_FILE_NAMES[0]
        if not market_hours_database_path.is_file():
            market_hours_database_path = data_dir / "market-hours" / MARKET_HOURS_DATABASE_FILE_NAMES[1]

        market_hours_database = market_hours_database_path.read_text(encoding="utf-8")
        self._entries = {}
        for name, entry in parse_market_hours_database_entries(market_hours_database).items():
            # Same as LEAN, the first entry is used when a name is defined more than once
            self._entries.setdefault(name.lower(), entry)
        return self._entries
