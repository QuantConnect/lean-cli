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
from pathlib import Path
from unittest import mock
from datetime import datetime

import pytest
from click.testing import CliRunner

from lean.commands import lean
from lean.components.cloud.push_manager import PushManager
from lean.models.api import ProjectEncryptionKey, QCFullFile, QCLanguage
from lean.models.errors import RequestFailedError
from tests.test_helpers import create_fake_lean_cli_directory, create_api_project
from tests.conftest import initialize_container
from lean.container import container
from lean.components.util.encryption_helper import get_project_key_hash

def init_container(**kwargs) -> None:
    organization_manager = mock.Mock()
    organization_manager.get_working_organization_id = mock.MagicMock(return_value="abc")
    organization_manager.try_get_working_organization_id = mock.MagicMock(return_value="abc")

    if "organization_manager_to_use" not in kwargs:
        kwargs["organization_manager_to_use"] = organization_manager

    initialize_container(**kwargs)


def test_cloud_push_pushes_all_projects_when_no_options_given() -> None:
    create_fake_lean_cli_directory()

    cloud_projects = [
        create_api_project(1, "Python Project"),
        create_api_project(2, "CSharp Project"),
        create_api_project(3, "Library/Python Library"),
        create_api_project(4, "Library/CSharp Library")
    ]
    api_client = mock.Mock()
    api_client.projects.get_all = mock.MagicMock(return_value=cloud_projects)

    push_manager = mock.Mock()
    init_container(api_client_to_use=api_client, push_manager_to_use=push_manager)

    result = CliRunner().invoke(lean, ["cloud", "push"])

    assert result.exit_code == 0

    push_manager.push_projects.assert_called_once()
    args, kwargs = push_manager.push_projects.call_args

    expected_args = {
        Path.cwd() / "Python Project",
        Path.cwd() / "CSharp Project",
        Path.cwd() / "Library/Python Library",
        Path.cwd() / "Library/CSharp Library"
    }

    assert set(args[0]) == expected_args


def test_cloud_push_pushes_single_project_when_project_option_given() -> None:
    create_fake_lean_cli_directory()

    cloud_projects = [create_api_project(1, "Python Project")]
    api_client = mock.Mock()
    api_client.projects.get_all = mock.MagicMock(return_value=cloud_projects)

    push_manager = mock.Mock()
    init_container(api_client_to_use=api_client, push_manager_to_use=push_manager)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Python Project"])

    assert result.exit_code == 0

    push_manager.push_project.assert_called_once_with(Path.cwd() / "Python Project", None, None, False)


@pytest.mark.parametrize("project_names, options", [
    (["Python Project"], ["--project", "Python Project"]),
    (["Library/Python Library", "Python Project"], ["--project", "Python Project"]),
    (["Python Project", "CSharp Project", "Library/Python Library", "Library/CSharp Library"], []),
], ids=["single-project", "referenced-library", "all-projects"])
def test_cloud_push_exits_nonzero_on_write_permission_failure(project_names, options) -> None:
    create_fake_lean_cli_directory()
    api_client = mock.Mock()
    init_container(api_client_to_use=api_client)

    cloud_projects = {}
    for project_id, name in enumerate(project_names, start=1):
        container.project_config_manager.get_project_config(Path.cwd() / name).set("cloud-id", project_id)
        cloud_projects[project_id] = create_api_project(project_id, name)
    if options and len(project_names) > 1:
        container.library_manager.add_lean_library_reference_to_project(Path.cwd() / "Python Project",
                                                                        Path.cwd() / "Library/Python Library")

    api_client.projects.get.side_effect = lambda project_id, organization_id: cloud_projects[project_id]
    locked = RequestFailedError(mock.Mock(status_code=403), "Another collaborator controls the write permission")
    api_client.projects.update.side_effect = [locked] + [None] * (len(project_names) - 1)

    result = CliRunner().invoke(lean, ["cloud", "push", *options])

    updated = [call.kwargs["name"] for call in api_client.projects.update.call_args_list]
    assert sorted(updated) == sorted(project_names)
    if options:
        assert updated == project_names  # Referenced libraries are attempted before the project.
    output = " ".join(result.output.split())
    assert f"Cannot push '{Path(updated[0])}': {locked}" in output
    assert "Please pull any required changes and push with --force" in output
    assert result.exit_code != 0
    assert isinstance(result.exception, RuntimeError)


def test_cloud_push_aborts_when_given_directory_is_not_lean_project() -> None:
    create_fake_lean_cli_directory()

    push_manager = mock.Mock()
    init_container(push_manager_to_use=push_manager)

    (Path.cwd() / "Empty Project").mkdir()

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Empty Project"])

    assert result.exit_code != 0

    push_manager.push_projects.assert_not_called()


def test_cloud_push_aborts_when_given_directory_does_not_exist() -> None:
    create_fake_lean_cli_directory()

    push_manager = mock.Mock()
    init_container(push_manager_to_use=push_manager)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Empty Project"])

    assert result.exit_code != 0

    push_manager.push_projects.assert_not_called()


def test_cloud_push_updates_lean_config() -> None:

    create_fake_lean_cli_directory()
    project_path = Path.cwd() / "Python Project"
    cloud_project = create_api_project(1, "Python Project")
    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="removed_file.py", content="", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)
    api_client.files.delete = mock.Mock()

    api_client.projects.get_all = mock.MagicMock(return_value=[cloud_project])
    api_client.projects.get = mock.MagicMock(return_value=create_api_project(1, "Python Project"))

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    assert project_config.get("organization-id", None) == None
    assert cloud_project.organizationId == "123"

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Python Project"])

    assert result.exit_code == 0

    project_config = container.project_config_manager.get_project_config(project_path)
    assert project_config.get("organization-id", None) == "123"


def test_cloud_push_aborts_when_encrypting_without_key_given() -> None:
    create_fake_lean_cli_directory()

    push_manager = mock.Mock()
    init_container(push_manager_to_use=push_manager)

    (Path.cwd() / "Empty Project").mkdir()

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Empty Project", "--encrypt"])

    assert result.exit_code != 0

    push_manager.push_projects.assert_not_called()

def test_cloud_push_aborts_when_decrypting_without_key_given() -> None:
    create_fake_lean_cli_directory()

    push_manager = mock.Mock()
    init_container(push_manager_to_use=push_manager)

    (Path.cwd() / "Empty Project").mkdir()

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Empty Project", "--decrypt"])

    assert result.exit_code != 0

    push_manager.push_projects.assert_not_called()


def test_cloud_push_sends_encrypted_files_and_turns_on_encryption_with_encrypted_flag_given() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    # Keys API Data
    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Python Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", False)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--encrypt", "--key", encryption_file_path])

    assert result.exit_code == 0
    expected_encrypted_files = _get_expected_encrypted_files_content()
    # verify that the 'encryption_key' is being set to turn on the encryption in the cloud.
    expected_arguments = {
        "name": "Python Project",
        "description": "",
        "files":[{'name': name, 'content': content} for name, content in expected_encrypted_files.items()],
        "encryption_key": key_hash,
        "code_source_id": 'cli'
    }
    api_client.projects.update.assert_called_once_with(1, **expected_arguments)

