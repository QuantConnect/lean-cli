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
from typing import List, Any, Tuple
from unittest import mock
import os
import platform
import pytest

from pyfakefs.fake_filesystem import FakeFilesystem

from lean.components.cloud.pull_manager import PullManager
from lean.components.config.storage import Storage
from lean.components.util.project_manager import ProjectManager
from lean.container import container
from lean.models.api import QCProject, QCLanguage, QCProjectLibrary, QCFullFile
from tests.test_helpers import create_fake_lean_cli_directory, create_api_project, create_lean_environments
from tests.test_helpers import create_fake_lean_cli_project
from lean.components import forbidden_characters

def _create_pull_manager(api_client: mock.Mock,
                         project_config_manager: mock.Mock,
                         library_manager: mock.Mock = mock.Mock()) -> PullManager:
    logger = mock.Mock()
    platform_manager = mock.Mock()
    project_manager = container.project_manager
    organization_manager = container.organization_manager
    return PullManager(logger, api_client, project_manager,
                       project_config_manager, library_manager, platform_manager, organization_manager)


def _make_cloud_projects_and_libraries(project_count: int,
                                       library_count: int) -> Tuple[List[QCProject], List[QCProject]]:
    cloud_projects = [create_api_project(i, f"Project {i}") for i in range(1, project_count + 1)]
    libraries = [create_api_project(i, f"Library/Library {i - project_count}")
                 for i in range(project_count + 1, project_count + library_count + 1)]

    return cloud_projects, libraries


def _add_libraries_to_cloud_project(project: QCProject, libraries: List[QCProject], withAccess: bool = True) -> None:
    libraries = [QCProjectLibrary(projectId=library.projectId,
                                  libraryName=library.name,
                                  ownerName="Owner",
                                  access=withAccess)
                 for library in libraries]
    project.libraries.extend(libraries)


def _add_local_library_to_local_project(project_path: Path, library_path: Path) -> None:
    library_manager = container.library_manager
    library_manager.add_lean_library_to_project(project_path, library_path, False)


def _assert_pull_manager_adds_property_to_project_config(prop: str,
                                                         expected_value: Any,
                                                         cloud_projects: List[QCProject]) -> None:
    api_client = mock.Mock()
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.files.get_all = mock.MagicMock(return_value=[])

    def config_get_side_effect(key: str, default: Any = None):
        if key == "encryption-key-path":
            return None
        return []

    project_config = mock.Mock()
    project_config.get = mock.MagicMock(side_effect=config_get_side_effect)
    project_config.set = mock.Mock()

    project_config_manager = mock.Mock()
    project_config_manager.get_project_config = mock.MagicMock(return_value=project_config)

    pull_manager = _create_pull_manager(api_client, project_config_manager)
    pull_manager.pull_projects(cloud_projects, cloud_projects)

    project_config.set.assert_any_call(prop, expected_value)


def test_pull_manager_adds_lean_engine_version_to_config() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    project_id = 1000
    cloud_project = create_api_project(project_id, project_path.name)
    cloud_project.leanPinnedToMaster = False

    _assert_pull_manager_adds_property_to_project_config("lean-engine", cloud_project.leanVersionId, [cloud_project])


def test_pull_manager_adds_python_venv_to_config() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    project_id = 1000
    cloud_project = create_api_project(project_id, project_path.name)
    environments = create_lean_environments()
    environment = next(env for env in environments if env.path is not None)
    cloud_project.leanEnvironment = environment.id

    _assert_pull_manager_adds_property_to_project_config("python-venv", environment.id, [cloud_project])


def _assert_pull_manager_removes_property_from_project_config(prop: str, cloud_projects: List[QCProject]) -> None:
    api_client = mock.Mock()
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())
    api_client.files.get_all = mock.MagicMock(return_value=[])

    def config_get_side_effect(key: str, default: Any = None):
        if key == "encryption-key-path":
            return None
        return []

    project_config = mock.Mock()
    project_config.get = mock.MagicMock(side_effect=config_get_side_effect)
    project_config.set = mock.Mock()
    project_config.delete = mock.Mock()

    project_config_manager = mock.Mock()
    project_config_manager.get_project_config = mock.MagicMock(return_value=project_config)

    pull_manager = _create_pull_manager(api_client, project_config_manager)
    pull_manager.pull_projects(cloud_projects, cloud_projects)

    assert mock.call(prop) in project_config.delete.call_args_list
    assert prop not in [call.args[0] for call in project_config.set.call_args_list]


