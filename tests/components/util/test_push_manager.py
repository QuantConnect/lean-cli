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
from typing import List, Optional
from unittest import mock
import pytest
import platform
from lean.components.cloud.push_manager import PushManager
from lean.container import container
from lean.models.api import QCFullFile, QCLanguage, QCProject
from lean.models.errors import RequestFailedError
from tests.test_helpers import create_fake_lean_cli_directory, create_api_project, create_lean_environments
from tests.test_helpers import create_fake_lean_cli_project
from lean.components import forbidden_characters
from lean.components.util.encryption_helper import get_encrypted_file_content_for_local_project, get_project_key_hash
from lean.models.encryption import ActionType

def _create_organization_manager() -> mock.Mock:
    organization_manager = mock.Mock()
    organization_manager.try_get_working_organization_id = mock.MagicMock(return_value="abc")
    return organization_manager


def _create_push_manager(api_client: mock.Mock, project_manager: mock.Mock,
                         organization_manager: mock.Mock() = None) -> PushManager:
    logger = mock.Mock()
    if organization_manager is None:
        organization_manager = _create_organization_manager()

    return PushManager(logger, api_client, project_manager, container.project_config_manager, container.library_manager,
                       organization_manager, container.lean_config_manager)


def _get_base_cloud_projects() -> List[QCProject]:
    return [create_api_project(i, f"Project: number {i}") for i in range(1, 6)]


def test_push_project_uses_gets_organization_id_from_organization_manager() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[])
    project_manager.get_source_files = mock.MagicMock(return_value=[])

    project_id = 1000
    cloud_projects = [create_api_project(project_id, project_path.name)]
    api_client = mock.Mock()

    def create_project(proj_name, *args):
        return next(iter(p for p in cloud_projects if p.name == proj_name))

    def get_project(proj_id, *args):
        return next(iter(p for p in cloud_projects if p.projectId == proj_id))

    api_client.projects.create = mock.MagicMock(side_effect=create_project)
    api_client.projects.get = mock.MagicMock(side_effect=get_project)
    api_client.files.get_all = mock.MagicMock(return_value=[])

    organization_manager = _create_organization_manager()

    push_manager = _create_push_manager(api_client, project_manager, organization_manager)
    push_manager.push_project(project_path)

    organization_manager.try_get_working_organization_id.assert_called_once()


def test_push_projects_pushes_libraries_referenced_by_the_projects() -> None:
    create_fake_lean_cli_directory()

    lean_config_manager = container.lean_config_manager
    lean_cli_root_dir = lean_config_manager.get_cli_root_directory()

    def get_local_project_path(project_name, *args, **kwargs):
        return lean_cli_root_dir / project_name

    project_path = lean_cli_root_dir / "Python Project"
    python_library_relative_path = "Library/Python Library"
    csharp_library_relative_path = "Library/CSharp Library"
    python_library_path = lean_cli_root_dir / python_library_relative_path
    csharp_library_path = lean_cli_root_dir / csharp_library_relative_path

    library_manager = container.library_manager
    library_manager.add_lean_library_reference_to_project(project_path, python_library_path)
    library_manager.add_lean_library_reference_to_project(python_library_path, csharp_library_path)

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[csharp_library_path, python_library_path])
    project_manager.get_source_files = mock.MagicMock(return_value=[])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)

    project_id = 1000
    python_library_id = 1001
    csharp_library_id = 1002
    cloud_projects = [
        create_api_project(csharp_library_id, csharp_library_relative_path),
        create_api_project(python_library_id, python_library_relative_path),
        create_api_project(project_id, project_path.name),
    ]
    api_client = mock.Mock()

    def create_project(proj_name, *args):
        return next(iter(p for p in cloud_projects if p.name == proj_name))

    def get_project(proj_id, *args):
        return next(iter(p for p in cloud_projects if p.projectId == proj_id))

    api_client.projects.create = mock.MagicMock(side_effect=create_project)
    api_client.projects.get = mock.MagicMock(side_effect=get_project)
    api_client.projects.update = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])

    push_manager = _create_push_manager(api_client, project_manager)
    push_manager.push_project(project_path)

    project_manager.get_project_libraries.assert_called_once_with(project_path)
    project_manager.get_source_files.assert_has_calls([mock.call(csharp_library_path),
                                                       mock.call(python_library_path),
                                                       mock.call(project_path)],
                                                      any_order=True)

    api_client.projects.create.assert_has_calls([
        mock.call(csharp_library_path.relative_to(lean_cli_root_dir).as_posix(), QCLanguage.CSharp, "abc"),
        mock.call(python_library_path.relative_to(lean_cli_root_dir).as_posix(), QCLanguage.Python, "abc"),
        mock.call(project_path.relative_to(lean_cli_root_dir).as_posix(), QCLanguage.Python, "abc")
    ], any_order=True)

    expected_update_call_arguments = [
        {'project_id': csharp_library_id, 'libraries': []},
        {'project_id': python_library_id, 'libraries': [csharp_library_id]},
        {'project_id': project_id, 'libraries': [python_library_id]}
    ]
    update_call_args_list = api_client.projects.update.call_args_list
    assert len(update_call_args_list) == len(expected_update_call_arguments)

    for i, (args, kwargs) in enumerate(update_call_args_list):
        assert args[0] == expected_update_call_arguments[i]["project_id"]
        if expected_update_call_arguments[i]["libraries"] == []:
            # Without libraries locally or in the cloud, the update sends none
            assert "libraries" not in kwargs
        else:
            assert kwargs["libraries"] == expected_update_call_arguments[i]["libraries"]


@pytest.mark.parametrize("local_libraries,removes", [([], True), (None, True), ("missing", False)])
def test_push_projects_removes_libraries_in_the_cloud_only_when_the_config_says_so(local_libraries, removes) -> None:
    create_fake_lean_cli_directory()

    lean_config_manager = container.lean_config_manager
    lean_cli_root_dir = lean_config_manager.get_cli_root_directory()

    def get_local_project_path(project_name, *args, **kwargs):
        return lean_cli_root_dir / project_name

    project_path = lean_cli_root_dir / "Python Project"
    python_library_relative_path = "Library/Python Library"
    python_library_path = lean_cli_root_dir / python_library_relative_path

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[])
    project_manager.get_source_files = mock.MagicMock(return_value=[])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)
    
    project_id = 1000
    python_library_id = 1001
    cloud_project = create_api_project(project_id, project_path.name)
    cloud_library = create_api_project(python_library_id, python_library_relative_path)
    cloud_project.libraries = [cloud_library.projectId]

    project_config_manager = container.project_config_manager
    project_config = project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", project_id)
    # `lean library remove` stores [], while a pull that couldn't pull the libraries leaves the key out
    if local_libraries != "missing":
        project_config.set("libraries", local_libraries)
    library_config = project_config_manager.get_project_config(python_library_path)
    library_config.set("cloud-id", python_library_id)

    api_client = mock.Mock()
    api_client.projects.get = mock.MagicMock(side_effect=[cloud_project, cloud_library])
    api_client.projects.update = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    push_manager = _create_push_manager(api_client, project_manager)
    push_manager.push_project(project_path)

    project_manager.get_project_libraries.assert_called_once_with(project_path)
    project_manager.get_source_files.assert_called_once_with(project_path)

    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == project_id
    if removes:
        assert kwargs["libraries"] == []
    else:
        assert "libraries" not in kwargs


