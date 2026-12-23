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

import re
import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock

import docker.types
import pytest
from pyfakefs.fake_filesystem import FakeFilesystem

from lean.components.config.lean_config_manager import LeanConfigManager
from lean.components.config.output_config_manager import OutputConfigManager
from lean.components.config.project_config_manager import ProjectConfigManager
from lean.components.config.storage import Storage
from lean.components.docker.lean_runner import LeanRunner
from lean.components.util.path_manager import PathManager
from lean.components.util.platform_manager import PlatformManager
from lean.components.util.project_manager import ProjectManager
from lean.components.util.temp_manager import TempManager
from lean.components.util.xml_manager import XMLManager
from lean.constants import DEFAULT_ENGINE_IMAGE, LEAN_ROOT_PATH, DEFAULT_DATA_DIRECTORY_NAME, DEFAULT_LEAN_DOTNET_FRAMEWORK
from lean.models.utils import DebuggingMethod
from lean.models.docker import DockerImage
from lean.models.modules import NuGetPackage
from tests.test_helpers import create_fake_lean_cli_directory, run_bash_recording_calls

ENGINE_IMAGE = DockerImage.parse(DEFAULT_ENGINE_IMAGE)


def _generate_file(file: Path, content: str) -> None:
    """Writes to a file, which is created if it doesn't exist yet, and normalizes the content before doing so.

    :param file: the file to write to
    :param content: the content to write to the file
    """
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w+", encoding="utf-8") as file:
        file.write(content.strip() + "\n")


def create_lean_runner(docker_manager: mock.Mock) -> LeanRunner:
    logger = mock.Mock()
    logger.debug_logging_enabled = False

    cli_config_manager = mock.Mock()
    cli_config_manager.user_id.get_value.return_value = "123"
    cli_config_manager.api_token.get_value.return_value = "456"

    project_config_manager = ProjectConfigManager(XMLManager())

    cache_storage = Storage(str(Path("~/.lean/cache").expanduser()))
    lean_config_manager = LeanConfigManager(logger,
                                            cli_config_manager,
                                            project_config_manager,
                                            mock.Mock(),
                                            cache_storage)
    output_config_manager = OutputConfigManager(lean_config_manager)

    module_manager = mock.Mock()
    module_manager.get_installed_packages.return_value = [NuGetPackage(name="QuantConnect.Brokerages", version="1.0.0")]

    xml_manager = XMLManager()
    platform_manager = PlatformManager()
    path_manager = PathManager(lean_config_manager, platform_manager)
    project_manager = ProjectManager(logger,
                                     project_config_manager,
                                     lean_config_manager,
                                     path_manager,
                                     xml_manager,
                                     platform_manager,
                                     cli_config_manager,
                                     docker_manager)

    return LeanRunner(logger,
                      project_config_manager,
                      lean_config_manager,
                      output_config_manager,
                      docker_manager,
                      module_manager,
                      project_manager,
                      TempManager(logger),
                      xml_manager)


def test_handle_data_providers_keeps_zip_providers_for_futures_only_data() -> None:
    # Regression: a futures-only data folder has fresh map/factor file zips under future/cme but no
    # equity/usa data. The global zip providers must be kept; downgrading to the disk providers would
    # silently break futures map-file resolution (continuous futures would never map, Mapped: None).
    lean_runner = create_lean_runner(mock.Mock())

    data_dir = Path.cwd() / "data"
    fresh = datetime.now().strftime("%Y%m%d")
    for auxiliary_dir_name in ["map_files", "factor_files"]:
        directory = data_dir / "future" / "cme" / auxiliary_dir_name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{auxiliary_dir_name}_{fresh}.zip").touch()

    lean_config = {
        "data-provider": "QuantConnect.Lean.Engine.DataFeeds.DefaultDataProvider",
        "map-file-provider": "QuantConnect.Data.Auxiliary.LocalZipMapFileProvider",
        "factor-file-provider": "QuantConnect.Data.Auxiliary.LocalZipFactorFileProvider",
    }
    lean_runner._handle_data_providers(lean_config, data_dir)

    assert lean_config["map-file-provider"] == "QuantConnect.Data.Auxiliary.LocalZipMapFileProvider"
    assert lean_config["factor-file-provider"] == "QuantConnect.Data.Auxiliary.LocalZipFactorFileProvider"