def test_cloud_push_follows_encryption_key_inside_project_when_push_renames_project() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    # the cloud assigns a different name, so the push renames the local directory (and the key inside it)
    cloud_project = create_api_project(1, "Renamed Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    project_config.set("encryption-key-path", str(encryption_file_path))
    _write_encrypted_source_files(project_path)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path])

    assert result.exit_code == 0
    api_client.projects.update.assert_called_once()

    new_project_path = Path.cwd() / "Renamed Project"
    assert not project_path.exists()
    new_config = container.project_config_manager.get_project_config(new_project_path)
    assert Path(new_config.get("encryption-key-path")) == new_project_path / "encryption.txt"


def test_cloud_push_follows_given_encryption_key_inside_project_when_push_renames_project() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Renamed Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--encrypt", "--key", encryption_file_path])

    assert result.exit_code == 0
    expected_encrypted_files = _get_expected_encrypted_files_content()
    expected_arguments = {
        "name": "Renamed Project",
        "description": "",
        "files": [{'name': name, 'content': content} for name, content in expected_encrypted_files.items()],
        "encryption_key": key_hash,
        "code_source_id": 'cli'
    }
    api_client.projects.update.assert_called_once_with(1, **expected_arguments)


def test_cloud_push_keeps_encryption_key_path_outside_project_when_push_renames_project() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = Path.cwd() / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Renamed Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    project_config.set("encryption-key-path", str(encryption_file_path))
    _write_encrypted_source_files(project_path)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path])

    assert result.exit_code == 0
    api_client.projects.update.assert_called_once()

    new_config = container.project_config_manager.get_project_config(Path.cwd() / "Renamed Project")
    assert new_config.get("encryption-key-path") == str(encryption_file_path)


def test_cloud_push_writes_no_files_when_a_too_large_push_turns_on_encryption() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    keys_api_data = {'keys': [{'name': 'test', 'hash': get_project_key_hash(encryption_file_path)}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    api_client.projects.create = mock.MagicMock(return_value=create_api_project(1, "Python Project"))
    api_client.projects.update = mock.MagicMock(side_effect=[RequestFailedError(mock.Mock(status_code=413)), None])
    api_client.files.get_all = mock.MagicMock(return_value=[])

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", False)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--encrypt", "--key", encryption_file_path])

    assert result.exit_code != 0
    # The cloud may still refuse the key, so the files must not be pushed one by one before it is accepted
    api_client.projects.update.assert_called_once()
    api_client.files.create.assert_not_called()
    api_client.files.update.assert_not_called()
    api_client.files.delete.assert_not_called()

def test_cloud_push_pushes_files_one_by_one_when_a_too_large_project_keeps_its_encryption_key() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    cloud_project = create_api_project(1, "Python Project")
    cloud_project.encrypted = True
    cloud_project.encryptionKey = ProjectEncryptionKey(id=key_hash, name="test")

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.MagicMock(side_effect=[RequestFailedError(mock.Mock(status_code=413)), None])
    api_client.files.get_all = mock.MagicMock(return_value=[])

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", False)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--encrypt", "--key", encryption_file_path])

    assert result.exit_code == 0
    expected_encrypted_files = _get_expected_encrypted_files_content()
    api_client.files.create.assert_has_calls([mock.call(1, name, content, code_source_id="cli")
                                              for name, content in expected_encrypted_files.items()])
    assert api_client.files.create.call_count == len(expected_encrypted_files)
    assert api_client.projects.update.call_count == 2
    assert "encryption_key" not in api_client.projects.update.call_args.kwargs
    assert "files" not in api_client.projects.update.call_args.kwargs

def test_cloud_push_aborts_sending_encrypted_files_when_local_file_encrypted_with_key_x_and_given_key_y() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path_x = project_path / "encryption_x.txt"
    encryption_file_path_x.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")

    encryption_file_path_y = project_path / "encryption_y.txt"
    encryption_file_path_y.write_text("Jtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")

    # Keys API Data
    key_hash = get_project_key_hash(encryption_file_path_y)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Python Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    project_config.set("encryption-key-path", str(encryption_file_path_x))

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--encrypt", "--key", encryption_file_path_y])

    assert result.exit_code != 0
    api_client.projects.update.assert_not_called()

def test_cloud_push_aborts_when_local_files_encrypted_with_key_x_and_new_cloud_project_given_key_y() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path_y = Path.cwd() / "encryption_y.txt"
    encryption_file_path_y.write_text("Jtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")

    # both keys are registered with the cloud
    encryption_file_path_x = Path.cwd() / "encryption_x.txt"
    encryption_file_path_x.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    keys_api_data = {'keys': [{'name': 'x', 'hash': get_project_key_hash(encryption_file_path_x)},
                              {'name': 'y', 'hash': get_project_key_hash(encryption_file_path_y)}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Python Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.files.get_all = mock.MagicMock(return_value=[])

    init_container(api_client_to_use=api_client)

    # the files are encrypted with key x, and neither the cloud project nor the key path is known
    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    _write_encrypted_source_files(project_path)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--encrypt", "--key", encryption_file_path_y])

    assert result.exit_code != 0
    assert "is not encrypted with the encryption key" in " ".join(result.output.split())
    api_client.projects.update.assert_not_called()


def test_cloud_push_sends_decrypted_files_and_turns_off_encryption_with_decrypted_flag_given() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    # Keys API Data
    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Python Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", False)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--decrypt", "--key", encryption_file_path])

    assert result.exit_code == 0
    # verify that the encryption key is set to empty string to turn off the encryption.
    expected_arguments = {
        "name": "Python Project",
        "description": "",
        "files": [{'name': 'main.py', 'content': '# region imports\nfrom AlgorithmImports import *\n# endregion\n\nclass PythonProject(QCAlgorithm):\n\n    def initialize(self):\n        # Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data\n        self.set_start_date(2013, 10, 7)  # Set Start Date\n        self.set_end_date(2013, 10, 11)  # Set End Date\n        self.set_cash(100000)  # Set Strategy Cash\n        self.add_equity("SPY", Resolution.MINUTE)\n\n    def on_data(self, data: Slice):\n        """on_data event is the primary entry point for your algorithm. Each new data point will be pumped in here.\n            Arguments:\n                data: Slice object keyed by symbol containing the stock data\n        """\n        if not self.portfolio.invested:\n            self.set_holdings("SPY", 1)\n            self.debug("Purchased Stock")\n'}, {'name': 'research.ipynb', 'content': '{\n    "cells": [\n        {\n            "cell_type": "markdown",\n            "metadata": {},\n            "source": [\n                "![QuantConnect Logo](https://cdn.quantconnect.com/web/i/icon.png)\\n",\n                "<hr>"\n            ]\n        },\n        {\n            "cell_type": "code",\n            "execution_count": null,\n            "metadata": {},\n            "outputs": [],\n            "source": [\n                "# QuantBook Analysis Tool \\n",\n                "# For more information see [https://www.quantconnect.com/docs/v2/our-platform/research/getting-started]\\n",\n                "qb = QuantBook()\\n",\n                "spy = qb.add_equity(\\"SPY\\")\\n",\n                "# Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data \\n",\n                "qb.set_start_date(2013, 10, 11)\\n",\n                "history = qb.history(qb.securities.keys(), 360, Resolution.DAILY)\\n",\n                "\\n",\n                "# Indicator Analysis\\n",\n                "bbdf = qb.indicator(BollingerBands(30, 2), spy.symbol, 360, Resolution.DAILY)\\n",\n                "bbdf.drop(\'standarddeviation\', axis=1).plot()"\n            ]\n        }\n    ],\n    "metadata": {\n        "kernelspec": {\n            "display_name": "Python 3",\n            "language": "python",\n            "name": "python3"\n        }\n    },\n    "nbformat": 4,\n    "nbformat_minor": 2\n}\n'}],
        "encryption_key": '',
        "code_source_id": 'cli'
    }
    api_client.projects.update.assert_called_once_with(1, **expected_arguments)