def test_push_projects_adds_and_removes_libraries_simultaneously() -> None:
    create_fake_lean_cli_directory()

    lean_config_manager = container.lean_config_manager
    lean_cli_root_dir = lean_config_manager.get_cli_root_directory()

    def get_local_project_path(project_name, *args, **kwargs):
        return lean_cli_root_dir / project_name

    project_path = lean_cli_root_dir / "Python Project"
    python_library_relative_path = "Library/Python Library"
    csharp_library_relative_path = "Library/CSharp Library"
    python_library_path = lean_cli_root_dir / python_library_relative_path
    csharp_library_path = lean_cli_root_dir / csharp_library_relative_path

    library_manager = container.library_manager
    library_manager.add_lean_library_reference_to_project(project_path, python_library_path)

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[python_library_path])
    project_manager.get_source_files = mock.MagicMock(return_value=[])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)

    project_id = 1000
    python_library_id = 1001
    csharp_library_id = 1002
    cloud_project = create_api_project(project_id, project_path.name)
    python_library_cloud_project = create_api_project(python_library_id, python_library_relative_path)
    csharp_library_cloud_project = create_api_project(csharp_library_id, csharp_library_relative_path)
    cloud_project.libraries = [csharp_library_id]

    project_config_manager = container.project_config_manager
    project_config = project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", project_id)
    csharp_library_config = project_config_manager.get_project_config(csharp_library_path)
    csharp_library_config.set("cloud-id", csharp_library_id)

    api_client = mock.Mock()

    def projects_get_side_effect(proj_id: int, organization_id: int) -> QCProject:
        return [p for p in [cloud_project, python_library_cloud_project, csharp_library_cloud_project]
                if proj_id == p.projectId][0]

    api_client.projects.get = mock.MagicMock(side_effect=projects_get_side_effect)
    api_client.projects.create = mock.MagicMock(return_value=python_library_cloud_project)
    api_client.projects.update = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    push_manager = _create_push_manager(api_client, project_manager)
    push_manager.push_project(project_path)

    project_manager.get_project_libraries.assert_called_once_with(project_path)
    project_manager.get_source_files.assert_has_calls([mock.call(python_library_path), mock.call(project_path)],
                                                      any_order=True)

    api_client.projects.create.assert_called_once_with(python_library_path.relative_to(lean_cli_root_dir).as_posix(),
                                                       QCLanguage.Python,
                                                       "abc")

    expected_update_call_arguments = [
        {'project_id': python_library_id, 'libraries': []},
        {'project_id': project_id, 'libraries': [python_library_id]}
    ]
    update_call_args_list = api_client.projects.update.call_args_list
    assert len(update_call_args_list) == len(expected_update_call_arguments)

    for i, (args, kwargs) in enumerate(update_call_args_list):
        assert args[0] == expected_update_call_arguments[i]["project_id"]
        if expected_update_call_arguments[i]["libraries"] == []:
            # Without libraries locally or in the cloud, the update sends none
            assert "libraries" not in kwargs
        else:
            assert kwargs["libraries"] == expected_update_call_arguments[i]["libraries"]


def test_push_projects_pushes_lean_engine_version() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    def get_local_project_path(project_name, *args, **kwargs):
        return Path.cwd() / project_name

    project_id = 1000
    cloud_project = create_api_project(project_id, project_path.name)

    project_config_manager = container.project_config_manager
    project_config = project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", project_id)
    project_config.set("description", cloud_project.description)
    project_config.set("lean-engine", 456)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[])
    project_manager.get_source_files = mock.MagicMock(return_value=[])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)

    push_manager = _create_push_manager(api_client, project_manager)
    push_manager.push_projects([project_path])

    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == project_id
    assert "lean_engine" in kwargs and kwargs["lean_engine"] == 456


def test_push_projects_pushes_lean_engine_version_to_default() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    def get_local_project_path(project_name, *args, **kwargs):
        return Path.cwd() / project_name

    project_id = 1000
    cloud_project = create_api_project(project_id, project_path.name)
    cloud_project.leanPinnedToMaster = False

    project_config_manager = container.project_config_manager
    project_config = project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", project_id)
    project_config.set("description", cloud_project.description)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[])
    project_manager.get_source_files = mock.MagicMock(return_value=[])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)

    push_manager = _create_push_manager(api_client, project_manager)
    push_manager.push_projects([project_path])

    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == project_id
    assert "lean_engine" in kwargs and kwargs["lean_engine"] == -1


def test_push_projects_pushes_lean_environment() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    def get_local_project_path(project_name, *args, **kwargs):
        return Path.cwd() / project_name

    project_id = 1000
    cloud_project = create_api_project(project_id, project_path.name)

    project_config_manager = container.project_config_manager
    project_config = project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", project_id)
    project_config.set("description", cloud_project.description)
    project_config.set("lean-engine", cloud_project.leanVersionId)
    project_config.set("python-venv", 2)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[])
    project_manager.get_source_files = mock.MagicMock(return_value=[])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)

    push_manager = _create_push_manager(api_client, project_manager)
    push_manager.push_projects([project_path])

    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == project_id
    assert "python_venv" in kwargs and kwargs["python_venv"] == 2


def test_push_projects_does_not_push_lean_environment_when_unset() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"

    def get_local_project_path(project_name, *args, **kwargs):
        return Path.cwd() / project_name

    project_id = 1000
    cloud_project = create_api_project(project_id, project_path.name)
    cloud_project.leanEnvironment = 2

    project_config_manager = container.project_config_manager
    project_config = project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", project_id)
    project_config.set("description", cloud_project.description)
    project_config.set("lean-engine", cloud_project.leanVersionId)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[])
    project_manager.get_source_files = mock.MagicMock(return_value=[])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)

    push_manager = _create_push_manager(api_client, project_manager)
    push_manager.push_projects([project_path])

    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == project_id
    assert "python_venv" not in kwargs


@pytest.mark.parametrize("test_platform, unsupported_character", [
    *[("linux", char) for char in forbidden_characters],
    ("macos", ":")
])
def test_push_projects_detects_unsupported_paths(test_platform: str, unsupported_character: str) -> None:
    
    if test_platform == "linux" and platform.system() != "Linux":
        pytest.skip("This test requires Linux")

    if test_platform == "macos" and platform.system() != "Darwin":
        pytest.skip("This test requires MacOS")

    expected_correct_project_name = "Python Project"
    project_name  = expected_correct_project_name + unsupported_character
    project_path = Path.cwd() / project_name
    create_fake_lean_cli_project(project_name, "python")

    api_client = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_projects([project_path])

    api_client.projects.create.assert_called_once()


@pytest.mark.parametrize("test_platform, unsupported_character", [
    *[("linux", char) for char in forbidden_characters],
    ("macos", ":")
])
def test_push_projects_renames_project_if_required(test_platform: str, unsupported_character: str) -> None:
    
    if test_platform == "linux" and platform.system() != "Linux":
        pytest.skip("This test requires Linux")

    if test_platform == "macos" and platform.system() != "Darwin":
        pytest.skip("This test requires MacOS")

    expected_correct_project_name = "Python Project"
    project_name  = expected_correct_project_name + unsupported_character
    project_path = Path.cwd() / project_name
    create_fake_lean_cli_project(project_name, "python")

    assert (project_path).exists()

    api_client = mock.Mock()
    cloud_project = create_api_project(100, expected_correct_project_name)
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_projects([project_path])
    assert not (Path.cwd() / project_path).exists()
    assert (Path.cwd() / expected_correct_project_name).exists()