def test_handle_data_providers_downgrades_to_disk_providers_without_any_zip() -> None:
    # When the data folder only has loose csv auxiliary files (e.g. the free sample data) and no zips
    # for any market, fall back to the disk providers which read those loose files.
    lean_runner = create_lean_runner(mock.Mock())

    data_dir = Path.cwd() / "data"
    directory = data_dir / "equity" / "usa" / "map_files"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "spy.csv").touch()

    lean_config = {
        "data-provider": "QuantConnect.Lean.Engine.DataFeeds.DefaultDataProvider",
        "map-file-provider": "QuantConnect.Data.Auxiliary.LocalZipMapFileProvider",
        "factor-file-provider": "QuantConnect.Data.Auxiliary.LocalZipFactorFileProvider",
    }
    lean_runner._handle_data_providers(lean_config, data_dir)

    assert lean_config["map-file-provider"] == "QuantConnect.Data.Auxiliary.LocalDiskMapFileProvider"
    assert lean_config["factor-file-provider"] == "QuantConnect.Data.Auxiliary.LocalDiskFactorFileProvider"


def test_handle_data_providers_downgrades_to_disk_providers_when_zips_are_stale() -> None:
    # If the newest zip for every market is older than the freshness window, fall back to disk.
    lean_runner = create_lean_runner(mock.Mock())

    data_dir = Path.cwd() / "data"
    directory = data_dir / "future" / "cme" / "map_files"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "map_files_20200101.zip").touch()

    lean_config = {
        "data-provider": "QuantConnect.Lean.Engine.DataFeeds.DefaultDataProvider",
        "map-file-provider": "QuantConnect.Data.Auxiliary.LocalZipMapFileProvider",
        "factor-file-provider": "QuantConnect.Data.Auxiliary.LocalZipFactorFileProvider",
    }
    lean_runner._handle_data_providers(lean_config, data_dir)

    assert lean_config["map-file-provider"] == "QuantConnect.Data.Auxiliary.LocalDiskMapFileProvider"


@pytest.mark.parametrize("release", [False, True])
def test_run_lean_compiles_csharp_project_in_correct_configuration(release: bool) -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "CSharp Project" / "Main.cs",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         release,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    build_command = next((cmd for cmd in kwargs["commands"] if cmd.startswith("dotnet build")), None)
    assert build_command is not None

    assert f"Configuration={'Release' if release else 'Debug'}" in build_command


def test_run_lean_runs_lean_container_detached() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "CSharp Project" / "Main.cs",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         True)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert kwargs.get("detach", False)


def test_run_lean_runs_lean_container() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert args[0] == ENGINE_IMAGE
    assert any(cmd for cmd in kwargs["commands"] if cmd.endswith("dotnet QuantConnect.Lean.Launcher.dll"))


def test_run_lean_mounts_config_file() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert any([mount["Target"] == f"{LEAN_ROOT_PATH}/config.json" for mount in kwargs["mounts"]])


def test_run_lean_mounts_data_directory() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert any([volume["bind"] == "/Lean/Data" for volume in kwargs["volumes"].values()])

    key = next(key for key in kwargs["volumes"].keys() if kwargs["volumes"][key]["bind"] == "/Lean/Data")
    assert key == str(Path.cwd() / "data")


def test_run_lean_mounts_output_directory() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert any([volume["bind"] == "/Results" for volume in kwargs["volumes"].values()])

    key = next(key for key in kwargs["volumes"].keys() if kwargs["volumes"][key]["bind"] == "/Results")
    assert key == str(Path.cwd() / "output")


def test_run_lean_mounts_storage_directory() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert any([volume["bind"] == "/Storage" for volume in kwargs["volumes"].values()])

    key = next(key for key in kwargs["volumes"].keys() if kwargs["volumes"][key]["bind"] == "/Storage")
    assert key == str(Path.cwd() / "storage")


