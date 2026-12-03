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

from pathlib import Path
from unittest import mock

import pytest

from lean.components.util.market_hours_database import MarketHoursDatabase
from lean.models.api import QCSecurityType


@pytest.fixture(autouse=True)
def create_market_hours_database() -> None:
    """A pytest fixture which creates a fake market hours database before every test."""
    path = Path.cwd() / "data" / "market-hours" / "market-hours-database.json"
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w+", encoding="utf-8") as file:
        file.write("""
{
  "entries": {
    "Cfd-fxcm-[*]": {
      "dataTimeZone": "UTC-05",
      "exchangeTimeZone": "UTC-05",
      "sunday": [
        {
          "start": "17:00:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "monday": [
        {
          "start": "00:00:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "tuesday": [
        {
          "start": "00:00:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "wednesday": [
        {
          "start": "00:00:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "thursday": [
        {
          "start": "00:00:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "friday": [
        {
          "start": "00:00:00",
          "end": "17:00:00",
          "state": "market"
        }
      ],
      "saturday": [],
      "holidays": []
    },
    "Cfd-fxcm-AU200AUD": {
      "dataTimeZone": "UTC",
      "exchangeTimeZone": "UTC",
      "sunday": [
        {
          "start": "22:50:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "monday": [
        {
          "start": "00:00:00",
          "end": "05:30:00",
          "state": "market"
        },
        {
          "start": "06:10:00",
          "end": "21:00:00",
          "state": "market"
        },
        {
          "start": "22:50:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "tuesday": [
        {
          "start": "00:00:00",
          "end": "05:30:00",
          "state": "market"
        },
        {
          "start": "06:10:00",
          "end": "21:00:00",
          "state": "market"
        },
        {
          "start": "22:50:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "wednesday": [
        {
          "start": "00:00:00",
          "end": "05:30:00",
          "state": "market"
        },
        {
          "start": "06:10:00",
          "end": "21:00:00",
          "state": "market"
        },
        {
          "start": "22:50:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "thursday": [
        {
          "start": "00:00:00",
          "end": "05:30:00",
          "state": "market"
        },
        {
          "start": "06:10:00",
          "end": "21:00:00",
          "state": "market"
        },
        {
          "start": "22:50:00",
          "end": "1.00:00:00",
          "state": "market"
        }
      ],
      "friday": [
        {
          "start": "00:00:00",
          "end": "05:30:00",
          "state": "market"
        },
        {
          "start": "06:10:00",
          "end": "21:00:00",
          "state": "market"
        }
      ],
      "saturday": [],
      "holidays": [
        "1/2/2017",
        "1/26/2017",
        "4/14/2017",
        "4/17/2017",
        "4/25/2017",
        "6/12/2017",
        "12/25/2017",
        "12/26/2017",
        "1/1/2018",
        "1/26/2018",
        "3/30/2018",
        "4/2/2018",
        "4/25/2018",
        "6/11/2018",
        "12/25/2018",
        "12/26/2018",
        "1/1/2019",
        "1/28/2019",
        "4/19/2019",
        "4/22/2019",
        "4/25/2019",
        "6/10/2019",
        "12/25/2019",
        "12/26/2019",
        "1/1/2020",
        "1/27/2020",
        "4/10/2020",
        "4/13/2020",
        "4/27/2020",
        "6/8/2020",
        "12/25/2020",
        "12/26/2020",
        "1/1/2021",
        "1/26/2021",
        "4/2/2021",
        "4/5/2021",
        "4/26/2021",
        "6/14/2021",
        "12/27/2021",
        "12/28/2021",
        "1/3/2022",
        "1/26/2022",
        "4/15/2022",
        "4/18/2022",
        "4/25/2022",
        "6/13/2022",
        "12/26/2022",
        "12/27/2022"
      ]
    }
  }
}
        """)