@pytest.mark.parametrize("test_platform, unsupported_character", [
    *[("linux", char) for char in forbidden_characters],
    ("macos", ":")
])
def test_push_projects_updates_name_in_cloud_if_required(test_platform: str, unsupported_character: str) -> None:
    
    if test_platform == "linux" and platform.system() != "Linux":
        pytest.skip("This test requires Linux")

    if test_platform == "macos" and platform.system() != "Darwin":
        pytest.skip("This test requires MacOS")

    expected_correct_project_name = "Python Project"
    project_name  = expected_correct_project_name + unsupported_character
    project_path = Path.cwd() / project_name
    create_fake_lean_cli_project(project_name, "python")

    project_id = 1000
    cloud_project = create_api_project(project_id, project_name)

    project_config_manager = container.project_config_manager
    project_config = project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", project_id)
    project_config.set("description", cloud_project.description)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_projects([project_path])

    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert kwargs['name'] == expected_correct_project_name

def _create_too_large_project_push_manager(api_client: mock.Mock) -> PushManager:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    (project_path / "new_file.py").write_text("# new file", encoding="utf-8")
    container.project_config_manager.get_project_config(project_path).set("cloud-id", 1000)

    def get_local_project_path(project_name, *args, **kwargs):
        return Path.cwd() / project_name

    project_manager = mock.Mock()
    project_manager.get_project_libraries = mock.MagicMock(return_value=[])
    project_manager.get_source_files = mock.MagicMock(return_value=[project_path / "main.py",
                                                                    project_path / "research.ipynb",
                                                                    project_path / "new_file.py"])
    project_manager.get_local_project_path = mock.MagicMock(side_effect=get_local_project_path)

    api_client.projects.get = mock.MagicMock(return_value=create_api_project(1000, project_path.name))
    return _create_push_manager(api_client, project_manager)


def _create_cloud_file(name: str, content: str, is_library: bool = False) -> QCFullFile:
    return QCFullFile(name=name, content=content, modified=datetime.now(), isLibrary=is_library)


@pytest.mark.parametrize("force, expected_code_source_id", [(False, "cli"), (True, None)])
def test_push_projects_pushes_files_one_by_one_when_the_project_is_too_large(force: bool,
                                                                            expected_code_source_id: Optional[str]) -> None:
    api_client = mock.Mock()
    api_client.projects.update = mock.MagicMock(side_effect=[RequestFailedError(mock.Mock(status_code=413)), None])
    push_manager = _create_too_large_project_push_manager(api_client)

    project_path = Path.cwd() / "Python Project"
    main_content = (project_path / "main.py").read_text(encoding="utf-8")
    research_content = (project_path / "research.ipynb").read_text(encoding="utf-8")
    api_client.files.get_all = mock.MagicMock(return_value=[
        _create_cloud_file("main.py", main_content),
        # A trailing character can matter too, a non-breaking space is a syntax error in Python
        _create_cloud_file("research.ipynb", research_content + "\u00a0"),
        _create_cloud_file("removed.py", "# removed locally"),
        _create_cloud_file("Library/library.py", "# library file", is_library=True)
    ])

    push_manager.push_projects([project_path], force=force)

    assert api_client.projects.update.call_count == 2
    first_call_kwargs = api_client.projects.update.call_args_list[0].kwargs
    second_call_args, second_call_kwargs = api_client.projects.update.call_args_list[1]
    assert "files" in first_call_kwargs
    assert first_call_kwargs.get("code_source_id") == expected_code_source_id
    assert second_call_args[0] == 1000
    assert second_call_kwargs == {key: value for key, value in first_call_kwargs.items() if key != "files"}

    api_client.files.create.assert_called_once_with(1000, "new_file.py", "# new file",
                                                    code_source_id=expected_code_source_id)
    api_client.files.update.assert_called_once_with(1000, "research.ipynb", research_content,
                                                    code_source_id=expected_code_source_id)
    api_client.files.delete.assert_called_once_with(1000, "removed.py", code_source_id=expected_code_source_id)

    # Deletes go first and the metadata last, so a collaboration lock stops the push before anything is written
    write_calls = [name for name, _, _ in api_client.mock_calls
                   if name in ["projects.update", "files.delete", "files.create", "files.update"]]
    assert write_calls == ["projects.update", "files.delete", "files.update", "files.create", "projects.update"]


def test_push_projects_one_by_one_ignores_library_files_named_like_project_files() -> None:
    api_client = mock.Mock()
    api_client.projects.update = mock.MagicMock(side_effect=[RequestFailedError(mock.Mock(status_code=413)), None])
    push_manager = _create_too_large_project_push_manager(api_client)

    project_path = Path.cwd() / "Python Project"
    main_content = (project_path / "main.py").read_text(encoding="utf-8")
    research_content = (project_path / "research.ipynb").read_text(encoding="utf-8")
    # The API lists the files of the project's libraries after its own, under their own names
    api_client.files.get_all = mock.MagicMock(return_value=[
        _create_cloud_file("main.py", "# old main"),
        _create_cloud_file("research.ipynb", research_content),
        _create_cloud_file("new_file.py", "# new file"),
        _create_cloud_file("renamed.py", "# renamed locally"),
        _create_cloud_file("main.py", main_content, is_library=True),
        _create_cloud_file("renamed.py", "# library file", is_library=True)
    ])

    assert push_manager.push_projects([project_path])

    api_client.files.update.assert_called_once_with(1000, "main.py", main_content, code_source_id="cli")
    api_client.files.delete.assert_called_once_with(1000, "renamed.py", code_source_id="cli")
    api_client.files.create.assert_not_called()


def test_push_projects_leaves_the_project_unchanged_when_the_first_file_push_fails() -> None:
    api_client = mock.Mock()
    api_client.projects.update = mock.MagicMock(side_effect=[RequestFailedError(mock.Mock(status_code=413)), None])
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.files.create = mock.MagicMock(side_effect=RequestFailedError(mock.Mock(), "You do not have write permission"))
    push_manager = _create_too_large_project_push_manager(api_client)

    push_manager.push_projects([Path.cwd() / "Python Project"])

    api_client.files.create.assert_called_once()
    api_client.projects.update.assert_called_once()
    push_manager._logger.warn.assert_called_once_with("Cannot push 'Python Project': creating 'main.py' failed, "
                                                      "nothing was pushed: You do not have write permission")
    push_manager._logger.info.assert_any_call("Please pull any required changes and push with --force")


def test_push_projects_returns_false_when_a_file_push_fails_after_other_files_were_pushed() -> None:
    api_client = mock.Mock()
    api_client.projects.update = mock.MagicMock(side_effect=[RequestFailedError(mock.Mock(status_code=413)), None])
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.files.create = mock.MagicMock(side_effect=[None, RequestFailedError(mock.Mock(), "Internal error")])
    push_manager = _create_too_large_project_push_manager(api_client)

    assert not push_manager.push_projects([Path.cwd() / "Python Project"])

    assert api_client.files.create.call_count == 2
    api_client.projects.update.assert_called_once()
    warning = push_manager._logger.warn.call_args.args[0]
    assert "Only part of 'Python Project' was pushed: creating 'research.ipynb' failed" in warning
    assert "Internal error" in warning


