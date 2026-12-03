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

from datetime import datetime
from typing import List, Dict, Any, Optional

from lean.models.pydantic import WrappedBaseModel, field_validator

class MarketHoursSegment(WrappedBaseModel):
    start: str
    end: str
    state: str


class MarketHoursDatabaseEntry(WrappedBaseModel):
    """An entry of the market hours database, as it is in the file.

    An entry of market-hours.json is for a market and one or more of its tickers. It names its schedule, its calendars
    and its bank holidays calendars, which are defined once in the file for the entries that share them. It is delisted
    if its tickers no longer trade and it is kept for their history.
    An entry of market-hours-database.json has the hours of each day of the week and its holidays, early closes and
    late opens.
    """
    market: Optional[str] = None
    tickers: List[str] = []
    delisted: bool = False
    dataTimeZone: str
    exchangeTimeZone: str
    calendars: List[str] = []
    bankHolidays: List[str] = []
    schedule: Optional[str] = None
    monday: List[MarketHoursSegment] = []
    tuesday: List[MarketHoursSegment] = []
    wednesday: List[MarketHoursSegment] = []
    thursday: List[MarketHoursSegment] = []
    friday: List[MarketHoursSegment] = []
    saturday: List[MarketHoursSegment] = []
    sunday: List[MarketHoursSegment] = []
    holidays: List[datetime] = []
    earlyCloses: Dict[str, str] = {}
    lateOpens: Dict[str, str] = {}

    @field_validator("holidays", mode="before")
    @classmethod
    def parse_holidays(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [datetime.strptime(x, "%m/%d/%Y") for x in value]
        return value