def test_cloud_push_sends_decrypted_files_when_project_in_encrypted_state_with_decrypted_flag_given() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    # Keys API Data
    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Python Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    project_config.set("encryption-key-path", str(encryption_file_path))
    # update the project with encrypted files so that it's in encrypted state
    expected_encrypted_files = _get_expected_encrypted_files_content()
    source_files = container.project_manager.get_source_files(project_path)
    for source_file in source_files:
        source_file.write_text(expected_encrypted_files[source_file.name])

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path, "--decrypt", "--key", encryption_file_path])

    assert result.exit_code == 0
    # verify that the encryption key is set to empty string to turn off the encryption.
    expected_arguments = {
        "name": "Python Project",
        "description": "",
        "files": [{'name': 'main.py', 'content': '# region imports\nfrom AlgorithmImports import *\n# endregion\n\nclass PythonProject(QCAlgorithm):\n\n    def initialize(self):\n        # Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data\n        self.set_start_date(2013, 10, 7)  # Set Start Date\n        self.set_end_date(2013, 10, 11)  # Set End Date\n        self.set_cash(100000)  # Set Strategy Cash\n        self.add_equity("SPY", Resolution.MINUTE)\n\n    def on_data(self, data: Slice):\n        """on_data event is the primary entry point for your algorithm. Each new data point will be pumped in here.\n            Arguments:\n                data: Slice object keyed by symbol containing the stock data\n        """\n        if not self.portfolio.invested:\n            self.set_holdings("SPY", 1)\n            self.debug("Purchased Stock")\n'}, {'name': 'research.ipynb', 'content': '{\n    "cells": [\n        {\n            "cell_type": "markdown",\n            "metadata": {},\n            "source": [\n                "![QuantConnect Logo](https://cdn.quantconnect.com/web/i/icon.png)\\n",\n                "<hr>"\n            ]\n        },\n        {\n            "cell_type": "code",\n            "execution_count": null,\n            "metadata": {},\n            "outputs": [],\n            "source": [\n                "# QuantBook Analysis Tool \\n",\n                "# For more information see [https://www.quantconnect.com/docs/v2/our-platform/research/getting-started]\\n",\n                "qb = QuantBook()\\n",\n                "spy = qb.add_equity(\\"SPY\\")\\n",\n                "# Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data \\n",\n                "qb.set_start_date(2013, 10, 11)\\n",\n                "history = qb.history(qb.securities.keys(), 360, Resolution.DAILY)\\n",\n                "\\n",\n                "# Indicator Analysis\\n",\n                "bbdf = qb.indicator(BollingerBands(30, 2), spy.symbol, 360, Resolution.DAILY)\\n",\n                "bbdf.drop(\'standarddeviation\', axis=1).plot()"\n            ]\n        }\n    ],\n    "metadata": {\n        "kernelspec": {\n            "display_name": "Python 3",\n            "language": "python",\n            "name": "python3"\n        }\n    },\n    "nbformat": 4,\n    "nbformat_minor": 2\n}\n'}],
        "encryption_key": '',
        "code_source_id": 'cli'
    }
    api_client.projects.update.assert_called_once_with(1, **expected_arguments)

def test_cloud_push_encrypts_when_local_files_in_encrypted_state_and_cloud_project_in_decrypted_state_without_key_given() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption_x.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")

    key_hash = get_project_key_hash(encryption_file_path)
    keys_api_data = {'keys': [{'name': 'test', 'hash': key_hash}]}

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value=keys_api_data)
    cloud_project = create_api_project(1, "Python Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)
    # update the project with encrypted files so that it's in encrypted state
    expected_encrypted_files = _get_expected_encrypted_files_content()
    source_files = container.project_manager.get_source_files(project_path)
    for source_file in source_files:
        source_file.write_text(expected_encrypted_files[source_file.name])

    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    project_config.set("encryption-key-path", str(encryption_file_path))

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path])

    assert result.exit_code == 0
    source_files = container.project_manager.get_source_files(project_path)
    expected_encrypted_files = _get_expected_encrypted_files_content()
    for file in source_files:
        assert expected_encrypted_files[file.name].strip() == file.read_text().strip()
    expected_arguments = {
        "name": "Python Project",
        "description": "",
        "files":[{'name': name, 'content': content} for name, content in expected_encrypted_files.items()],
        "encryption_key": key_hash,
        "code_source_id": 'cli'
    }
    api_client.projects.update.assert_called_once_with(1, **expected_arguments)

def test_cloud_push_decrypted_when_local_files_in_decrypted_state_and_cloud_project_in_encrypted_state_without_key_given() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path = project_path / "encryption_x.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)

    api_client = mock.Mock()
    cloud_project = create_api_project(1, "Python Project", encrypted=True, encryptionKey={"name":"test", "id": key_hash})
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path])

    assert result.exit_code == 0
    expected_arguments = {
        "name": "Python Project",
        "description": "",
        "files": [{'name': 'main.py', 'content': '# region imports\nfrom AlgorithmImports import *\n# endregion\n\nclass PythonProject(QCAlgorithm):\n\n    def initialize(self):\n        # Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data\n        self.set_start_date(2013, 10, 7)  # Set Start Date\n        self.set_end_date(2013, 10, 11)  # Set End Date\n        self.set_cash(100000)  # Set Strategy Cash\n        self.add_equity("SPY", Resolution.MINUTE)\n\n    def on_data(self, data: Slice):\n        """on_data event is the primary entry point for your algorithm. Each new data point will be pumped in here.\n            Arguments:\n                data: Slice object keyed by symbol containing the stock data\n        """\n        if not self.portfolio.invested:\n            self.set_holdings("SPY", 1)\n            self.debug("Purchased Stock")\n'}, {'name': 'research.ipynb', 'content': '{\n    "cells": [\n        {\n            "cell_type": "markdown",\n            "metadata": {},\n            "source": [\n                "![QuantConnect Logo](https://cdn.quantconnect.com/web/i/icon.png)\\n",\n                "<hr>"\n            ]\n        },\n        {\n            "cell_type": "code",\n            "execution_count": null,\n            "metadata": {},\n            "outputs": [],\n            "source": [\n                "# QuantBook Analysis Tool \\n",\n                "# For more information see [https://www.quantconnect.com/docs/v2/our-platform/research/getting-started]\\n",\n                "qb = QuantBook()\\n",\n                "spy = qb.add_equity(\\"SPY\\")\\n",\n                "# Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data \\n",\n                "qb.set_start_date(2013, 10, 11)\\n",\n                "history = qb.history(qb.securities.keys(), 360, Resolution.DAILY)\\n",\n                "\\n",\n                "# Indicator Analysis\\n",\n                "bbdf = qb.indicator(BollingerBands(30, 2), spy.symbol, 360, Resolution.DAILY)\\n",\n                "bbdf.drop(\'standarddeviation\', axis=1).plot()"\n            ]\n        }\n    ],\n    "metadata": {\n        "kernelspec": {\n            "display_name": "Python 3",\n            "language": "python",\n            "name": "python3"\n        }\n    },\n    "nbformat": 4,\n    "nbformat_minor": 2\n}\n'}],
        "encryption_key": '',
        "code_source_id": 'cli'
    }
    api_client.projects.update.assert_called_once_with(1, **expected_arguments)