def test_push_projects_returns_false_when_only_the_project_details_fail_after_the_files_were_pushed() -> None:
    api_client = mock.Mock()
    api_client.projects.update = mock.MagicMock(side_effect=[RequestFailedError(mock.Mock(status_code=413)),
                                                             RequestFailedError(mock.Mock(), "Name already taken")])
    api_client.files.get_all = mock.MagicMock(return_value=[])
    push_manager = _create_too_large_project_push_manager(api_client)

    assert not push_manager.push_projects([Path.cwd() / "Python Project"])

    assert api_client.files.create.call_count == 3
    warning = push_manager._logger.warn.call_args.args[0]
    assert "All files of 'Python Project' were pushed, but updating the project details failed" in warning
    assert "Name already taken" in warning


def test_push_projects_does_not_push_files_one_by_one_on_other_errors() -> None:
    api_client = mock.Mock()
    api_client.projects.update = mock.MagicMock(side_effect=RequestFailedError(mock.Mock(status_code=400)))
    push_manager = _create_too_large_project_push_manager(api_client)

    push_manager.push_projects([Path.cwd() / "Python Project"])

    api_client.projects.update.assert_called_once()
    api_client.files.get_all.assert_not_called()
    api_client.files.create.assert_not_called()


def test_push_projects_updates_name_locally_if_updated_by_cloud() -> None:
    
    project_name = "Python Project"
    project_path = Path.cwd() / project_name
    create_fake_lean_cli_project(project_name, "python")

    project_id = 1000
    project_name_renamed_by_cloud = "Python Project Renamed By Cloud"
    cloud_project = create_api_project(project_id, project_name_renamed_by_cloud)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_projects([project_path])

    assert not (Path.cwd() / project_path).exists()
    assert (Path.cwd() / project_name_renamed_by_cloud).exists()

def test_push_projects_returns_true_when_every_project_is_pushed() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    cloud_project = create_api_project(1, project_path.name)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", cloud_project.projectId)

    api_client = mock.Mock()
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)

    push_manager = _create_push_manager(api_client, container.project_manager)

    assert push_manager.push_projects([project_path])
    api_client.projects.update.assert_called_once()


def test_push_projects_returns_false_when_a_project_with_cloud_id_cannot_be_pushed() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    cloud_project = create_api_project(1, project_path.name)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", cloud_project.projectId)

    api_client = mock.Mock()
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.MagicMock(side_effect=RuntimeError("You don't have write permission"))

    push_manager = _create_push_manager(api_client, container.project_manager)

    assert not push_manager.push_projects([project_path])


def _create_project_with_library_in_encrypted_cloud_project(library_path: Optional[Path] = None) -> (mock.Mock, Path, Path, Path):
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    if library_path is None:
        library_path = Path.cwd() / "Library/Python Library"
    else:
        container.project_manager.create_new_project(library_path, QCLanguage.Python)
    container.library_manager.add_lean_library_reference_to_project(project_path, library_path)

    encryption_key_path = Path.cwd() / "encryption.txt"
    encryption_key_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_key_path)

    library_id = 31
    project_id = 32
    container.project_config_manager.get_project_config(library_path).set("cloud-id", library_id)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", project_id)
    cloud_projects = [create_api_project(library_id, library_path.relative_to(Path.cwd()).as_posix(), encrypted=True,
                                         encryptionKey={"name": "test", "id": key_hash}),
                      create_api_project(project_id, project_path.name, encrypted=True,
                                         encryptionKey={"name": "test", "id": key_hash})]

    def update(proj_id, **kwargs):
        # an update that sends a key sets it on a new copy of the cloud project, as a later projects/read returns it
        if "encryption_key" in kwargs:
            index = next(i for i, p in enumerate(cloud_projects) if p.projectId == proj_id)
            key = kwargs["encryption_key"]
            cloud_projects[index] = create_api_project(proj_id, cloud_projects[index].name, encrypted=key != "",
                                                       encryptionKey={"name": "test", "id": key} if key != "" else None)

    api_client = mock.Mock()
    api_client.projects.get = mock.MagicMock(side_effect=lambda proj_id, *args: next(p for p in cloud_projects
                                                                                     if p.projectId == proj_id))
    api_client.projects.update = mock.MagicMock(side_effect=update)
    api_client.encryption_keys.list = mock.MagicMock(return_value={"keys": [{"name": "test", "hash": key_hash}]})

    return api_client, project_path, library_path, encryption_key_path


def _encrypt_project_locally(project_path: Path, encryption_key_path: Path) -> List[str]:
    source_files = container.project_manager.get_source_files(project_path)
    encrypted_contents = get_encrypted_file_content_for_local_project(project_path, source_files, encryption_key_path,
                                                                      container.project_config_manager, "abc")
    for source_file, encrypted_content in zip(source_files, encrypted_contents):
        source_file.write_text(encrypted_content, encoding="utf-8")
    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("encrypted", True)
    project_config.set("encryption-key-path", str(encryption_key_path))
    return encrypted_contents


@pytest.mark.parametrize("encryption_action,other_key", [(None, False),
                                                          (ActionType.ENCRYPT, True),
                                                          (ActionType.DECRYPT, False)])
def test_push_project_pushes_nothing_when_a_library_would_lose_its_cloud_encryption(encryption_action: Optional[ActionType],
                                                                                     other_key: bool) -> None:
    api_client, project_path, library_path, encryption_key_path = _create_project_with_library_in_encrypted_cloud_project()
    if other_key:
        encryption_key_path = Path.cwd() / "other-encryption.txt"
        encryption_key_path.write_text("aNotherKeyEmJ4KfR8vPzW2xYq7TbN3sLcUd6HgA9VrXk5mQwE1yZoBiCtFnDp")

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="would lose their cloud encryption") as error:
        push_manager.push_project(project_path, encryption_action,
                                  encryption_key_path if encryption_action is not None else None)

    assert "'Library/Python Library'" in str(error.value)
    api_client.projects.update.assert_not_called()


def test_push_project_creates_nothing_when_a_nested_library_would_lose_its_cloud_encryption() -> None:
    api_client, project_path, library_path, _ = _create_project_with_library_in_encrypted_cloud_project()
    new_library_path = Path.cwd() / "Library/New Library"
    container.project_manager.create_new_project(new_library_path, QCLanguage.Python)
    container.library_manager.remove_lean_library_reference_from_project(project_path, library_path)
    container.library_manager.add_lean_library_reference_to_project(project_path, new_library_path)
    container.library_manager.add_lean_library_reference_to_project(new_library_path, library_path)

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="'Library/Python Library'"):
        push_manager.push_project(project_path)

    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_not_called()
    assert container.project_config_manager.get_project_config(new_library_path).get("cloud-id") is None


@pytest.mark.skipif(platform.system() == "Windows", reason="Windows does not allow creating the unsupported path")
def test_push_project_does_not_rename_library_that_would_lose_its_cloud_encryption() -> None:
    library_path = Path.cwd() / "Library/Trailing Lib."
    api_client, project_path, _, _ = _create_project_with_library_in_encrypted_cloud_project(library_path)

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="'Library/Trailing Lib.'"):
        push_manager.push_project(project_path)

    assert library_path.exists()
    project_libraries = container.project_config_manager.get_project_config(project_path).get("libraries")
    assert project_libraries == [{"name": "Trailing Lib.", "path": "Library/Trailing Lib."}]
    api_client.projects.update.assert_not_called()


