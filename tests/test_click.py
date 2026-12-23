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

import os
from datetime import datetime
from pathlib import Path
from typing import Optional
from unittest import mock
from unittest.mock import patch

import click
import pytest
from click.testing import CliRunner

from lean.click import CaseInsensitiveChoice, DateParameter, LeanCommand, PathParameter, RegexParameter
from lean.container import container
from tests.test_helpers import create_fake_lean_cli_directory


@patch("platform.platform", lambda: "OS")
def test_lean_command_enables_verbose_logging_when_verbose_option_given() -> None:
    @click.command(cls=LeanCommand)
    def command() -> None:
        pass

    logger = mock.Mock()
    container.logger = logger

    result = CliRunner().invoke(command, ["--verbose"])

    assert result.exit_code == 0

    assert logger.debug_logging_enabled


def test_lean_command_sets_default_lean_config_path_when_lean_config_option_given() -> None:
    create_fake_lean_cli_directory()

    @click.command(cls=LeanCommand, requires_lean_config=True)
    def command() -> None:
        pass

    lean_config_manager = mock.Mock()
    lean_config_manager.get_cli_root_directory = mock.MagicMock(return_value=Path.cwd())
    container.lean_config_manager = lean_config_manager

    with (Path.cwd() / "custom-config.json").open("w+", encoding="utf-8") as file:
        file.write("{}")

    result = CliRunner().invoke(command, ["--lean-config", "custom-config.json"])

    assert result.exit_code == 0

    lean_config_manager.set_default_lean_config_path.assert_called_once_with(Path.cwd() / "custom-config.json")


def test_lean_command_fails_when_lean_config_not_available() -> None:
    @click.command(cls=LeanCommand, requires_lean_config=True)
    def command() -> None:
        pass

    os.chdir(Path.home())

    result = CliRunner().invoke(command)

    assert result.exit_code != 0


def test_lean_command_parses_unknown_options() -> None:
    given_ctx: Optional[click.Context] = None

    @click.command(cls=LeanCommand, allow_unknown_options=True)
    @click.pass_context
    def command(ctx: click.Context, **kwargs) -> None:
        nonlocal given_ctx
        given_ctx = ctx

    result = CliRunner().invoke(command, ["--key1", "value1", "abc", "--key2=value2", "def", "--key3", "", "ghi"])

    assert result.exit_code == 0

    assert given_ctx is not None
    assert given_ctx.params == {
        "key1": "value1",
        "key2": "value2",
        "key3": ""
    }


def test_lean_command_checks_for_cli_updates() -> None:
    @click.command(cls=LeanCommand)
    def command() -> None:
        pass

    update_manager = mock.Mock()
    container.update_manager = update_manager

    result = CliRunner().invoke(command)

    assert result.exit_code == 0

    update_manager.warn_if_cli_outdated.assert_called_once()


def test_lean_command_does_not_check_for_cli_updates_when_command_raises() -> None:
    @click.command(cls=LeanCommand)
    def command() -> None:
        raise RuntimeError("Oops")

    update_manager = mock.Mock()
    container.update_manager = update_manager

    result = CliRunner().invoke(command)

    assert result.exit_code != 0

    update_manager.warn_if_cli_outdated.assert_not_called()


def test_lean_command_keeps_docker_client_timeout_when_elevating_to_access_docker() -> None:
    import sys

    @click.command(cls=LeanCommand, requires_docker=True)
    def command() -> None:
        pass

    container.platform_manager = mock.Mock()
    container.platform_manager.is_system_linux.return_value = True
    container.docker_manager = mock.Mock()
    container.docker_manager.is_missing_permission.return_value = True

    # The CLI never elevates while running under pytest, so pytest is hidden from that check
    with mock.patch.dict(sys.modules), \
            mock.patch("os.getuid", return_value=1000), \
            mock.patch("shutil.which", return_value="/usr/bin/docker"), \
            mock.patch("os.execlp", side_effect=SystemExit(0)) as execlp_mock:
        del sys.modules["pytest"]
        CliRunner().invoke(command)

    execlp_mock.assert_called_once()
    assert execlp_mock.call_args[0][:3] == ("sudo", "sudo", "--preserve-env=HOME,DOCKER_CLIENT_TIMEOUT")


