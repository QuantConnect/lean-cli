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
import stat
from pathlib import Path
from unittest import mock

import pytest

from lean.components.config.project_config_manager import ProjectConfigManager
from lean.models.errors import RequestFailedError
from tests.conftest import initialize_container
from lean.components.util.xml_manager import XMLManager
from lean.models.utils import CSharpLibrary
from tests.test_helpers import create_fake_lean_cli_directory


def test_get_project_config_returns_storage_instance_of_correct_file() -> None:
    create_fake_lean_cli_directory()

    project_config_manager = ProjectConfigManager(XMLManager())
    project_config = project_config_manager.get_project_config(Path.cwd() / "Python Project")

    assert project_config.file == Path.cwd() / "Python Project" / "config.json"


def test_get_local_id_returns_unique_id_per_project() -> None:
    create_fake_lean_cli_directory()

    project_config_manager = ProjectConfigManager(XMLManager())

    python_id = project_config_manager.get_local_id(Path.cwd() / "Python Project")
    csharp_id = project_config_manager.get_local_id(Path.cwd() / "CSharp Project")

    assert python_id != csharp_id


def test_get_local_id_returns_same_id_for_project_when_called_multiple_times() -> None:
    create_fake_lean_cli_directory()

    project_config_manager = ProjectConfigManager(XMLManager())

    ids = []
    for _ in range(5):
        ids.append(project_config_manager.get_local_id(Path.cwd() / "Python Project"))

    assert len(set(ids)) == 1


def test_get_csharp_libraries_returns_all_libraries_in_package_reference_tags_in_csproj() -> None:
    create_fake_lean_cli_directory()

    with (Path.cwd() / "CSharp Project" / "CSharp Project.csproj").open("w+", encoding="utf-8") as file:
        file.write("""
<Project Sdk="Microsoft.NET.Sdk">
    <PropertyGroup>
        <Configuration Condition=" '$(Configuration)' == '' ">Debug</Configuration>
        <Platform Condition=" '$(Platform)' == '' ">AnyCPU</Platform>
        <TargetFramework>net9.0</TargetFramework>
        <OutputPath>bin/$(Configuration)</OutputPath>
        <AppendTargetFrameworkToOutputPath>false</AppendTargetFrameworkToOutputPath>
        <NoWarn>CS0618</NoWarn>
    </PropertyGroup>
    <ItemGroup>
        <PackageReference Include="QuantConnect.Lean" Version="2.5.11586"/>
        <PackageReference Include="Microsoft.ML" Version="1.5.5"/>
        <PackageReference Include="LibTopoART" Version="0.94.0"/>
    </ItemGroup>
</Project>
        """)

    project_config_manager = ProjectConfigManager(XMLManager())
    libraries = project_config_manager.get_csharp_libraries(Path.cwd() / "CSharp Project")

    assert len(libraries) == 3
    assert CSharpLibrary(name="QuantConnect.Lean", version="2.5.11586") in libraries
    assert CSharpLibrary(name="Microsoft.ML", version="1.5.5") in libraries
    assert CSharpLibrary(name="LibTopoART", version="0.94.0") in libraries


def test_get_csharp_libraries_returns_empty_list_when_no_csproj_in_project_directory() -> None:
    create_fake_lean_cli_directory()

    project_config_manager = ProjectConfigManager(XMLManager())

    assert len(project_config_manager.get_csharp_libraries(Path.cwd() / "Python Project")) == 0


