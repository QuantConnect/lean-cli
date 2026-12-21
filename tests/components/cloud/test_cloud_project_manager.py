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
import os
from pathlib import Path
from typing import Tuple
from unittest import mock

import pytest
from pyfakefs.helpers import reset_ids, set_uid

from lean.container import container
from lean.models.api import QCProjectLibrary
from lean.models.errors import PartialPushError, PushFailedError
from tests.test_helpers import create_api_project, create_fake_lean_cli_directory
from tests.conftest import initialize_container


def test_get_cloud_project_pushing_new_project():
    create_fake_lean_cli_directory()

    cloud_project = create_api_project(20, "Python Project")
    cloud_project.description = ""

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project

    push_manager = mock.Mock()
    push_manager.push_project_before_run = mock.Mock()
    push_manager.pushed_project_paths = {Path.cwd() / "Python Project": Path.cwd() / "Python Project"}

    project_config = mock.Mock()
    project_config.get = mock.MagicMock(side_effect=lambda key, default=None: cloud_project.projectId if key == "cloud-id" else default)
    project_config.is_empty = mock.MagicMock(return_value=False)
    project_config_manager = mock.Mock()
    project_config_manager.try_get_project_config = mock.MagicMock(return_value=None)
    project_config_manager.get_project_config = mock.MagicMock(return_value=project_config)

    initialize_container(api_client_to_use=api_client, push_manager_to_use=push_manager,
                         project_config_manager_to_use=project_config_manager)

    cloud_project_manager = container.cloud_project_manager
    created_cloud_project = cloud_project_manager.get_cloud_project("Python Project", push=True)

    assert created_cloud_project == cloud_project

    api_client.projects.get.assert_called_with(cloud_project.projectId, "abc")
    push_manager.push_project_before_run.assert_called_once_with(Path.cwd() / "Python Project")


def test_get_cloud_project_raises_when_push_of_project_with_cloud_id_fails() -> None:
    create_fake_lean_cli_directory()

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get.return_value = cloud_project

    push_manager = mock.Mock()
    push_manager.push_project_before_run = mock.Mock(return_value=False)

    initialize_container(api_client_to_use=api_client, push_manager_to_use=push_manager)
    container.project_config_manager.get_project_config(Path.cwd() / "Python Project").set("cloud-id", cloud_project.projectId)

    with pytest.raises(PushFailedError):
        container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    push_manager.push_project_before_run.assert_called_once_with(Path.cwd() / "Python Project")
    api_client.projects.get.assert_not_called()


def test_get_cloud_project_raises_when_push_of_project_given_by_id_fails() -> None:
    create_fake_lean_cli_directory()

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]

    push_manager = mock.Mock()
    push_manager.push_project_before_run = mock.Mock(return_value=False)

    initialize_container(api_client_to_use=api_client, push_manager_to_use=push_manager)
    container.project_config_manager.get_project_config(Path.cwd() / "Python Project").set("cloud-id", cloud_project.projectId)

    with pytest.raises(PushFailedError):
        container.cloud_project_manager.get_cloud_project(str(cloud_project.projectId), push=True)

    push_manager.push_project_before_run.assert_called_once_with(Path.cwd() / "Python Project")
    api_client.projects.get.assert_not_called()


def test_get_cloud_project_pushes_project_given_by_id_after_its_directory_was_renamed() -> None:
    create_fake_lean_cli_directory()
    (Path.cwd() / "Python Project").rename(Path.cwd() / "Renamed Project")

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project

    push_manager = mock.Mock()
    push_manager.push_project_before_run = mock.Mock(return_value=True)
    push_manager.pushed_project_paths = {Path.cwd() / "Renamed Project": Path.cwd() / "Renamed Project"}

    initialize_container(api_client_to_use=api_client, push_manager_to_use=push_manager)
    container.project_config_manager.get_project_config(Path.cwd() / "Renamed Project").set("cloud-id", cloud_project.projectId)

    assert container.cloud_project_manager.get_cloud_project(str(cloud_project.projectId), push=True) == cloud_project

    push_manager.push_project_before_run.assert_called_once_with(Path.cwd() / "Renamed Project")
    api_client.projects.get.assert_called_once_with(cloud_project.projectId, "abc")