def test_pull_manager_removes_lean_engine_from_config_when_lean_pinned_to_master() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Python Project"
    config = Storage(str(project_path / "config.json"))
    config.set("lean-engine", 456)

    project_id = 1000
    cloud_project = create_api_project(project_id, project_path.name)
    cloud_project.leanPinnedToMaster = True

    _assert_pull_manager_removes_property_from_project_config("lean-engine", [cloud_project])


def test_pulls_libraries_referenced_by_the_project() -> None:
    create_fake_lean_cli_directory()

    cloud_projects, libraries = _make_cloud_projects_and_libraries(3, 5)
    cloud_projects.extend(libraries)

    test_project = cloud_projects[0]
    test_project_libraries = libraries[:2]
    _add_libraries_to_cloud_project(test_project, test_project_libraries)

    test_library = test_project_libraries[0]
    test_library_library = libraries[2]
    _add_libraries_to_cloud_project(test_library, [test_library_library])

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    library_manager = mock.Mock()
    library_manager.add_lean_library_to_project = mock.Mock()
    library_manager.remove_lean_library_from_project = mock.Mock()

    pull_manager = _create_pull_manager(api_client, container.project_config_manager, library_manager)
    pull_manager.pull_projects([test_project], cloud_projects)

    api_client.files.get_all.assert_has_calls(
        [mock.call(test_project.projectId)] + [mock.call(library.projectId) for library in test_project.libraries] +
        [mock.call(library.projectId) for library in test_library.libraries],
        any_order=True)

    library_manager.add_lean_library_to_project.assert_has_calls(
        [mock.call(Path.cwd() / test_project.name, Path.cwd() / library.name, True)
         for library in test_project_libraries] +
        [mock.call(Path.cwd() / test_library.name, Path.cwd() / test_library_library.name, True)],
        any_order=True)
    library_manager.remove_lean_library_from_project.assert_not_called()


def test_pull_removes_library_references() -> None:
    create_fake_lean_cli_directory()

    cloud_projects, libraries = _make_cloud_projects_and_libraries(3, 5)
    cloud_projects.extend(libraries)

    test_project = create_api_project(1000, "Python Project")
    cloud_projects.append(test_project)

    # Add library reference to local project to test its removal
    project_path = Path.cwd() / "Python Project"
    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", test_project.projectId)
    library_path = Path.cwd() / "Library" / "Python Library"
    _add_local_library_to_local_project(project_path, library_path)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    library_manager = mock.Mock()
    library_manager.add_lean_library_to_project = mock.Mock()
    library_manager.remove_lean_library_from_project = mock.Mock()

    pull_manager = _create_pull_manager(api_client, container.project_config_manager, library_manager)
    pull_manager.pull_projects([test_project], cloud_projects)

    api_client.files.get_all.assert_called_once_with(test_project.projectId)

    library_manager.add_lean_library_to_project.assert_not_called()
    library_manager.remove_lean_library_from_project.assert_called_once_with(project_path, library_path, True)


def test_pull_keeps_reference_to_library_the_cloud_project_uses_that_could_not_be_pulled() -> None:
    create_fake_lean_cli_directory()

    test_project = create_api_project(1000, "Python Project")
    library = create_api_project(1001, "Library/Python Library")
    _add_libraries_to_cloud_project(test_project, [library])

    project_path = Path.cwd() / "Python Project"
    container.project_config_manager.get_project_config(project_path).set("cloud-id", test_project.projectId)
    library_path = Path.cwd() / "Library" / "Python Library"
    container.project_config_manager.get_project_config(library_path).set("cloud-id", library.projectId)
    _add_local_library_to_local_project(project_path, library_path)

    def get_all(project_id: int):
        if project_id == library.projectId:
            raise RuntimeError("Cannot write the library's files")
        return []

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(side_effect=get_all)
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    library_manager = mock.Mock()
    pull_manager = _create_pull_manager(api_client, container.project_config_manager, library_manager)
    pull_manager.pull_projects([test_project], [test_project, library])

    # Removing the reference would make the next push remove the library from the cloud project
    library_manager.remove_lean_library_from_project.assert_not_called()