def test_cloud_push_aborts_when_local_files_in_encrypted_state_with_key_x_and_cloud_project_in_encrypted_state_with_key_y() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    encryption_file_path_x = project_path / "encryption_x.txt"
    encryption_file_path_x.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")

    encryption_file_path_y = project_path / "encryption_y.txt"
    encryption_file_path_y.write_text("Jtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")

    # Keys API Data
    key_hash_y = get_project_key_hash(encryption_file_path_y)

    api_client = mock.Mock()
    cloud_project = create_api_project(1, "Python Project", encrypted=True, encryptionKey={"name":"test", "id": key_hash_y})
    api_client.projects.create = mock.MagicMock(return_value=cloud_project, encrypted=True, encryptionKey={"name":"test", "id": key_hash_y})
    fake_cloud_files = [QCFullFile(name="file.py", content="testing", modified=datetime.now(), isLibrary=False)]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)
    init_container(api_client_to_use=api_client)

    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    project_config.set("encryption-key-path", str(encryption_file_path_x))

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", project_path])

    assert result.exit_code != 0
    api_client.projects.update.assert_not_called()


def _pull_encrypted_cloud_project_without_key() -> (mock.Mock, Path):
    create_fake_lean_cli_directory()

    encryption_file_path = Path.cwd() / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value={'keys': [{'name': 'test', 'hash': key_hash}]})
    cloud_project = create_api_project(1, "Python Project", encrypted=True, encryptionKey={"name": "test", "id": key_hash})
    api_client.projects.get_all = mock.MagicMock(return_value=[cloud_project])
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    fake_cloud_files = [QCFullFile(name=name, content=content, modified=datetime.now(), isLibrary=False)
                        for name, content in _get_expected_encrypted_files_content().items()]
    api_client.files.get_all = mock.MagicMock(return_value=fake_cloud_files)

    init_container(api_client_to_use=api_client)

    project_path = Path.cwd() / "Python Project"
    container.project_config_manager.get_project_config(project_path).set("cloud-id", 1)

    result = CliRunner().invoke(lean, ["cloud", "pull", "--project", "1"])

    assert result.exit_code == 0
    project_config = container.project_config_manager.get_project_config(project_path)
    assert project_config.get("encrypted") == True
    assert project_config.get("encryption-key-path") is None

    return api_client, encryption_file_path


def test_cloud_push_aborts_without_updating_cloud_project_when_project_pulled_encrypted_without_key() -> None:
    api_client, _ = _pull_encrypted_cloud_project_without_key()

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Python Project"])

    assert result.exit_code != 0
    assert "its files are encrypted" in result.output
    api_client.projects.update.assert_not_called()
    api_client.projects.create.assert_not_called()


def test_cloud_push_keeps_cloud_project_encrypted_when_project_pulled_encrypted_without_key_and_encrypted_flag_given() -> None:
    api_client, encryption_file_path = _pull_encrypted_cloud_project_without_key()

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Python Project", "--encrypt", "--key", encryption_file_path])

    assert result.exit_code == 0
    args, kwargs = api_client.projects.update.call_args
    assert "encryption_key" not in kwargs
    expected_encrypted_files = _get_expected_encrypted_files_content()
    assert {file["name"]: file["content"].strip() for file in kwargs["files"]} == \
           {name: content.strip() for name, content in expected_encrypted_files.items()}


def test_cloud_push_decrypts_cloud_project_when_project_pulled_encrypted_without_key_and_decrypted_flag_given() -> None:
    api_client, encryption_file_path = _pull_encrypted_cloud_project_without_key()

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Python Project", "--decrypt", "--key", encryption_file_path])

    assert result.exit_code == 0
    args, kwargs = api_client.projects.update.call_args
    assert kwargs["encryption_key"] == ''
    main_file = next(file for file in kwargs["files"] if file["name"] == "main.py")
    assert main_file["content"].startswith("# region imports")


def _write_encrypted_source_files(project_path: Path) -> None:
    expected_encrypted_files = _get_expected_encrypted_files_content()
    for source_file in container.project_manager.get_source_files(project_path):
        source_file.write_text(expected_encrypted_files[source_file.name])


