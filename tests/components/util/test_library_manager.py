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

from pathlib import Path
from unittest import mock

import pytest

from lean.components.util.library_manager import LibraryManager
from lean.container import container
from lean.models.utils import LeanLibraryReference
from tests.conftest import initialize_container
from tests.test_helpers import create_fake_lean_cli_directory


def _create_library_manager() -> LibraryManager:
    return initialize_container().library_manager


def _project_has_library_reference_in_config(project_dir: Path, library_dir: Path) -> bool:
    project_config = container.project_config_manager.get_project_config(project_dir)
    libraries = project_config.get("libraries", [])

    return any(LeanLibraryReference(**library).path == library_dir.relative_to(Path.cwd()) for library in libraries)


@pytest.mark.parametrize("path, expected_result", [
    (Path("Library/Python Library"), True),
    (Path("Library/CSharp Library"), True),
    (Path("Python Project"), False),
    (Path("CSharp Project"), False),
    (Path("Library/Python Library/main.py"), False),
    (Path("NonExistingDirectory"), False)
])
def test_is_lean_library_returns_true_when_path_is_a_library_directory(path: Path, expected_result: bool) -> None:
    create_fake_lean_cli_directory()

    library_manager = _create_library_manager()
    result = library_manager.is_lean_library(Path.cwd() / path)

    assert result == expected_result


@pytest.mark.parametrize("project_depth", range(5))
def test_get_csharp_lean_library_path_for_csproj_file(project_depth: int) -> None:
    create_fake_lean_cli_directory()

    library_dir_relative_to_cli = Path("Library/CSharp Library")
    library_dir = Path.cwd() / library_dir_relative_to_cli
    project_dir = Path.cwd() / Path("/".join([f"Subdir{i}" for i in range(project_depth)])) / "CSharp Project"

    library_manager = _create_library_manager()
    csproj_file_path = library_manager.get_csharp_lean_library_path_for_csproj_file(project_dir, library_dir)

    # 'csproj_file_path' should contain:
    # ('project_depth' + 1) ../ parts (to go from the project dir to the cli root dir),
    # plus 'Library/CSharp Library/CSharp Project.csproj' (2 more parts),
    # plus the csproj file name (1 more part)
    expected_csproj_file_path = \
        (Path("/".join(".." for _ in range(project_depth + 1))) / library_dir_relative_to_cli / "CSharp Library.csproj")
    assert Path(csproj_file_path) == expected_csproj_file_path


def test_get_library_path_for_project_config_file() -> None:
    create_fake_lean_cli_directory()

    library_dir = Path.cwd() / "Library" / "CSharp Library"

    library_manager = _create_library_manager()
    library_reference = Path(library_manager.get_library_path_for_project_config_file(library_dir))

    assert library_reference == library_dir.relative_to(Path.cwd())


def test_add_and_remove_lean_library_reference_to_project() -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / "CSharp Project"
    library_dir = Path.cwd() / "Library" / "CSharp Library"

    library_manager = _create_library_manager()

    # Add
    assert not library_manager.add_lean_library_reference_to_project(project_dir, library_dir)
    # Already added
    assert library_manager.add_lean_library_reference_to_project(project_dir, library_dir)

    assert _project_has_library_reference_in_config(project_dir, library_dir)

    # Remove
    library_manager.remove_lean_library_reference_from_project(project_dir, library_dir)

    assert not _project_has_library_reference_in_config(project_dir, library_dir)


def test_add_csharp_library_to_csharp_project_does_not_modify_csproj_if_library_is_already_added() -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / "CSharp Project"
    library_dir = Path.cwd() / "Library" / "CSharp Library"

    library_manager = _create_library_manager()
    with mock.patch.object(library_manager,
                           "get_csharp_lean_library_path_for_csproj_file",
                           return_value="") as mock_get_library_csproj:

        # Add
        assert not library_manager.add_lean_library_reference_to_project(project_dir, library_dir)

        # Already added, csproj shouldn't be touched
        library_manager.add_lean_library_to_csharp_project(project_dir, library_dir, True)
        mock_get_library_csproj.assert_not_called()