def test_run_lean_creates_output_directory_when_not_existing_yet() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    assert (Path.cwd() / "output").is_dir()


def test_lean_runner_copies_code_to_output_directory() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    source_content = (Path.cwd() / "Python Project" / "main.py").read_text(encoding="utf-8")
    copied_content = (Path.cwd() / "output" / "code" / "main.py").read_text(encoding="utf-8")
    assert source_content == copied_content


def test_run_lean_compiles_python_project() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    build_command = next((cmd for cmd in kwargs["commands"] if cmd.startswith("""if [ -d '/LeanCLI' ];
            then
                python -m compileall""")), None)
    assert build_command is not None


SHELL_SYNTAX_NAMES = ["Profit $SPY", "Profit ${SPY}", "report $(echo substituted)", "report `echo substituted`",
                      "the trader's report"]


def test_run_lean_compiles_python_files_named_with_shell_syntax_literally(fs: FakeFilesystem) -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / "Python Project"
    for name in SHELL_SYNTAX_NAMES:
        _generate_file(project_dir / f"{name}.py", "")
    _generate_file(project_dir / "Profit $SPY" / "alpha.py", "")

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         project_dir / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    commands = docker_manager.run_image.call_args.kwargs["commands"]
    compile_command = next(cmd for cmd in commands if "python -m compileall" in cmd)

    calls = run_bash_recording_calls(fs, [compile_command], ["[", "python"])

    assert len(calls) == 2
    assert calls[0] == ["[", "-d", "/LeanCLI", "]"]
    assert calls[1][:3] == ["python", "-m", "compileall"]
    assert sorted(calls[1][3:]) == sorted(["/LeanCLI/main.py",
                                           "/LeanCLI/research.ipynb",
                                           "/LeanCLI/Profit $SPY/alpha.py",
                                           *[f"/LeanCLI/{name}.py" for name in SHELL_SYNTAX_NAMES]])


@pytest.mark.parametrize("project_name", SHELL_SYNTAX_NAMES)
def test_run_lean_compiles_csharp_project_named_with_shell_syntax_literally(project_name: str,
                                                                            fs: FakeFilesystem) -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / project_name
    shutil.copytree(Path.cwd() / "CSharp Project", project_dir)
    (project_dir / "CSharp Project.csproj").rename(project_dir / f"{project_name}.csproj")

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         project_dir / "Main.cs",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    # The build, the copy of its output and the copy of its dependencies
    commands = docker_manager.run_image.call_args.kwargs["commands"]
    build_index = next(index for index, cmd in enumerate(commands) if cmd.startswith("dotnet build "))

    calls = run_bash_recording_calls(fs, commands[build_index:build_index + 3], ["dotnet", "cp", "python"])

    assert calls[0][:3] == ["dotnet", "build", f"/LeanCLI/{project_name}.csproj"]
    assert len(calls[0]) == 4
    assert calls[0][3].startswith("-p:Configuration=Debug;")
    assert f";PathMap=/LeanCLI={project_dir};" in calls[0][3]
    assert calls[1] == ["cp", "-R", "-n", "/Compile/bin/.", f"{LEAN_ROOT_PATH}/"]
    assert calls[2] == ["python", "/copy_csharp_dependencies.py", f"/Compile/obj/{project_name}/project.assets.json"]


def split_on_compiler_separator(value: str, separator: str) -> list:
    # The C# compiler reads a doubled separator in its pathmap option as a literal character
    parts = [""]
    for token in re.findall(f"{separator}{separator}|.", value):
        if token == separator:
            parts.append("")
        else:
            parts[-1] += token[0]
    return parts


@pytest.mark.parametrize("directory_name", ["a;b", "a,b", "a%3Bb", "a\"b", "a;NoWarn=CS0001",
                                            "a=b", "a,b=c", "a,,b"])