def _get_expected_encrypted_files_content() -> dict:
    return {
        "main.py":
                """UpMdqgoXS1tgqGgy6nKkmlxrOV7ikoc5oJAmS+pcMcmD0qsfJq5GE/yvdg9mucXrhfgLjD7of3YalHYC
mJcVeO1VSlHCA3oNq5kS82YV4Rt0KL0IApPXlV7yAvJW/SbqrOHY57aVV1/y3q/TQJsj92K2E96sISXJ
jJbNRLat9DCo9tu7c+XKQsHlgCu33WfI2H1cUknOasBuyEbrtFSoBAM8f46+thPU7Zx2EZIHkiXFmHPh
FeoKueMiE6DFOeau66LkVJmGy3SIKpCIWQFYHKDNeI0dF4NdxO5W7h6Ro0ew3UWA0TEc14SWDD4oRWPz
L+G9UMzlxZ41lferZKy6JmxFqduTENbT5jo3pnMTZ7OT5sxuVkFKvS5m4OcHt2jNY7HDmx0uy5oMQPwc
KecKbw+0tyS9Bc/b95eofMCXuZ976aV8lGDdeOTnxUNle82b+dWTtAcL2s7AKK6B8nuhZzTPkl6iMBtR
0Nvyjx8YVne5CRIRyFweU88y/d63oefj911nfpBG2q+gUogNZD8rCRbWCYtYXCUytz/tHDQf0ZWAqe40
Y+Y4fbVfgyQ7exfsmNB31DFUHcoFKjS6o6fU1Rel/KAVkjbcG8THKmDyv07Rtez8qRSND+vNTUJAjmxh
r8KFaksyX252Mfoy8+9mr2TeQeWl8acFGwaQTuyxSYmvOd84SUGsTP8pHtQ9I+phiHXAOfHaQ36PSWvo
q4TSr2yY1zRZtLXTMLbEfZCQz7F6DqmOxCW1JMkLvC9EfqHcad1KfhONpGWdiAeZEe8n3NoN5p8L/nn5
WZV968oSK5HC5WJsK2+w8XamQhBi1YxuIxFN2rZ53MzEzGJZx6QOKQiOEKFS3oheygBYBSFxuovzFJdZ
iaL5FDXrD9WwUrqgy4NQYKXvNcme+qkYp6z8rGMRaLfPzBwl1gjpyuE0UIwCTGPZ/qL0xqKeyrBLHCQV
Fh/ZJnVdf41A5snQgeotDAFrohOnkafbXBg4pqd5ZQ+G5hSg+BTXqIaydbYR4RwBN/RgHb9jfKDZFd1i
4T/vRU2aSdisuNMdXyuF4OH7ZgBdUYaNtfxmuJlmS4tYsom5xJfxrEEGG203gq0ME5eZCmu4JlLbEo1w
L4u74Hsr4mWkJKbMJMcwW8ByRuy/VJiWW8JKIcoB0yHlwLJ/YoqMDF0BPG5i2EF0DXu1USNC/vE="""
,
"research.ipynb":
                """NIiAgzU8gzaJ3YEIWysBh0e0xxm9rpAWDE4Pir/wzKtla/wcbs98GU5cdOxgd7Gjlcu0zNbFzE5x8Eyx
qSuh3cQU17xQSisPxvjfDD/h2z9AnFT1jD1Vhc+Nn5ngwpgCA6P5fHT4VhPgaKDp7r9zc8pAURcSd04M
2dmHtGs89it3QFrYNgYAvN4kIYVZuROhnUSiYN+y7kzWzLKLIK3a+y6R4ibr9ju5S0DCtIS87MwrHFbi
NmS0mqnlYmBqLPVijrgAJYu4YmqrOb+LxwQSUXL80UsgddUFtgKWDKGyTVFs0o92/x9OT2XTCcMOhhQg
X/6h5c99rP5W3GqkcDaaiueShSD43u3LXnijK6yugUqALcMIBLxF4Iczq3xLov9MfrdgDUaxFEOu0dDK
JpecJeSx9TxVUxzcWvn3alUycScBRV1w8VH0Wa4Lf9vc1YIOe9ITy/hLW2+QEBAHxrhYd7vq1MVVDdRI
lbXtLVMOVI9YYBNEunf3drQm6fCnKv+arnt/rYSIQDvhrlqem6qKS3JE4V8gVzXQDefTewx3/hppDOxL
+ccikaUcVkIAULF1Jwp9qxCpCsiz5vLXynD47pf3mhS2FC6Dd1g30xXUVNeTmpRE7TfS/gHzkyDrtTvC
LBvBnkImsJQjDCJl/NzLlFRh4wiY4SL/bTdxL2YZJebJ1zdw3PXQhvWvgztG0wmIRE/U+1xv95gc5w5x
7N2WT7F9KVHI6NrtrcU6c5hWo4q/QEBxb5ETSyNpgsVHvKxKblPGslki/aH6WOexu7tSzbuA9rSwVgiS
NWh9y3qZ6aMOMq3dDAr4wGBkkGQsirasCEt3YEa9rG5CDH8JYApCeaDioLeCA5k0ub2OkbfEN0IlXj/8
Y2R+plJgG1DT+YWebyvY/54Ct0lsZ2Q3mKOci9cesrdoLwakcmbMcBw/+0SFXZTXKN29xMTc9aY0BLdL
LakUDL2drQhlxQZUJ7sDKtwL1yCkcagSjXBFkptNifbT6dM64klo/mr1G8NJwWwvKBHGeEoEiDByOk+7
7dEJDe6ogFWh0iucrmOr8c1cKeEPp5Z5MAGkDLNQWo+tosuspqJdEIReAgFVMg9U+ebp8CaUUFaj24T2
fa/X8D9Noq3k2riBIMTtJYMxFz4iFrFfXV7NGJfI4F5+wlEZwOLypuLSk6g9upIJL0JmaHPkapeFBrc5
JxRPUfKO/vUl7MFIcGGOYsPRTdziC4Xql13DdoRxWYxuXgZT3d41kEsOsJYUg9d0djE8+1jLDTWQ3WGJ
Ph2j6d2HCeg2i37wsGSfEi/lxbEca3qYSNQFGe20jp+XKz5SWddK1YU+eUDI661LYiqumCQrpVp1WJT5
IZBSK+VDp1bDEIZmNDOLx7hQ1o2ZLjubIDKA0PKDTUP/HobY/QrTM/QRYXyVFQnzSnYH02SaWYa5gKrV
kxGUD6HHzZ8Cq20kX4rPNWpqna4u9pEdfwuWWPzFrV7R5lNoogqPPVu3BkZ48vdxWp1Y0wXlb4crQqzf
8qj0zZeZiEf6wPA805MCoPb7M/SUpgTV1+eWePFpbBTQk9JI9utcr1nojf/eAfNEw6T4zzpg/9h8gGSh
olU0isNw6Xn7NgOkwq9RaFbHkY/1DM6eR1tWd6qo2IGjh/M0s2C1f16rkaOLdZ2x7v5g1XbnvQTTJFUD
HrFPt9ElvzsATZvrloOCorTqbWc5BYmXb+u4MZ4vLtnU2wq/j5B+DvSswQkXsvtlGDsNPwLyi4dZuIVV
Oae0ese2fAU8lmosUY95ghYxEOGrMHg5ZPklje/afjpxwKAAgTfWqozYPdpNL+MJEqrVA9YRq5wSvjuX
UGw0ehtO8qY5FmPGcUlkBGuqmd7r6aLE4mosoZrc/UyZb+clWNYJITRLFJbQpWm3EU/Xrt5UM8uWwEdV
bFWAAkX56MyDHwJefC1nkA=="""
}

@pytest.mark.parametrize("force_flag, expected_code_source_id", [
    (False, "cli"),
    (True, None),
])
def test_cloud_push_code_source_id_behavior(force_flag: bool, expected_code_source_id: str) -> None:
    create_fake_lean_cli_directory()
    project_path = Path.cwd() / "Python Project"

    api_client = mock.Mock()
    cloud_project = create_api_project(1, "Python Project")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.files.get_all = mock.MagicMock(return_value=[
        QCFullFile(name="file.py", content="print(123)", modified=datetime.now(), isLibrary=False)
    ])

    init_container(api_client_to_use=api_client)

    command = ["cloud", "push", "--project", project_path]
    if force_flag:
        command.append("--force")

    result = CliRunner().invoke(lean, command)
    assert result.exit_code == 0

    expected_arguments = {
        "name": "Python Project",
        "description": "",
        "files": [{'name': 'main.py', 'content': '# region imports\nfrom AlgorithmImports import *\n# endregion\n\nclass PythonProject(QCAlgorithm):\n\n    def initialize(self):\n        # Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data\n        self.set_start_date(2013, 10, 7)  # Set Start Date\n        self.set_end_date(2013, 10, 11)  # Set End Date\n        self.set_cash(100000)  # Set Strategy Cash\n        self.add_equity("SPY", Resolution.MINUTE)\n\n    def on_data(self, data: Slice):\n        """on_data event is the primary entry point for your algorithm. Each new data point will be pumped in here.\n            Arguments:\n                data: Slice object keyed by symbol containing the stock data\n        """\n        if not self.portfolio.invested:\n            self.set_holdings("SPY", 1)\n            self.debug("Purchased Stock")\n'}, {'name': 'research.ipynb', 'content': '{\n    "cells": [\n        {\n            "cell_type": "markdown",\n            "metadata": {},\n            "source": [\n                "![QuantConnect Logo](https://cdn.quantconnect.com/web/i/icon.png)\\n",\n                "<hr>"\n            ]\n        },\n        {\n            "cell_type": "code",\n            "execution_count": null,\n            "metadata": {},\n            "outputs": [],\n            "source": [\n                "# QuantBook Analysis Tool \\n",\n                "# For more information see [https://www.quantconnect.com/docs/v2/our-platform/research/getting-started]\\n",\n                "qb = QuantBook()\\n",\n                "spy = qb.add_equity(\\"SPY\\")\\n",\n                "# Locally Lean installs free sample data, to download more data please visit https://www.quantconnect.com/docs/v2/lean-cli/datasets/downloading-data \\n",\n                "qb.set_start_date(2013, 10, 11)\\n",\n                "history = qb.history(qb.securities.keys(), 360, Resolution.DAILY)\\n",\n                "\\n",\n                "# Indicator Analysis\\n",\n                "bbdf = qb.indicator(BollingerBands(30, 2), spy.symbol, 360, Resolution.DAILY)\\n",\n                "bbdf.drop(\'standarddeviation\', axis=1).plot()"\n            ]\n        }\n    ],\n    "metadata": {\n        "kernelspec": {\n            "display_name": "Python 3",\n            "language": "python",\n            "name": "python3"\n        }\n    },\n    "nbformat": 4,\n    "nbformat_minor": 2\n}\n'}],
        "encryption_key": "",
    }

    if expected_code_source_id is not None:
        expected_arguments["code_source_id"] = expected_code_source_id

    api_client.projects.update.assert_called_once_with(1, **expected_arguments)


