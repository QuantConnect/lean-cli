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
from typing import Any, Dict, List, Optional

from lean.components.config.storage import Storage, parse_json
from lean.components.util.xml_manager import XMLManager
from lean.constants import PROJECT_CONFIG_FILE_NAME
from lean.models.api import QCLanguage
from lean.models.utils import CSharpLibrary


class ProjectConfigManager:
    """The ProjectConfigManager class manages the configuration of a single project."""

    def __init__(self, xml_manager: XMLManager) -> None:
        """Creates a new ProjectConfigManager instance.

        :param xml_manager: the XMLManager instance to use when parsing XML files
        """
        self._xml_manager = xml_manager

    def try_get_project_config(self, project_directory: Path) -> Storage:
        """Returns a Storage instance to get/set the configuration for a project.

        :param project_directory: the path to the project to retrieve the configuration of
        :return: the Storage instance containing the project-specific configuration of the given project
        """
        if self.get_project_config(project_directory).file.exists():
            return Storage(str(project_directory / PROJECT_CONFIG_FILE_NAME), delete_if_unreadable=False)
        else:
            return False

    def get_project_config(self, project_directory: Path) -> Storage:
        """Returns a Storage instance to get/set the configuration for a project.

        :param project_directory: the path to the project to retrieve the configuration of
        :return: the Storage instance containing the project-specific configuration of the given project
        """
        # A project's config.json is edited by hand, so one that can't be read is reported instead of deleted
        return Storage(str(project_directory / PROJECT_CONFIG_FILE_NAME), delete_if_unreadable=False)

    def try_read_project_config(self, project_directory: Path) -> Optional[Dict[str, Any]]:
        """Reads a project's configuration file as a dictionary without modifying any file.

        Storage raises for files it can't parse, such as another app's config.json, so this reads the file directly.

        :param project_directory: the path to the directory that may contain a project
        :return: the parsed configuration dictionary, or None if the directory has no valid JSON object configuration
        """
        try:
            project_config = parse_json((project_directory / PROJECT_CONFIG_FILE_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(project_config, dict):
            return None
        return project_config

    def try_get_cloud_id(self, project_directory: Path) -> Optional[int]:
        """Returns the cloud id in a project's configuration, without changing any file.

        Storage raises for files it can't parse, such as another app's config.json, so this reads the file directly.

        :param project_directory: the path to the directory that may contain a project
        :return: the cloud id of the project, or None if the directory has no project configuration with one
        """
        project_config = self.try_read_project_config(project_directory)
        return project_config.get("cloud-id") if project_config is not None else None

    def is_project_directory(self, project_directory: Path) -> bool:
        """Returns whether the directory has a Lean project configuration without modifying any file.

        :param project_directory: the path to the directory that may contain a Lean project
        :return: True if the directory's config.json declares a valid Lean language or a positive integer cloud id
        """
        config = self.try_read_project_config(project_directory)
        if config is None:
            return False
        language = config.get("algorithm-language")
        cloud_id = config.get("cloud-id")
        return (
            (isinstance(language, str) and language in QCLanguage.__members__) or
            (isinstance(cloud_id, int) and not isinstance(cloud_id, bool) and cloud_id > 0)
        )

    def get_local_id(self, project_directory: Path) -> int:
        """Returns the local id of a project.

        Every Lean CLI project has a unique local id, regardless of whether the project is synchronized with the cloud.

        :param project_directory: the path to the project to retrieve the local id of
        :return: the local id of the given project
        """
        project_config = self.get_project_config(project_directory)

        if project_config.has("local-id"):
            return project_config.get("local-id")

        from random import randint
        project_id = randint(100_000_000, 999_999_999)
        project_config.set("local-id", project_id)

        return project_id

    def get_project_id_from_project_config(self, project_directory: Path) -> int:
        """
        Resolves the project ID from the configuration.

        Args:
            project_directory (Path): The directory of the project. If None,
                                      it indicates the directory is unavailable.

        Returns:
            int: Returns the 'cloud-id' if available and the project it refers to still exists in the cloud.
                 Otherwise returns the negative of 'local-id'.
                 If neither is found nor if project_directory is None, returns -1.
        """
        if project_directory is None:
            return -1

        project_config = self.get_project_config(project_directory)

        cloud_id = project_config.get("cloud-id")
        if cloud_id is not None and self._cloud_project_exists(cloud_id):
            return cloud_id

        return -abs(int(project_config.get("local-id", 1)))

    def _cloud_project_exists(self, cloud_id: int) -> bool:
        """Returns whether a project still exists in the cloud.

        A 'cloud-id' left behind by a project that no longer exists in the cloud identifies nothing,
        and neither does one this user cannot reach, so it cannot be used as the id of the project that runs.

        :param cloud_id: the cloud id to look up
        :return: True if the cloud project exists, False if it does not or if it could not be looked up
        """
        from lean.container import container

        try:
            organization_id = container.organization_manager.try_get_working_organization_id()
            container.api_client.projects.get(cloud_id, organization_id)
            return True
        except Exception as e:
            container.logger.debug(f"ProjectConfigManager._cloud_project_exists(): cloud project {cloud_id} "
                                   f"is unavailable, falling back to the local id: {e}")
            return False

    def get_latest_live_directory(self, project_directory: Path) -> Path:
        """Returns the path of the latest live directory.

        :param project_directory: the path to the project to retrieve the local id of
        :return: the path of the latest live directory
        """
        live_root_dir = project_directory / "live"
        if not live_root_dir.is_dir():
            raise ValueError(f"live directory {live_root_dir} is not a directory")

        for live_dir in sorted(list(live_root_dir.iterdir()), reverse=True):
            if not (live_dir / "log.txt").is_file():
                continue
            return live_dir

        raise ValueError("live directory with log.txt not found")


    def get_csharp_libraries(self, project_directory: Path) -> List[CSharpLibrary]:
        """Returns the custom C# libraries in a project.

        :param project_directory: the path to the project to retrieve the C# libraries of
        :return: a list containing the information of all PackageReferences in the project's .csproj file, if any
        """
        csproj_file = next((p for p in project_directory.iterdir() if p.name.endswith(".csproj")), None)
        if csproj_file is None:
            return []

        libraries = []
        csproj_tree = self._xml_manager.parse(csproj_file.read_text(encoding="utf-8"))

        for package_reference in csproj_tree.findall(".//PackageReference"):
            name = package_reference.get("Include", None)
            version = package_reference.get("Version", None)

            if name is not None and version is not None:
                libraries.append(CSharpLibrary(name=name, version=version))

        return libraries