def test_run_lean_passes_csharp_host_path_with_msbuild_syntax_as_one_property_value(directory_name: str,
                                                                                    fs: FakeFilesystem) -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / directory_name / "Algorithm"
    shutil.copytree(Path.cwd() / "CSharp Project", project_dir)

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         project_dir / "Main.cs",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    commands = docker_manager.run_image.call_args.kwargs["commands"]
    build_command = next(cmd for cmd in commands if cmd.startswith("dotnet build "))

    calls = run_bash_recording_calls(fs, [build_command], ["dotnet"])
    property_switch = calls[0][3]
    assert property_switch.startswith("-p:")

    # MSBuild drops double quotes, splits the switch into properties on ";" and ",", then unescapes %XX in their values
    properties = {}
    for prop in re.split("[;,]", property_switch[len("-p:"):].replace('"', "")):
        key, value = prop.split("=", 1)
        properties[key] = re.sub("%([0-9A-Fa-f]{2})", lambda match: chr(int(match.group(1), 16)), value)

    path_map = [split_on_compiler_separator(mapping, "=")
                for mapping in split_on_compiler_separator(properties["PathMap"], ",")]
    assert path_map == [["/LeanCLI", str(project_dir)]]
    assert properties["NoWarn"] == "MSB3277;CS0618"
    assert properties["Configuration"] == "Debug"
    assert len(properties) == 11


def test_run_lean_mounts_project_directory_when_running_python_algorithm() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert str(Path.cwd() / "Python Project") in kwargs["volumes"]


def test_run_lean_exposes_5678_when_debugging_with_ptvsd() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         DebuggingMethod.PTVSD,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert kwargs["ports"]["5678"] == "5678"


def test_run_lean_sets_image_name_when_debugging_with_vsdbg() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "CSharp Project" / "Main.cs",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         DebuggingMethod.VSDBG,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert kwargs["name"] == "lean_cli_vsdbg"


def test_run_lean_exposes_ssh_when_debugging_with_rider() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         Path.cwd() / "CSharp Project" / "Main.cs",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         DebuggingMethod.Rider,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert kwargs["ports"]["22"] == "2222"


def test_run_lean_raises_when_run_image_fails() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = False

    lean_runner = create_lean_runner(docker_manager)

    with pytest.raises(Exception):
        lean_runner.run_lean({},
                             "backtesting",
                             Path.cwd() / "Python Project" / "main.py",
                             Path.cwd() / "output",
                             ENGINE_IMAGE,
                             DebuggingMethod.PTVSD,
                             False,
                             False)

    docker_manager.run_image.assert_called_once()