def test_push_project_pushes_library_encrypted_locally_with_its_cloud_key() -> None:
    api_client, project_path, library_path, encryption_key_path = _create_project_with_library_in_encrypted_cloud_project()
    encrypted_contents = _encrypt_project_locally(library_path, encryption_key_path)

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_project(project_path, ActionType.ENCRYPT, encryption_key_path)

    update_calls = api_client.projects.update.call_args_list
    assert [args[0] for args, _ in update_calls] == [31, 32]
    assert "encryption_key" not in update_calls[0].kwargs
    assert {file["content"] for file in update_calls[0].kwargs["files"]} == set(encrypted_contents)
    assert "encryption_key" not in update_calls[1].kwargs
    assert update_calls[1].kwargs["libraries"] == [31]
    push_manager._logger.warn.assert_not_called()


def test_push_project_pushes_library_encrypted_in_the_cloud_with_the_key_the_project_is_encrypted_with() -> None:
    api_client, project_path, library_path, encryption_key_path = _create_project_with_library_in_encrypted_cloud_project()
    source_files = container.project_manager.get_source_files(library_path)
    encrypted_contents = get_encrypted_file_content_for_local_project(library_path, source_files, encryption_key_path,
                                                                      container.project_config_manager, "abc")

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_project(project_path, ActionType.ENCRYPT, encryption_key_path)

    update_calls = api_client.projects.update.call_args_list
    assert [args[0] for args, _ in update_calls] == [31, 32]
    assert "encryption_key" not in update_calls[0].kwargs
    assert {file["content"] for file in update_calls[0].kwargs["files"]} == set(encrypted_contents)
    assert "encryption_key" not in update_calls[1].kwargs
    assert not container.project_config_manager.get_project_config(library_path).get("encrypted", False)
    push_manager._logger.warn.assert_not_called()


@pytest.mark.parametrize("library_encrypted_locally", [False, True])
def test_push_project_creates_nothing_when_an_unencrypted_library_uses_a_library_pushed_encrypted(
        library_encrypted_locally: bool) -> None:
    api_client, project_path, library_path, encryption_key_path = _create_project_with_library_in_encrypted_cloud_project()
    if library_encrypted_locally:
        _encrypt_project_locally(library_path, encryption_key_path)
    new_library_path = Path.cwd() / "Library/New Library"
    container.project_manager.create_new_project(new_library_path, QCLanguage.Python)
    container.library_manager.remove_lean_library_reference_from_project(project_path, library_path)
    container.library_manager.add_lean_library_reference_to_project(project_path, new_library_path)
    container.library_manager.add_lean_library_reference_to_project(new_library_path, library_path)

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="pushed without encryption") as error:
        push_manager.push_project(project_path, ActionType.ENCRYPT, encryption_key_path)

    assert "'Library/New Library'" in str(error.value)
    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_not_called()
    assert container.project_config_manager.get_project_config(new_library_path).get("cloud-id") is None


@pytest.mark.parametrize("encryption_action", [None, ActionType.DECRYPT])
def test_push_project_pushes_nothing_when_unencrypted_project_uses_locally_encrypted_library(
        encryption_action: Optional[ActionType]) -> None:
    api_client, project_path, library_path, encryption_key_path = _create_project_with_library_in_encrypted_cloud_project()
    _encrypt_project_locally(library_path, encryption_key_path)
    if encryption_action == ActionType.DECRYPT:
        _encrypt_project_locally(project_path, encryption_key_path)

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="pushed without encryption") as error:
        push_manager.push_project(project_path, encryption_action,
                                  encryption_key_path if encryption_action is not None else None)

    assert "'Python Project'" in str(error.value)
    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_not_called()


def test_push_projects_decrypts_encrypted_cloud_library_pushed_on_its_own() -> None:
    api_client, _, library_path, _ = _create_project_with_library_in_encrypted_cloud_project()

    push_manager = _create_push_manager(api_client, container.project_manager)

    assert push_manager.push_projects([library_path])
    api_client.projects.update.assert_called_once()
    assert api_client.projects.update.call_args.kwargs["encryption_key"] == ""


def test_push_projects_sends_key_again_after_another_copy_of_the_project_removed_it() -> None:
    api_client, project_path, _, encryption_key_path = _create_project_with_library_in_encrypted_cloud_project()
    copy_path = Path.cwd() / "Python Project Copy"
    copy_path.mkdir()
    for file in project_path.iterdir():
        (copy_path / file.name).write_bytes(file.read_bytes())
    _encrypt_project_locally(copy_path, encryption_key_path)

    push_manager = _create_push_manager(api_client, container.project_manager)

    assert push_manager.push_projects([project_path, copy_path])
    update_calls = api_client.projects.update.call_args_list
    assert [args[0] for args, _ in update_calls] == [32, 32]
    assert update_calls[0].kwargs["encryption_key"] == ""
    assert update_calls[1].kwargs["encryption_key"] == get_project_key_hash(encryption_key_path)


@pytest.mark.parametrize("config_content", [
    '{"libraries": null}',
    '{"libraries": ["numpy", "pandas"]}',
    '{"libraries": {"react": "18.0"}}',
    '{"libraries": [{"package": "foo"}]}',
    '[1, 2, 3]',
])
def test_push_projects_still_pushes_valid_projects_when_another_config_has_invalid_libraries(config_content: str) -> None:
    create_fake_lean_cli_directory()

    bad_dir = Path.cwd() / "Other App"
    bad_dir.mkdir()
    (bad_dir / "config.json").write_text(config_content, encoding="utf-8")

    project_path = Path.cwd() / "Python Project"
    cloud_project = create_api_project(1, project_path.name)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", cloud_project.projectId)

    api_client = mock.Mock()
    api_client.projects.get = mock.MagicMock(return_value=cloud_project)

    push_manager = _create_push_manager(api_client, container.project_manager)

    assert not push_manager.push_projects([bad_dir, project_path])
    api_client.projects.update.assert_called_once()
    assert api_client.projects.update.call_args.args[0] == cloud_project.projectId


@pytest.mark.parametrize("key_problem", ["missing", "wrong", "unregistered"])
def test_push_projects_creates_nothing_when_the_key_of_a_new_project_is_unusable(key_problem: str) -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    encryption_key_path = Path.cwd() / "encryption.txt"
    encryption_key_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    _encrypt_project_locally(project_path, encryption_key_path)
    key_hash = get_project_key_hash(encryption_key_path)
    if key_problem == "missing":
        encryption_key_path.unlink()
    elif key_problem == "wrong":
        encryption_key_path.write_text("aNotherKeyEmJ4KfR8vPzW2xYq7TbN3sLcUd6HgA9VrXk5mQwE1yZoBiCtFnDp")

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(return_value=create_api_project(1000, project_path.name))
    registered_keys = [] if key_problem == "unregistered" else [{"name": "test", "hash": key_hash}]
    api_client.encryption_keys.list = mock.MagicMock(return_value={"keys": registered_keys})

    push_manager = _create_push_manager(api_client, container.project_manager)

    assert not push_manager.push_projects([project_path])
    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_not_called()
    project_config = container.project_config_manager.get_project_config(project_path)
    assert not project_config.has("cloud-id")
    assert not project_config.has("organization-id")


