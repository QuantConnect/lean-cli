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

from typing import Optional


class RequestFailedError(Exception):
    """A RequestFailedError indicates that an HTTP request has failed."""

    def __init__(self, response, message: Optional[str] = None) -> None:
        """Creates a new RequestFailedError instance.

        :param response: the data of the failed response
        :param message: a display-friendly error message, defaults to a message based on the response
        """
        if message is None:
            request = response.request
            message = f"{request.method} request to {request.url} failed with status code {response.status_code}"
            if response.status_code == 413:
                message += "\nThe uploaded files exceed the allowed size limit. Please upload smaller files"

        super().__init__(message)

        self.response = response


class MoreInfoError(Exception):
    """An error which consists of a message and a link to documentation with more information."""

    def __init__(self, message: str, link: str) -> None:
        """Creates a new MoreInfoError instance.

        :param message: the error message
        :param link: the link to documentation containing more information
        """
        super().__init__(message)

        self.link = link


class AuthenticationError(MoreInfoError):
    """An error indicating that a request has failed because the used credentials were invalid."""

    def __init__(self, response=None) -> None:
        """Creates a new AuthenticationError instance.

        :param response: the data of the failed response, if the error was inferred from an HTTP response
        """
        super().__init__("Invalid credentials, please log in using `lean login`",
                         "https://www.lean.io/docs/v2/lean-cli/initialization/authenticating-accounts#02-Log-In")

        self.response = response


class PartialPushError(RuntimeError):
    """An error indicating that a push failed after part of it was written to the cloud."""


class ProjectNotFoundError(RuntimeError):
    """An error indicating that no local or cloud project matches the name or id the user gave."""


class PushFailedError(Exception):
    """An error indicating that local changes the user asked to push could not be pushed to the cloud."""

    def __init__(self, project: str) -> None:
        """Creates a new PushFailedError instance.

        :param project: the name or id of the project that could not be pushed
        """
        super().__init__(f"Cannot push '{project}' to the cloud, aborting so the cloud does not run outdated files")