def test_cloud_push_does_not_reuse_original_directory_when_copy_name_sanitizes_to_it() -> None:
    create_fake_lean_cli_directory()

    original_path = Path.cwd() / "Python Project"
    copy_path = Path.cwd() / "Python:Project"
    original_config = container.project_config_manager.get_project_config(original_path)
    original_config.set("cloud-id", 10)
    original_config.set("local-id", 123456789)
    original_main = (original_path / "main.py").read_text(encoding="utf-8")

    # The copy keeps the local-id of the original but is a different project without a cloud-id
    copy_path.mkdir()
    for file in original_path.iterdir():
        if file.is_file():
            (copy_path / file.name).write_text(file.read_text(encoding="utf-8"), encoding="utf-8")
    (copy_path / "main.py").write_text("# COPY", encoding="utf-8")
    container.project_config_manager.get_project_config(copy_path).delete("cloud-id")

    original_cloud_project = create_api_project(10, "Python Project")
    copy_cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all = mock.MagicMock(return_value=[original_cloud_project])
    api_client.projects.create = mock.MagicMock(return_value=copy_cloud_project)
    api_client.projects.get = mock.MagicMock(side_effect=lambda project_id, *_: {10: original_cloud_project,
                                                                                 20: copy_cloud_project}[project_id])
    api_client.files.get_all = mock.MagicMock(return_value=[])

    init_container(api_client_to_use=api_client)

    # Pushed through the push manager because the CLI option rejects names with ':'
    container.push_manager.push_project(copy_path)

    # The original keeps its cloud id and its files
    assert container.project_config_manager.get_project_config(original_path).get("cloud-id") == 10
    assert (original_path / "main.py").read_text(encoding="utf-8") == original_main
    assert not (original_path / copy_path.name).exists()

    # The copy is stored in its own directory and its own files are the ones uploaded
    new_copy_path = Path.cwd() / "Python Project 2"
    assert container.project_config_manager.get_project_config(new_copy_path).get("cloud-id") == 20
    assert (new_copy_path / "main.py").read_text(encoding="utf-8") == "# COPY"

    updated_ids = [call.args[0] for call in api_client.projects.update.call_args_list]
    assert 10 not in updated_ids
    uploaded = [call.kwargs["files"] for call in api_client.projects.update.call_args_list if call.args[0] == 20]
    assert uploaded and {"name": "main.py", "content": "# COPY"} in uploaded[0]


def test_cloud_push_does_not_reuse_original_directory_when_copy_with_same_cloud_id_sanitizes_to_it() -> None:
    create_fake_lean_cli_directory()

    original_path = Path.cwd() / "Python Project"
    copy_path = Path.cwd() / "Python:Project"
    original_config = container.project_config_manager.get_project_config(original_path)
    original_config.set("cloud-id", 10)
    original_main = (original_path / "main.py").read_text(encoding="utf-8")

    # The copy keeps the cloud-id of the original
    copy_path.mkdir()
    for file in original_path.iterdir():
        if file.is_file():
            (copy_path / file.name).write_text(file.read_text(encoding="utf-8"), encoding="utf-8")
    (copy_path / "main.py").write_text("# COPY", encoding="utf-8")

    cloud_project = create_api_project(10, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all = mock.MagicMock(return_value=[cloud_project])
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.files.get_all = mock.MagicMock(return_value=[])

    init_container(api_client_to_use=api_client)

    # Pushed through the push manager because the CLI option rejects names with ':'
    container.push_manager.push_project(copy_path)

    # The original keeps its files and nothing is moved inside it
    assert container.project_config_manager.get_project_config(original_path).get("cloud-id") == 10
    assert (original_path / "main.py").read_text(encoding="utf-8") == original_main
    assert not (original_path / copy_path.name).exists()

    # The copy is stored in its own directory and its own files are the ones uploaded
    new_copy_path = Path.cwd() / "Python Project 2"
    assert not copy_path.exists()
    assert (new_copy_path / "main.py").read_text(encoding="utf-8") == "# COPY"

    uploaded = [call.kwargs["files"] for call in api_client.projects.update.call_args_list if call.args[0] == 10]
    assert uploaded and {"name": "main.py", "content": "# COPY"} in uploaded[0]


def test_cloud_push_does_not_read_config_of_other_directories_when_searching_for_a_free_name() -> None:
    create_fake_lean_cli_directory()

    original_path = Path.cwd() / "Python Project"
    copy_path = Path.cwd() / "Python:Project"
    container.project_config_manager.get_project_config(original_path).set("cloud-id", 10)

    # The copy keeps the cloud-id of the original
    copy_path.mkdir()
    for file in original_path.iterdir():
        if file.is_file():
            (copy_path / file.name).write_text(file.read_text(encoding="utf-8"), encoding="utf-8")
    (copy_path / "main.py").write_text("# COPY", encoding="utf-8")

    # An unrelated directory on the next free name, whose config the CLI can't parse
    unrelated_path = Path.cwd() / "Python Project 2"
    unrelated_path.mkdir()
    unrelated_config_bytes = b'{\n    // a comment\n    "cloud-id": 30\n}\n'
    (unrelated_path / "config.json").write_bytes(unrelated_config_bytes)

    cloud_project = create_api_project(10, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all = mock.MagicMock(return_value=[cloud_project])
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.files.get_all = mock.MagicMock(return_value=[])

    init_container(api_client_to_use=api_client)

    # Pushed through the push manager because the CLI option rejects names with ':'
    container.push_manager.push_project(copy_path)

    # The unrelated directory is left exactly as it was
    assert (unrelated_path / "config.json").read_bytes() == unrelated_config_bytes
    assert [path.name for path in unrelated_path.iterdir()] == ["config.json"]

    # The copy is stored on the next free name
    new_copy_path = Path.cwd() / "Python Project 3"
    assert not copy_path.exists()
    assert (new_copy_path / "main.py").read_text(encoding="utf-8") == "# COPY"


@pytest.mark.parametrize("command", [["cloud", "push"], ["cloud", "push", "--project", "."]])
def test_cloud_push_from_inside_nested_project_directory_without_cloud_id(command: list) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    os.chdir(project_path)

    cloud_project = create_api_project(42, "Folder/Strategy")
    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    init_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, command)

    assert result.exit_code == 0
    assert "Cannot push" not in result.output
    assert project_path.is_dir()
    assert not (project_path / "_").exists()
    assert not (project_path / "Folder").exists()
    assert container.project_config_manager.get_project_config(project_path).get("cloud-id") == 42

    api_client.projects.create.assert_called_once_with("Folder/Strategy", QCLanguage.Python, "abc")
    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == 42
    assert kwargs["name"] == "Folder/Strategy"
    assert {file["name"] for file in kwargs["files"]} == {"main.py", "research.ipynb"}


@pytest.mark.parametrize("command", [["cloud", "push"], ["cloud", "push", "--project", "."]])
@pytest.mark.parametrize("existing_cloud_name", ["Folder/Strategy", "Old Name"])
def test_cloud_push_from_inside_nested_project_directory_with_cloud_id(command: list,
                                                                       existing_cloud_name: str) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", 42)
    os.chdir(project_path)

    cloud_project = create_api_project(42, existing_cloud_name)
    api_client = mock.Mock()
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    init_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, command)

    assert result.exit_code == 0
    assert "Cannot push" not in result.output
    assert project_path.is_dir()
    assert not (project_path / "_").exists()
    assert not (project_path / "Folder").exists()

    api_client.projects.create.assert_not_called()
    api_client.projects.get.assert_called_once_with(42, "abc")
    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == 42
    assert kwargs["name"] == "Folder/Strategy"
    assert {file["name"] for file in kwargs["files"]} == {"main.py", "research.ipynb"}


