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
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

from lean.commands import lean
from lean.container import container
from lean.models.errors import PushFailedError
from lean.models.api import QCBacktest
from tests.test_helpers import create_api_project, create_fake_lean_cli_directory
from tests.conftest import initialize_container


def create_api_backtest() -> QCBacktest:
    return QCBacktest(
        backtestId="123",
        projectId=1,
        status="Completed.",
        name="Backtest name",
        created=datetime.now(),
        completed=True,
        progress=1.0,
        runtimeStatistics={},
        statistics={}
    )


def test_cloud_backtest_runs_project_by_id() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "1"])

    assert result.exit_code == 0

    cloud_runner.run_backtest.assert_called_once_with(project, mock.ANY, mock.ANY)


def test_cloud_backtest_runs_project_by_name() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "My Project"])

    assert result.exit_code == 0

    cloud_runner.run_backtest.assert_called_once_with(project, mock.ANY, mock.ANY)


def test_cloud_backtest_uses_given_name() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]
    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest

    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "My Project", "--name", "My Name"])

    assert result.exit_code == 0

    cloud_runner.run_backtest.assert_called_once()
    args, kwargs = cloud_runner.run_backtest.call_args

    assert args[1] == "My Name"


def test_cloud_backtest_logs_statistics() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    backtest.statistics = {
        "stat1": "1.0",
        "stat2": "-1.0",
        "stat3": "0.0"
    }

    backtest.runtimeStatistics = {
        "stat3": "1.0",
        "stat4": "-1.0",
        "stat5": "0.0"
    }

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest

    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "My Project"])

    assert result.exit_code == 0

    for i in range(1, 6):
        assert f"stat{i}" in result.output


@mock.patch("webbrowser.open")
def test_cloud_backtest_opens_browser_when_open_option_given(open) -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "My Project", "--open"])

    assert result.exit_code == 0

    open.assert_called_once_with(backtest.get_url())


@mock.patch("webbrowser.open")
def test_cloud_backtest_does_not_open_browser_when_init_error_happens(open) -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()
    backtest.error = "During the algorithm initialization, the following exception has occurred:\nOops"

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "My Project", "--open"])

    assert result.exit_code == 0

    open.assert_not_called()


def test_cloud_backtest_pushes_nothing_when_project_does_not_exist_locally() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest

    push_manager = mock.Mock()
    initialize_container(api_client_to_use=api_client,
                         cloud_runner_to_use=cloud_runner,
                         push_manager_to_use=push_manager)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "My Project", "--push"])

    assert result.exit_code == 0

    push_manager.push_project_before_run.assert_not_called()


def test_cloud_backtest_aborts_when_push_of_project_with_cloud_id_fails() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]
    api_client.projects.get.return_value = project
    api_client.projects.update.side_effect = RuntimeError("You don't have write permission for this project")

    cloud_runner = mock.Mock()
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)
    container.project_config_manager.get_project_config(Path.cwd() / "Python Project").set("cloud-id", project.projectId)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "Python Project", "--push"])

    assert result.exit_code != 0
    assert isinstance(result.exception, PushFailedError)

    api_client.projects.update.assert_called_once()
    cloud_runner.compile_project.assert_not_called()
    cloud_runner.run_backtest.assert_not_called()


def test_cloud_backtest_aborts_when_backtest_fails() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")

    def run_backtest(*args, **kwargs):
        raise RuntimeError("Oops")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.side_effect = run_backtest
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "My Project"])

    assert result.exit_code != 0

    cloud_runner.run_backtest.assert_called_once()


def test_cloud_backtest_aborts_when_input_matches_no_cloud_project() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    result = CliRunner().invoke(lean, ["cloud", "backtest", "Fake Project"])

    assert result.exit_code != 0
    assert 'No project with the given name or id "Fake Project" found' in str(result.exception)

    cloud_runner.run_backtest.assert_not_called()


def test_cloud_backtest_shows_why_a_push_is_refused() -> None:
    create_fake_lean_cli_directory()

    cloud_runner = mock.Mock()
    initialize_container(api_client_to_use=mock.Mock(), cloud_runner_to_use=cloud_runner)

    refused = RuntimeError("The cloud doesn't let projects and libraries pushed without encryption use the encrypted "
                           "libraries pushed with them: 'Python Project'")
    with mock.patch.object(container.cloud_project_manager, "get_cloud_project", side_effect=refused):
        result = CliRunner().invoke(lean, ["cloud", "backtest", "Python Project", "--push"])

    assert result.exit_code != 0
    assert result.exception is refused
    cloud_runner.compile_project.assert_not_called()
    cloud_runner.run_backtest.assert_not_called()


def test_cloud_backtest_with_parameters() -> None:
    create_fake_lean_cli_directory()

    project = create_api_project(1, "My Project")
    backtest = create_api_backtest()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project]

    cloud_runner = mock.Mock()
    cloud_runner.run_backtest.return_value = backtest
    initialize_container(api_client_to_use=api_client, cloud_runner_to_use=cloud_runner)

    # Run cloud backtest with --parameter option
    result = CliRunner().invoke(lean, [
        "cloud", "backtest", "My Project",
        "--parameter", "integer", "123",
        "--parameter", "float", "456.789",
        "--parameter", "string", "hello world",
        "--parameter", "negative", "-42.5"
    ])

    assert result.exit_code == 0

    cloud_runner.run_backtest.assert_called_once()
    args, _ = cloud_runner.run_backtest.call_args
    parameters = args[2]

    # --parameter values should be parsed correctly
    assert parameters["integer"] == "123"
    assert parameters["float"] == "456.789"
    assert parameters["string"] == "hello world"
    assert parameters["negative"] == "-42.5"