def test_get_csharp_libraries_skips_invalid_package_reference_tags() -> None:
    create_fake_lean_cli_directory()

    with (Path.cwd() / "CSharp Project" / "CSharp Project.csproj").open("w+", encoding="utf-8") as file:
        file.write("""
<Project Sdk="Microsoft.NET.Sdk">
    <PropertyGroup>
        <Configuration Condition=" '$(Configuration)' == '' ">Debug</Configuration>
        <Platform Condition=" '$(Platform)' == '' ">AnyCPU</Platform>
        <TargetFramework>net9.0</TargetFramework>
        <OutputPath>bin/$(Configuration)</OutputPath>
        <AppendTargetFrameworkToOutputPath>false</AppendTargetFrameworkToOutputPath>
        <NoWarn>CS0618</NoWarn>
    </PropertyGroup>
    <ItemGroup>
        <PackageReference Include="QuantConnect.Lean" Version="2.5.11586"/>
        <PackageReference Include="Microsoft.ML"/>
        <PackageReference Version="0.94.0"/>
        <PackageReference/>
    </ItemGroup>
</Project>
        """)

    project_config_manager = ProjectConfigManager(XMLManager())
    libraries = project_config_manager.get_csharp_libraries(Path.cwd() / "CSharp Project")

    assert len(libraries) == 1
    assert CSharpLibrary(name="QuantConnect.Lean", version="2.5.11586") in libraries


def test_get_project_id_from_project_config_returns_negative_local_id() -> None:
    create_fake_lean_cli_directory()

    project_config_manager = ProjectConfigManager(XMLManager())
    project_directory = Path.cwd() / "Python Project"
    local_id = project_config_manager.get_local_id(project_directory)

    assert project_config_manager.get_project_id_from_project_config(project_directory) == -local_id


def test_get_project_id_from_project_config_returns_cloud_id_when_the_cloud_project_exists() -> None:
    create_fake_lean_cli_directory()
    initialize_container()

    project_config_manager = ProjectConfigManager(XMLManager())
    project_directory = Path.cwd() / "Python Project"
    project_config_manager.get_project_config(project_directory).set("cloud-id", 1234)

    assert project_config_manager.get_project_id_from_project_config(project_directory) == 1234


def test_get_project_id_from_project_config_falls_back_to_local_id_when_the_cloud_project_is_gone() -> None:
    """A cloud-id left behind by a project deleted in the cloud identifies nothing."""
    create_fake_lean_cli_directory()
    container = initialize_container()
    container.api_client.projects.get.side_effect = RequestFailedError(mock.MagicMock())

    project_config_manager = ProjectConfigManager(XMLManager())
    project_directory = Path.cwd() / "Python Project"
    project_config_manager.get_project_config(project_directory).set("cloud-id", 1234)
    local_id = project_config_manager.get_local_id(project_directory)

    assert project_config_manager.get_project_id_from_project_config(project_directory) == -local_id


def test_get_project_id_from_project_config_returns_minus_one_without_a_project_directory() -> None:
    create_fake_lean_cli_directory()

    project_config_manager = ProjectConfigManager(XMLManager())

    assert project_config_manager.get_project_id_from_project_config(None) == -1


@pytest.mark.parametrize("raw_content,expected", [
    (b'{"algorithm-language": "Python", "cloud-id": 42}', {"algorithm-language": "Python", "cloud-id": 42}),
    (b'{"period": 30}', {"period": 30}),
    (b"", None),
    (b"{not valid json", None),
    (b'{\n    // comment\n    "period": 30\n}\n', {"period": 30}),
    (b'{"period": 30,}', {"period": 30}),
    (b"[1, 2, 3]", None),
    (b'"text"', None),
    (b"42", None),
    (b"null", None),
    (b"\xff\xfe\x00", None),
])
def test_try_read_project_config_reads_dict_and_does_not_modify_file(raw_content: bytes, expected) -> None:
    project_directory = Path.cwd() / "Module"
    project_directory.mkdir()
    config_file = project_directory / "config.json"
    config_file.write_bytes(raw_content)

    project_config_manager = ProjectConfigManager(XMLManager())

    assert project_config_manager.try_read_project_config(project_directory) == expected
    assert config_file.is_file()
    assert config_file.read_bytes() == raw_content


