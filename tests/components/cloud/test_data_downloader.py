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
from typing import Any, Dict
from unittest import mock

import pytest

import responses
from requests.exceptions import ConnectionError, HTTPError

from lean.components.api.api_client import APIClient
from lean.components.cloud.data_downloader import DataDownloader
from lean.components.util.http_client import HTTPClient

LOCAL_DATABASE = '{"entries": {"Equity-usa-[*]": {}}}'
VALID_DATABASE = b'/*\n comment\n*/\n{"entries": {"Forex-oanda-[*]": {}}}'

# The names of the market hours database files, in the order they are downloaded
FILE_NAMES = ["market-hours.json", "market-hours-database.json"]


def _update_database_files(downloaded_databases: Dict[str, Any]) -> Path:
    data_dir = Path.cwd() / "data"
    for file_name in FILE_NAMES:
        database_path = data_dir / "market-hours" / file_name
        database_path.parent.mkdir(parents=True, exist_ok=True)
        database_path.write_text(LOCAL_DATABASE, encoding="utf-8")

    lean_config_manager = mock.Mock()
    lean_config_manager.get_lean_config.return_value = {}
    lean_config_manager.get_data_directory.return_value = data_dir
    api_client = mock.Mock()
    api_client.data.download_public_file.side_effect = [b"symbol,property\n",
                                                        *[downloaded_databases[x] for x in FILE_NAMES]]

    DataDownloader(mock.Mock(), api_client, lean_config_manager, "1.00:00:00").update_database_files()

    urls = [call.args[0] for call in api_client.data.download_public_file.call_args_list]
    assert [url.split("/")[-1] for url in urls[1:]] == FILE_NAMES
    return data_dir / "market-hours"


@pytest.mark.parametrize("file_name", FILE_NAMES)
@pytest.mark.parametrize("downloaded_database", [b"not json", b"", b"null", b"[]", b'{"other": {}}',
                                                 b'{"entries": []}', b"\xff"])
def test_update_database_files_keeps_market_hours_database_when_download_is_invalid(downloaded_database: bytes,
                                                                                    file_name: str) -> None:
    other_file_name = next(x for x in FILE_NAMES if x != file_name)

    directory = _update_database_files({file_name: downloaded_database, other_file_name: VALID_DATABASE})

    assert (directory / file_name).read_text(encoding="utf-8") == LOCAL_DATABASE
    assert (directory / other_file_name).read_bytes() == VALID_DATABASE


@pytest.mark.parametrize("file_name", FILE_NAMES)
@pytest.mark.parametrize("error", [HTTPError("404 Client Error: Not Found", response=mock.Mock(status_code=404)),
                                   HTTPError("500 Server Error", response=mock.Mock(status_code=500)),
                                   ConnectionError("Connection refused")])
def test_update_database_files_keeps_market_hours_database_when_download_fails(error: Exception,
                                                                               file_name: str) -> None:
    other_file_name = next(x for x in FILE_NAMES if x != file_name)

    directory = _update_database_files({file_name: error, other_file_name: VALID_DATABASE})

    assert (directory / file_name).read_text(encoding="utf-8") == LOCAL_DATABASE
    assert (directory / other_file_name).read_bytes() == VALID_DATABASE


@responses.activate
@pytest.mark.parametrize("file_name", FILE_NAMES)
def test_update_database_files_updates_the_market_hours_database_that_exists(file_name: str) -> None:
    other_file_name = next(x for x in FILE_NAMES if x != file_name)
    lean_data_url = "https://raw.githubusercontent.com/QuantConnect/Lean/master/Data"
    responses.add(responses.GET, f"{lean_data_url}/symbol-properties/symbol-properties-database.csv", body="symbol,property")
    responses.add(responses.GET, f"{lean_data_url}/market-hours/{file_name}", status=404)
    responses.add(responses.GET, f"{lean_data_url}/market-hours/{other_file_name}", body=VALID_DATABASE)

    data_dir = Path.cwd() / "data"
    for name in FILE_NAMES:
        (data_dir / "market-hours" / name).parent.mkdir(parents=True, exist_ok=True)
        (data_dir / "market-hours" / name).write_text(LOCAL_DATABASE, encoding="utf-8")
    lean_config_manager = mock.Mock()
    lean_config_manager.get_lean_config.return_value = {}
    lean_config_manager.get_data_directory.return_value = data_dir
    logger = mock.Mock()
    api_client = APIClient(mock.Mock(), HTTPClient(mock.Mock()), user_id="123", api_token="abc")

    DataDownloader(logger, api_client, lean_config_manager, "1.00:00:00").update_database_files()

    assert (data_dir / "market-hours" / file_name).read_text(encoding="utf-8") == LOCAL_DATABASE
    assert (data_dir / "market-hours" / other_file_name).read_bytes() == VALID_DATABASE
    logger.error.assert_not_called()


def test_update_database_files_replaces_market_hours_databases_with_valid_downloads() -> None:
    directory = _update_database_files({file_name: VALID_DATABASE for file_name in FILE_NAMES})

    for file_name in FILE_NAMES:
        assert (directory / file_name).read_bytes() == VALID_DATABASE