def test_get_cloud_project_pushes_project_given_by_id_renamed_under_a_workspace_subfolder() -> None:
    create_fake_lean_cli_directory()
    (Path.cwd() / "Sub").mkdir()
    (Path.cwd() / "Python Project").rename(Path.cwd() / "Sub" / "Renamed Project")
    os.chdir(Path.cwd() / "Sub")

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project
    api_client.files.get_all.return_value = []

    initialize_container(api_client_to_use=api_client)
    container.project_config_manager.get_project_config(Path.cwd() / "Renamed Project").set("cloud-id", cloud_project.projectId)

    assert container.cloud_project_manager.get_cloud_project(str(cloud_project.projectId), push=True) == cloud_project

    api_client.projects.update.assert_called()
    assert api_client.projects.update.call_args_list[0].kwargs["name"] == "Renamed Project"


@pytest.mark.parametrize("renamed", [True, False])
def test_get_cloud_project_given_by_id_preserves_unrelated_config_it_cannot_parse(renamed: bool) -> None:
    create_fake_lean_cli_directory()
    other_config_path = Path.cwd() / "Other App" / "config.json"
    other_config_content = '{\n// application setting\n"setting": "keep"\n}'
    other_config_path.parent.mkdir()
    other_config_path.write_text(other_config_content)
    if renamed:
        (Path.cwd() / "Python Project").rename(Path.cwd() / "Renamed Project")

    cloud_project = create_api_project(20, "Cloud Only Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project
    api_client.files.get_all.return_value = []

    initialize_container(api_client_to_use=api_client)
    if renamed:
        container.project_config_manager.get_project_config(Path.cwd() / "Renamed Project").set("cloud-id", cloud_project.projectId)

    assert container.cloud_project_manager.get_cloud_project(str(cloud_project.projectId), push=True) == cloud_project

    assert other_config_path.read_text() == other_config_content
    assert api_client.projects.update.called == renamed


def test_get_cloud_project_given_by_id_skips_directories_it_cannot_list() -> None:
    create_fake_lean_cli_directory()
    unlistable_path = Path.cwd() / "Unlistable"
    unlistable_path.mkdir()

    cloud_project = create_api_project(20, "Cloud Only Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]

    initialize_container(api_client_to_use=api_client)

    # Resolve the workspace while its config can still be cached, so only the listing is denied
    container.lean_config_manager.get_cli_root_directory()
    os.chmod(unlistable_path, 0o111)
    set_uid(1000)
    try:
        assert container.cloud_project_manager.get_cloud_project(str(cloud_project.projectId), push=True) == cloud_project
    finally:
        reset_ids()

    api_client.projects.update.assert_not_called()


def test_get_cloud_project_given_by_id_finds_renamed_project_after_an_entry_it_cannot_inspect() -> None:
    create_fake_lean_cli_directory()
    locked_path = Path.cwd() / "Locked"
    (locked_path / "Target").mkdir(parents=True)
    (Path.cwd() / "Link").symlink_to(locked_path / "Target")
    (Path.cwd() / "Sub").mkdir()
    project_path = Path.cwd() / "Sub" / "Renamed Project"
    (Path.cwd() / "Python Project").rename(project_path)

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project
    api_client.files.get_all.return_value = []

    initialize_container(api_client_to_use=api_client)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", cloud_project.projectId)

    # Resolve the workspace while its config can still be cached, so only the locked folder is denied
    container.lean_config_manager.get_cli_root_directory()
    os.chmod(locked_path, 0o000)
    set_uid(1000)
    try:
        os.chdir(Path.cwd() / "Sub")
        assert container.cloud_project_manager.get_cloud_project(str(cloud_project.projectId), push=True) == cloud_project
    finally:
        reset_ids()

    api_client.projects.update.assert_called()


def test_get_cloud_project_given_by_id_does_not_push_project_outside_the_working_directory() -> None:
    create_fake_lean_cli_directory()
    (Path.cwd() / "Sub").mkdir()
    os.chdir(Path.cwd() / "Sub")

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]

    initialize_container(api_client_to_use=api_client)
    project_path = container.lean_config_manager.get_cli_root_directory() / "Python Project"
    container.project_config_manager.get_project_config(project_path).set("cloud-id", cloud_project.projectId)

    assert container.cloud_project_manager.get_cloud_project(str(cloud_project.projectId), push=True) == cloud_project

    api_client.projects.update.assert_not_called()
    api_client.projects.create.assert_not_called()


@pytest.mark.parametrize("input", ["Python Project", "1"])
def test_get_cloud_project_pushing_project_also_pushes_its_changed_libraries(input: str) -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())

    assert container.cloud_project_manager.get_cloud_project(input, push=True).projectId == 1

    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [2, 1]


