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

import contextlib
import os
from datetime import datetime
from time import sleep
from typing import ContextManager
from unittest import mock
from uuid import uuid4

import pytest
from responses import RequestsMock

from lean.components.api.account_client import AccountClient
from lean.components.api.api_client import APIClient
from lean.components.api.backtest_client import BacktestClient
from lean.components.api.compile_client import CompileClient
from lean.components.api.data_client import DataClient
from lean.components.api.file_client import FileClient
from lean.components.api.node_client import NodeClient
from lean.components.api.organization_client import OrganizationClient
from lean.components.api.project_client import ProjectClient
from lean.components.util.http_client import HTTPClient
from lean.constants import API_BASE_URL
from lean.models.api import QCCompileState, QCLanguage, QCParameter, QCProject
from lean.models.errors import AuthenticationError

# These tests require a QuantConnect user id and API token
# The credentials can also be provided using the QC_USER_ID and QC_API_TOKEN environment variables
USER_ID = ""
API_TOKEN = ""


@pytest.fixture(autouse=True)
def allow_http_requests(requests_mock: RequestsMock) -> None:
    """A pytest fixture which allows HTTP requests to the API to pass through the requests mock."""
    requests_mock.add_passthru(API_BASE_URL)


def create_api_client() -> APIClient:
    if os.environ.get("QC_API", "") == "local":
        user_id = "123"
        api_token = "abc"
    else:
        user_id = USER_ID or os.environ.get("QC_USER_ID", "")
        api_token = API_TOKEN or os.environ.get("QC_API_TOKEN", "")

    if user_id == "" or api_token == "":
        pytest.skip("API credentials not specified")

    return APIClient(mock.Mock(), HTTPClient(mock.Mock()), user_id, api_token)


@contextlib.contextmanager
def create_project(api_client: APIClient, name_prefix: str) -> ContextManager[QCProject]:
    project_client = ProjectClient(api_client)

    # Create the project
    created_project = project_client.create(f"{name_prefix} {datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}", QCLanguage.Python, None)

    # Retrieve full project details
    project = project_client.get(created_project.projectId, None)

    # Do something with the project
    yield project

    # Delete the project
    project_client.delete(project.projectId)


def test_api_credentials_valid() -> None:
    assert create_api_client().is_authenticated()


def test_projects_crud() -> None:
    api_client = create_api_client()
    project_client = ProjectClient(api_client)

    # Test a project can be created
    name = f"Test Project {datetime.now().strftime('%Y-%m-%d_%H-%M-%S')} {uuid4().hex}"
    created_project = project_client.create(name, QCLanguage.Python, None)

    assert created_project.name == name
    assert created_project.projectId > 0

    # Test the project can be retrieved
    retrieved_project = project_client.get(created_project.projectId, None)

    assert retrieved_project.projectId == created_project.projectId

    # Test the project's name can be updated
    project_client.update(created_project.projectId, name=f"{name} 2")
    retrieved_project = project_client.get(created_project.projectId, None)

    assert retrieved_project.name == f"{name} 2"

    # Test the project's description can be updated
    project_client.update(created_project.projectId, description="New description")
    retrieved_project = project_client.get(created_project.projectId, None)

    assert retrieved_project.description == "New description"

    # Test the project's parameters can be updated
    project_client.update(created_project.projectId, parameters={"key1": "value1", "key2": "value2", "key3": "value3"})
    retrieved_project = project_client.get(created_project.projectId, None)

    assert retrieved_project.parameters == [
        QCParameter(key="key1", value="value1"),
        QCParameter(key="key2", value="value2"),
        QCParameter(key="key3", value="value3")
    ]

    # Test libraries can be added
    with create_project(api_client, "Test Library") as library_project:
        project_client.add_library(created_project.projectId, library_project.projectId)
        retrieved_project = project_client.get(created_project.projectId, None)

        assert len(retrieved_project.libraries) == 1
        assert retrieved_project.libraries[0].projectId == library_project.projectId

        # Test libraries can be deleted
        project_client.delete_library(created_project.projectId, library_project.projectId)
        retrieved_project = project_client.get(created_project.projectId, None)

        assert retrieved_project.libraries == []

    # Test the project can be deleted
    project_client.delete(created_project.projectId)

    # Test the project is really deleted
    # The API soft deletes projects (moves them to "Recycle Bin/..."), so exclude those
    projects = [p for p in project_client.get_all(None) if not p.name.startswith("Recycle Bin/")]
    assert not any([p.projectId == created_project.projectId for p in projects])