def test_pull_adds_and_removes_library_references_simultaneously() -> None:
    create_fake_lean_cli_directory()

    cloud_projects, libraries = _make_cloud_projects_and_libraries(3, 5)
    cloud_projects.extend(libraries)

    test_project = create_api_project(1000, "Python Project")
    cloud_projects.append(test_project)

    # Add cloud libraries to cloud project to test additions
    test_project_libraries = libraries[:2]
    _add_libraries_to_cloud_project(test_project, test_project_libraries)

    # Add library reference to local project to test removal
    project_path = Path.cwd() / "Python Project"
    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", test_project.projectId)
    library_path = Path.cwd() / "Library" / "Python Library"
    _add_local_library_to_local_project(project_path, library_path)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    library_manager = mock.Mock()
    library_manager.add_lean_library_to_project = mock.Mock()
    library_manager.remove_lean_library_from_project = mock.Mock()

    pull_manager = _create_pull_manager(api_client, container.project_config_manager, library_manager)
    pull_manager.pull_projects([test_project], cloud_projects)

    api_client.files.get_all.assert_has_calls(
        [mock.call(test_project.projectId)] + [mock.call(library.projectId) for library in test_project.libraries],
        any_order=True)

    library_manager.add_lean_library_to_project.assert_has_calls(
        [mock.call(Path.cwd() / test_project.name, Path.cwd() / library.name, True)
         for library in test_project_libraries],
        any_order=True)
    library_manager.remove_lean_library_from_project.assert_called_once_with(project_path, library_path, True)


def test_pull_projects_restores_csharp_projects_and_its_libraries() -> None:
    create_fake_lean_cli_directory()

    cloud_projects, libraries = _make_cloud_projects_and_libraries(3, 5)
    cloud_projects.extend(libraries)

    test_project = cloud_projects[0]
    test_project.language = QCLanguage.CSharp
    test_project_libraries = libraries[:3]
    test_csharp_library1 = test_project_libraries[0]
    test_csharp_library1.language = QCLanguage.CSharp
    _add_libraries_to_cloud_project(test_project, test_project_libraries)

    test_csharp_library2 = libraries[3]
    test_csharp_library2.language = QCLanguage.CSharp
    _add_libraries_to_cloud_project(test_csharp_library1, [test_csharp_library2])

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    library_manager = mock.Mock()
    library_manager.add_lean_library_to_project = mock.Mock()
    library_manager.remove_lean_library_from_project = mock.Mock()

    with mock.patch.object(ProjectManager, 'try_restore_csharp_project') as mock_try_restore_csharp_project:
        pull_manager = _create_pull_manager(api_client, container.project_config_manager, library_manager)
        pull_manager.pull_projects([test_project], cloud_projects)

    api_client.files.get_all.assert_has_calls(
        [mock.call(test_project.projectId)] + [mock.call(library.projectId) for library in test_project.libraries] +
        [mock.call(library.projectId) for library in test_csharp_library1.libraries],
        any_order=True)

    library_manager.add_lean_library_to_project.assert_has_calls(
        [mock.call(Path.cwd() / test_project.name, Path.cwd() / library.name, True)
         for library in test_project_libraries] +
        [mock.call(Path.cwd() / test_csharp_library1.name, Path.cwd() / test_csharp_library2.name, True)],
        any_order=True)
    library_manager.remove_lean_library_from_project.assert_not_called()

    test_csharp_library1_path = Path.cwd() / test_csharp_library1.name
    test_csharp_library1_csproj_file_path = (test_csharp_library1_path / f"{test_csharp_library1_path.name}.csproj")

    test_csharp_library2_path = Path.cwd() / test_csharp_library2.name
    test_csharp_library2_csproj_file_path = (test_csharp_library2_path / f"{test_csharp_library2_path.name}.csproj")

    test_project_path = Path.cwd() / test_project.name
    test_project_csproj_file_path = (test_project_path / f"{test_project_path.name}.csproj")

    assert mock_try_restore_csharp_project.call_count == 3
    mock_try_restore_csharp_project.assert_has_calls([
        mock.call(test_csharp_library1_csproj_file_path),
        mock.call(test_csharp_library2_csproj_file_path),
        mock.call(test_project_csproj_file_path)
    ])