@pytest.mark.parametrize("local_name,cloud_name", [("Unsafe:Project", "Unsafe Project"),
                                                   ("Python Project", "Renamed Project")])
def test_get_cloud_project_follows_project_renamed_by_push(local_name: str, cloud_name: str) -> None:
    create_fake_lean_cli_directory()
    if local_name != "Python Project":
        (Path.cwd() / "Python Project").rename(Path.cwd() / local_name)

    cloud_project = create_api_project(20, cloud_name)

    api_client = mock.Mock()
    api_client.projects.create.return_value = cloud_project
    api_client.projects.get.return_value = cloud_project

    initialize_container(api_client_to_use=api_client)

    returned_cloud_project = container.cloud_project_manager.get_cloud_project(local_name, push=True)

    assert returned_cloud_project == cloud_project
    assert not (Path.cwd() / local_name).exists()
    final_config = container.project_config_manager.get_project_config(Path.cwd() / cloud_name)
    assert final_config.get("cloud-id") == cloud_project.projectId
    api_client.projects.update.assert_called_once()
    api_client.projects.get.assert_called_with(cloud_project.projectId, "abc")


def test_get_cloud_project_leaves_other_project_configs_untouched_when_push_renames_project() -> None:
    create_fake_lean_cli_directory()
    (Path.cwd() / "Python Project").rename(Path.cwd() / "Unsafe:Project")
    other_config_path = Path.cwd() / "Other App" / "config.json"
    other_config_content = '{\n// application setting\n"setting": "keep"\n}'
    other_config_path.parent.mkdir()
    other_config_path.write_text(other_config_content)

    cloud_project = create_api_project(20, "Unsafe Project")

    api_client = mock.Mock()
    api_client.projects.create.return_value = cloud_project
    api_client.projects.get.return_value = cloud_project

    initialize_container(api_client_to_use=api_client)

    assert container.cloud_project_manager.get_cloud_project("Unsafe:Project", push=True) == cloud_project
    assert other_config_path.read_text() == other_config_content


def test_get_cloud_project_returns_pushed_copy_sharing_the_local_id_of_its_original() -> None:
    create_fake_lean_cli_directory()
    original_path = Path.cwd() / "Python Project"
    copy_path = Path.cwd() / "Unsafe:Copy"
    original_config = container.project_config_manager.get_project_config(original_path)
    original_config.set("cloud-id", 10)
    original_config.set("local-id", 123456789)
    copy_path.mkdir()
    for file in original_path.iterdir():
        if file.is_file():
            (copy_path / file.name).write_text(file.read_text())
    container.project_config_manager.get_project_config(copy_path).delete("cloud-id")

    original_cloud_project = create_api_project(10, "Python Project")
    copy_cloud_project = create_api_project(20, "Unsafe Copy")

    api_client = mock.Mock()
    api_client.projects.create.return_value = copy_cloud_project
    api_client.projects.get.side_effect = lambda project_id, _: {10: original_cloud_project,
                                                                 20: copy_cloud_project}[project_id]

    initialize_container(api_client_to_use=api_client)

    assert container.cloud_project_manager.get_cloud_project("Unsafe:Copy", push=True) == copy_cloud_project


def test_get_cloud_project_pushes_read_only_linked_project_without_local_id() -> None:
    create_fake_lean_cli_directory()
    project_path = Path.cwd() / "Python Project"
    config_path = project_path / "config.json"
    config = json.loads(config_path.read_text())
    config.pop("local-id", None)
    config["cloud-id"] = 20
    config_path.write_text(json.dumps(config))

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get.return_value = cloud_project

    initialize_container(api_client_to_use=api_client)

    os.chmod(config_path, 0o444)
    os.chmod(project_path, 0o555)
    set_uid(1000)
    try:
        assert container.cloud_project_manager.get_cloud_project("Python Project", push=True) == cloud_project
    finally:
        reset_ids()

    api_client.projects.update.assert_called_once()
    assert "local-id" not in json.loads(config_path.read_text())


@pytest.mark.parametrize("input,push", [("Python Project", False), ("Python Project", True), ("20", False),
                                        ("20", True), ("Python Project Cloud", False)])