def test_files_crud() -> None:
    api_client = create_api_client()
    file_client = FileClient(api_client)

    with create_project(api_client, "Test Project") as project:
        # Test a file can be created
        file_client.create(project.projectId, "file.py", "# This is a comment")

        # Test the file can be retrieved
        retrieved_file = file_client.get(project.projectId, "file.py")

        assert retrieved_file.name == "file.py"
        assert retrieved_file.content == "# This is a comment"

        # Test the file can be updated
        file_client.update(project.projectId, "file.py", "# This is a new comment")
        retrieved_file = file_client.get(project.projectId, "file.py")

        assert retrieved_file.name == "file.py"
        assert retrieved_file.content == "# This is a new comment"

        # Test the file can be deleted
        file_client.delete(project.projectId, "file.py")

        # Test the file is really deleted
        files = file_client.get_all(project.projectId)

        assert not any([file.name == "file.py" for file in files])


def test_compiling() -> None:
    api_client = create_api_client()
    compile_client = CompileClient(api_client)

    with create_project(api_client, "Test Project") as project:
        # Test a compilation can be started
        created_compile = compile_client.create(project.projectId)

        # Test compilation can be retrieved
        retrieved_compile = compile_client.get(project.projectId, created_compile.compileId)

        assert retrieved_compile.compileId == created_compile.compileId


def test_backtest_crud() -> None:
    api_client = create_api_client()
    compile_client = CompileClient(api_client)
    backtest_client = BacktestClient(api_client)
    node_client = NodeClient(api_client)

    with create_project(api_client, "Test Project") as project:
        # Compile the project
        created_compile = compile_client.create(project.projectId)

        # Wait for the compile to be completed
        while True:
            if compile_client.get(project.projectId, created_compile.compileId).state in [QCCompileState.BuildSuccess,
                                                                                          QCCompileState.BuildError]:
                break
            sleep(1)

        # Test a backtest can be started
        backtest_name = f"Test Backtest {datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}"
        created_backtest = backtest_client.create(project.projectId, created_compile.compileId, backtest_name)

        assert created_backtest.name == backtest_name

        # Wait for the backtest to be completed
        while True:
            if backtest_client.get(project.projectId, created_backtest.backtestId).completed:
                break
            sleep(1)

        # Test the backtest can be retrieved
        retrieved_backtest = backtest_client.get(project.projectId, created_backtest.backtestId)

        assert retrieved_backtest.backtestId == created_backtest.backtestId
        assert retrieved_backtest.name == backtest_name

        # Test the backtest can be deleted
        backtest_client.delete(project.projectId, created_backtest.backtestId)


def test_account_client_get_organization() -> None:
    api_client = create_api_client()
    account_client = AccountClient(api_client)
    organization_client = OrganizationClient(api_client)

    # Test get_organization() returns the same value when retrieving preferred organization with and without parameter
    preferred_organization = account_client.get_organization()
    specific_organization = account_client.get_organization(preferred_organization.organizationId)

    # Test default organization is preferred organization
    all_organizations = organization_client.get_all()
    assert next(x.id for x in all_organizations if x.preferred) == preferred_organization.organizationId

    # creditBalance changes whenever credit is spent between the two reads
    assert preferred_organization.model_dump(exclude={"creditBalance"}) == \
           specific_organization.model_dump(exclude={"creditBalance"})


def test_organization_client_get_details() -> None:
    api_client = create_api_client()
    organization_client = OrganizationClient(api_client)

    # Test organizations can be retrieved
    organizations = organization_client.get_all()

    # Test full organization details can be retrieved
    for organization in organizations:
        full_organization = organization_client.get(organization.id)
        assert organization.id == full_organization.id
        assert organization.name == full_organization.name


def test_data_client_list_files() -> None:
    api_client = create_api_client()
    data_client = DataClient(api_client, HTTPClient(mock.Mock()))

    # Test files can be listed
    files = data_client.list_files("crypto/coinbase/daily/")

    # Test all files start with the requested prefix
    for file in files:
        assert file.startswith("crypto/coinbase/daily/")


def test_data_client_list_files_raises_data_not_available_error_when_api_returns_500() -> None:
    api_client = mock.Mock()
    api_client.post.side_effect = AuthenticationError(mock.Mock(status_code=500))
    data_client = DataClient(api_client, HTTPClient(mock.Mock()))

    with pytest.raises(RuntimeError) as error:
        data_client.list_files("setup/forex/oanda/202")

    assert "setup/forex/oanda/202" in str(error.value)
    assert "is not available" in str(error.value)
    assert "support@quantconnect.com" in str(error.value)


def test_data_client_list_files_raises_authentication_error_when_credentials_are_invalid() -> None:
    api_client = mock.Mock()
    api_client.post.side_effect = AuthenticationError()
    data_client = DataClient(api_client, HTTPClient(mock.Mock()))

    with pytest.raises(AuthenticationError) as error:
        data_client.list_files("equity/usa/daily")

    assert "Invalid credentials" in str(error.value)


def test_data_client_get_info() -> None:
    api_client = create_api_client()
    account_client = AccountClient(api_client)
    data_client = DataClient(api_client, HTTPClient(mock.Mock()))

    # Test data information can be parsed
    preferred_organization = account_client.get_organization()
    data_client.get_info(preferred_organization.organizationId)