def test_pull_projects_updates_lean_config() -> None:
    create_fake_lean_cli_directory()

    cloud_projects = [create_api_project(1, "Project 1")]

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = cloud_projects
    api_client.files.get_all = mock.MagicMock(return_value=[])

    def config_get_side_effect(key: str, default: Any = None):
        if key == "encryption-key-path":
            return None
        return []

    project_config = mock.Mock()
    project_config.get = mock.MagicMock(side_effect=config_get_side_effect)

    project_config_manager = mock.Mock()
    project_config_manager.get_project_config = mock.MagicMock(return_value=project_config)

    library_manager = mock.Mock()

    pull_manager = _create_pull_manager(api_client, project_config_manager, library_manager)
    pull_manager.pull_projects(cloud_projects, cloud_projects)

    project_config.set.assert_has_calls([mock.call("python-venv", 1), mock.call("organization-id", "123")],
                                        any_order=True)


@pytest.mark.parametrize("unsupported_character", forbidden_characters)
def test_pull_projects_detects_unsupported_paths(unsupported_character: str) -> None:

    create_fake_lean_cli_directory()

    cloud_projects, libraries = _make_cloud_projects_and_libraries(3, 5)
    cloud_projects.extend(libraries)

    test_project = cloud_projects[0]
    expected_project_name_in_path = test_project.name
    test_project.name += unsupported_character

    test_project_libraries = libraries[:2]
    expected_library_names_in_paths = []
    for lib in test_project_libraries:
        expected_library_names_in_paths.append(lib.name)
        lib.name += unsupported_character
    _add_libraries_to_cloud_project(test_project, test_project_libraries)

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    library_manager = mock.Mock()
    library_manager.add_lean_library_to_project = mock.Mock()
    library_manager.remove_lean_library_from_project = mock.Mock()

    pull_manager = _create_pull_manager(api_client, container.project_config_manager, library_manager)
    pull_manager.pull_projects([test_project], cloud_projects)

    api_client.files.get_all.assert_has_calls(
        [mock.call(test_project.projectId)] + [mock.call(library.projectId) for library in test_project.libraries],
        any_order=True)

    library_manager.add_lean_library_to_project.assert_has_calls(
        [mock.call(Path.cwd() / expected_project_name_in_path, Path.cwd() / library_name, True)
         for library_name in expected_library_names_in_paths],
        any_order=True)
    library_manager.remove_lean_library_from_project.assert_not_called()


@pytest.mark.parametrize("unsupported_character", forbidden_characters)
def test_push_projects_updates_name_in_cloud_if_required(unsupported_character: str) -> None:
    create_fake_lean_cli_directory()
    project_name = "Project 1"
    cloud_projects = [create_api_project(1, project_name + unsupported_character)]

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = cloud_projects
    api_client.files.get_all = mock.MagicMock(return_value=[])

    project_config = mock.Mock()
    project_config.get = mock.MagicMock(return_value=[])    # get("libraries")

    project_config_manager = mock.Mock()
    project_config_manager.get_project_config = mock.MagicMock(return_value=project_config)

    library_manager = mock.Mock()

    pull_manager = _create_pull_manager(api_client, project_config_manager, library_manager)
    pull_manager.pull_projects(cloud_projects, cloud_projects)

    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert "name" in kwargs and kwargs['name'] == project_name

