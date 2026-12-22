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
from tempfile import TemporaryDirectory
from typing import List, Optional, Tuple
from lean.components.api.api_client import APIClient
from lean.components.config.project_config_manager import ProjectConfigManager
from lean.components.util.library_manager import LibraryManager
from lean.components.util.logger import Logger
from lean.components.util.platform_manager import PlatformManager
from lean.components.util.project_manager import ProjectManager
from lean.models.api import QCProject, QCLanguage, QCProjectLibrary
from lean.components.util.organization_manager import OrganizationManager
from lean.models.errors import RequestFailedError
from lean.models.utils import LeanLibraryReference
from lean.models.encryption import ActionType
from lean.components.config.storage import safe_save
from lean.constants import CLOUD_ASSIGNED_NAME_KEY

class PullManager:
    """The PullManager class is responsible for synchronizing cloud projects to the local drive."""

    def __init__(self,
                 logger: Logger,
                 api_client: APIClient,
                 project_manager: ProjectManager,
                 project_config_manager: ProjectConfigManager,
                 library_manager: LibraryManager,
                 platform_manager: PlatformManager,
                 organization_manager: OrganizationManager) -> None:
        """Creates a new PullManager instance.

        :param logger: the logger to use when printing messages
        :param api_client: the APIClient instance to use when communicating with the cloud
        :param project_manager: the ProjectManager instance to use when creating new projects
        :param project_config_manager: the ProjectConfigManager instance to use
        :param library_manager: the LibraryManager instance to use when updating library references
        :param platform_manager: the PlatformManager used when checking which operating system is in use
        """
        self._logger = logger
        self._api_client = api_client
        self._project_manager = project_manager
        self._project_config_manager = project_config_manager
        self._library_manager = library_manager
        self._platform_manager = platform_manager
        self._organization_manager = organization_manager
        self._last_file = None

    def _get_libraries(self, project: QCProject,
                       seen_projects: List[int] = None) -> Tuple[List[QCProject], List[QCProjectLibrary]]:
        """Gets the libraries referenced by the given project.

        :return: two lists including the libraries referenced by the project.
            The first one containing the library projects that could be fetched and
            the second list containing the libraries that could not be fetched because the user has no access to them.
        """
        if seen_projects is None:
            seen_projects = [project.projectId]

        libraries = []
        inaccessible_libraries = []
        for library in project.libraries:
            if library.projectId in seen_projects:
                continue

            if not library.access:
                inaccessible_libraries.append(library)
                continue

            seen_projects.append(library.projectId)

            try:
                library_project = self._api_client.projects.get(library.projectId, project.organizationId)
            except RequestFailedError:
                # the library could not be fetched, probably because it was deleted
                inaccessible_libraries.append(library)
                continue

            libraries.append(library_project)

            libraries_for_library, inaccessible_libs_for_library = self._get_libraries(library_project, seen_projects)
            libraries.extend(libraries_for_library)
            inaccessible_libraries.extend(inaccessible_libs_for_library)

        return libraries, inaccessible_libraries

    def pull_projects(self, projects_to_pull: List[QCProject], all_cloud_projects: Optional[List[QCProject]] = None, encryption_action: Optional[ActionType]=None, encryption_key: Optional[Path]=None) -> None:
        """Pulls the given projects from the cloud to the local drive.

        This will also pull libraries referenced by the project.

        :param projects_to_pull: the cloud projects that need to be pulled
        :param all_cloud_projects: all the projects available in the cloud
        """
        if all_cloud_projects is not None:
            projects, inaccessible_libraries = self._project_manager.get_cloud_projects_libraries(all_cloud_projects,
                                                                                               projects_to_pull)
            projects_to_pull.extend(projects)
        else:
            inaccessible_libraries = []
            for project in projects_to_pull:
                projects, libs_not_found = self._get_libraries(project, [p.projectId for p in projects_to_pull])
                projects_to_pull.extend(projects)
                inaccessible_libraries.extend(libs_not_found)

        for library in inaccessible_libraries:
            # let's build the right message, either the user has no access to the library or it may have been deleted
            projects_referencing_library = [p for p in projects_to_pull
                                            if any(lib.projectId == library.projectId for lib in p.libraries)]
            if len(projects_referencing_library) == 1:
                projects_str = f"project '{projects_referencing_library[0].name}'"
            else:
                joined_projects = ", ".join([f"''{p.name}''" for p in projects_referencing_library])
                projects_str = f"projects {joined_projects}"

            if library.access:
                reason = "The library might haven been deleted but the project still references it."
            else:
                reason = f"You don't have access to the library. " \
                         f"Please ask '{library.ownerName}' to add you as a collaborator to the project "\
                         f"in order to pull it."
            self._logger.warn(f"Cannot pull library '{library.libraryName}', which is referenced by {projects_str}. "
                              + reason)

        projects_to_pull = sorted(projects_to_pull, key=lambda p: p.name)
        projects_with_paths = []

        for index, project in enumerate(projects_to_pull, start=1):
            try:
                self._logger.info(f"[{index}/{len(projects_to_pull)}] Pulling '{project.name}'")
                projects_with_paths.append((project, self._pull_project(project, encryption_action, encryption_key)))
            except Exception as ex:
                from traceback import format_exc
                self._logger.debug(format_exc().strip())
                if self._last_file is not None:
                    self._logger.warn(
                        f"Cannot pull '{project.name}' (id {project.projectId}, failed on {self._last_file}): {ex}")
                else:
                    self._logger.warn(f"Cannot pull '{project.name}' (id {project.projectId}): {ex}")

        self._update_local_library_references(projects_with_paths)

    def _pull_project(self, project: QCProject, encryption_action: Optional[ActionType], encryption_key: Optional[Path]) -> Path:
        """Pulls a single project from the cloud to the local drive.

        Raises an error with a descriptive message if the project cannot be pulled.

        :param project: the cloud project to pull
        :return the actual local path of the project
        """
        local_project_path = self._project_manager.get_local_project_path(project.name, project.projectId,
                                                                          allow_corrupted=True)
        local_project_name = local_project_path.relative_to(Path.cwd()).as_posix()
        # Check if cloud project has invalid name, if so update it and inform user.
        if local_project_name != project.name:
            # update project name in cloud
            self._api_client.projects.update(project.projectId, **{"name": local_project_name})
            self._logger.info(f"Renamed project in cloud from '{project.name}' to '{local_project_name}'")
            project.name = local_project_name

        # rename project on disk if we find a directory with the old name (invalid/renamed name)
        # only check for old directory if expected directory does not exist
        if not local_project_path.exists():
            project_path_on_disk = self._project_manager.try_get_project_path_by_cloud_id(project.projectId)
            if project_path_on_disk:
                project_name_on_disk = project_path_on_disk.relative_to(Path.cwd()).as_posix()
                if project_name_on_disk != project.name:
                    self._project_manager.rename_project_and_contents(project_path_on_disk, Path.cwd() / project.name)

                    # a key stored inside the project directory moved together with it
                    renamed_config = self._project_config_manager.get_project_config(local_project_path)
                    configured_key = renamed_config.get("encryption-key-path", None)
                    if configured_key is not None:
                        moved_key = self._project_manager.get_path_after_project_rename(Path(configured_key),
                                                                                       project_path_on_disk,
                                                                                       local_project_path)
                        if moved_key != Path(configured_key):
                            renamed_config.set("encryption-key-path", str(moved_key))
                    if encryption_key is not None:
                        encryption_key = self._project_manager.get_path_after_project_rename(encryption_key,
                                                                                            project_path_on_disk,
                                                                                            local_project_path)

        project_config = self._project_config_manager.get_project_config(local_project_path)
        local_encryption_state = project_config.get("encrypted", False)
        local_encryption_key = project_config.get("encryption-key-path", None)
        if local_encryption_key is not None:
            local_encryption_key = Path(local_encryption_key)
        # Handle mismatch cases
        from lean.components.util.encryption_helper import validate_key_and_encryption_state_for_cloud_project
        validate_key_and_encryption_state_for_cloud_project(project, local_encryption_state, encryption_key, local_encryption_key, self._logger)

        # Pull the cloud files to the local drive
        self._pull_files(project, local_project_path, encryption_action, encryption_key)

        # Update the local project config with the latest details
        project_config = self._project_config_manager.get_project_config(local_project_path)
        project_config.set("cloud-id", project.projectId)
        project_config.set("algorithm-language", project.language.name)
        project_config.set("parameters", {parameter.key: parameter.value for parameter in project.parameters})
        project_config.set("description", project.description)
        project_config.set("organization-id", project.organizationId)
        project_config.set("python-venv", project.leanEnvironment)
        if encryption_key:
            project_config.set("encrypted", encryption_action == ActionType.ENCRYPT)
            if encryption_action == ActionType.ENCRYPT:
                project_config.set("encryption-key-path", str(encryption_key))
            else:
                project_config.delete("encryption-key-path")
        else:
            project_config.set('encrypted', project.encrypted)

        if not project.leanPinnedToMaster:
            project_config.set("lean-engine", project.leanVersionId)
        else:
            project_config.delete("lean-engine")

        if project_config.has(CLOUD_ASSIGNED_NAME_KEY):
            project_config.delete(CLOUD_ASSIGNED_NAME_KEY)

        return local_project_path

    def _pull_files(self, project: QCProject, local_project_path: Path, encryption_action: Optional[ActionType], encryption_key: Optional[Path]) -> None:
        """Pull the files of a single project.

        :param project: the cloud project of which the files need to be pulled
        :param local_project_path: the path to the local project directory
        """
        if not local_project_path.exists():
            self._project_manager.create_new_project(local_project_path, project.language)

        cloud_files = self._api_client.files.get_all(project.projectId)
        if encryption_key:
            from lean.components.util.encryption_helper import get_appropriate_files_from_cloud_project
            organization_id = self._organization_manager.try_get_working_organization_id()
            cloud_files = get_appropriate_files_from_cloud_project(project, cloud_files, encryption_key, organization_id, encryption_action)

        resolved_project_path = local_project_path.resolve()
        files_to_pull = []
        names_by_path = {}
        case_sensitive = None

        for cloud_file in cloud_files:
            self._last_file = cloud_file.name

            if cloud_file.isLibrary:
                continue

            local_file_path: Optional[Path] = None
            if "\\" not in cloud_file.name and "\x00" not in cloud_file.name and not Path(cloud_file.name).anchor:
                try:
                    candidate = resolved_project_path / cloud_file.name
                    resolved_candidate = candidate.resolve()
                    resolved_parent = candidate.parent.resolve()
                    if (resolved_candidate != resolved_project_path
                            and resolved_candidate.is_relative_to(resolved_project_path)
                            and resolved_parent.is_relative_to(resolved_project_path)
                            and candidate.name not in ("", ".", "..")):
                        local_file_path = resolved_parent / candidate.name
                except (OSError, ValueError, RuntimeError):
                    pass

            if local_file_path is None:
                self._logger.warn(
                    f"Skipping file with invalid path '{cloud_file.name}' in project '{project.name}'")
                continue

            # Check before updating either file, including when one already exists locally.
            # lower() rather than casefold(): casefold() maps 'ß' to 'ss', which file systems keep apart
            key = str(local_file_path).lower()
            previous = names_by_path.setdefault(key, cloud_file.name)
            if previous != cloud_file.name:
                # Case sensitivity depends on the destination volume, not just the OS.
                if case_sensitive is None:
                    with TemporaryDirectory(dir=resolved_project_path, prefix="lean-case-") as probe:
                        directory = Path(probe)
                        case_sensitive = not directory.with_name(directory.name.swapcase()).exists()
                if not case_sensitive:
                    raise ValueError(f"Cloud files '{previous}' and '{cloud_file.name}' differ only in case, which the "
                                     "local filesystem can't tell apart. Rename one of them in the cloud")

            files_to_pull.append((cloud_file, local_file_path))

        for cloud_file, local_file_path in files_to_pull:
            self._last_file = cloud_file.name

            # Skip if the local file already exists with the correct content
            if local_file_path.exists():
                if local_file_path.read_text(encoding="utf-8").strip() == cloud_file.content.strip():
                    self._project_manager.update_last_modified_time(local_file_path, cloud_file.modified)
                    continue

            local_file_path.parent.mkdir(parents=True, exist_ok=True)

            # Make sure we always work with unix line endings in memory,
            # so they can be properly translated to the local OS line endings when writing to disk.
            content = cloud_file.content.replace("\r\n", "\n")
            if content != "" and not content.endswith("\n"):
                content += "\n"
            safe_save(content, local_file_path)

            self._project_manager.update_last_modified_time(local_file_path, cloud_file.modified)
            self._logger.info(f"Successfully pulled '{project.name}/{cloud_file.name}'")

        self._last_file = None
        self._project_manager.update_last_modified_time(local_project_path, project.modified)

    def _add_local_library_references_to_project(self, project_dir: Path, cloud_libraries_paths: List[Path]) -> None:
        if len(cloud_libraries_paths) > 0:
            self._logger.info(f"Adding/updating local library references to project {project_dir.name}")

        for i, library_dir in enumerate(cloud_libraries_paths, start=1):
            self._logger.info(f"[{i}/{len(cloud_libraries_paths)}] Adding/updating local library "
                              f"{library_dir.name} reference to project {project_dir.name}")
            # Add library references without restoring. It will be done after all lib references have been updated
            self._library_manager.add_lean_library_to_project(project_dir, library_dir, True)

    def _remove_local_library_references_from_project(self,
                                                      project_dir: Path,
                                                      cloud_libraries_paths: List[Path]) -> None:

        project_config = self._project_config_manager.get_project_config(project_dir)
        local_libraries = project_config.get("libraries") or []
        cloud_library_relative_paths = [library_dir.relative_to(Path.cwd()) for library_dir in cloud_libraries_paths]
        libraries_to_remove = [LeanLibraryReference(**library_reference)
                               for library_reference in local_libraries
                               if Path(library_reference["path"]) not in cloud_library_relative_paths]

        if len(libraries_to_remove) > 0:
            self._logger.info(f"Removing local library references from project {project_dir.name}")

        for i, library_reference in enumerate(libraries_to_remove, start=1):
            self._logger.info(f"[{i}/{len(libraries_to_remove)}] Removing local library "
                              f"{library_reference.name} reference from project {project_dir.name}")
            # Remove library references without restoring. It will be done after all lib references have been updated
            self._library_manager.remove_lean_library_from_project(project_dir,
                                                                   Path.cwd() / library_reference.path,
                                                                   True)

    def _update_local_library_references(self, projects: List[Tuple[QCProject, Path]]) -> None:
        for project, path in projects:
            libraries = [library.projectId for library in project.libraries]
            cloud_libraries_paths = [library_path for library, library_path in projects
                                     if library.projectId in libraries]

            # Add cloud library references to local config
            self._add_local_library_references_to_project(path, cloud_libraries_paths)

            # Remove library references locally if they were removed in the cloud
            self._remove_local_library_references_from_project(path, cloud_libraries_paths)

            # Only pulled libraries are referenced, as a push uploads a referenced library and would delete cloud files
            # a failed pull didn't write. When none of the cloud project's libraries were pulled, the config is left
            # without libraries, like after a first pull, so the next push keeps them in the cloud project
            if len(libraries) > 0 and len(cloud_libraries_paths) == 0:
                self._project_config_manager.get_project_config(path).delete("libraries")

            # Restore the project to automatically enable local auto-complete
            try:
                self._restore_project(project, path)
            except RuntimeWarning as e:
                self._logger.info(e)

    def _restore_project(self, project: QCProject, project_dir: Path) -> None:
        if project.language != QCLanguage.CSharp:
            return

        project_csproj_file = self._project_manager.get_csproj_file_path(project_dir)
        self._project_manager.try_restore_csharp_project(project_csproj_file)