def test_get_entry_returns_entry_scoped_to_symbol() -> None:
    lean_config_manager = mock.Mock()
    lean_config_manager.get_data_directory.return_value = Path.cwd() / "data"

    market_hours_database = MarketHoursDatabase(lean_config_manager)
    entry = market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "AU200AUD")

    assert len(entry.monday) > 0
    assert len(entry.tuesday) > 0
    assert len(entry.wednesday) > 0
    assert len(entry.thursday) > 0
    assert len(entry.friday) > 0
    assert len(entry.saturday) == 0
    assert len(entry.sunday) > 0

    assert len(entry.holidays) > 0


def test_get_entry_returns_entry_scoped_to_wildcard() -> None:
    lean_config_manager = mock.Mock()
    lean_config_manager.get_data_directory.return_value = Path.cwd() / "data"

    market_hours_database = MarketHoursDatabase(lean_config_manager)
    entry = market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "XXXXXX")

    assert len(entry.monday) > 0
    assert len(entry.tuesday) > 0
    assert len(entry.wednesday) > 0
    assert len(entry.thursday) > 0
    assert len(entry.friday) > 0
    assert len(entry.saturday) == 0
    assert len(entry.sunday) > 0

    assert len(entry.holidays) == 0


def test_get_entry_reads_market_hours_file_if_it_exists() -> None:
    data_dir = Path.cwd() / "data"
    (data_dir / "market-hours" / "market-hours.json").write_text("""
{ "3": { "markets": [] }, "2": {
  "calendars": {
    "cfd-fxcm": { "timeZone": "UTC-05", "days": { "closed": ["2026-12-25"] }, "hours": [ { "close": "13:00:00", "dates": ["2026-12-24"] } ] },
    "banks": { "days": { "closed": ["2026-10-12"] } }
  },
  "schedules": {
    "cfd-fxcm": [
      { "monday-friday": [ { "start": "09:30:00", "end": "16:00:00", "state": "market" } ] },
      { "from": "2026-12-07", "monday-friday": [ { "start": "-03:00:00", "end": "16:00:00", "state": "market" } ] }
    ]
  },
  "entries": {
    "equity": [
      { "market": "usa", "tickers": ["[*]"], "dataTimeZone": "America/New_York", "exchangeTimeZone": "America/New_York", "schedule": "cfd-fxcm" }
    ],
    "cfd": [
      {
        "market": "fxcm",
        "tickers": ["[*]", "xauusd"],
        "delisted": true,
        "dataTimeZone": "UTC-05",
        "exchangeTimeZone": "UTC-05",
        "calendars": ["cfd-fxcm"],
        "bankHolidays": ["banks"],
        "schedule": "cfd-fxcm"
      },
      { "market": "fxcm", "tickers": ["de30eur", "xauusd"], "dataTimeZone": "UTC", "exchangeTimeZone": "UTC", "schedule": "cfd-fxcm" },
      { "market": "oanda", "tickers": ["au200aud"], "dataTimeZone": "UTC", "exchangeTimeZone": "UTC", "schedule": "cfd-fxcm" }
    ],
    "crypto": [
      { "market": "kraken", "tickers": ["*"], "dataTimeZone": "UTC", "exchangeTimeZone": "UTC", "schedule": "cfd-fxcm" }
    ]
  }
} }
        """, encoding="utf-8")

    lean_config_manager = mock.Mock()
    lean_config_manager.get_data_directory.return_value = data_dir

    market_hours_database = MarketHoursDatabase(lean_config_manager)
    entry = market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "AU200AUD")

    assert entry.dataTimeZone == "UTC-05"
    assert entry.exchangeTimeZone == "UTC-05"
    assert entry.market == "fxcm"
    assert entry.tickers == ["[*]", "xauusd"]
    assert entry.delisted
    assert entry.calendars == ["cfd-fxcm"]
    assert entry.bankHolidays == ["banks"]
    assert entry.schedule == "cfd-fxcm"

    # The hours of each day of the week and the holidays are only in the entries of market-hours-database.json
    assert len(entry.monday) == 0
    assert len(entry.holidays) == 0

    # An entry is for one or more tickers of a market, and the first one is used when a ticker is defined more than once
    assert market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "XAUUSD").dataTimeZone == "UTC-05"
    assert market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "DE30EUR").dataTimeZone == "UTC"
    assert not market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "DE30EUR").delisted
    assert market_hours_database.get_entry(QCSecurityType.CFD, "oanda", "AU200AUD").tickers == ["au200aud"]
    assert market_hours_database.get_entry(QCSecurityType.Equity, "usa", "SPY").dataTimeZone == "America/New_York"

    # The wildcard is written without brackets, and it is read with them too
    assert market_hours_database.get_entry(QCSecurityType.Crypto, "kraken", "BTCUSD").tickers == ["*"]

    # A market without a wildcard has no entry for its other tickers
    with pytest.raises(Exception):
        market_hours_database.get_entry(QCSecurityType.CFD, "oanda", "XAUUSD")