@pytest.mark.parametrize("os,root", [
    ("Windows", ""),
    ("Linux", ""),
    ("Darwin", ""),
    ("Windows", "some/directory"),
    ("Linux", "some/directory"),
    ("Darwin", "some/directory"),
    ("Windows", r"C:\Users\user\some_directory"),
    ("Linux", "/home/user/some_directory"),
    ("Darwin", "/Users/user/some_directory")
])
def test_run_lean_mounts_quant_bridge_symbol_map_file_from_data_folder(os: str, root: str) -> None:
    from platform import system
    if os != system():
        pytest.skip(f"This test requires {os}")

    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    local_path = Path(root) / "quant-bridge-symbol-map.json"

    lean_runner = create_lean_runner(docker_manager)
    lean_runner.run_lean({"quant-bridge-symbol-map-file": str(local_path)},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    from lean.container import container
    cli_root_dir = container.lean_config_manager.get_cli_root_directory()
    expected_source = local_path \
        if local_path.is_absolute() \
        else cli_root_dir / DEFAULT_DATA_DIRECTORY_NAME / "symbol-properties" / local_path

    assert any([
        Path(mount["Source"]) == expected_source and
        mount["Target"] == f'/Files/quant-bridge-symbol-map-file'
        for mount in kwargs["mounts"]
    ])


def test_run_lean_mounts_transaction_log_file_from_cli_root() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({"transaction-log": "transaction-log.log"},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    from lean.container import container
    cli_root_dir = container.lean_config_manager.get_cli_root_directory()

    assert any([
        Path(mount["Source"]) == Path(f'{cli_root_dir}/transaction-log.log') and
        mount["Target"] == f'/Files/transaction-log'
        for mount in kwargs["mounts"]
    ])


@pytest.mark.parametrize("in_solution", [True, False])
def test_run_lean_compiles_csharp_project_that_is_part_of_a_solution(in_solution: bool) -> None:
    create_fake_lean_cli_directory()

    if in_solution:
        _generate_file(Path.cwd() / "Solution.sln", """
Microsoft Visual Studio Solution File, Format Version 12.00
# Visual Studio Version 16
VisualStudioVersion = 16.0.31605.126
MinimumVisualStudioVersion = 10.0.40219.1
Project("{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}") = "CSharp Project", "CSharp Project\CSharp Project.csproj", "{E0B7E0A0-0F0B-4F1A-9F0B-0F0B0F0B0F0B}"
EndProject
Global
    GlobalSection(SolutionConfigurationPlatforms) = preSolution
        Debug|Any CPU = Debug|Any CPU
        Release|Any CPU = Release|Any CPU
    EndGlobalSection
    GlobalSection(ProjectConfigurationPlatforms) = postSolution
        {E0B7E0A0-0F0B-4F1A-9F0B-0F0B0F0B0F0B}.Debug|Any CPU.ActiveCfg = Debug|Any CPU
        {E0B7E0A0-0F0B-4F1A-9F0B-0F0B0F0B0F0B}.Debug|Any CPU.Build.0 = Debug|Any CPU
        {E0B7E0A0-0F0B-4F1A-9F0B-0F0B0F0B0F0B}.Release|Any CPU.ActiveCfg = Release|Any CPU
        {E0B7E0A0-0F0B-4F1A-9F0B-0F0B0F0B0F0B}.Release|Any CPU.Build.0 = Release|Any CPU
    EndGlobalSection
    GlobalSection(SolutionProperties) = preSolution
        HideSolutionNode = FALSE
    EndGlobalSection
EndGlobal
        """)

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    root_dir = Path.cwd()
    lean_runner = create_lean_runner(docker_manager)
    lean_runner.run_lean({},
                         "backtesting",
                         root_dir / "CSharp Project" / "Main.cs",
                         root_dir / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    build_command = next((cmd for cmd in kwargs["commands"] if cmd.startswith("dotnet build")), None)
    assert build_command is not None

    project_dir_str = str(root_dir / "CSharp Project")
    # The volume should be mounted at the solution directory, not the project directory
    if in_solution:
        assert str(root_dir) in kwargs["volumes"]
        assert kwargs["volumes"][str(root_dir)]["bind"] == "/LeanCLI"
        assert project_dir_str not in kwargs["volumes"]
    else:
        assert project_dir_str in kwargs["volumes"]
        assert kwargs["volumes"][project_dir_str]["bind"] == "/LeanCLI"
        assert str(root_dir) not in kwargs["volumes"]


def test_lean_runner_parses_device_requests_from_extra_docker_configs() -> None:
    create_fake_lean_cli_directory()

    run_options = {}
    LeanRunner.parse_extra_docker_config(run_options,
                                         {"device_requests": [{"count": -1, "capabilities": [["compute"]]}]})

    assert "device_requests" in run_options

    device_requests = run_options["device_requests"]
    assert len(device_requests) == 1

    device_request: docker.types.DeviceRequest = device_requests[0]
    assert isinstance(device_request, docker.types.DeviceRequest)
    assert device_request.count == -1
    assert (len(device_request.capabilities) == 1 and
            len(device_request.capabilities[0]) == 1 and
            device_request.capabilities[0][0] == "compute")
    assert device_request.driver == ""
    assert device_request.device_ids == []
    assert device_request.options == {}


def test_lean_runner_parses_volumes_from_extra_docker_configs() -> None:
    create_fake_lean_cli_directory()

    run_options = {
        "volumes": {
            "source/path": {
                "bind": "/target/path",
                "mode": "rw"
            }
        }
    }
    LeanRunner.parse_extra_docker_config(run_options,
                                         {"volumes": {"extra/path": {"bind": "/extra/bound/path", "mode": "rw"}}})

    assert "volumes" in run_options

    volumes = run_options["volumes"]
    assert len(volumes) == 2
    assert "source/path" in volumes
    assert "extra/path" in volumes

    existing_volume = volumes["source/path"]
    assert existing_volume["bind"] == "/target/path"
    assert existing_volume["mode"] == "rw"

    new_volume = volumes["extra/path"]
    assert new_volume["bind"] == "/extra/bound/path"
    assert new_volume["mode"] == "rw"


def test_run_lean_passes_device_requests() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({"transaction-log": "transaction-log.log"},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False,
                         extra_docker_config={"device_requests": [{"count": -1, "capabilities": [["compute"]]}]})

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert "device_requests" in kwargs
    assert kwargs["device_requests"] == [docker.types.DeviceRequest(count=-1, capabilities=[["compute"]])]


def test_run_lean_passes_extra_volumes() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({"transaction-log": "transaction-log.log"},
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False,
                         extra_docker_config={"volumes": {"extra/path": {"bind": "/extra/bound/path", "mode": "rw"}}})

    docker_manager.run_image.assert_called_once()
    args, kwargs = docker_manager.run_image.call_args

    assert "volumes" in kwargs
    volumes = kwargs["volumes"]
    assert "extra/path" in volumes
    assert volumes["extra/path"]["bind"] == "/extra/bound/path"
    assert volumes["extra/path"]["mode"] == "rw"


def test_run_lean_mounts_additional_paths() -> None:
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)

    lean_config = {
        "transaction-log": "transaction-log.log",
        "environment": "backtesting",
        "environments": {
            "backtesting": {}
        }
    }
    paths_to_mount = {
        "file-to-mount-key": "../some/path/to/mount/file.json",
        "directory-to-mount-key": "../some/path/to/mount"
    }

    lean_runner.run_lean(lean_config,
                         "backtesting",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False,
                         {},
                         paths_to_mount)

    docker_manager.run_image.assert_called_once()
    _, kwargs = docker_manager.run_image.call_args

    assert "mounts" in kwargs
    mounts = kwargs["mounts"]

    def source_to_target(path):
        return f"/Files/{str(Path(path).name)}"

    def path_is_in_mounts(path):
        return any([mount["Source"] == str(Path(path).resolve()) for mount in mounts])

    def path_is_mounted_in_files(path):
        return any([mount["Target"] == source_to_target(path) for mount in mounts])

    assert all([path_is_in_mounts(path) and path_is_mounted_in_files(path) for path in paths_to_mount.values()])

    # The target paths should have been added to the lean config
    lean_config_path = next((mount["Source"] for mount in mounts if mount["Target"].endswith("config.json")), None)
    assert lean_config_path is not None

    # Read temporal lean config
    with open(lean_config_path, "r") as f:
        import json
        lean_config = json.load(f)

    backtesting_env = lean_config["environments"]["backtesting"]

    assert all([key in backtesting_env and backtesting_env[key] == source_to_target(value)
                for key, value in paths_to_mount.items()])


def test_lean_runner_parses_environment_values_containing_equals_from_extra_docker_configs() -> None:
    run_options = {}
    LeanRunner.parse_extra_docker_config(run_options,
                                         {"environment": ["JAVA_TOOL_OPTIONS=-Dfile.encoding=UTF-8", "TOKEN=abc=="]})

    assert run_options["environment"] == {"JAVA_TOOL_OPTIONS": "-Dfile.encoding=UTF-8", "TOKEN": "abc=="}


def _run_with_environment_config(lean_config: dict):
    create_fake_lean_cli_directory()

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True

    lean_runner = create_lean_runner(docker_manager)
    lean_runner.run_lean(lean_config,
                         "lean-cli",
                         Path.cwd() / "Python Project" / "main.py",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    docker_manager.run_image.assert_called_once()
    return docker_manager.run_image.call_args


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_run_lean_rewrites_localhost_quant_bridge_host_in_selected_environment(host: str) -> None:
    lean_config = {
        "environment": "lean-cli",
        "environments": {"lean-cli": {"quant-bridge-server-host": host}}
    }

    _run_with_environment_config(lean_config)

    assert lean_config["environments"]["lean-cli"]["quant-bridge-server-host"] == "host.docker.internal"


def test_run_lean_mounts_quant_bridge_symbol_map_file_from_selected_environment() -> None:
    lean_config = {
        "environment": "lean-cli",
        "environments": {"lean-cli": {"quant-bridge-symbol-map-file": "quant-bridge-symbol-map.json"}}
    }

    args, kwargs = _run_with_environment_config(lean_config)

    from lean.container import container
    cli_root_dir = container.lean_config_manager.get_cli_root_directory()
    expected_source = cli_root_dir / DEFAULT_DATA_DIRECTORY_NAME / "symbol-properties" / "quant-bridge-symbol-map.json"

    assert any([
        Path(mount["Source"]) == expected_source and
        mount["Target"] == "/Files/quant-bridge-symbol-map-file"
        for mount in kwargs["mounts"]
    ])
    assert lean_config["environments"]["lean-cli"]["quant-bridge-symbol-map-file"] == "/Files/quant-bridge-symbol-map-file"


def test_run_lean_mounts_quant_bridge_symbol_map_file_once_when_set_in_root_and_environment() -> None:
    lean_config = {
        "environment": "lean-cli",
        "quant-bridge-symbol-map-file": "root-symbol-map.json",
        "environments": {"lean-cli": {"quant-bridge-symbol-map-file": "env-symbol-map.json"}}
    }

    args, kwargs = _run_with_environment_config(lean_config)

    from lean.container import container
    cli_root_dir = container.lean_config_manager.get_cli_root_directory()
    expected_source = cli_root_dir / DEFAULT_DATA_DIRECTORY_NAME / "symbol-properties" / "env-symbol-map.json"

    targets = [mount["Target"] for mount in kwargs["mounts"]]
    assert targets.count("/Files/quant-bridge-symbol-map-file") == 1
    assert any(Path(mount["Source"]) == expected_source for mount in kwargs["mounts"])
    assert lean_config["quant-bridge-symbol-map-file"] == "/Files/quant-bridge-symbol-map-file"
    assert lean_config["environments"]["lean-cli"]["quant-bridge-symbol-map-file"] == "/Files/quant-bridge-symbol-map-file"


@pytest.mark.parametrize("no_warn,expected_codes", [("<NoWarn />", "MSB3277"),
                                                    ("<NoWarn></NoWarn>", "MSB3277"),
                                                    ("<NoWarn>CS0618;CS1998</NoWarn>", "MSB3277%3BCS0618%3BCS1998")])
def test_run_lean_inherits_no_warn_codes_from_csharp_project(no_warn: str, expected_codes: str) -> None:
    create_fake_lean_cli_directory()

    project_dir = Path.cwd() / "CSharp Project"
    _generate_file(project_dir / "CSharp Project.csproj", f"""
<Project Sdk="Microsoft.NET.Sdk">
    <PropertyGroup>
        <TargetFramework>{DEFAULT_LEAN_DOTNET_FRAMEWORK}</TargetFramework>
        {no_warn}
    </PropertyGroup>
</Project>
    """)

    docker_manager = mock.Mock()
    docker_manager.run_image.return_value = True
    docker_manager.get_image_label.return_value = DEFAULT_LEAN_DOTNET_FRAMEWORK

    lean_runner = create_lean_runner(docker_manager)

    lean_runner.run_lean({},
                         "backtesting",
                         project_dir / "Main.cs",
                         Path.cwd() / "output",
                         ENGINE_IMAGE,
                         None,
                         False,
                         False)

    build_command = next(cmd for cmd in docker_manager.run_image.call_args.kwargs["commands"]
                         if cmd.startswith("dotnet build"))

    assert build_command.endswith(f";NoWarn={expected_codes}'")