def test_path_parameter_fails_when_input_not_valid_path() -> None:
    @click.command()
    @click.argument("arg", type=PathParameter(exists=False, file_okay=True, dir_okay=True))
    def command(arg: Path) -> None:
        pass

    path_manager = mock.Mock()
    path_manager.is_cli_path_valid.return_value = False
    container.path_manager = path_manager

    result = CliRunner().invoke(command, ["invalid-path.txt"])

    assert result.exit_code != 0


def test_path_parameter_fails_when_input_not_existent_and_exists_required() -> None:
    @click.command()
    @click.argument("arg", type=PathParameter(exists=True, file_okay=True, dir_okay=True))
    def command(arg: Path) -> None:
        pass

    result = CliRunner().invoke(command, ["fake-file.txt"])

    assert result.exit_code != 0


def test_path_parameter_fails_when_input_is_file_and_file_not_okay() -> None:
    @click.command()
    @click.argument("arg", type=PathParameter(exists=True, file_okay=False, dir_okay=True))
    def command(arg: Path) -> None:
        pass

    (Path.cwd() / "empty-file.txt").touch()

    result = CliRunner().invoke(command, ["empty-file.txt"])

    assert result.exit_code != 0


def test_path_parameter_fails_when_input_is_directory_and_directory_not_okay() -> None:
    @click.command()
    @click.argument("arg", type=PathParameter(exists=True, file_okay=True, dir_okay=False))
    def command(arg: Path) -> None:
        pass

    (Path.cwd() / "Empty Directory").mkdir()

    result = CliRunner().invoke(command, ["Empty Directory"])

    assert result.exit_code != 0


@pytest.mark.parametrize("keep_workspace_links, value, expected", [
    (True, "Link", "Workspace/Link"),
    (True, "Link/Nested", "Workspace/Link/Nested"),
    (True, "InnerLink", "Workspace/Project"),
    (True, "Link/../Project", "Project"),
    (True, "../Outside", "Outside"),
    (False, "Link", "Outside"),
])
def test_path_parameter_keeps_links_that_leave_the_workspace_only_when_asked_to(keep_workspace_links, value, expected) -> None:
    received = []

    @click.command()
    @click.argument("arg", type=PathParameter(exists=True, file_okay=False, dir_okay=True,
                                              keep_workspace_links=keep_workspace_links))
    def command(arg: Path) -> None:
        received.append(arg)

    root = Path.cwd()
    for directory in ["Workspace/Project", "Outside/Nested", "Project"]:
        (root / directory).mkdir(parents=True)
    (root / "Workspace/Link").symlink_to(root / "Outside", target_is_directory=True)
    (root / "Workspace/InnerLink").symlink_to(root / "Workspace/Project", target_is_directory=True)
    os.chdir(root / "Workspace")

    result = CliRunner().invoke(command, [value])

    assert result.exit_code == 0
    assert received == [root / expected]


@pytest.mark.parametrize("input", ["20201231", "2020-12-31"])
def test_date_parameter_returns_datetime_object(input: str) -> None:
    given_arg: Optional[datetime] = None

    @click.command()
    @click.argument("arg", type=DateParameter())
    def command(arg: datetime) -> None:
        nonlocal given_arg
        given_arg = arg

    result = CliRunner().invoke(command, [input])

    assert result.exit_code == 0

    assert given_arg is not None
    assert given_arg.year == 2020
    assert given_arg.month == 12
    assert given_arg.day == 31