def test_get_cloud_project_and_local_path_returns_the_local_project_directory(input: str, push: bool) -> None:
    create_fake_lean_cli_directory()
    if input == "Python Project Cloud":
        (Path.cwd() / "Python Project").rename(Path.cwd() / input)
        project_path = Path.cwd() / input
    else:
        project_path = Path.cwd() / "Python Project"

    cloud_project = create_api_project(20, project_path.name)

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project

    push_manager = mock.Mock()
    push_manager.push_project_before_run = mock.Mock(return_value=True)
    push_manager.pushed_project_paths = {project_path: project_path}

    initialize_container(api_client_to_use=api_client, push_manager_to_use=push_manager)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", cloud_project.projectId)

    assert container.cloud_project_manager.get_cloud_project_and_local_path(input, push) == (cloud_project, project_path)


@pytest.mark.parametrize("local_name,cloud_name", [("Unsafe:Project", "Unsafe Project"),
                                                   ("Python Project", "Renamed Project")])
def test_get_cloud_project_and_local_path_returns_the_directory_a_push_renamed(local_name: str, cloud_name: str) -> None:
    create_fake_lean_cli_directory()
    if local_name != "Python Project":
        (Path.cwd() / "Python Project").rename(Path.cwd() / local_name)

    cloud_project = create_api_project(20, cloud_name)

    api_client = mock.Mock()
    api_client.projects.create.return_value = cloud_project
    api_client.projects.get.return_value = cloud_project

    initialize_container(api_client_to_use=api_client)

    assert container.cloud_project_manager.get_cloud_project_and_local_path(local_name, push=True) == \
           (cloud_project, Path.cwd() / cloud_name)


