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

import json
from pathlib import Path
from typing import Any, Dict
from unittest import mock

import pytest
from click.testing import CliRunner

from lean.components.util.live_utils import _get_last_portfolio, configure_initial_holdings
from lean.container import container
from lean.models.json_module import LiveInitialStateInput
from tests.test_helpers import create_fake_lean_cli_directory

LOCAL_STATE = {"Cash": {"USD": {"Symbol": "USD", "Amount": 100000.0}}}
CLOUD_STATE = {"cash": {"USD": {"Symbol": "USD", "Amount": 5000.0}}}


def _live_directory() -> Path:
    return Path.cwd() / "Python Project" / "live"


def _create_deployment(directory: Path, state: Dict[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config").write_text(json.dumps({"id": 3875119070}), encoding="utf-8")
    (directory / "L-3875119070.json").write_text(json.dumps(state), encoding="utf-8")


def _get_last_local_portfolio() -> Any:
    return _get_last_portfolio(mock.MagicMock(), None, Path.cwd() / "Python Project")


def test_get_last_portfolio_reads_the_latest_local_deployment() -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "2024-09-26_17-25-28", LOCAL_STATE)

    assert _get_last_local_portfolio() == {"cash": LOCAL_STATE["Cash"]}


@pytest.mark.parametrize("stray_entry,is_directory", [(".DS_Store", False), ("my-run", True)])
def test_get_last_portfolio_ignores_entries_that_are_not_deployments(stray_entry: str, is_directory: bool) -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "2024-09-26_17-25-28", LOCAL_STATE)
    if is_directory:
        (_live_directory() / stray_entry).mkdir()
    else:
        (_live_directory() / stray_entry).touch()

    with mock.patch.object(container.logger, "debug") as debug:
        assert _get_last_local_portfolio() == {"cash": LOCAL_STATE["Cash"]}

    assert any(stray_entry in str(call) for call in debug.call_args_list)


def test_get_last_portfolio_survives_a_deployment_name_before_1970() -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "2024-09-26_17-25-28", LOCAL_STATE)
    # converting this name to UTC raises OSError on Windows; elsewhere it is just an older deployment
    (_live_directory() / "1960-01-01_00-00-00").mkdir()

    assert _get_last_local_portfolio() == {"cash": LOCAL_STATE["Cash"]}


def test_get_last_portfolio_returns_none_without_deployments() -> None:
    create_fake_lean_cli_directory()
    _live_directory().mkdir()
    (_live_directory() / ".DS_Store").touch()

    assert _get_last_local_portfolio() is None


def test_get_last_portfolio_reads_a_deployment_in_a_custom_output_directory() -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "my-run", LOCAL_STATE)

    assert _get_last_local_portfolio() == {"cash": LOCAL_STATE["Cash"]}


def test_get_last_portfolio_prefers_the_cloud_deployment_when_it_is_more_recent() -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "2024-09-26_17-25-28", LOCAL_STATE)

    api_client = mock.MagicMock()
    api_client.get.side_effect = lambda endpoint, *args, **kwargs: {
        "live/read": {"success": True, "status": "Stopped", "stopped": "2030-01-01 00:00:00", "launched": "2029-12-31 00:00:00"},
        "live/portfolio/read": {"portfolio": CLOUD_STATE}
    }[endpoint]

    assert _get_last_portfolio(api_client, 1234, Path.cwd() / "Python Project") == CLOUD_STATE


def test_get_last_portfolio_reads_the_latest_deployment_of_the_given_project() -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "2024-09-26_17-25-28", LOCAL_STATE)
    _create_deployment(_live_directory() / "2024-09-25_17-25-28", {"Cash": {"USD": {"Symbol": "USD", "Amount": 1.0}}})
    # a newer deployment of another project must not be read
    _create_deployment(Path.cwd() / "CSharp Project" / "live" / "2024-09-27_17-25-28", CLOUD_STATE)

    assert _get_last_local_portfolio() == {"cash": LOCAL_STATE["Cash"]}


def test_get_last_portfolio_skips_a_newer_deployment_without_results() -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "2024-09-26_17-25-28", LOCAL_STATE)
    (_live_directory() / "2024-09-27_17-25-28").mkdir()

    assert _get_last_local_portfolio() == {"cash": LOCAL_STATE["Cash"]}


def test_get_last_portfolio_reads_only_the_cloud_without_a_local_project() -> None:
    create_fake_lean_cli_directory()
    _create_deployment(_live_directory() / "2024-09-26_17-25-28", LOCAL_STATE)

    assert _get_last_portfolio(mock.MagicMock(), None, None) is None