@pytest.mark.parametrize("input", ["20203112", "2020-31-12", "yyyymmdd", "this is invalid input"])
def test_date_parameter_fails_when_input_not_formatted_as_yyyymmdd(input: str) -> None:
    @click.command()
    @click.argument("arg", type=DateParameter())
    def command(arg: datetime) -> None:
        pass

    result = CliRunner().invoke(command, [input])

    assert result.exit_code != 0


# The regex the modules json uses for ib-weekly-restart-utc-time,
# Interactive Brokers doesn't support weekly restart times later than 23:30 UTC
TIME_REGEX = r"^(?:(?:[01][0-9]|2[0-2]):[0-5][0-9]:[0-5][0-9]|23:(?:[0-2][0-9]:[0-5][0-9]|30:00))$"
TIME_REGEX_MESSAGE = "must be a UTC time in hh:mm:ss format, no later than 23:30:00"


@pytest.mark.parametrize("input", ["21:00:00", "00:00:00", "23:29:59", "23:30:00"])
def test_regex_parameter_returns_input_when_it_matches(input: str) -> None:
    given_arg: Optional[str] = None

    @click.command()
    @click.argument("arg", type=RegexParameter(TIME_REGEX, TIME_REGEX_MESSAGE))
    def command(arg: str) -> None:
        nonlocal given_arg
        given_arg = arg

    result = CliRunner().invoke(command, [input])

    assert result.exit_code == 0

    assert given_arg == input


@pytest.mark.parametrize("input", ["23:30:01", "23:50:00", "21:00", "25:00:00", "21:60:00", "210000", "invalid"])
def test_regex_parameter_fails_when_input_does_not_match(input: str) -> None:
    @click.command()
    @click.argument("arg", type=RegexParameter(TIME_REGEX, TIME_REGEX_MESSAGE))
    def command(arg: str) -> None:
        pass

    result = CliRunner().invoke(command, [input])

    assert result.exit_code != 0
    assert f"'{input}' is not supported, it {TIME_REGEX_MESSAGE}" in result.output


def test_regex_parameter_falls_back_to_the_pattern_when_no_message_is_given() -> None:
    @click.command()
    @click.argument("arg", type=RegexParameter(TIME_REGEX))
    def command(arg: str) -> None:
        pass

    result = CliRunner().invoke(command, ["invalid"])

    assert result.exit_code != 0
    assert f"must match the '{TIME_REGEX}' format" in result.output


def test_case_insensitive_choice_shows_original_casing_in_help() -> None:
    @click.command()
    @click.option("--brokerage", type=CaseInsensitiveChoice(["Paper Trading", "Interactive Brokers"]))
    def command(brokerage: str) -> None:
        pass

    result = CliRunner().invoke(command, ["--help"])

    assert result.exit_code == 0
    assert "[Paper Trading|Interactive Brokers]" in result.output


@pytest.mark.parametrize("input", ["Interactive Brokers", "interactive brokers", "INTERACTIVE BROKERS"])
def test_case_insensitive_choice_returns_original_choice_regardless_of_input_casing(input: str) -> None:
    given_brokerage: Optional[str] = None

    @click.command()
    @click.option("--brokerage", type=CaseInsensitiveChoice(["Paper Trading", "Interactive Brokers"]))
    def command(brokerage: str) -> None:
        nonlocal given_brokerage
        given_brokerage = brokerage

    result = CliRunner().invoke(command, ["--brokerage", input])

    assert result.exit_code == 0

    assert given_brokerage == "Interactive Brokers"


def test_case_insensitive_choice_shows_original_casing_when_input_not_valid() -> None:
    @click.command()
    @click.option("--brokerage", type=CaseInsensitiveChoice(["Paper Trading", "Interactive Brokers"]))
    def command(brokerage: str) -> None:
        pass

    result = CliRunner().invoke(command, ["--brokerage", "invalid"])

    assert result.exit_code != 0
    assert "'invalid' is not one of 'Paper Trading', 'Interactive Brokers'." in result.output