def test_get_cloud_project_and_local_path_returns_the_directory_a_push_of_a_project_given_by_id_renamed() -> None:
    create_fake_lean_cli_directory()
    (Path.cwd() / "Python Project").rename(Path.cwd() / "Unsafe:Project")

    cloud_project = create_api_project(20, "Python Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project
    api_client.files.get_all.return_value = []

    initialize_container(api_client_to_use=api_client)
    container.project_config_manager.get_project_config(Path.cwd() / "Unsafe:Project").set("cloud-id", cloud_project.projectId)

    assert container.cloud_project_manager.get_cloud_project_and_local_path("20", push=True) == \
           (cloud_project, Path.cwd() / "Unsafe Project")


@pytest.mark.parametrize("config_content", [None, '{"cloud-id": 21}', '{"cloud-id": 20,,}'])
def test_get_cloud_project_and_local_path_returns_no_directory_for_a_project_without_local_counterpart(
        config_content: str) -> None:
    create_fake_lean_cli_directory()
    config_path = Path.cwd() / "Cloud Only Project" / "config.json"
    if config_content is not None:
        config_path.parent.mkdir()
        config_path.write_text(config_content)

    cloud_project = create_api_project(20, "Cloud Only Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]

    initialize_container(api_client_to_use=api_client)

    assert container.cloud_project_manager.get_cloud_project_and_local_path("20", push=False) == (cloud_project, None)
    if config_content is not None:
        assert config_path.read_text() == config_content


def test_get_cloud_project_and_local_path_finds_local_project_with_a_hand_edited_config() -> None:
    create_fake_lean_cli_directory()
    config_content = '{\n// edited by hand\n"cloud-id": 20,\n}'
    config_path = Path.cwd() / "Cloud Project" / "config.json"
    config_path.parent.mkdir()
    config_path.write_text(config_content)

    cloud_project = create_api_project(20, "Cloud Project")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]

    initialize_container(api_client_to_use=api_client)

    assert container.cloud_project_manager.get_cloud_project_and_local_path("20", push=False) == \
           (cloud_project, Path.cwd() / "Cloud Project")
    assert config_path.read_text() == config_content


def test_get_cloud_project_and_local_path_pushes_current_nested_project_directory() -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    os.chdir(project_path)

    cloud_project = create_api_project(20, "Folder/Strategy")

    api_client = mock.Mock()
    api_client.projects.create.return_value = cloud_project
    api_client.projects.get.return_value = cloud_project

    initialize_container(api_client_to_use=api_client)

    assert container.cloud_project_manager.get_cloud_project_and_local_path(".", push=True) == \
           (cloud_project, project_path)
    assert project_path.is_dir()
    assert not (project_path / "_").exists()
    api_client.projects.create.assert_called_once_with("Folder/Strategy", cloud_project.language, "abc")
    api_client.projects.update.assert_called_once()
    assert api_client.projects.update.call_args.kwargs["name"] == "Folder/Strategy"


@pytest.mark.parametrize("input_value,existing_cloud_name", [
    ("20", "Folder/Strategy"),
    ("Folder/Strategy", "Folder/Strategy"),
    ("20", "Old Name"),
    ("Old Name", "Old Name"),
])
def test_get_cloud_project_and_local_path_pushes_current_nested_project_given_by_id_or_name(
        input_value: str, existing_cloud_name: str) -> None:
    create_fake_lean_cli_directory()

    workspace_root = Path.cwd()
    project_path = workspace_root / "Folder" / "Strategy"
    project_path.parent.mkdir()
    (workspace_root / "Python Project").rename(project_path)
    (project_path / "main.py").write_text("# local edit", encoding="utf-8")
    os.chdir(project_path)

    cloud_project = create_api_project(20, existing_cloud_name)

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project

    initialize_container(api_client_to_use=api_client)
    container.project_config_manager.get_project_config(project_path).set("cloud-id", 20)

    assert container.cloud_project_manager.get_cloud_project_and_local_path(input_value, push=True) == \
           (cloud_project, project_path)
    assert project_path.is_dir()
    assert not (project_path / "_").exists()
    assert not (project_path / "Folder").exists()
    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == 20
    assert kwargs["name"] == "Folder/Strategy"
    assert {"name": "main.py", "content": "# local edit"} in kwargs["files"]


def test_get_cloud_project_and_local_path_pushes_renamed_symlinked_project_given_by_id() -> None:
    create_fake_lean_cli_directory()

    source_checkout = Path.cwd().parent / "source-checkout"
    (Path.cwd() / "Python Project").rename(source_checkout)
    initial_link = Path.cwd() / "LinkRenamed"
    initial_link.symlink_to(Path("..") / "source-checkout", target_is_directory=True)
    updated_link = Path.cwd() / "LinkUpdated"
    initial_link.rename(updated_link)
    (updated_link / "main.py").write_text("# edited through symlink", encoding="utf-8")

    cloud_project = create_api_project(20, "LinkRenamed")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [cloud_project]
    api_client.projects.get.return_value = cloud_project

    initialize_container(api_client_to_use=api_client)
    container.project_config_manager.get_project_config(updated_link).set("cloud-id", 20)

    assert container.cloud_project_manager.get_cloud_project_and_local_path("20", push=True) == \
           (cloud_project, updated_link)
    api_client.projects.create.assert_not_called()
    api_client.projects.update.assert_called_once()
    args, kwargs = api_client.projects.update.call_args
    assert args[0] == 20
    assert kwargs["name"] == "LinkUpdated"
    assert {"name": "main.py", "content": "# edited through symlink"} in kwargs["files"]


def _setup_project_with_library(write_denied_project_ids: Tuple[int, ...] = (2,)) -> mock.Mock:
    """Sets up project 1 referencing library 2."""
    create_fake_lean_cli_directory()
    project_path = Path.cwd() / "Python Project"
    library_path = Path.cwd() / "Library" / "Python Library"

    library_cloud_project = create_api_project(2, "Library/Python Library")
    library_cloud_project.description = ""
    project_cloud_project = create_api_project(1, "Python Project")
    project_cloud_project.libraries = [QCProjectLibrary(projectId=2, libraryName="Python Library",
                                                         ownerName="owner", access=True)]

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project_cloud_project, library_cloud_project]
    api_client.projects.get.side_effect = lambda project_id, _: {1: project_cloud_project,
                                                                 2: library_cloud_project}[project_id]

    def update(project_id: int, **kwargs):
        if project_id in write_denied_project_ids:
            raise RuntimeError("You do not have write permission on this project.")

    api_client.projects.update.side_effect = update

    initialize_container(api_client_to_use=api_client)

    container.project_config_manager.get_project_config(project_path).set("cloud-id", 1)
    container.project_config_manager.get_project_config(project_path).set(
        "libraries", [{"name": "Python Library", "path": str(library_path)}])
    container.project_config_manager.get_project_config(library_path).set("cloud-id", 2)

    return api_client


