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
import subprocess
from io import BytesIO
from pathlib import Path
from unittest import mock

import docker
import pytest

from docker.errors import ImageNotFound
from pyfakefs.fake_filesystem import FakeFilesystem

from lean.components.docker.docker_manager import DockerManager
from lean.models.docker import DockerImage
from tests.test_helpers import run_bash, run_bash_recording_calls


def _create_docker_manager() -> DockerManager:
    return DockerManager(mock.Mock(), mock.Mock(), mock.Mock())


def test_write_to_file_does_not_let_the_host_shell_expand_the_payload() -> None:
    docker_manager = _create_docker_manager()

    container = mock.Mock()
    container.status = "running"

    payload = {"$type": "QuantConnect.Orders.MarketOrder", "quantity": 100}

    with mock.patch.object(docker_manager, "get_container_by_name", return_value=container), \
            mock.patch("subprocess.run") as run_mock:
        docker_manager.write_to_file("my-container", Path("/tmp/command.json"), payload)

    run_mock.assert_called_once()
    args, kwargs = run_mock.call_args

    # The command must be passed as a list so the host shell never parses it
    command = args[0]
    assert isinstance(command, list)
    assert kwargs.get("shell", False) is False

    echo_command = command[-1]

    # $type must reach the container untouched (raw JSON: real double quotes, no backslash escaping)
    assert '"$type"' in echo_command
    assert "\\" not in echo_command


def _write_with_failed_docker(error: subprocess.CalledProcessError) -> str:
    docker_manager = _create_docker_manager()

    container = mock.Mock()
    container.status = "running"

    with mock.patch.object(docker_manager, "get_container_by_name", return_value=container), \
            mock.patch("subprocess.run", side_effect=error):
        with pytest.raises(ValueError) as excinfo:
            docker_manager.write_to_file("my-container", Path("command.json"), {"Tag": "sample"})

    return str(excinfo.value)


def test_write_to_file_raises_value_error_when_docker_fails_without_output() -> None:
    message = _write_with_failed_docker(subprocess.CalledProcessError(1, ["docker", "exec"]))

    assert message.startswith("Failed to write to command.json")


def test_write_to_file_includes_docker_diagnostic_when_docker_fails() -> None:
    error = subprocess.CalledProcessError(1, ["docker", "exec"], output=b"", stderr=b"container is not running")

    assert "container is not running" in _write_with_failed_docker(error)


def test_write_to_file_does_not_let_the_container_shell_interpret_the_payload(fs: FakeFilesystem) -> None:
    docker_manager = _create_docker_manager()

    container = mock.Mock()
    container.status = "running"

    payload = {"$type": "QuantConnect.Commands.OrderCommand, QuantConnect.Common",
               "Tag": "the trader's $SPY $(echo substituted) `echo substituted` order"}

    with mock.patch.object(docker_manager, "get_container_by_name", return_value=container), \
            mock.patch("subprocess.run") as run_mock:
        docker_manager.write_to_file("my-container", Path("command.json"), payload)

    command = run_mock.call_args.args[0]
    assert command[:5] == ["docker", "exec", "my-container", "bash", "-c"]

    # Run the container's command in a temporary directory and print the file it writes
    written = run_bash(fs, "\n".join(['directory="$(mktemp -d)"',
                                      'cd "$directory"',
                                      command[5],
                                      "cat command.json",
                                      'cd / && rm -r "$directory"']))
    assert written == json.dumps(payload) + "\n"


def test_read_from_file_does_not_let_the_container_shell_interpret_the_file_name(fs: FakeFilesystem) -> None:
    docker_manager = _create_docker_manager()

    container = mock.Mock()
    container.status = "running"

    file_name = "command-result-the trader's $SPY $(echo substituted) `echo substituted`.json"

    with mock.patch.object(docker_manager, "get_container_by_name", return_value=container), \
            mock.patch("subprocess.Popen") as popen_mock:
        popen_mock.return_value.communicate.return_value = (b'{"Success": true}', b"")
        result = docker_manager.read_from_file("my-container", Path(file_name))

    assert result["success"] is True

    command = popen_mock.call_args.args[0]
    assert command[:5] == ["docker", "exec", "my-container", "bash", "-c"]

    assert run_bash_recording_calls(fs, [command[5]], ["cat"]) == [["cat", file_name]]