def test_try_read_project_config_handles_missing_directory_and_readonly_config() -> None:
    project_config_manager = ProjectConfigManager(XMLManager())

    missing_dir = Path.cwd() / "Missing"
    missing_dir.mkdir()
    assert project_config_manager.try_read_project_config(missing_dir) is None

    dir_config = Path.cwd() / "DirConfig"
    (dir_config / "config.json").mkdir(parents=True)
    assert project_config_manager.try_read_project_config(dir_config) is None
    assert (dir_config / "config.json").is_dir()

    readonly_dir = Path.cwd() / "ReadOnly"
    readonly_dir.mkdir()
    readonly_file = readonly_dir / "config.json"
    readonly_file.write_text('{"period": 30}', encoding="utf-8")
    os.chmod(readonly_file, stat.S_IREAD)
    try:
        assert project_config_manager.try_read_project_config(readonly_dir) == {"period": 30}
        assert readonly_file.read_text(encoding="utf-8") == '{"period": 30}'
    finally:
        os.chmod(readonly_file, stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize("raw_content,expected", [
    (b'{"algorithm-language": "Python"}', True),
    (b'{"algorithm-language": "CSharp"}', True),
    (b'{"cloud-id": 42}', True),
    (b'{"cloud-id": 0}', False),
    (b'{"cloud-id": -5}', False),
    (b'{"cloud-id": true}', False),
    (b'{"cloud-id": "42"}', False),
    (b'{"algorithm-language": "Rust"}', False),
    (b'{"period": 30}', False),
    (b'{"parameters": {"fast": "10"}}', False),
    (b'{"local-id": 123456789}', False),
    (b"{}", False),
    (b'{\n    // comment\n    "algorithm-language": "Python"\n}\n', True),
    (b"{not valid json", False),
    (b"[1, 2, 3]", False),
    (b"\xff\xfe\x00", False),
])
def test_is_project_directory_identifies_lean_projects_without_modifying_files(raw_content: bytes,
                                                                             expected: bool) -> None:
    project_directory = Path.cwd() / "Candidate"
    project_directory.mkdir()
    config_file = project_directory / "config.json"
    config_file.write_bytes(raw_content)

    project_config_manager = ProjectConfigManager(XMLManager())

    assert project_config_manager.is_project_directory(project_directory) is expected
    assert config_file.is_file()
    assert config_file.read_bytes() == raw_content


def test_is_project_directory_returns_false_without_config_file() -> None:
    project_config_manager = ProjectConfigManager(XMLManager())

    empty_dir = Path.cwd() / "Empty"
    empty_dir.mkdir()
    assert project_config_manager.is_project_directory(empty_dir) is False

    dir_config = Path.cwd() / "DirConfig"
    (dir_config / "config.json").mkdir(parents=True)
    assert project_config_manager.is_project_directory(dir_config) is False
    assert (dir_config / "config.json").is_dir()



def test_get_project_config_reads_hand_edited_config() -> None:
    project_directory = Path.cwd() / "Project"
    project_directory.mkdir()
    (project_directory / "config.json").write_text('{\n    // edited by hand\n    "cloud-id": 42,\n}\n', encoding="utf-8")

    project_config = ProjectConfigManager(XMLManager()).get_project_config(project_directory)
    assert project_config.get("cloud-id") == 42

    project_config.set("description", "edited")
    assert json.loads((project_directory / "config.json").read_text(encoding="utf-8")) == {"cloud-id": 42,
                                                                                         "description": "edited"}


@pytest.mark.parametrize("raw_content", [b'{"cloud-id": 42,,}', b"[1, 2, 3]", b"\xff\xfe\x00"])
def test_get_project_config_raises_and_keeps_config_it_cannot_read(raw_content: bytes) -> None:
    project_directory = Path.cwd() / "Project"
    project_directory.mkdir()
    config_file = project_directory / "config.json"
    config_file.write_bytes(raw_content)

    project_config_manager = ProjectConfigManager(XMLManager())
    with pytest.raises(RuntimeError, match="Cannot read"):
        project_config_manager.get_project_config(project_directory)
    with pytest.raises(RuntimeError, match="Cannot read"):
        project_config_manager.try_get_project_config(project_directory)

    assert config_file.read_bytes() == raw_content