def test_get_cloud_project_push_warns_and_continues_when_library_refused_before_write() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=(2,))

    with mock.patch.object(container.logger, "warn") as warn:
        assert container.cloud_project_manager.get_cloud_project("Python Project", push=True).projectId == 1

    warn.assert_called_once_with(f"Cannot push '{Path('Library') / 'Python Library'}': "
                                 f"You do not have write permission on this project.")
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [2, 1]


def test_get_cloud_project_push_stops_on_partial_library_upload() -> None:
    from requests import Response
    from lean.models.errors import RequestFailedError

    api_client = _setup_project_with_library(write_denied_project_ids=())
    library_path = Path.cwd() / "Library" / "Python Library"
    (library_path / "a.py").write_text("# a\n", encoding="utf-8")
    (library_path / "b.py").write_text("# b\n", encoding="utf-8")

    response_413 = Response()
    response_413.status_code = 413

    def update(project_id: int, **kwargs):
        if project_id == 2 and "files" in kwargs:
            raise RequestFailedError(response_413, "Payload Too Large")

    api_client.projects.update.side_effect = update
    api_client.files.get_all.return_value = []
    api_client.files.create.side_effect = [None, RuntimeError("network error")]

    with pytest.raises(PushFailedError):
        container.cloud_project_manager.get_cloud_project("Python Project", push=True)


@pytest.mark.parametrize("error", [
    # The cloud can save some files of an update before it refuses another, such as one that is too large
    RuntimeError("File size exceeds the limit"),
    # Refused after the files were saved, so the refusal doesn't mean nothing was written
    PartialPushError("The project was updated, but removing its last libraries failed: You do not have write permission")])
def test_get_cloud_project_push_stops_when_library_update_may_have_written_part_of_it(error) -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())

    def update(project_id: int, **kwargs):
        if project_id == 2:
            raise error

    api_client.projects.update.side_effect = update

    with mock.patch.object(container.logger, "warn") as warn:
        with pytest.raises(PushFailedError):
            container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    warn.assert_called_once_with(f"Cannot push '{Path('Library') / 'Python Library'}': {error}")
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [2, 1]


@pytest.mark.parametrize("pulled_library_files", [[], ["Library.py"]])
def test_push_after_pull_that_could_not_pull_the_library_keeps_its_cloud_files_and_link(pulled_library_files) -> None:
    from lean.models.api import QCFullFile
    from tests.test_helpers import create_lean_environments

    create_fake_lean_cli_directory()
    project_path = Path.cwd() / "Python Project"
    library_path = Path.cwd() / "Library" / "Python Library"

    project_cloud_project = create_api_project(1, "Python Project")
    library_cloud_project = create_api_project(2, "Library/Python Library")
    project_cloud_project.libraries = [QCProjectLibrary(projectId=2, libraryName="Python Library",
                                                         ownerName="owner", access=True)]
    now = project_cloud_project.modified

    def cloud_file(name: str) -> QCFullFile:
        return QCFullFile(name=name, content=f"# {name}\n", modified=now, isLibrary=False)

    def get_all_files(project_id: int):
        if project_id == 1:
            return [cloud_file("main.py")]
        if pulled_library_files:
            # The library pulls its first files, then fails on a cloud file it can't write locally
            for name in pulled_library_files:
                (library_path / name).write_text(f"# {name}\n", encoding="utf-8")
        raise RuntimeError("Cannot write 'extras/sizing.py'")

    api_client = mock.Mock()
    api_client.projects.get_all.return_value = [project_cloud_project, library_cloud_project]
    api_client.projects.get.side_effect = lambda project_id, _: {1: project_cloud_project,
                                                                 2: library_cloud_project}[project_id]
    api_client.files.get_all.side_effect = get_all_files
    api_client.lean.environments.return_value = create_lean_environments()
    initialize_container(api_client_to_use=api_client)

    # A repeat pull: the project already references the library
    container.project_config_manager.get_project_config(project_path).set("cloud-id", 1)
    container.project_config_manager.get_project_config(library_path).set("cloud-id", 2)
    container.library_manager.add_lean_library_reference_to_project(project_path, library_path)

    container.pull_manager.pull_projects([project_cloud_project], [project_cloud_project, library_cloud_project])

    assert not container.project_config_manager.get_project_config(project_path).has("libraries")

    container.push_manager.push_project(project_path)

    # The library isn't uploaded, which would delete the cloud files the pull didn't write, and its link is kept
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [1]
    assert "libraries" not in api_client.projects.update.call_args.kwargs
    api_client.files.delete.assert_not_called()