BTC_SYMBOL = {"Value": "BTCUSD", "ID": "BTCUSD 2XR"}


def _btc_holding(quantity: Any) -> Dict[str, Any]:
    return {"symbol": "BTCUSD", "symbolId": "BTCUSD 2XR", "quantity": quantity, "averagePrice": 64778.92}


def _assert_quantities(holdings: Any, expected: Any) -> None:
    quantities = [holding["quantity"] for holding in holdings]
    assert quantities == expected
    # whole quantities must stay ints so the request and the config do not change for them
    assert [type(quantity) for quantity in quantities] == [type(quantity) for quantity in expected]


@pytest.mark.parametrize("quantity,expected", [(0.3, 0.3), (-1.75, -1.75), (1, 1), (1.0, 1), ("1", 1), ("0.3", 0.3)])
def test_configure_initial_holdings_keeps_the_last_portfolio_quantity(quantity: Any, expected: Any) -> None:
    previous_holdings = {"BTCUSD 2XR": {"Symbol": BTC_SYMBOL, "Quantity": quantity, "AveragePrice": 64778.92}}

    with CliRunner().isolation(input="y\n"):
        holdings = configure_initial_holdings(container.logger, LiveInitialStateInput.Required, "", previous_holdings)

    assert holdings == [_btc_holding(expected)]
    _assert_quantities(holdings, [expected])


@pytest.mark.parametrize("quantity", ["abc", "nan", "inf", float("nan"), float("-inf")])
def test_configure_initial_holdings_rejects_an_invalid_last_portfolio_quantity(quantity: Any) -> None:
    previous_holdings = {"BTCUSD 2XR": {"Symbol": BTC_SYMBOL, "Quantity": quantity, "AveragePrice": 64778.92}}

    with pytest.raises(ValueError):
        configure_initial_holdings(container.logger, LiveInitialStateInput.Required, "", previous_holdings)


@pytest.mark.parametrize("quantity,expected", [("0.3", 0.3), ("-1.75", -1.75), ("1", 1), ("1.0", 1), ("-2", -2)])
def test_configure_initial_holdings_keeps_the_prompted_quantity(quantity: str, expected: Any) -> None:
    with CliRunner().isolation(input=f"n\nBTCUSD\nBTCUSD 2XR\n{quantity}\n64778.92\nn\n"):
        holdings = configure_initial_holdings(container.logger, LiveInitialStateInput.Required, "", {})

    assert holdings == [_btc_holding(expected)]
    _assert_quantities(holdings, [expected])


@pytest.mark.parametrize("quantity", ["abc", "nan", "inf", "-inf"])
def test_configure_initial_holdings_prompts_again_for_an_invalid_quantity(quantity: str) -> None:
    with CliRunner().isolation(input=f"n\nBTCUSD\nBTCUSD 2XR\n{quantity}\n0.3\n64778.92\nn\n") as streams:
        holdings = configure_initial_holdings(container.logger, LiveInitialStateInput.Required, "", {})
        output = streams[0].getvalue().decode()

    assert holdings == [_btc_holding(0.3)]
    assert output.count("Quantity:") == 2


def test_configure_initial_holdings_keeps_the_live_holdings_option_quantities() -> None:
    holdings = configure_initial_holdings(container.logger, LiveInitialStateInput.Required,
                                          "BTCUSD:BTCUSD 2XR:0.3:64778.92,ETHUSD:ETHUSD 2XR:-1.75:3500.5,"
                                          "A:A 2T:1:145.1,AA:AA 2T:2.0:20.35",
                                          {})

    assert holdings == [_btc_holding(0.3),
                        {"symbol": "ETHUSD", "symbolId": "ETHUSD 2XR", "quantity": -1.75, "averagePrice": 3500.5},
                        {"symbol": "A", "symbolId": "A 2T", "quantity": 1, "averagePrice": 145.1},
                        {"symbol": "AA", "symbolId": "AA 2T", "quantity": 2, "averagePrice": 20.35}]
    _assert_quantities(holdings, [0.3, -1.75, 1, 2])


@pytest.mark.parametrize("quantity", ["abc", "nan", "inf", "-inf", ""])
def test_configure_initial_holdings_rejects_an_invalid_live_holdings_option_quantity(quantity: str) -> None:
    with pytest.raises(ValueError):
        configure_initial_holdings(container.logger, LiveInitialStateInput.Required,
                                   f"BTCUSD:BTCUSD 2XR:{quantity}:64778.92", {})
