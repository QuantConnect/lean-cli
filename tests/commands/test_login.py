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

from unittest import mock

import pytest
from click.testing import CliRunner
from responses import RequestsMock

from lean.commands import lean
from lean.components.api.api_client import APIClient
from lean.components.util.http_client import HTTPClient
from lean.constants import API_BASE_URL
from lean.container import container
from lean.models.errors import AuthenticationError, MoreInfoError
from tests.conftest import initialize_container


def test_login_logs_in_with_options_when_given() -> None:
    api_client = mock.Mock()
    api_client.is_authenticated.return_value = True
    initialize_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, ["login", "--user-id", "123", "--api-token", "456"])

    assert result.exit_code == 0

    assert container.cli_config_manager.user_id.get_value() == "123"
    assert container.cli_config_manager.api_token.get_value() == "456"


def test_login_prompts_when_user_id_not_given() -> None:
    api_client = mock.Mock()
    api_client.is_authenticated.return_value = True
    initialize_container(api_client_to_use=api_client)
    result = CliRunner().invoke(lean, ["login", "--api-token", "456"], input="123\n")

    assert result.exit_code == 0
    assert "User id:" in result.output

    assert container.cli_config_manager.user_id.get_value() == "123"
    assert container.cli_config_manager.api_token.get_value() == "456"


def test_login_prompts_when_api_token_not_given() -> None:
    api_client = mock.Mock()
    api_client.is_authenticated.return_value = True
    initialize_container(api_client_to_use=api_client)
    result = CliRunner().invoke(lean, ["login", "--user-id", "123"], input="456\n")

    assert result.exit_code == 0
    assert "API token:" in result.output

    assert container.cli_config_manager.user_id.get_value() == "123"
    assert container.cli_config_manager.api_token.get_value() == "456"


def test_login_aborts_when_credentials_are_invalid() -> None:
    api_client = mock.Mock()
    api_client.authenticate.side_effect = AuthenticationError()
    initialize_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, ["login", "--user-id", "123", "--api-token", "456"])

    assert result.exit_code != 0

    assert container.cli_config_manager.user_id.get_value() is None
    assert container.cli_config_manager.api_token.get_value() is None


def _create_api_client() -> APIClient:
    logger = mock.MagicMock()
    logger.debug_logging_enabled = False
    return APIClient(logger, HTTPClient(logger), "", "")


@pytest.mark.parametrize("status", [200, 403])
def test_login_shows_api_error_when_authentication_is_rejected_for_another_reason(requests_mock: RequestsMock,
                                                                                  status: int) -> None:
    requests_mock.add(requests_mock.GET, API_BASE_URL + "authenticate", status=status,
                      json={"success": False, "errors": ["API access is not available on the free plan."]})
    initialize_container(api_client_to_use=_create_api_client())

    result = CliRunner().invoke(lean, ["login", "--user-id", "123", "--api-token", "456"])

    assert result.exit_code != 0
    assert isinstance(result.exception, MoreInfoError)
    assert "API access is not available on the free plan." in str(result.exception)
    assert "computer clock" not in str(result.exception)

    assert container.cli_config_manager.user_id.get_value() is None
    assert container.cli_config_manager.api_token.get_value() is None


@pytest.mark.parametrize("error", ["Hash doesn't match.", "UserID not valid"])
def test_login_shows_credentials_hint_when_credentials_are_rejected(requests_mock: RequestsMock, error: str) -> None:
    requests_mock.add(requests_mock.GET, API_BASE_URL + "authenticate", json={"success": False, "errors": [error]})
    initialize_container(api_client_to_use=_create_api_client())

    result = CliRunner().invoke(lean, ["login", "--user-id", "123", "--api-token", "456"])

    assert result.exit_code != 0
    assert isinstance(result.exception, MoreInfoError)
    assert str(result.exception).startswith("Credentials are invalid. Please ensure your computer clock is correct")

    assert container.cli_config_manager.user_id.get_value() is None
    assert container.cli_config_manager.api_token.get_value() is None


def test_login_succeeds_when_api_accepts_credentials(requests_mock: RequestsMock) -> None:
    requests_mock.add(requests_mock.GET, API_BASE_URL + "authenticate", json={"success": True})
    initialize_container(api_client_to_use=_create_api_client())

    result = CliRunner().invoke(lean, ["login", "--user-id", "123", "--api-token", "456"])

    assert result.exit_code == 0
    assert container.cli_config_manager.user_id.get_value() == "123"
    assert container.cli_config_manager.api_token.get_value() == "456"