def test_get_cloud_project_push_stops_when_locked_library_update_applied_a_rename() -> None:
    from lean.models.errors import RequestFailedError

    api_client = _setup_project_with_library(write_denied_project_ids=())
    library_cloud_project = api_client.projects.get_all.return_value[1]
    renamed_library = library_cloud_project.model_copy(update={"name": "Library/Renamed Library"})
    cloud_state = {1: api_client.projects.get_all.return_value[0], 2: library_cloud_project}

    def update(project_id: int, **kwargs):
        if project_id == 2:
            # A collaboration lock refuses the files after the cloud applied the rename
            cloud_state[2] = renamed_library
            raise RequestFailedError(mock.Mock(), "Another collaborator controls the write permission")

    api_client.projects.update.side_effect = update
    api_client.projects.get.side_effect = lambda project_id, _: cloud_state[project_id]

    with mock.patch.object(container.logger, "warn") as warn:
        with pytest.raises(PushFailedError):
            container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    assert "applied part of the refused update" in warn.call_args.args[0]
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [2, 1]


@pytest.mark.parametrize("libraries_value", [False, True, 0, "Library/Nested Library", {}])
def test_get_cloud_project_push_fails_only_the_library_with_an_invalid_libraries_value(libraries_value) -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())
    library_path = Path.cwd() / "Library" / "Python Library"
    container.project_config_manager.get_project_config(library_path).set("libraries", libraries_value)

    assert container.project_manager.get_project_libraries(Path.cwd() / "Python Project") == [library_path]

    with mock.patch.object(container.logger, "warn") as warn:
        with pytest.raises(PushFailedError):
            container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    # The library's cloud libraries are left alone, and the project is pushed with the library's cloud id
    assert "'libraries' in its config.json must be a list or null" in warn.call_args.args[0]
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [1]
    assert api_client.projects.update.call_args.kwargs["libraries"] == [2]


def test_get_cloud_project_push_fails_project_with_an_invalid_libraries_value_without_changing_its_libraries() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())
    container.project_config_manager.get_project_config(Path.cwd() / "Python Project").set("libraries", False)

    with pytest.raises(PushFailedError):
        container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    api_client.projects.update.assert_not_called()


def test_get_cloud_project_push_stops_when_new_library_upload_fails() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())
    library_path = Path.cwd() / "Library" / "Python Library"
    container.project_config_manager.get_project_config(library_path).delete("cloud-id")
    new_library = create_api_project(3, "Library/Python Library")
    api_client.projects.create.return_value = new_library
    api_client.projects.get.side_effect = lambda project_id, _: {1: api_client.projects.get_all.return_value[0],
                                                                 3: new_library}[project_id]

    def update(project_id: int, **kwargs):
        if project_id == 3:
            raise RuntimeError("File size exceeds the limit")

    api_client.projects.update.side_effect = update

    # The library is created in the cloud before its files fail to upload, so the project would use an empty library
    with pytest.raises(PushFailedError):
        container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    api_client.projects.create.assert_called_once()


def test_get_cloud_project_push_skips_nested_library_with_unreadable_config_without_changing_it() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())
    library_path = Path.cwd() / "Library" / "Python Library"
    nested_path = Path.cwd() / "Library" / "Nested Library"
    nested_path.mkdir(parents=True)
    nested_config = nested_path / "config.json"
    nested_config.write_text('{"cloud-id": 3,,}', encoding="utf-8")
    container.project_config_manager.get_project_config(library_path).set(
        "libraries", [{"name": "Nested Library", "path": str(nested_path)}])

    assert container.project_manager.get_project_libraries(Path.cwd() / "Python Project") == [library_path]

    with mock.patch.object(container.logger, "warn") as warn:
        with pytest.raises(PushFailedError):
            container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    # The library that uses it can't be pushed, the project still is with the library's cloud id, and the file is kept
    warn.assert_called_once()
    assert "config.json can't be read" in warn.call_args.args[0]
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [1]
    assert api_client.projects.update.call_args.kwargs["libraries"] == [2]
    assert nested_config.read_text(encoding="utf-8") == '{"cloud-id": 3,,}'


