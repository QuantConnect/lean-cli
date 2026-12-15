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
from functools import partial
from typing import Any, List, Dict, Optional, Set

from lean.components.api.api_client import APIClient
from lean.components.config.lean_config_manager import LeanConfigManager
from lean.components.config.project_config_manager import ProjectConfigManager
from lean.components.config.storage import Storage
from lean.components.util.logger import Logger
from lean.components.util.library_manager import LibraryManager
from lean.components.util.organization_manager import OrganizationManager
from lean.components.util.project_manager import ProjectManager
from lean.constants import CLOUD_ASSIGNED_NAME_KEY
from lean.models.api import QCLanguage, QCProject
from lean.models.utils import LeanLibraryReference
from lean.models.encryption import ActionType
from lean.models.errors import RequestFailedError

class PushManager:
    """The PushManager class is responsible for synchronizing local projects to the cloud."""

    def __init__(self,
                 logger: Logger,
                 api_client: APIClient,
                 project_manager: ProjectManager,
                 project_config_manager: ProjectConfigManager,
                 library_manager: LibraryManager,
                 organization_manager: OrganizationManager,
                 lean_config_manager: LeanConfigManager) -> None:
        """Creates a new PushManager instance.

        :param logger: the logger to use when printing messages
        :param api_client: the APIClient instance to use when communicating with the cloud
        :param project_manager: the ProjectManager to use when looking for certain projects
        :param project_config_manager: the ProjectConfigManager instance to use
        :param library_manager: the LibraryManager to use when updating library references
        :param organization_manager: the OrganizationManager instance to use
        :param lean_config_manager: the LeanConfigManager to get the CLI root directory from
        """
        self._logger = logger
        self._api_client = api_client
        self._project_manager = project_manager
        self._project_config_manager = project_config_manager
        self._library_manager = library_manager
        self._organization_manager = organization_manager
        self._lean_config_manager = lean_config_manager
        self._cloud_projects = []
        # Where each pushed project is after its push, which renames directories whose name is not valid locally or in the cloud
        self.pushed_project_paths: Dict[Path, Path] = {}

    def push_project(self, project: Path, encryption_action: Optional[ActionType]=None, encryption_key: Optional[Path]=None, force: Optional[bool]=False) -> None:
        """Pushes the given project from the local drive to the cloud.

        It will also push every library referenced by the project and add or remove references.

        :param project: path to the directory containing the local project that needs to be pushed
        """
        libraries = self._project_manager.get_project_libraries(project)
        self.push_projects([project], libraries, encryption_action, encryption_key, force)

    def push_projects(self, projects_to_push: List[Path], associated_libraries_to_push: Optional[List[Path]]=[], encryption_action: Optional[ActionType]=None, encryption_key: Optional[Path]=None, force: Optional[bool]=False) -> bool:
        """Pushes the given projects from the local drive to the cloud.

        It will also push every library referenced by each project and add or remove references.

        :param projects_to_push: a list of directories containing the local projects that need to be pushed
        :return: True if every project and library was pushed, False if any of them could not be pushed
        """
        all_projects_to_push = associated_libraries_to_push + projects_to_push

        if len(all_projects_to_push) == 0:
            return True

        all_pushed = True

        organization_id = self._organization_manager.try_get_working_organization_id()

        cwd = Path.cwd().resolve()
        has_current_directory = any(path.resolve() == cwd for path in all_projects_to_push)
        used_names: Optional[Set[str]] = None
        if has_current_directory:
            # Push shallower projects before nested ones so cwd's name is resolved before any child checks for collisions
            all_projects_to_push = associated_libraries_to_push + sorted(
                projects_to_push,
                key=lambda p: (len(p.resolve().parts), p.resolve().as_posix())
            )
            used_names = set()
            try:
                cwd_local_name = self._get_project_relative_path(cwd, use_cli_root=True).as_posix()
                used_names.add(cwd_local_name.casefold())
                cwd_assigned_name = self._get_assigned_cloud_name(
                    self._project_config_manager.get_project_config(cwd),
                    cwd_local_name
                )
                if cwd_assigned_name is not None:
                    used_names.add(cwd_assigned_name.casefold())
            except Exception:
                pass

        for index, path in enumerate(all_projects_to_push, start=1):

            # Check if it's an associated library to push, we don't encrypt those.
            encryption_action_value = encryption_action if path not in associated_libraries_to_push else None
            encryption_key_value = encryption_key if path not in associated_libraries_to_push else None
            is_current_directory = path.resolve() == cwd
            if is_current_directory:
                relative_path = Path(".")
            else:
                relative_path = path.relative_to(Path.cwd())
            use_cli_root_name = is_current_directory or (
                used_names is not None and relative_path.as_posix().casefold() in used_names
            )
            try:
                if use_cli_root_name:
                    relative_path = self._get_project_relative_path(path, use_cli_root=True)
                self._logger.info(f"[{index}/{len(all_projects_to_push)}] Pushing '{relative_path}'")
                self.pushed_project_paths[path] = self._push_project(path, organization_id, encryption_action_value,
                                                                     encryption_key_value, force=force,
                                                                     use_cli_root_name=use_cli_root_name,
                                                                     used_names=used_names)
            except Exception as ex:
                from traceback import format_exc
                self._logger.debug(format_exc().strip())
                self._logger.warn(f"Cannot push '{relative_path}': {ex}")
                if "write permission" in str(ex).lower():
                    self._logger.info("Please pull any required changes and push with --force")
                all_pushed = False

        return all_pushed

    def _get_local_libraries_cloud_ids(self, project_dir: Path) -> List[int]:
        project_config = self._project_config_manager.get_project_config(project_dir)

        libraries_in_config = project_config.get("libraries", [])
        library_paths = []
        renamed_library_found = False
        for library in libraries_in_config:
            library_path = LeanLibraryReference(**library).path.expanduser().resolve()
            pushed_library_path = self.pushed_project_paths.get(library_path, library_path)
            if pushed_library_path != library_path:
                # The library was renamed when it was pushed before this project, so the reference follows it
                library.update(LeanLibraryReference(name=pushed_library_path.name,
                                                    path=pushed_library_path.relative_to(Path.cwd()))
                               .model_dump(mode="json"))
                self._library_manager.add_csharp_library_to_csproj(project_dir, pushed_library_path)
                renamed_library_found = True
            library_paths.append(pushed_library_path)

        if renamed_library_found:
            project_config.set("libraries", libraries_in_config)

        local_libraries_cloud_ids = [int(self._project_config_manager.get_project_config(path).get("cloud-id", None))
                                     for path in library_paths]

        return local_libraries_cloud_ids

    def _get_assigned_cloud_name(self, project_config: Storage, local_name: str) -> Optional[str]:
        """Returns the persisted cloud-assigned name when the project still matches its recorded cloud id and local path."""
        cloud_id = project_config.get("cloud-id")
        assigned = project_config.get(CLOUD_ASSIGNED_NAME_KEY)
        if (cloud_id is not None and
                isinstance(assigned, dict) and
                assigned.get("cloud-id") == cloud_id and
                assigned.get("local-name") == local_name and
                isinstance(assigned.get("cloud-name"), str)):
            return assigned["cloud-name"]
        return None

    def _get_project_relative_path(self, project_path: Path, use_cli_root: bool = False) -> Path:
        """Returns the path of a project relative to the working directory, or the CLI root when requested or when it is the working directory.

        :param project_path: the path to the local project directory
        :param use_cli_root: whether to compute the path relative to the Lean CLI root directory
        :return: the relative path of the project
        """
        resolved_project_path = project_path.resolve()
        if not use_cli_root and resolved_project_path != Path.cwd().resolve():
            return project_path.relative_to(Path.cwd())

        cli_root_dir = self._lean_config_manager.get_cli_root_directory().resolve()
        relative_path = resolved_project_path.relative_to(cli_root_dir)
        if relative_path == Path("."):
            raise RuntimeError("the project directory cannot be the Lean CLI root directory")
        return relative_path

    def _push_project(self, project_path: Path, organization_id: str, encryption_action: Optional[ActionType],
                      encryption_key: Optional[Path], force: Optional[bool], suggested_rename_path: Path = None,
                      use_cli_root_name: bool = False, used_names: Optional[Set[str]] = None) -> Path:
        """Pushes a single local project to the cloud.

        Raises an error with a descriptive message if the project cannot be pushed.

        :param project_path: the local project to push
        :param organization_id: the id of the organization to push the project to
        :param suggested_rename_path: the path to move the project to.
        :param use_cli_root_name: whether to name the project relative to the Lean CLI root without moving it locally
        :param used_names: case-folded cloud names already claimed by projects in the current batch
        :return: the path of the pushed project, which differs from project_path when the push renamed it
        """

        is_current_directory = project_path.resolve() == Path.cwd().resolve()
        use_cli_root_name = use_cli_root_name or is_current_directory
        local_name = self._get_project_relative_path(project_path, use_cli_root=use_cli_root_name).as_posix()
        project_name = local_name

        project_config = self._project_config_manager.get_project_config(project_path)
        cloud_id = project_config.get("cloud-id")
        local_encryption_state = project_config.get("encrypted", False)
        local_encryption_key = project_config.get("encryption-key-path", None)
        if local_encryption_key is not None:
            local_encryption_key = Path(local_encryption_key)

        # without a key, the encrypted files would be pushed as plain source and the cloud project's encryption turned off
        if local_encryption_state and encryption_key is None and local_encryption_key is None:
            raise RuntimeError("its files are encrypted and it has no encryption key. "
                               "Push it with --encrypt --key to keep the cloud project encrypted, or --decrypt --key to decrypt it")

        # check if project name is valid or if rename is required
        expected_correct_project_path = project_path
        if not use_cli_root_name:
            potential_new_name = project_name
            if suggested_rename_path and suggested_rename_path != project_path:
                potential_new_name = suggested_rename_path.relative_to(Path.cwd()).as_posix()

            if cloud_id is not None:
                expected_correct_project_path = self._project_manager.get_local_project_path(potential_new_name, cloud_id,
                                                                                             source_path=project_path)
            else:
                local_id = self._project_config_manager.get_local_id(project_path)
                expected_correct_project_path = self._project_manager.get_local_project_path(potential_new_name, None, local_id,
                                                                                             source_path=project_path)
        if expected_correct_project_path != project_path:
            # rename project
            valid_project_name = expected_correct_project_path.relative_to(Path.cwd()).as_posix()
            self._logger.info(f"Renaming '{project_name}' to '{valid_project_name}'")
            self._project_manager.rename_project_and_contents(project_path, expected_correct_project_path)
            old_project_path = project_path
            project_path = expected_correct_project_path
            local_name = valid_project_name
            project_name = valid_project_name
            project_config = self._project_config_manager.get_project_config(project_path)

            # a key stored inside the project directory moved together with it
            if local_encryption_key is not None:
                moved_key = self._project_manager.get_path_after_project_rename(local_encryption_key, old_project_path, project_path)
                if moved_key != local_encryption_key:
                    local_encryption_key = moved_key
                    project_config.set("encryption-key-path", str(moved_key))
            if encryption_key is not None:
                encryption_key = self._project_manager.get_path_after_project_rename(encryption_key, old_project_path, project_path)

            if used_names is not None and project_name.casefold() in used_names:
                use_cli_root_name = True
                local_name = self._get_project_relative_path(project_path, use_cli_root=True).as_posix()
                project_name = local_name

        # Find the cloud project to push the files to
        assigned_cloud_name = None
        if cloud_id is not None:
            # Project has cloud id which matches cloud project, update cloud project
            cloud_project = self._get_cloud_project(cloud_id, organization_id)
            assigned_cloud_name = self._get_assigned_cloud_name(project_config, local_name)
            if assigned_cloud_name is not None:
                project_name = cloud_project.name
        else:
            # Project has invalid cloud id or no cloud id at all, create new cloud project
            cloud_project = self._api_client.projects.create(project_name,
                                                             QCLanguage[project_config.get("algorithm-language")],
                                                             organization_id)
            project_config.set("cloud-id", cloud_project.projectId)
            project_config.set("organization-id", cloud_project.organizationId)

            if cloud_project.name != project_name:
                self._logger.info(f"Received new name '{cloud_project.name}' for project '{project_name}' from QuantConnect.com")
                if not use_cli_root_name:
                    # cloud project name was changed. Repeat steps to validate the new name locally.
                    return self._push_project(project_path, organization_id, encryption_action, encryption_key, force,
                                              Path.cwd() / cloud_project.name, used_names=used_names)
                project_name = cloud_project.name
                assigned_cloud_name = cloud_project.name
                project_config.set(CLOUD_ASSIGNED_NAME_KEY, {
                    "cloud-id": cloud_project.projectId,
                    "local-name": local_name,
                    "cloud-name": cloud_project.name
                })

            self._cloud_projects.append(cloud_project)
            organization_message_part = f" in organization '{organization_id}'" if organization_id is not None else ""
            self._logger.info(f"Successfully created cloud project '{cloud_project.name}'{organization_message_part}")

        if used_names is not None:
            used_names.add(local_name.casefold())
            used_names.add(project_name.casefold())

        # Handle mismatch cases
        from lean.components.util.encryption_helper import validate_key_and_encryption_state_for_cloud_project
        validate_key_and_encryption_state_for_cloud_project(cloud_project, local_encryption_state, encryption_key, local_encryption_key, self._logger)
        if local_encryption_state == True and encryption_key is None and local_encryption_key is not None:
            encryption_key = local_encryption_key
            encryption_action = ActionType.ENCRYPT if local_encryption_state else ActionType.DECRYPT
        # Finalize pushing by updating locally modified metadata, files and libraries
        self._push_metadata(project_path, project_name, cloud_project, encryption_action, encryption_key, force)

        if project_name == local_name and project_config.has(CLOUD_ASSIGNED_NAME_KEY):
            self._project_config_manager.get_project_config(project_path).delete(CLOUD_ASSIGNED_NAME_KEY)
        elif assigned_cloud_name is not None and project_name != assigned_cloud_name:
            self._project_config_manager.get_project_config(project_path).set(CLOUD_ASSIGNED_NAME_KEY, {
                "cloud-id": cloud_project.projectId,
                "local-name": local_name,
                "cloud-name": project_name
            })

        return project_path

    def _get_files(self, project: Path, encryption_action: Optional[ActionType], encryption_key: Optional[Path]) -> List[Dict[str, str]]:
        """Pushes the files of a local project to the cloud.

        :param project: the local project to push the files of
        """
        paths = self._project_manager.get_source_files(project)
        if project.resolve() == Path.cwd().resolve():
            nested_project_dirs: Dict[Path, bool] = {}
            filtered_paths = []
            for path in paths:
                subdir = project
                for part in path.relative_to(project).parts[:-1]:
                    subdir = subdir / part
                    if subdir not in nested_project_dirs:
                        config = self._project_config_manager.try_read_project_config(subdir)
                        if isinstance(config, dict):
                            language = config.get("algorithm-language")
                            cloud_id = config.get("cloud-id")
                            is_nested_project = (
                                (isinstance(language, str) and language in QCLanguage.__members__) or
                                (isinstance(cloud_id, int) and not isinstance(cloud_id, bool) and cloud_id > 0)
                            )
                        else:
                            is_nested_project = False
                        nested_project_dirs[subdir] = is_nested_project
                    if nested_project_dirs[subdir]:
                        break
                else:
                    filtered_paths.append(path)
            paths = filtered_paths
        if encryption_key:
            from lean.components.util.encryption_helper import get_appropriate_files_from_local_project
            organization_id = self._organization_manager.try_get_working_organization_id()
            data = get_appropriate_files_from_local_project(project, paths, encryption_key, self._project_config_manager, organization_id, encryption_action)
            files = [
            {
                'name': path.relative_to(project).as_posix(),
                'content': encrypted_content
            }
            for path, encrypted_content in zip(paths, data)
        ]
        else:
            files = [
                {
                    'name': path.relative_to(project).as_posix(),
                    'content': path.read_text(encoding="utf-8")
                }
                for path in paths
            ]

        return files

    def _push_metadata(self, project: Path, project_name: str, cloud_project: QCProject, encryption_action: Optional[ActionType], encryption_key: Optional[Path], force: Optional[bool]) -> None:
        """Pushes local project description and parameters to the cloud.

        Does nothing if the cloud is already up-to-date.

        :param project: the local project to push the parameters of
        :param project_name: the cloud name of the project
        :param cloud_project: the cloud project to push the parameters to
        """
        project_config = self._project_config_manager.get_project_config(project)

        local_description = project_config.get("description", "")
        cloud_description = cloud_project.description

        local_parameters = project_config.get("parameters", {})
        cloud_parameters = {parameter.key: parameter.value for parameter in cloud_project.parameters}

        # Use latest (-1) by default
        local_lean_version = int(project_config.get("lean-engine", "-1"))
        cloud_lean_version = cloud_project.leanVersionId

        local_lean_venv = project_config.get("python-venv", None)
        cloud_lean_venv = cloud_project.leanEnvironment

        update_args = {}

        # update project name in cloud in case it was incorrect and renamed locally otherwise update the same name
        update_args["name"] = project_name
        if cloud_project.name != project_name:
            self._logger.info(f"Renaming project in cloud from '{cloud_project.name}' to '{project_name}'")

        if local_description != cloud_description:
            update_args["description"] = local_description

        if local_parameters != cloud_parameters:
            update_args["parameters"] = local_parameters

        if (local_lean_version != cloud_lean_version and
           (local_lean_version != -1 or not cloud_project.leanPinnedToMaster)):
            update_args["lean_engine"] = local_lean_version

        # Initially, python-venv is not defined in the config and the default one will be used.
        # After it is changed, in order to use the default one again, it must not be removed from the config,
        # but it should be set to the default env id explicitly instead.
        if local_lean_venv is not None and local_lean_venv != cloud_lean_venv:
            update_args["python_venv"] = local_lean_venv

        update_args["files"] = self._get_files(project, encryption_action, encryption_key)
        update_args["libraries"] = self._get_local_libraries_cloud_ids(project)

        # default value
        update_args["encryption_key"] = ''
        if (encryption_action is not None and encryption_key is not None):
            # lets check if the given key is registered with the cloud
            from lean.components.util.encryption_helper import validate_encryption_key_registered_with_cloud, get_project_key_hash
            validate_encryption_key_registered_with_cloud(encryption_key, self._organization_manager, self._api_client)

            if encryption_action == ActionType.ENCRYPT:
                encryption_key_id = get_project_key_hash(encryption_key)
                update_args["encryption_key"] = encryption_key_id

        if not force:
            update_args["code_source_id"] = "cli"
        if update_args != {}:
            try:
                self._api_client.projects.update(cloud_project.projectId, **update_args)
            except RequestFailedError as error:
                if error.response.status_code != 413:
                    raise
                # projects/update checks a new encryption key before it writes any file, but the per-file path
                # sends the key last, so a refused key would leave the cloud files encrypted or decrypted anyway
                cloud_encryption_key = cloud_project.encryptionKey.id if cloud_project.encryptionKey else ''
                if update_args["encryption_key"] != cloud_encryption_key:
                    raise
                self._push_one_by_one(cloud_project, update_args)

            if "encryption_key" in update_args:
                del update_args["encryption_key"]

            updated_keys = list(update_args)
            if len(updated_keys) == 1:
                updated_keys_str = updated_keys[0]
            elif len(updated_keys) == 2:
                updated_keys_str = " and ".join(updated_keys)
            else:
                updated_keys_str = ", ".join(updated_keys[:-1]) + f", and {updated_keys[-1]}"

            self._logger.info(f"Successfully updated {updated_keys_str} for '{cloud_project.name}'")

    def _push_one_by_one(self, cloud_project: QCProject, update_args: Dict[str, Any]) -> None:
        """Pushes a project that is too large for a single projects/update request, with one request per change.

        The files go first and the other metadata last. The API checks the collaboration lock on files/* requests
        that carry codeSourceId, but not on a projects/update without files, so a lock held by someone else stops
        the push before any file is written.

        :param cloud_project: the cloud project to push to
        :param update_args: the arguments of the projects/update request that was too large
        """
        project_id = cloud_project.projectId
        code_source_id = update_args.get("code_source_id")
        local_files = update_args["files"]
        local_file_names = {file["name"] for file in local_files}
        self._logger.info(f"'{cloud_project.name}' is too large to push in one request, pushing its changed files one by one")
        # Library files come with their own names, which may be the same as the project's files
        cloud_files = {file.name: file for file in self._api_client.files.get_all(project_id) if not file.isLibrary}

        # Deletes go first, so a rename in a project at its file quota doesn't go over the quota
        requests = [(f"deleting '{cloud_file.name}'",
                     partial(self._api_client.files.delete, project_id, cloud_file.name, code_source_id=code_source_id))
                    for cloud_file in cloud_files.values()
                    if cloud_file.name not in local_file_names]
        for file in local_files:
            cloud_file = cloud_files.get(file["name"])
            if cloud_file is None:
                requests.append((f"creating '{file['name']}'",
                                 partial(self._api_client.files.create, project_id, file["name"], file["content"],
                                         code_source_id=code_source_id)))
            elif cloud_file.content != file["content"]:
                requests.append((f"updating '{file['name']}'",
                                 partial(self._api_client.files.update, project_id, file["name"], file["content"],
                                         code_source_id=code_source_id)))
        requests.append(("updating the project details",
                         partial(self._api_client.projects.update, project_id,
                                 **{key: value for key, value in update_args.items() if key != "files"})))

        for index, (description, request) in enumerate(requests):
            try:
                request()
            except Exception as error:
                if index == 0:
                    raise RuntimeError(f"{description} failed, nothing was pushed: {error}") from error
                if index == len(requests) - 1:
                    raise RuntimeError(f"All files of '{cloud_project.name}' were pushed, but updating the project "
                                       f"details failed. Fix the problem and push again. Error: {error}") from error
                raise RuntimeError(f"Only part of '{cloud_project.name}' was pushed: {description} failed, so the "
                                   f"cloud project now mixes old and new code. Fix the problem and push again. "
                                   f"Error: {error}") from error

    def _get_cloud_project(self, project_id: int, organization_id: str) -> QCProject:
        project = next(iter(p for p in self._cloud_projects if p.projectId == project_id), None)
        if project is None:
            project = self._api_client.projects.get(project_id, organization_id)
            self._cloud_projects.append(project)

        return project