def test_add_library_to_csharp_project_does_not_modify_csproj_if_library_is_python() -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / "CSharp Project"
    library_dir = Path.cwd() / "Library" / "Python Library"

    library_manager = _create_library_manager()
    with mock.patch.object(library_manager,
                           "get_csharp_lean_library_path_for_csproj_file",
                           return_value="") as mock_get_library_csproj:
        # Already added, csproj shouldn't be touched
        library_manager.add_lean_library_to_csharp_project(project_dir, library_dir, True)
        mock_get_library_csproj.assert_not_called()


def test_add_csharp_library_to_csharp_project_adds_library_to_project_csproj() -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / "CSharp Project"
    library_dir = Path.cwd() / "Library" / "CSharp Library"

    library_manager = _create_library_manager()
    with mock.patch.object(library_manager,
                           "get_csharp_lean_library_path_for_csproj_file",
                           return_value=(library_dir / f"{library_dir.name}.csproj").as_posix()) \
            as mock_get_library_csproj:
        # Already added, csproj shouldn't be touched
        library_manager.add_lean_library_to_csharp_project(project_dir, library_dir, True)
        mock_get_library_csproj.assert_called_once_with(project_dir, library_dir)


def test_detects_circular_dependencies() -> None:
    create_fake_lean_cli_directory()

    python_library_dir = Path.cwd() / "Library" / "Python Library"
    csharp_library_dir = Path.cwd() / "Library" / "CSharp Library"

    library_manager = _create_library_manager()

    assert not library_manager.add_lean_library_reference_to_project(python_library_dir, csharp_library_dir)

    try:
        library_manager.add_lean_library_reference_to_project(csharp_library_dir, python_library_dir)
        assert False, "Expected library_manager.add_lean_library_reference_to_project() to raise on circular dependency"
    except RuntimeError:
        pass


def _csproj_with_conditional_item_group(only_conditional: bool) -> Path:
    groups = "" if only_conditional else """
  <ItemGroup>
    <PackageReference Include="QuantConnect.Lean" Version="2.5.*" />
  </ItemGroup>"""
    csproj_file = Path.cwd() / "App.csproj"
    csproj_file.write_text(f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
  </PropertyGroup>{groups}
  <ItemGroup Condition="'$(Configuration)' == 'Debug'" />
</Project>
""", encoding="utf-8")
    return csproj_file


def _item_groups_by_condition(csproj_file: Path):
    csproj_tree = container.xml_manager.parse(csproj_file.read_text(encoding="utf-8"))
    groups = csproj_tree.findall(".//ItemGroup")
    unconditional = [group for group in groups if group.get("Condition") is None]
    conditional = [group for group in groups if group.get("Condition") is not None]
    return unconditional, conditional


def test_add_csharp_project_to_csproj_does_not_use_a_conditional_item_group() -> None:
    create_fake_lean_cli_directory()

    csproj_file = _csproj_with_conditional_item_group(False)
    reference = "../Library/Lib/Lib.csproj"
    _create_library_manager()._add_csharp_project_to_csproj(csproj_file, reference)

    unconditional, conditional = _item_groups_by_condition(csproj_file)
    assert len(unconditional) == 1
    assert [element.get("Include") for element in unconditional[0].findall("ProjectReference")] == [reference]
    assert unconditional[0].find("PackageReference").get("Include") == "QuantConnect.Lean"
    assert conditional[0].find("ProjectReference") is None
    assert conditional[0].get("Condition") == "'$(Configuration)' == 'Debug'"


def test_add_csharp_project_to_csproj_with_only_a_conditional_item_group_adds_an_unconditional_one() -> None:
    create_fake_lean_cli_directory()

    csproj_file = _csproj_with_conditional_item_group(True)
    reference = "../Library/Lib/Lib.csproj"
    _create_library_manager()._add_csharp_project_to_csproj(csproj_file, reference)

    unconditional, conditional = _item_groups_by_condition(csproj_file)
    assert len(unconditional) == 1
    assert [element.get("Include") for element in unconditional[0].findall("ProjectReference")] == [reference]
    assert conditional[0].find("ProjectReference") is None


def test_add_csharp_package_to_csproj_does_not_use_a_conditional_item_group() -> None:
    from lean.commands.library.add import _add_csharp_package_to_csproj

    create_fake_lean_cli_directory()

    csproj_file = _csproj_with_conditional_item_group(False)
    _add_csharp_package_to_csproj(csproj_file, "Example.Package", "1.2.3")

    unconditional, conditional = _item_groups_by_condition(csproj_file)
    assert len(unconditional) == 1
    assert any(element.get("Include") == "Example.Package" and element.get("Version") == "1.2.3"
               for element in unconditional[0].findall("PackageReference"))
    assert conditional[0].find("PackageReference") is None


def test_add_csharp_project_to_csproj_does_not_use_an_item_group_inside_a_target() -> None:
    create_fake_lean_cli_directory()

    csproj_file = Path.cwd() / "App.csproj"
    csproj_file.write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <ItemGroup>
    <PackageReference Include="QuantConnect.Lean" Version="2.5.*" />
  </ItemGroup>
  <Target Name="CopyExtra">
    <ItemGroup>
      <Content Include="extra.txt" />
    </ItemGroup>
  </Target>
</Project>
""", encoding="utf-8")
    reference = "../Library/Lib/Lib.csproj"
    _create_library_manager()._add_csharp_project_to_csproj(csproj_file, reference)

    csproj_tree = container.xml_manager.parse(csproj_file.read_text(encoding="utf-8"))
    project_group = csproj_tree.find("ItemGroup")
    target_group = csproj_tree.find("Target/ItemGroup")
    assert [element.get("Include") for element in project_group.findall("ProjectReference")] == [reference]
    assert target_group.find("ProjectReference") is None