@pytest.mark.parametrize("entry", ['{ "tickers": ["[*]"] }', '{ "market": "fxcm" }', '{ "market": "fxcm", "tickers": "[*]" }'])
def test_get_entry_raises_if_an_entry_has_no_market_or_tickers(entry: str) -> None:
    data_dir = Path.cwd() / "data"
    (data_dir / "market-hours" / "market-hours.json").write_text("""
{ "2": { "calendars": {}, "schedules": {}, "entries": { "cfd": [ %s ] } } }
        """ % entry, encoding="utf-8")

    lean_config_manager = mock.Mock()
    lean_config_manager.get_data_directory.return_value = data_dir

    market_hours_database = MarketHoursDatabase(lean_config_manager)

    with pytest.raises(ValueError, match="has an entry of 'cfd' without its market and tickers"):
        market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "AU200AUD")


def test_get_entry_raises_if_the_file_does_not_hold_the_version_the_cli_reads() -> None:
    data_dir = Path.cwd() / "data"
    (data_dir / "market-hours" / "market-hours.json").write_text("""
{ "3": { "entries": { "Cfd-fxcm-[*]": { "dataTimeZone": "UTC", "exchangeTimeZone": "UTC" } } } }
        """, encoding="utf-8")

    lean_config_manager = mock.Mock()
    lean_config_manager.get_data_directory.return_value = data_dir

    market_hours_database = MarketHoursDatabase(lean_config_manager)

    with pytest.raises(ValueError, match="holds version 3 of its format, the supported version is 2"):
        market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "AU200AUD")


def test_get_entry_is_not_case_sensitive() -> None:
    data_dir = Path.cwd() / "data"
    (data_dir / "market-hours" / "market-hours.json").write_text("""
{ "2": {
  "Calendars": {},
  "Schedules": { "Weekdays": [ { "Monday-Friday": [] } ], "None": [] },
  "Entries": {
    "cfd": [ { "Market": "FXCM", "Tickers": ["au200aud"], "DataTimeZone": "UTC", "exchangetimezone": "utc", "Schedule": "Weekdays" } ],
    "CFD": [ { "market": "fxcm", "tickers": ["AU200AUD"], "dataTimeZone": "UTC-05", "exchangeTimeZone": "UTC-05", "schedule": "None" } ]
  }
} }
        """, encoding="utf-8")

    lean_config_manager = mock.Mock()
    lean_config_manager.get_data_directory.return_value = data_dir

    market_hours_database = MarketHoursDatabase(lean_config_manager)
    entry = market_hours_database.get_entry(QCSecurityType.CFD, "fxcm", "AU200AUD")

    # The first entry is used when a ticker is defined more than once
    assert entry.dataTimeZone == "UTC"
    assert entry.exchangeTimeZone == "utc"
    assert entry.schedule == "Weekdays"


def test_get_entry_raises_if_entry_does_not_exist() -> None:
    lean_config_manager = mock.Mock()
    lean_config_manager.get_data_directory.return_value = Path.cwd() / "data"

    market_hours_database = MarketHoursDatabase(lean_config_manager)

    with pytest.raises(Exception):
        market_hours_database.get_entry(QCSecurityType.CFD, "fake-market", "XXXXXX")