@pytest.mark.parametrize("command", [["cloud", "push"], ["cloud", "push", "--project", "."]])
@pytest.mark.parametrize("local_rel,expected_cloud_name,existing_names", [
    ("Folder/Strategy", "Folder/Strategy 1", ["Folder/Strategy"]),
    ("Folder/Strategy.v2", "Folder/Strategyv2", []),
])
def test_cloud_push_from_inside_project_repeats_after_cloud_assigned_name(
        command: list, local_rel: str, expected_cloud_name: str, existing_names: list) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / local_rel
    project_path.parent.mkdir(parents=True, exist_ok=True)
    (workspace_root / "Python Project").rename(project_path)
    (project_path / "main.py").write_text("# first edit", encoding="utf-8")
    os.chdir(project_path)

    projects_by_id = {10 + i: create_api_project(10 + i, name) for i, name in enumerate(existing_names)}
    uploaded_files = {}
    next_id = 100

    def create_project(name, language, org_id):
        nonlocal next_id
        normalized = name.replace(".", "")
        assigned = normalized
        suffix = 1
        while any(p.name.casefold() == assigned.casefold() for p in projects_by_id.values()):
            assigned = f"{normalized} {suffix}"
            suffix += 1
        project = create_api_project(next_id, assigned)
        project.language = language
        projects_by_id[next_id] = project
        next_id += 1
        return project

    def update_project(project_id, **kwargs):
        project = projects_by_id[project_id]
        new_name = kwargs.get("name")
        if new_name is not None and new_name != project.name:
            if "." in new_name:
                raise RequestFailedError(mock.Mock(status_code=400), "Unsupported special character")
            if any(p.projectId != project_id and p.name.casefold() == new_name.casefold()
                   for p in projects_by_id.values()):
                raise RequestFailedError(mock.Mock(status_code=400), "Given name already exist")
            project.name = new_name
        uploaded_files[project_id] = {file["name"]: file["content"] for file in kwargs["files"]}

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(side_effect=create_project)
    api_client.projects.get = mock.MagicMock(side_effect=lambda project_id, *_: projects_by_id[project_id])
    api_client.projects.update = mock.MagicMock(side_effect=update_project)

    init_container(api_client_to_use=api_client)
    first_result = CliRunner().invoke(lean, command)
    assert first_result.exit_code == 0
    assert "Cannot push" not in first_result.output

    cloud_id = container.project_config_manager.get_project_config(project_path).get("cloud-id")
    assert projects_by_id[cloud_id].name == expected_cloud_name
    assert uploaded_files[cloud_id]["main.py"] == "# first edit"

    # Re-initialize container to simulate a brand-new CLI invocation
    (project_path / "main.py").write_text("# second edit", encoding="utf-8")
    init_container(api_client_to_use=api_client)
    second_result = CliRunner().invoke(lean, command)
    assert second_result.exit_code == 0
    assert "Cannot push" not in second_result.output

    assert projects_by_id[cloud_id].name == expected_cloud_name
    assert uploaded_files[cloud_id]["main.py"] == "# second edit"
    assert api_client.projects.create.call_count == 1
    assert project_path.is_dir()


@pytest.mark.parametrize("inner_name", ["Twin", "Nested"])
def test_cloud_push_from_inside_project_pushes_only_current_project_when_nested_projects_exist(inner_name: str) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    outer_path = workspace_root / "Twin"
    inner_path = outer_path / inner_name
    (workspace_root / "Python Project").rename(outer_path)
    (workspace_root / "CSharp Project").rename(inner_path)

    projects_by_id = {}
    uploaded_files = {}
    next_id = 100

    def create_project(name, language, org_id):
        nonlocal next_id
        project = create_api_project(next_id, name)
        project.language = language
        projects_by_id[next_id] = project
        next_id += 1
        return project

    def update_project(project_id, **kwargs):
        project = projects_by_id[project_id]
        new_name = kwargs.get("name")
        if new_name is not None and new_name != project.name:
            if any(p.projectId != project_id and p.name.casefold() == new_name.casefold()
                   for p in projects_by_id.values()):
                raise RequestFailedError(mock.Mock(status_code=400), "Given name already exist")
            project.name = new_name
        uploaded_files[project_id] = {file["name"]: file["content"] for file in kwargs["files"]}

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(side_effect=create_project)
    api_client.projects.get = mock.MagicMock(side_effect=lambda project_id, *_: projects_by_id[project_id])
    api_client.projects.update = mock.MagicMock(side_effect=update_project)

    # First push only Twin/<inner_name> from workspace root
    init_container(api_client_to_use=api_client)
    first_result = CliRunner().invoke(lean, ["cloud", "push", "--project", f"Twin/{inner_name}"])
    assert first_result.exit_code == 0
    assert "Cannot push" not in first_result.output
    inner_id = container.project_config_manager.get_project_config(inner_path).get("cloud-id")
    assert projects_by_id[inner_id].name == f"Twin/{inner_name}"
    initial_inner_files = dict(uploaded_files[inner_id])

    # Edit both and run bare `lean cloud push` from inside outer Twin: only Twin is pushed
    (outer_path / "main.py").write_text("# outer edit", encoding="utf-8")
    (inner_path / "Main.cs").write_text("// inner edit", encoding="utf-8")
    os.chdir(outer_path)
    init_container(api_client_to_use=api_client)
    second_result = CliRunner().invoke(lean, ["cloud", "push"])
    assert second_result.exit_code == 0
    assert "Cannot push" not in second_result.output

    outer_id = container.project_config_manager.get_project_config(outer_path).get("cloud-id")
    assert outer_id != inner_id
    assert projects_by_id[outer_id].name == "Twin"
    assert projects_by_id[inner_id].name == f"Twin/{inner_name}"
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [inner_id, outer_id]
    assert uploaded_files[outer_id]["main.py"] == "# outer edit"
    assert set(uploaded_files[outer_id]) == {"main.py", "research.ipynb"}
    assert uploaded_files[inner_id] == initial_inner_files

    # Pushing the nested project explicitly with --project still names it relative to cwd
    if inner_name != "Twin":
        init_container(api_client_to_use=api_client)
        nested_result = CliRunner().invoke(lean, ["cloud", "push", "--project", inner_name])
        assert nested_result.exit_code == 0
        assert "Cannot push" not in nested_result.output
        assert projects_by_id[inner_id].name == inner_name
        assert set(uploaded_files[inner_id]) == {"Main.cs", "Research.ipynb"}
        assert uploaded_files[inner_id]["Main.cs"] == "// inner edit"