def test_get_cloud_project_push_treats_null_libraries_in_a_library_as_none() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())
    library_path = Path.cwd() / "Library" / "Python Library"
    container.project_config_manager.get_project_config(library_path).set("libraries", None)

    assert container.cloud_project_manager.get_cloud_project("Python Project", push=True).projectId == 1

    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [2, 1]


def test_get_cloud_project_push_raises_when_project_cannot_be_pushed_after_its_libraries() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=(1,))

    with pytest.raises(PushFailedError):
        container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [2, 1]


def test_get_cloud_project_push_stops_when_library_outside_workspace_cannot_be_pushed() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())
    external_lib = Path.cwd().parent / "external-python-library"
    library_path = Path.cwd() / "Library" / "Python Library"
    library_path.rename(external_lib)
    container.project_config_manager.get_project_config(Path.cwd() / "Python Project").set(
        "libraries", [{"name": "Python Library", "path": str(external_lib)}])

    with mock.patch.object(container.logger, "warn") as warn:
        with pytest.raises(PushFailedError):
            container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    # Only a library the cloud refuses lets the run go on, but the project is still pushed with the library's cloud id
    warn.assert_called_once()
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [1]
    assert api_client.projects.update.call_args.kwargs["libraries"] == [2]


def test_get_cloud_project_push_stops_when_library_has_invalid_nested_reference() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=())
    library_path = Path.cwd() / "Library" / "Python Library"
    container.project_config_manager.get_project_config(library_path).set(
        "libraries", [{"name": "Broken Nested Library"}])

    with mock.patch.object(container.logger, "warn") as warn:
        with pytest.raises(PushFailedError):
            container.cloud_project_manager.get_cloud_project("Python Project", push=True)

    # Only a library the cloud refuses lets the run go on, but the project is still pushed with the library's cloud id
    warn.assert_called_once()
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [1]
    assert api_client.projects.update.call_args.kwargs["libraries"] == [2]


def test_get_cloud_project_push_continues_when_renamed_library_update_is_refused() -> None:
    api_client = _setup_project_with_library(write_denied_project_ids=(2,))
    project_path = Path.cwd() / "Python Project"
    old_library_path = Path.cwd() / "Library" / "Python Library"
    unsafe_library_path = Path.cwd() / "Library" / "Unsafe:Library"
    old_library_path.rename(unsafe_library_path)
    container.project_config_manager.get_project_config(project_path).set(
        "libraries", [{"name": "Unsafe:Library", "path": str(unsafe_library_path)}])

    with mock.patch.object(container.logger, "warn") as warn:
        assert container.cloud_project_manager.get_cloud_project("Python Project", push=True).projectId == 1

    warn.assert_called_once()
    assert [call.args[0] for call in api_client.projects.update.call_args_list] == [2, 1]
    assert api_client.projects.update.call_args.kwargs["libraries"] == [2]


def test_project_client_update_removes_the_last_libraries_with_a_json_request() -> None:
    from lean.components.api.project_client import ProjectClient

    api = mock.Mock()
    ProjectClient(api).update(1, files=[], libraries=[])

    # A form request can't hold an empty list, so it leaves the libraries out and a JSON request removes them
    assert api.post.call_count == 2
    form_endpoint, form_payload = api.post.call_args_list[0].args
    assert form_endpoint == "projects/update"
    assert api.post.call_args_list[0].kwargs == {"data_as_json": False}
    assert not any(key.startswith("libraries") for key in form_payload)
    assert api.post.call_args_list[1].args == ("projects/update", {"projectId": 1, "libraries": []})
    assert api.post.call_args_list[1].kwargs == {}


def test_project_client_update_reports_a_failed_library_removal_as_partial() -> None:
    from lean.components.api.project_client import ProjectClient

    api = mock.Mock()
    api.post.side_effect = [None, RuntimeError("network error")]

    # The files were saved by the first request
    with pytest.raises(PartialPushError):
        ProjectClient(api).update(1, files=[], libraries=[])


@pytest.mark.parametrize("libraries", [None, [2, 3]])
def test_project_client_update_sends_one_request_unless_removing_the_last_libraries(libraries) -> None:
    from lean.components.api.project_client import ProjectClient

    api = mock.Mock()
    ProjectClient(api).update(1, files=[], libraries=libraries)

    api.post.assert_called_once()
    payload = api.post.call_args.args[1]
    assert [payload[key] for key in payload if key.startswith("libraries")] == (libraries or [])