def test_push_project_pushes_encrypted_project_with_unencrypted_library() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    library_path = Path.cwd() / "Library/Python Library"
    container.library_manager.add_lean_library_reference_to_project(project_path, library_path)

    encryption_key_path = Path.cwd() / "encryption.txt"
    encryption_key_path.write_text("KtSwJtq5a4uuQmxbPqcCP3d8yMRz5TZxDBAKy7kGwPcvcvsNBdCprGYwSBN8ntJa5JNNYHTB2GrBpAbkA38kCdnceegffZH7")
    key_hash = get_project_key_hash(encryption_key_path)

    library_id = 31
    project_id = 32
    container.project_config_manager.get_project_config(library_path).set("cloud-id", library_id)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", project_id)
    cloud_projects = {
        library_id: create_api_project(library_id, "Library/Python Library"),
        project_id: create_api_project(project_id, project_path.name),
    }

    api_client = mock.Mock()
    api_client.projects.get = mock.MagicMock(side_effect=lambda proj_id, *args: cloud_projects[proj_id])
    api_client.encryption_keys.list = mock.MagicMock(return_value={"keys": [{"name": "test", "hash": key_hash}]})

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_project(project_path, ActionType.ENCRYPT, encryption_key_path)

    update_calls = api_client.projects.update.call_args_list
    assert [args[0] for args, _ in update_calls] == [library_id, project_id]
    assert update_calls[0].kwargs["encryption_key"] == ""
    assert update_calls[1].kwargs["encryption_key"] == key_hash
    push_manager._logger.warn.assert_not_called()


@pytest.mark.parametrize("library_encrypted_locally", [False, True])
def test_push_project_stops_before_writing_when_library_cloud_project_cannot_be_read(
        library_encrypted_locally: bool) -> None:
    api_client, project_path, library_path, encryption_key_path = _create_project_with_library_in_encrypted_cloud_project()
    if library_encrypted_locally:
        _encrypt_project_locally(library_path, encryption_key_path)
    new_library_path = Path.cwd() / "Library/New Library"
    container.project_manager.create_new_project(new_library_path, QCLanguage.Python)
    container.library_manager.remove_lean_library_reference_from_project(project_path, library_path)
    container.library_manager.add_lean_library_reference_to_project(project_path, new_library_path)
    container.library_manager.add_lean_library_reference_to_project(new_library_path, library_path)

    api_client.projects.get = mock.MagicMock(
        side_effect=RequestFailedError(mock.Mock(status_code=503), "Project not found PID: 31"))

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="Cannot read cloud project for 'Library/Python Library'") as error:
        push_manager.push_project(project_path)

    assert "Project not found PID: 31" in str(error.value)
    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_not_called()
    assert container.project_config_manager.get_project_config(new_library_path).get("cloud-id") is None


def test_push_project_does_not_decrypt_library_after_transient_read_error() -> None:
    api_client, project_path, library_path, _ = _create_project_with_library_in_encrypted_cloud_project()
    encrypted_cloud_library = api_client.projects.get(31)
    api_client.projects.get = mock.MagicMock(side_effect=[
        RequestFailedError(mock.Mock(status_code=503), "Service unavailable"),
        encrypted_cloud_library,
    ])

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="Cannot read cloud project for 'Library/Python Library'"):
        push_manager.push_project(project_path)

    assert api_client.projects.get.call_count == 1
    api_client.projects.update.assert_not_called()


@pytest.mark.skipif(platform.system() == "Windows", reason="Windows does not allow creating the unsupported path")
def test_push_project_does_not_rename_library_when_cloud_project_cannot_be_read() -> None:
    library_path = Path.cwd() / "Library/Trailing Lib."
    api_client, project_path, _, _ = _create_project_with_library_in_encrypted_cloud_project(library_path)
    api_client.projects.get = mock.MagicMock(
        side_effect=RequestFailedError(mock.Mock(status_code=503), "Service unavailable"))

    push_manager = _create_push_manager(api_client, container.project_manager)
    with pytest.raises(RuntimeError, match="Cannot read cloud project for 'Library/Trailing Lib.'"):
        push_manager.push_project(project_path)

    assert library_path.exists()
    project_libraries = container.project_config_manager.get_project_config(project_path).get("libraries")
    assert project_libraries == [{"name": "Trailing Lib.", "path": "Library/Trailing Lib."}]
    api_client.projects.update.assert_not_called()


@pytest.mark.skipif(platform.system() == "Windows", reason="Windows does not allow creating the unsupported path")
def test_push_project_updates_reference_to_library_renamed_by_the_push() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    library_path = Path.cwd() / "Library/Unsafe:Lib"
    renamed_library_path = Path.cwd() / "Library/Unsafe Lib"
    container.project_manager.create_new_project(library_path, QCLanguage.Python)
    container.library_manager.add_lean_library_reference_to_project(project_path, library_path)

    library_id = 21
    project_id = 22
    cloud_projects = [create_api_project(library_id, "Library/Unsafe Lib"),
                      create_api_project(project_id, project_path.name)]

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(side_effect=lambda name, *args: next(p for p in cloud_projects
                                                                                     if p.name == name))
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_project(project_path)

    assert not library_path.exists()
    assert renamed_library_path.exists()

    project_libraries = container.project_config_manager.get_project_config(project_path).get("libraries")
    assert project_libraries == [{"name": "Unsafe Lib", "path": "Library/Unsafe Lib"}]

    update_calls = api_client.projects.update.call_args_list
    assert [args[0] for args, _ in update_calls] == [library_id, project_id]
    assert update_calls[1].kwargs["libraries"] == [library_id]


@pytest.mark.skipif(platform.system() == "Windows", reason="Windows does not allow creating the unsupported path")
@pytest.mark.parametrize("use_backslashes", [False, True])
def test_push_project_adds_csproj_reference_to_csharp_library_renamed_by_the_push(use_backslashes: bool) -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "CSharp Project"
    project_csproj_file = project_path / "CSharp Project.csproj"
    library_path = Path.cwd() / "Library/Unsafe:Lib"
    renamed_library_path = Path.cwd() / "Library/Unsafe Lib"
    container.project_manager.create_new_project(library_path, QCLanguage.CSharp)
    container.library_manager.add_lean_library_to_csharp_project(project_path, library_path, True)

    old_reference = "../Library/Unsafe:Lib/Unsafe:Lib.csproj"
    csproj_content = project_csproj_file.read_text(encoding="utf-8")
    assert f'Include="{old_reference}"' in csproj_content
    if use_backslashes:
        # MSBuild accepts backslashes as path separators on every platform
        old_reference = old_reference.replace("/", "\\")
        project_csproj_file.write_text(csproj_content.replace("../Library/Unsafe:Lib/Unsafe:Lib.csproj", old_reference),
                                       encoding="utf-8")

    library_id = 21
    project_id = 22
    cloud_projects = [create_api_project(library_id, "Library/Unsafe Lib"),
                      create_api_project(project_id, project_path.name)]

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(side_effect=lambda name, *args: next(p for p in cloud_projects
                                                                                     if p.name == name))
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    push_manager.push_project(project_path)

    assert (renamed_library_path / "Unsafe Lib.csproj").exists()

    project_libraries = container.project_config_manager.get_project_config(project_path).get("libraries")
    assert project_libraries == [{"name": "Unsafe Lib", "path": "Library/Unsafe Lib"}]

    csproj_tree = container.xml_manager.parse(project_csproj_file.read_text(encoding="utf-8"))
    assert [reference.get("Include") for reference in csproj_tree.findall(".//ProjectReference")] == \
           [old_reference, "../Library/Unsafe Lib/Unsafe Lib.csproj"]

    # Adding the library again finds it already referenced, in the config and in the .csproj file alike
    container.library_manager.add_lean_library_to_csharp_project(project_path, renamed_library_path, True)
    csproj_tree = container.xml_manager.parse(project_csproj_file.read_text(encoding="utf-8"))
    assert [reference.get("Include") for reference in csproj_tree.findall(".//ProjectReference")] == \
           [old_reference, "../Library/Unsafe Lib/Unsafe Lib.csproj"]

    update_calls = api_client.projects.update.call_args_list
    assert [args[0] for args, _ in update_calls] == [library_id, project_id]
    assert update_calls[1].kwargs["libraries"] == [library_id]