@pytest.mark.parametrize("test_platform, unsupported_character", [
    *[("linux", char) for char in forbidden_characters],
    ("macos", ":")
])
def test_pull_projects_renames_project_if_required(test_platform: str, unsupported_character: str) -> None:

    if test_platform == "linux" and platform.system() != "Linux":
        pytest.skip("This test requires Linux")

    if test_platform == "macos" and platform.system() != "Darwin":
        pytest.skip("This test requires MacOS")

    project_name = "Project 1"
    unsupported_name  = project_name + unsupported_character
    cloud_projects = [create_api_project(1, unsupported_name)]
    create_fake_lean_cli_project(unsupported_name, "csharp")
    project_path = Path.cwd() / unsupported_name
    project_config = container.project_config_manager.get_project_config(project_path)
    project_config.set("cloud-id", cloud_projects[0].projectId)
    assert (Path.cwd() / unsupported_name).exists()

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = cloud_projects
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.projects.create = mock.MagicMock(return_value=cloud_projects[0])

    project_config = mock.Mock()
    project_config.get = mock.MagicMock(return_value=[])

    project_config_manager = mock.Mock()
    project_config_manager.get_project_config = mock.MagicMock(return_value=project_config)

    library_manager = mock.Mock()

    pull_manager = _create_pull_manager(api_client, project_config_manager, library_manager)
    pull_manager.pull_projects(cloud_projects, cloud_projects)

    assert not (Path.cwd() / unsupported_name).exists()
    assert (Path.cwd() / project_name).exists()


def test_pull_project_doesnt_pull_libraries_the_user_doesnt_have_access_to() -> None:
    create_fake_lean_cli_directory()

    cloud_projects, libraries = _make_cloud_projects_and_libraries(5, 15)
    cloud_projects.extend(libraries)

    test_project = cloud_projects[0]
    test_project_own_libraries = libraries[:2]
    _add_libraries_to_cloud_project(test_project, test_project_own_libraries)
    test_project_collab_libraries = libraries[2:4]
    _add_libraries_to_cloud_project(test_project, test_project_collab_libraries, False)

    test_library = test_project_own_libraries[0]
    test_library_own_libraries = libraries[4:6]
    _add_libraries_to_cloud_project(test_library, test_library_own_libraries)
    test_library_collab_libraries = libraries[4:6]
    _add_libraries_to_cloud_project(test_library, test_library_collab_libraries, False)

    def api_client_projects_get_side_effect(project_id: int, *args):
        return next(iter(x for x in cloud_projects if x.projectId == project_id))

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.projects.get = mock.MagicMock(side_effect=api_client_projects_get_side_effect)

    library_manager = mock.Mock()
    library_manager.add_lean_library_to_project = mock.Mock()
    library_manager.remove_lean_library_from_project = mock.Mock()

    pull_manager = _create_pull_manager(api_client, container.project_config_manager, library_manager)
    pull_manager.pull_projects([test_project])

    api_client.files.get_all.assert_called()
    library_manager.add_lean_library_to_project.assert_has_calls(
        [mock.call(Path.cwd() / test_project.name, Path.cwd() / library.name, True)
         for library in test_project_own_libraries] +
        [mock.call(Path.cwd() / test_library.name, Path.cwd() / library.name, True)
         for library in test_library_own_libraries],
        any_order=True)
    library_manager.remove_lean_library_from_project.assert_not_called()


@pytest.mark.parametrize("case_sensitive", [True, False])
@pytest.mark.parametrize("existing", [True, False])
def test_pull_files_case_distinct_paths(fake_filesystem: FakeFilesystem, case_sensitive: bool, existing: bool) -> None:
    fake_filesystem.is_case_sensitive = case_sensitive
    project = create_api_project(2005, "Case Conflict")
    if existing:
        create_fake_lean_cli_project(project.name, "Python")
    else:
        create_fake_lean_cli_directory()
    project_path = Path.cwd() / project.name
    first = project_path / "Utils" / "Prices.py"
    second = project_path / "utils" / "prices.py"
    if existing:
        container.project_config_manager.get_project_config(project_path).set("cloud-id", project.projectId)
        first.parent.mkdir(parents=True, exist_ok=True)
        first.write_text("# local\n", encoding="utf-8")

    now = datetime.now()
    api_client = mock.Mock()
    api_client.files.get_all.return_value = [
        QCFullFile(name="Utils/Prices.py", content="FIRST = 1", modified=now, isLibrary=False),
        QCFullFile(name="utils/prices.py", content="SECOND = 2", modified=now, isLibrary=False),
    ]
    api_client.lean.environments.return_value = create_lean_environments()
    manager = _create_pull_manager(api_client, container.project_config_manager)
    manager.pull_projects([project], [project])

    if case_sensitive:
        manager._logger.warn.assert_not_called()
        assert first.read_text(encoding="utf-8") == "FIRST = 1\n"
        assert second.read_text(encoding="utf-8") == "SECOND = 2\n"
    else:
        manager._logger.warn.assert_called_once()
        message = manager._logger.warn.call_args[0][0]
        assert "Utils/Prices.py" in message and "utils/prices.py" in message
        if existing:
            assert first.read_text(encoding="utf-8") == "# local\n"
        else:
            assert not first.exists()