@pytest.mark.parametrize("stdout, diagnostic", [
    (b"", "within 2 seconds"),
    (b"\xff", "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte bad result")
])
def test_read_from_file_retries_when_the_result_is_empty_or_unreadable(stdout, diagnostic) -> None:
    docker_manager = _create_docker_manager()

    container = mock.Mock()
    container.status = "running"

    def sleep(seconds):
        clock.return_value += seconds

    with mock.patch.object(docker_manager, "get_container_by_name", return_value=container), \
            mock.patch("subprocess.Popen") as popen_mock, \
            mock.patch("time.monotonic", return_value=100) as clock, \
            mock.patch("time.sleep", side_effect=sleep) as sleep_mock:
        process = popen_mock.return_value
        process.stderr = BytesIO()
        process.stderr.close()  # communicate() returns the captured bytes and closes the pipe.
        process.communicate.return_value = (stdout, b"bad result")
        result = docker_manager.read_from_file("my-container", Path("command-result.json"), interval=1, timeout=2)

    assert result["success"] is False
    assert result["container-running"] is True
    assert "Failed to read result from docker file command-result.json" in result["error"]
    assert diagnostic in result["error"]
    assert popen_mock.call_count == 2
    assert sleep_mock.call_args_list == [mock.call(1), mock.call(1)]


@pytest.mark.parametrize("failure, expected", [
    (RuntimeError("transient docker API error"), "transient docker API error"),
    (subprocess.CalledProcessError(1, "docker", output=b"lookup failed"), "lookup failed")
])
def test_read_from_file_retries_a_lookup_error_after_exec_closes_its_pipes(failure, expected) -> None:
    docker_manager = _create_docker_manager()
    container = mock.Mock()

    def start_exec(*args, **kwargs):
        process = mock.Mock(stdout=BytesIO(), stderr=BytesIO(b"file missing"))

        def communicate(timeout):
            with process.stdout, process.stderr:
                return process.stdout.read(), process.stderr.read()

        process.communicate.side_effect = communicate
        return process

    def sleep(seconds):
        clock.return_value += seconds

    with mock.patch.object(docker_manager, "get_container_by_name", side_effect=[container, failure, container]), \
            mock.patch("subprocess.Popen", side_effect=start_exec) as popen_mock, \
            mock.patch("time.monotonic", return_value=100) as clock, \
            mock.patch("time.sleep", side_effect=sleep) as sleep_mock:
        result = docker_manager.read_from_file("my-container", Path("result.json"), interval=1, timeout=3)

    assert result == {"success": False, "container-running": True,
                      "error": f"Failed to read result from docker file result.json: {expected} file missing"}
    assert popen_mock.call_count == 2
    assert sleep_mock.call_args_list == [mock.call(1)] * 3


def test_read_from_file_returns_without_sleeping_when_the_result_is_available() -> None:
    docker_manager = _create_docker_manager()

    container = mock.Mock()
    container.status = "running"

    with mock.patch.object(docker_manager, "get_container_by_name", return_value=container), \
            mock.patch("subprocess.Popen") as popen_mock, \
            mock.patch("time.sleep") as sleep_mock:
        popen_mock.return_value.communicate.return_value = (b'{"Success": true}', b"")
        result = docker_manager.read_from_file("my-container", Path("command-result.json"), interval=1, timeout=5)

    assert result["success"] is True
    sleep_mock.assert_not_called()


@pytest.mark.parametrize("startup_time, remaining", [(0.5, 3.5), (6, 0)])
def test_read_from_file_times_out_waiting_for_docker_exec(startup_time, remaining) -> None:
    docker_manager = _create_docker_manager()
    unreadable = mock.Mock()
    unreadable.stdout.read.return_value = b"\xff"
    unreadable.stderr.read.return_value = b"bad result"
    unreadable.communicate.return_value = (b"\xff", b"bad result")
    process = mock.Mock()
    late_result = b'{"Success": true}'
    # The result would be available at EOF, but not within the remaining budget.
    process.stdout.read.return_value = late_result
    process.communicate.side_effect = [subprocess.TimeoutExpired("docker exec", remaining), (late_result, b"")]

    def start_exec(*args, **kwargs):
        if popen_mock.call_count == 1:
            return unreadable
        clock.return_value += startup_time
        return process

    def sleep(seconds):
        clock.return_value += seconds

    with mock.patch.object(docker_manager, "get_container_by_name", return_value=mock.Mock()), \
            mock.patch("time.monotonic", return_value=100) as clock, \
            mock.patch("subprocess.Popen", side_effect=start_exec) as popen_mock, \
            mock.patch("time.sleep", side_effect=sleep) as sleep_mock:
        result = docker_manager.read_from_file("my-container", Path("result.json"), timeout=5)

    assert result == {
        "success": False,
        "container-running": True,
        "error": "Failed to read result from docker file result.json within 5 seconds. This could be due to "
                 "an action taking longer than expected. Run 'docker logs my-container' for more information."
    }
    assert process.method_calls == [mock.call.communicate(timeout=remaining), mock.call.kill(), mock.call.communicate()]
    assert unreadable.method_calls == [mock.call.communicate(timeout=5)]
    assert popen_mock.call_count == 2
    sleep_mock.assert_called_once_with(1)