def test_add_csharp_project_to_csproj_without_item_group_adds_reference() -> None:
    create_fake_lean_cli_directory()

    csproj_file = Path.cwd() / "Empty.csproj"
    csproj_file.write_text('<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup />\n</Project>', encoding="utf-8")

    library_manager = _create_library_manager()
    library_manager._add_csharp_project_to_csproj(csproj_file, "../Library/Lib/Lib.csproj")

    content = csproj_file.read_text(encoding="utf-8")
    assert '<ProjectReference Include="../Library/Lib/Lib.csproj"' in content
    assert content.count("<ItemGroup>") == 1


@pytest.mark.parametrize("prefix", ["", "msbuild:"])
def test_add_csharp_references_to_a_namespaced_item_group(prefix: str) -> None:
    from lean.commands.library.add import _add_csharp_package_to_csproj

    create_fake_lean_cli_directory()
    namespace = "http://schemas.microsoft.com/developer/msbuild/2003"
    xmlns = "xmlns:msbuild" if prefix else "xmlns"
    csproj_file = Path.cwd() / "App.csproj"
    csproj_file.write_text(f"""<{prefix}Project {xmlns}="{namespace}">
  <{prefix}ItemGroup Label="References" />
  <{prefix}ItemGroup Condition="'$(Configuration)' == 'Debug'" />
</{prefix}Project>
""", encoding="utf-8")

    reference = "../Library/Lib/Lib.csproj"
    library_manager = _create_library_manager()
    library_manager._add_csharp_project_to_csproj(csproj_file, reference)
    library_manager._add_csharp_project_to_csproj(csproj_file, reference)
    _add_csharp_package_to_csproj(csproj_file, "Example.Package", "1.2.3")
    _add_csharp_package_to_csproj(csproj_file, "Example.Package", "2.0.0")

    project = container.xml_manager.parse(csproj_file.read_text(encoding="utf-8"))
    group, conditional_group = project
    assert group.tag == f"{{{namespace}}}ItemGroup"
    assert group.get("Label") == "References"
    assert len(conditional_group) == 0
    project_reference, package_reference = group
    assert project_reference.tag == f"{{{namespace}}}ProjectReference"
    assert project_reference.get("Include") == reference
    assert package_reference.tag == f"{{{namespace}}}PackageReference"
    assert package_reference.get("Include") == "Example.Package"
    assert package_reference.get("Version") == "2.0.0"