@pytest.mark.parametrize("invalid_name", [
    "../escaped.py",
    "sub/../../escaped.py",
    "..\\escaped.py",
    "/tmp/escaped.py",
    "//server/share/escaped.py",
    "",
    ".",
    "evil.py\x00.txt",
])
def test_pull_files_skips_invalid_paths_and_pulls_valid_nested_files(invalid_name: str) -> None:
    create_fake_lean_cli_directory()

    project_name = "Pull Path Safety"
    cloud_project = create_api_project(2001, project_name)
    now = datetime.now()

    sentinel = Path.cwd() / "escaped.py"
    sentinel.write_text("# original\n", encoding="utf-8")

    cloud_files = [
        QCFullFile(name=invalid_name, content="# overwritten\n", modified=now, isLibrary=False),
        QCFullFile(name="main.py", content="# main\n", modified=now, isLibrary=False),
        QCFullFile(name="sub/helper.py", content="# helper\n", modified=now, isLibrary=False),
        QCFullFile(name="v1.2/my.helper.py", content="# dotted\n", modified=now, isLibrary=False),
        QCFullFile(name="./helper.py", content="# dot relative\n", modified=now, isLibrary=False),
        QCFullFile(name="pkg//helper.py", content="# double slash\n", modified=now, isLibrary=False),
    ]
    if platform.system() != "Windows":
        cloud_files.append(QCFullFile(name="notes 10:30.py", content="# colon\n", modified=now, isLibrary=False))

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=cloud_files)
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    pull_manager = _create_pull_manager(api_client, container.project_config_manager)
    pull_manager.pull_projects([cloud_project], [cloud_project])

    assert sentinel.read_text(encoding="utf-8") == "# original\n"

    project_path = Path.cwd() / project_name
    assert (project_path / "main.py").read_text(encoding="utf-8") == "# main\n"
    assert (project_path / "sub" / "helper.py").read_text(encoding="utf-8") == "# helper\n"
    assert (project_path / "v1.2" / "my.helper.py").read_text(encoding="utf-8") == "# dotted\n"
    assert (project_path / "helper.py").read_text(encoding="utf-8") == "# dot relative\n"
    assert (project_path / "pkg" / "helper.py").read_text(encoding="utf-8") == "# double slash\n"
    if platform.system() != "Windows":
        assert (project_path / "notes 10:30.py").read_text(encoding="utf-8") == "# colon\n"

    pull_manager._logger.warn.assert_called_once()
    assert invalid_name in pull_manager._logger.warn.call_args[0][0]


@pytest.mark.skipif(platform.system() != "Windows", reason="Drive-qualified paths only escape on Windows")
@pytest.mark.parametrize("drive_name", [
    "C:/escaped.py",
    "C:escaped.py",
    "D:escaped.py",
])
def test_pull_files_skips_drive_qualified_paths_on_windows(drive_name: str) -> None:
    create_fake_lean_cli_directory()

    project_name = "Pull Windows Drive Safety"
    cloud_project = create_api_project(2003, project_name)
    now = datetime.now()

    cloud_files = [
        QCFullFile(name=drive_name, content="# escaped\n", modified=now, isLibrary=False),
        QCFullFile(name="main.py", content="# main\n", modified=now, isLibrary=False),
    ]

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=cloud_files)
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    pull_manager = _create_pull_manager(api_client, container.project_config_manager)
    pull_manager.pull_projects([cloud_project], [cloud_project])

    project_path = Path.cwd() / project_name
    assert (project_path / "main.py").read_text(encoding="utf-8") == "# main\n"
    assert not (project_path / "escaped.py").exists()
    pull_manager._logger.warn.assert_called_once()
    assert drive_name in pull_manager._logger.warn.call_args[0][0]