def test_get_image_label_returns_the_label_of_the_image() -> None:
    docker_manager = _create_docker_manager()

    with mock.patch.object(docker_manager, "get_image_labels", return_value={"target_framework": "net10.0"}.items()):
        label = docker_manager.get_image_label(DockerImage.parse("quantconnect/lean:latest"), "target_framework", "net9.0")

    assert label == "net10.0"



def test_get_image_label_returns_the_default_when_the_image_has_no_such_label() -> None:
    docker_manager = _create_docker_manager()

    with mock.patch.object(docker_manager, "get_image_labels", return_value={}.items()):
        label = docker_manager.get_image_label(DockerImage.parse("quantconnect/lean:latest"), "target_framework", "net9.0")

    assert label == "net9.0"


def test_get_image_label_raises_when_the_image_is_not_found_locally() -> None:
    docker_manager = _create_docker_manager()

    with mock.patch.object(docker_manager, "get_image_labels", side_effect=ImageNotFound("No such image")):
        with pytest.raises(ImageNotFound):
            docker_manager.get_image_label(DockerImage.parse("quantconnect/lean:latest"), "target_framework", "net9.0")


def _get_docker_client_with_env(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("DOCKER_CLIENT_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("DOCKER_CLIENT_TIMEOUT", value)

    docker_manager = _create_docker_manager()
    # docker is imported at the top of this file: the tests run on a fake filesystem, where importing it
    # inside the test would fail
    with mock.patch.object(docker, "from_env") as from_env_mock:
        from_env_mock.return_value.ping.return_value = True
        docker_manager._get_docker_client()

    return from_env_mock, docker_manager._logger


@pytest.mark.parametrize("value", [None, "", " "])
def test_get_docker_client_uses_the_sdk_default_timeout_when_docker_client_timeout_is_not_set(monkeypatch,
                                                                                               value) -> None:
    from_env_mock, logger = _get_docker_client_with_env(monkeypatch, value)

    from_env_mock.assert_called_once_with()
    logger.warn.assert_not_called()


@pytest.mark.parametrize("value", ["300", " 300 "])
def test_get_docker_client_passes_docker_client_timeout_to_the_docker_client(monkeypatch, value: str) -> None:
    from_env_mock, logger = _get_docker_client_with_env(monkeypatch, value)

    from_env_mock.assert_called_once_with(timeout=300)
    logger.warn.assert_not_called()


@pytest.mark.parametrize("value", ["abc", "0", "-5", "1.5", "²"])
def test_get_docker_client_warns_and_uses_the_sdk_default_timeout_when_docker_client_timeout_is_invalid(
        monkeypatch, value: str) -> None:
    from_env_mock, logger = _get_docker_client_with_env(monkeypatch, value)

    from_env_mock.assert_called_once_with()
    logger.warn.assert_called_once()
    assert "DOCKER_CLIENT_TIMEOUT" in logger.warn.call_args[0][0]


def test_get_docker_client_warns_about_an_invalid_docker_client_timeout_only_once(monkeypatch) -> None:
    monkeypatch.setenv("DOCKER_CLIENT_TIMEOUT", "abc")

    docker_manager = _create_docker_manager()
    with mock.patch.object(docker, "from_env") as from_env_mock:
        from_env_mock.return_value.ping.return_value = True
        docker_manager._get_docker_client()
        docker_manager._get_docker_client()

    assert from_env_mock.call_count == 2
    docker_manager._logger.warn.assert_called_once()


def test_is_missing_permission_passes_docker_client_timeout_to_the_docker_client(monkeypatch) -> None:
    monkeypatch.setenv("DOCKER_CLIENT_TIMEOUT", "300")

    docker_manager = _create_docker_manager()
    with mock.patch.object(docker, "from_env") as from_env_mock:
        assert not docker_manager.is_missing_permission()

    from_env_mock.assert_called_once_with(timeout=300)


def test_is_missing_permission_uses_the_sdk_default_timeout_when_docker_client_timeout_is_not_set(monkeypatch) -> None:
    monkeypatch.delenv("DOCKER_CLIENT_TIMEOUT", raising=False)

    docker_manager = _create_docker_manager()
    with mock.patch.object(docker, "from_env") as from_env_mock:
        assert not docker_manager.is_missing_permission()

    from_env_mock.assert_called_once_with()