def test_push_projects_from_inside_project_keeps_cloud_assigned_name_without_moving_directory() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    os.chdir(project_path)

    cloud_project = create_api_project(100, "Folder/Strategy 2")
    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    assert push_manager.push_projects([project_path])

    assert project_path.is_dir()
    assert not (workspace_root / "Folder" / "Strategy 2").exists()
    assert not (project_path / "Folder").exists()
    assert push_manager.pushed_project_paths[project_path] == project_path
    api_client.projects.create.assert_called_once_with("Folder/Strategy", QCLanguage.Python, "abc")
    api_client.projects.get.assert_not_called()
    api_client.projects.update.assert_called_once()
    assert api_client.projects.update.call_args.kwargs["name"] == "Folder/Strategy 2"


def test_push_projects_rejects_pushing_cli_root_directory_as_project() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    (workspace_root / "config.json").write_text('{"algorithm-language": "Python", "parameters": {}}', encoding="utf-8")

    api_client = mock.Mock()
    push_manager = _create_push_manager(api_client, container.project_manager)

    assert not push_manager.push_projects([workspace_root])
    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_not_called()
    push_manager._logger.warn.assert_called_once()
    assert "Lean CLI root directory" in push_manager._logger.warn.call_args.args[0]


def test_push_projects_from_workspace_subfolder_still_names_projects_relative_to_cwd() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    subfolder = workspace_root / "Folder"
    project_path = subfolder / "Strategy"
    subfolder.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    os.chdir(subfolder)

    cloud_project = create_api_project(100, "Strategy")
    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    assert push_manager.push_projects([project_path])

    api_client.projects.create.assert_called_once_with("Strategy", QCLanguage.Python, "abc")
    assert api_client.projects.update.call_args.kwargs["name"] == "Strategy"


@pytest.mark.skipif(platform.system() == "Windows", reason="Windows does not allow creating the unsupported path")
def test_push_projects_from_inside_project_with_unsupported_name_does_not_move_directory() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy:"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    os.chdir(project_path)

    cloud_project = create_api_project(100, "Folder/Strategy")
    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(return_value=cloud_project)
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    assert push_manager.push_projects([project_path])

    assert project_path.is_dir()
    assert not (workspace_root / "Folder" / "Strategy").exists()
    api_client.projects.create.assert_called_once_with("Folder/Strategy:", QCLanguage.Python, "abc")
    api_client.projects.update.assert_called_once()
    assert api_client.projects.update.call_args.kwargs["name"] == "Folder/Strategy"


def test_push_projects_from_inside_project_with_nested_project_pushes_both() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    nested_project_path = project_path / "Nested"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    (workspace_root / "CSharp Project").rename(nested_project_path)
    (project_path / "utils").mkdir()
    (project_path / "utils" / "helper.py").write_text("# parent helper", encoding="utf-8")
    (project_path / "main.py").write_text("# parent main", encoding="utf-8")
    (nested_project_path / "Main.cs").write_text("// child main", encoding="utf-8")
    os.chdir(project_path)

    cloud_projects = {
        "Folder/Strategy": create_api_project(100, "Folder/Strategy"),
        "Nested": create_api_project(101, "Nested")
    }
    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(side_effect=lambda name, *args: cloud_projects[name])
    api_client.projects.update = mock.Mock()

    push_manager = _create_push_manager(api_client, container.project_manager)
    assert push_manager.push_projects([project_path, nested_project_path])

    assert project_path.is_dir()
    assert nested_project_path.is_dir()
    assert [call.args[0] for call in api_client.projects.create.call_args_list] == ["Folder/Strategy", "Nested"]
    assert [call.kwargs["name"] for call in api_client.projects.update.call_args_list] == ["Folder/Strategy", "Nested"]

    files_by_id = {
        call.args[0]: {file["name"]: file["content"] for file in call.kwargs["files"]}
        for call in api_client.projects.update.call_args_list
    }
    assert files_by_id[100]["main.py"] == "# parent main"
    assert files_by_id[100]["utils/helper.py"] == "# parent helper"
    assert set(files_by_id[101]) == {"Main.cs", "Research.ipynb"}
    assert files_by_id[101]["Main.cs"] == "// child main"


def _create_stateful_cloud_api(initial_projects: Optional[List[QCProject]] = None) -> tuple:
    projects_by_id = {project.projectId: project for project in (initial_projects or [])}
    uploaded_files = {}
    next_id = max(projects_by_id, default=99) + 1

    def create_project(name: str, language: QCLanguage, organization_id: Optional[str]) -> QCProject:
        nonlocal next_id
        normalized = name.replace(".", "").replace(":", "")
        assigned_name = normalized
        suffix = 1
        existing_names = {p.name.casefold() for p in projects_by_id.values()}
        while assigned_name.casefold() in existing_names:
            assigned_name = f"{normalized} {suffix}"
            suffix += 1
        project = create_api_project(next_id, assigned_name)
        project.language = language
        projects_by_id[next_id] = project
        next_id += 1
        return project

    def get_project(project_id: int, organization_id: Optional[str]) -> QCProject:
        return projects_by_id[project_id]

    def update_project(project_id: int, **kwargs) -> None:
        project = projects_by_id[project_id]
        new_name = kwargs.get("name")
        if new_name is not None and new_name != project.name:
            if "." in new_name or ":" in new_name:
                raise RequestFailedError(mock.Mock(status_code=400),
                                         f"Project name contains unsupported special character")
            if any(p.projectId != project_id and p.name.casefold() == new_name.casefold()
                   for p in projects_by_id.values()):
                raise RequestFailedError(mock.Mock(status_code=400),
                                         f"Given name already exist in your organization. Received: '{new_name}'")
            project.name = new_name
        if "files" in kwargs:
            uploaded_files[project_id] = {file["name"]: file["content"] for file in kwargs["files"]}

    api_client = mock.Mock()
    api_client.projects.create = mock.MagicMock(side_effect=create_project)
    api_client.projects.get = mock.MagicMock(side_effect=get_project)
    api_client.projects.update = mock.MagicMock(side_effect=update_project)
    return api_client, projects_by_id, uploaded_files