@pytest.mark.skipif(platform.system() == "Windows", reason="Creating symlinks requires elevated privileges on Windows")
def test_pull_files_skips_symlink_escapes() -> None:
    create_fake_lean_cli_directory()

    project_name = "Pull Symlink Safety"
    project_path = Path.cwd() / project_name
    project_path.mkdir()

    outside_dir = Path.cwd() / "outside_dir"
    outside_dir.mkdir()
    outside_file = outside_dir / "target.py"
    outside_file.write_text("# untouched\n", encoding="utf-8")

    os.symlink(outside_dir, project_path / "linked_dir")
    os.symlink(outside_file, project_path / "linked_file.py")

    cloud_project = create_api_project(2002, project_name)
    now = datetime.now()
    cloud_files = [
        QCFullFile(name="linked_dir/created.py", content="# escaped\n", modified=now, isLibrary=False),
        QCFullFile(name="linked_file.py", content="# overwritten\n", modified=now, isLibrary=False),
        QCFullFile(name="main.py", content="# safe\n", modified=now, isLibrary=False),
    ]

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=cloud_files)
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    pull_manager = _create_pull_manager(api_client, container.project_config_manager)
    pull_manager.pull_projects([cloud_project], [cloud_project])

    assert not (outside_dir / "created.py").exists()
    assert outside_file.read_text(encoding="utf-8") == "# untouched\n"
    assert (project_path / "main.py").read_text(encoding="utf-8") == "# safe\n"
    assert pull_manager._logger.warn.call_count == 2


@pytest.mark.skipif(platform.system() == "Windows", reason="Creating symlinks requires elevated privileges on Windows")
def test_pull_files_replaces_in_project_symlink_without_overwriting_target() -> None:
    create_fake_lean_cli_directory()

    project_name = "Pull In-Project Symlink"
    project_path = Path.cwd() / project_name
    project_path.mkdir()

    base_file = project_path / "base.py"
    base_file.write_text("VALUE = 1\n", encoding="utf-8")
    custom_file = project_path / "custom.py"
    os.symlink(base_file, custom_file)

    cloud_project = create_api_project(2004, project_name)
    now = datetime.now()
    cloud_files = [
        QCFullFile(name="base.py", content="VALUE = 1\n", modified=now, isLibrary=False),
        QCFullFile(name="custom.py", content="VALUE = 2\n", modified=now, isLibrary=False),
    ]

    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=cloud_files)
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    pull_manager = _create_pull_manager(api_client, container.project_config_manager)
    pull_manager.pull_projects([cloud_project], [cloud_project])

    assert base_file.read_text(encoding="utf-8") == "VALUE = 1\n"
    assert custom_file.read_text(encoding="utf-8") == "VALUE = 2\n"
    assert not custom_file.is_symlink()
    pull_manager._logger.warn.assert_not_called()


def test_pull_project_clears_cloud_assigned_name_after_relocating_project() -> None:
    create_fake_lean_cli_directory()

    project_path = Path.cwd() / "Folder" / "Strategy"
    project_path.parent.mkdir()
    (Path.cwd() / "Python Project").rename(project_path)
    config = container.project_config_manager.get_project_config(project_path)
    config.set("cloud-id", 100)
    config.set("cloud-assigned-name", {
        "cloud-id": 100,
        "local-name": "Folder/Strategy",
        "cloud-name": "Folder/Strategy 1"
    })

    cloud_project = create_api_project(100, "Folder/Strategy 1")
    api_client = mock.Mock()
    api_client.files.get_all = mock.MagicMock(return_value=[])
    api_client.lean.environments = mock.MagicMock(return_value=create_lean_environments())

    pull_manager = _create_pull_manager(api_client, container.project_config_manager)
    pull_manager.pull_projects([cloud_project], [cloud_project])

    relocated_path = Path.cwd() / "Folder" / "Strategy 1"
    assert relocated_path.is_dir()
    assert not project_path.exists()
    assert not container.project_config_manager.get_project_config(relocated_path).has("cloud-assigned-name")