@pytest.mark.parametrize("run_from_project", [False, True])
def test_cloud_push_does_not_upload_files_of_nested_projects(run_from_project: bool) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Strategy"
    (workspace_root / "Python Project").rename(project_path)
    (project_path / "helpers").mkdir()
    (workspace_root / "CSharp Project").rename(project_path / "Nested")
    (workspace_root / "Library" / "Python Library").rename(project_path / "helpers" / "Deep")

    # Subdirectories without a Lean project's config.json are part of the project
    non_project_configs = [
        (project_path / "indicators" / "config.json", b'{"period": 30}'),
        (project_path / "broken" / "config.json", b'{"period": '),
    ]
    for config_path, raw_bytes in non_project_configs:
        config_path.parent.mkdir()
        config_path.write_bytes(raw_bytes)

    for file in ["helpers/helper.py", "indicators/rsi.py", "broken/signal.py", "Nested/models/Model.cs"]:
        (project_path / file).parent.mkdir(exist_ok=True)
        (project_path / file).write_text("content", encoding="utf-8")

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(return_value=create_api_project(42, "Strategy"))
    init_container(api_client_to_use=api_client)

    if run_from_project:
        os.chdir(project_path)
    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "." if run_from_project else "Strategy"])

    assert result.exit_code == 0
    api_client.projects.update.assert_called_once()
    assert {file["name"] for file in api_client.projects.update.call_args.kwargs["files"]} == {
        "main.py", "research.ipynb", "helpers/helper.py", "indicators/rsi.py", "broken/signal.py"
    }
    for config_path, raw_bytes in non_project_configs:
        assert config_path.read_bytes() == raw_bytes


def test_cloud_push_with_encryption_key_does_not_upload_files_of_nested_projects() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    (Path.cwd() / "CSharp Project").rename(project_path / "Nested")

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value={'keys': [{'name': 'test', 'hash': key_hash}]})
    api_client.projects.create = mock.MagicMock(return_value=create_api_project(42, "Python Project"))
    init_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, ["cloud", "push", "--project", "Python Project",
                                       "--encrypt", "--key", str(encryption_file_path)])

    assert result.exit_code == 0
    api_client.projects.update.assert_called_once()
    uploaded_files = {file["name"]: file["content"] for file in api_client.projects.update.call_args.kwargs["files"]}
    assert uploaded_files == _get_expected_encrypted_files_content()


@pytest.mark.parametrize("command", [["cloud", "push"], ["cloud", "push", "--project", "."]])
def test_cloud_push_from_inside_project_supports_encryption_key(command: list) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)

    encryption_file_path = project_path / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_file_path)

    api_client = mock.Mock()
    api_client.encryption_keys.list = mock.MagicMock(return_value={'keys': [{'name': 'test', 'hash': key_hash}]})
    cloud_project = create_api_project(42, "Folder/Strategy")
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.files.get_all = mock.MagicMock(return_value=[])

    os.chdir(project_path)
    init_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, [*command, "--encrypt", "--key", "encryption.txt"])

    assert result.exit_code == 0
    assert "Cannot push" not in result.output
    assert project_path.is_dir()
    api_client.encryption_keys.list.assert_called()
    api_client.projects.create.assert_called_once_with("Folder/Strategy", QCLanguage.Python, "abc")
    expected_encrypted_files = _get_expected_encrypted_files_content()
    expected_arguments = {
        "name": "Folder/Strategy",
        "description": "",
        "files": [{'name': name, 'content': content} for name, content in expected_encrypted_files.items()],
        "encryption_key": key_hash,
        "code_source_id": "cli"
    }
    api_client.projects.update.assert_called_once_with(42, **expected_arguments)


def test_cloud_push_outside_project_rejects_encryption_key() -> None:
    create_fake_lean_cli_directory()

    encryption_file_path = Path.cwd() / "encryption.txt"
    encryption_file_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")

    push_manager = mock.Mock()
    init_container(push_manager_to_use=push_manager)

    result = CliRunner().invoke(lean, ["cloud", "push", "--encrypt", "--key", str(encryption_file_path)])

    assert result.exit_code != 0
    assert isinstance(result.exception, RuntimeError)
    assert "Encryption key can only be specified when pushing a single project" in str(result.exception)
    push_manager.push_project.assert_not_called()
    push_manager.push_projects.assert_not_called()


def test_cloud_push_from_cli_root_with_stray_config_still_pushes_workspace_projects() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    (workspace_root / "config.json").write_text('{"algorithm-language": "Python", "parameters": {}}', encoding="utf-8")

    push_manager = mock.Mock()
    init_container(push_manager_to_use=push_manager)

    result = CliRunner().invoke(lean, ["cloud", "push"])

    assert result.exit_code == 0
    push_manager.push_projects.assert_called_once()
    pushed_paths = set(push_manager.push_projects.call_args.args[0])
    assert workspace_root in pushed_paths
    assert workspace_root / "Python Project" in pushed_paths
    assert workspace_root / "CSharp Project" in pushed_paths


@pytest.mark.parametrize("run_from_subfolder", [False, True])
def test_cloud_push_outside_project_leaves_non_project_configs_unchanged(run_from_subfolder: bool) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    if run_from_subfolder:
        run_dir = workspace_root / "Portfolio"
        run_dir.mkdir()
        project_path = run_dir / "Momentum"
        (workspace_root / "Python Project").rename(project_path)
        expected_pushed_names = {"Momentum"}
    else:
        run_dir = workspace_root
        project_path = workspace_root / "Python Project"
        expected_pushed_names = {
            "Python Project",
            "CSharp Project",
            "Library/Python Library",
            "Library/CSharp Library",
        }

    non_project_configs = [
        (project_path / "indicators" / "config.json", b'{"period": 30}'),
        (project_path / "notes" / "config.json", b'{\n    // tuning\n    "period": 10\n}\n'),
    ]
    if run_from_subfolder:
        non_project_configs.append((run_dir / "config.json", b'{"period": 30}'))

    for config_path, raw_bytes in non_project_configs:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_bytes(raw_bytes)

    os.chdir(run_dir)

    next_id = 100

    def create_project(name: str, language: QCLanguage, organization_id: str):
        nonlocal next_id
        project = create_api_project(next_id, name)
        project.language = language
        next_id += 1
        return project

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(side_effect=create_project)
    api_client.projects.update = mock.Mock()

    init_container(api_client_to_use=api_client)

    result = CliRunner().invoke(lean, ["cloud", "push"])

    assert result.exit_code == 0
    assert "Cannot push" not in result.output
    created_names = {call.args[0] for call in api_client.projects.create.call_args_list}
    assert created_names == expected_pushed_names
    for config_path, raw_bytes in non_project_configs:
        assert config_path.is_file()
        assert config_path.read_bytes() == raw_bytes