@pytest.mark.parametrize("local_rel,expected_cloud_name,renamed_rel,occupied_names", [
    ("Folder/Strategy", "Folder/Strategy 1", "Folder/StrategyRenamed", ["Folder/Strategy"]),
    ("Folder/Strategy.v2", "Folder/Strategyv2", "Folder/StrategyV3", []),
])
def test_push_projects_from_inside_project_retains_assigned_name_across_invocations_and_honors_local_rename(
        local_rel: str, expected_cloud_name: str, renamed_rel: str, occupied_names: List[str]) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / local_rel
    project_path.parent.mkdir(parents=True, exist_ok=True)
    (workspace_root / "Python Project").rename(project_path)
    (project_path / "main.py").write_text("# v1", encoding="utf-8")
    os.chdir(project_path)

    initial_projects = [create_api_project(10 + idx, name) for idx, name in enumerate(occupied_names)]
    api_client, projects_by_id, uploaded_files = _create_stateful_cloud_api(initial_projects)

    # First invocation creates the project and accepts the cloud-assigned name
    first_push_manager = _create_push_manager(api_client, container.project_manager)
    assert first_push_manager.push_projects([project_path])

    cloud_id = container.project_config_manager.get_project_config(project_path).get("cloud-id")
    assert projects_by_id[cloud_id].name == expected_cloud_name
    assert uploaded_files[cloud_id]["main.py"] == "# v1"
    assert project_path.is_dir()

    # Second separate invocation from the unchanged directory sends the edit to the same ID
    (project_path / "main.py").write_text("# v2", encoding="utf-8")
    second_push_manager = _create_push_manager(api_client, container.project_manager)
    assert second_push_manager.push_projects([project_path])

    assert projects_by_id[cloud_id].name == expected_cloud_name
    assert uploaded_files[cloud_id]["main.py"] == "# v2"
    assert api_client.projects.create.call_count == 1
    assert project_path.is_dir()

    # A real local rename renames the cloud project and clears the saved assigned-name record
    renamed_path = workspace_root / renamed_rel
    os.chdir(workspace_root)
    project_path.rename(renamed_path)
    (renamed_path / "main.py").write_text("# v3", encoding="utf-8")
    os.chdir(renamed_path)

    third_push_manager = _create_push_manager(api_client, container.project_manager)
    assert third_push_manager.push_projects([renamed_path])

    assert projects_by_id[cloud_id].name == renamed_rel
    assert uploaded_files[cloud_id]["main.py"] == "# v3"
    assert not container.project_config_manager.get_project_config(renamed_path).has("cloud-assigned-name")


def test_push_projects_retains_assigned_name_after_failed_first_update_and_handles_cloud_ui_rename() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir(parents=True)
    (workspace_root / "Python Project").rename(project_path)
    os.chdir(project_path)

    api_client, projects_by_id, uploaded_files = _create_stateful_cloud_api([create_api_project(10, "Folder/Strategy")])
    real_update = api_client.projects.update.side_effect
    update_attempts = 0

    def fail_first_update(project_id: int, **kwargs) -> None:
        nonlocal update_attempts
        update_attempts += 1
        if update_attempts == 1:
            raise RuntimeError("Transient failure")
        real_update(project_id, **kwargs)

    api_client.projects.update.side_effect = fail_first_update

    # First push creates project ("Folder/Strategy 1") but fails on update
    assert not _create_push_manager(api_client, container.project_manager).push_projects([project_path])
    cloud_id = container.project_config_manager.get_project_config(project_path).get("cloud-id")
    assert projects_by_id[cloud_id].name == "Folder/Strategy 1"

    # Retry succeeds using the persisted assigned name
    (project_path / "main.py").write_text("# retry", encoding="utf-8")
    assert _create_push_manager(api_client, container.project_manager).push_projects([project_path])
    assert uploaded_files[cloud_id]["main.py"] == "# retry"

    # Renaming in the cloud UI keeps the new cloud name and refreshes the persisted record
    projects_by_id[cloud_id].name = "Folder/Custom Name"
    (project_path / "main.py").write_text("# after web rename", encoding="utf-8")
    assert _create_push_manager(api_client, container.project_manager).push_projects([project_path])
    assert projects_by_id[cloud_id].name == "Folder/Custom Name"
    assert uploaded_files[cloud_id]["main.py"] == "# after web rename"
    assert container.project_config_manager.get_project_config(project_path).get("cloud-assigned-name")["cloud-name"] == \
           "Folder/Custom Name"

    # Pushing from workspace root keeps the assigned name
    os.chdir(workspace_root)
    (project_path / "main.py").write_text("# from workspace root", encoding="utf-8")
    assert _create_push_manager(api_client, container.project_manager).push_projects([project_path])
    assert projects_by_id[cloud_id].name == "Folder/Custom Name"
    assert uploaded_files[cloud_id]["main.py"] == "# from workspace root"

    # Renaming in cloud to match local clears the record
    projects_by_id.pop(10)
    projects_by_id[cloud_id].name = "Folder/Strategy"
    assert _create_push_manager(api_client, container.project_manager).push_projects([project_path])
    assert not container.project_config_manager.get_project_config(project_path).has("cloud-assigned-name")


def test_push_projects_ignores_stale_assigned_name_when_cloud_id_changes_or_is_removed() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir(parents=True)
    (workspace_root / "Python Project").rename(project_path)
    config = container.project_config_manager.get_project_config(project_path)
    config.set("cloud-id", 200)
    config.set("cloud-assigned-name", {
        "cloud-id": 100,
        "local-name": "Folder/Strategy",
        "cloud-name": "Folder/Strategy 1"
    })
    os.chdir(project_path)

    api_client, projects_by_id, _ = _create_stateful_cloud_api([create_api_project(200, "Other Name")])
    assert _create_push_manager(api_client, container.project_manager).push_projects([project_path])
    assert projects_by_id[200].name == "Folder/Strategy"
    assert not container.project_config_manager.get_project_config(project_path).has("cloud-assigned-name")

    # Removing cloud-id creates a fresh project and clears any stale assigned-name record when the name matches
    config = container.project_config_manager.get_project_config(project_path)
    config.delete("cloud-id")
    config.set("cloud-assigned-name", {
        "cloud-id": 200,
        "local-name": "Folder/Strategy",
        "cloud-name": "Folder/Strategy 1"
    })
    projects_by_id.pop(200)
    assert _create_push_manager(api_client, container.project_manager).push_projects([project_path])
    new_id = container.project_config_manager.get_project_config(project_path).get("cloud-id")
    assert projects_by_id[new_id].name == "Folder/Strategy"
    assert not container.project_config_manager.get_project_config(project_path).has("cloud-assigned-name")


def test_push_projects_preserves_input_order_for_sibling_renames() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    portfolio = workspace_root / "Portfolio"
    portfolio.mkdir()
    archive_path = portfolio / "MomentumArchive"
    momentum_path = portfolio / "Momentum"
    container.project_manager.create_new_project(archive_path, QCLanguage.Python)
    container.project_manager.create_new_project(momentum_path, QCLanguage.Python)
    container.project_config_manager.get_project_config(archive_path).set("cloud-id", 10)
    container.project_config_manager.get_project_config(momentum_path).set("cloud-id", 11)
    (archive_path / "main.py").write_text("# archive edit", encoding="utf-8")
    (momentum_path / "main.py").write_text("# momentum edit", encoding="utf-8")
    os.chdir(portfolio)

    api_client, projects_by_id, uploaded_files = _create_stateful_cloud_api([
        create_api_project(10, "Momentum"),
        create_api_project(11, "MomentumNext"),
    ])

    assert _create_push_manager(api_client, container.project_manager).push_projects([archive_path, momentum_path])

    assert projects_by_id[10].name == "MomentumArchive"
    assert projects_by_id[11].name == "Momentum"
    assert uploaded_files[10]["main.py"] == "# archive edit"
    assert uploaded_files[11]["main.py"] == "# momentum edit"


