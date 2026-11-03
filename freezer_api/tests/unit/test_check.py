# All Rights Reserved.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

from freezer_api.common.check import check_client_capabilities
from freezer_api.common.check import check_client_list_capabilities
from freezer_api.common import exceptions
from freezer_api.tests.unit import common


# check_client_capabilities takes freezer_action definitions directly,
# not the wrapping job_actions entries.
SUPPORTED_FREEZER_ACTIONS = [
    {
        "action": "backup",
        "mode": "cindernative",
        "storage": "",
        "engine": "",
    },
]

UNSUPPORTED_FREEZER_ACTIONS = [
    {
        "action": "exec",
        "mode": "fs",
        "storage": "local",
        "engine": "tar",
    },
]

TEST_CLIENT = {
    "client": {
        "client_id": "test-client-id",
        "supported_actions": ["backup"],
        "supported_modes": ["cindernative"],
        "supported_storages": [],
        "supported_engines": [],
    },
}

# The same client served by two schedulers, one of which cannot do
# cindernative.
NARROWER_MEMBER = {
    "client": {
        "client_id": "test-client-id",
        "uuid": "second-record",
        "supported_actions": ["backup"],
        "supported_modes": ["fs"],
        "supported_storages": [],
        "supported_engines": [],
    },
}


class TestCheck(common.FreezerBaseTestCase):
    def test_client_capabilities_supported(self):
        # Check passes when no exception is raised
        check_client_capabilities(SUPPORTED_FREEZER_ACTIONS, TEST_CLIENT)

    def test_client_capabilities_unsupported(self):
        self.assertRaises(
            exceptions.UnprocessableEntity,
            check_client_capabilities,
            UNSUPPORTED_FREEZER_ACTIONS,
            TEST_CLIENT,
        )

    def test_client_list_capabilities_supported_by_every_member(self):
        check_client_list_capabilities(SUPPORTED_FREEZER_ACTIONS,
                                       [TEST_CLIENT, TEST_CLIENT])

    def test_client_list_capabilities_unsupported_by_one_member(self):
        # The ring may hand the job to the narrower scheduler, so the
        # job is refused even though the other one could run it.
        self.assertRaises(
            exceptions.UnprocessableEntity,
            check_client_list_capabilities,
            SUPPORTED_FREEZER_ACTIONS,
            [TEST_CLIENT, NARROWER_MEMBER],
        )

    def test_client_list_capabilities_record_without_any_list(self):
        # The Elasticsearch driver stores what was registered, with no
        # defaults, so a record may carry no capabilities at all. It
        # supports nothing, which the caller is told rather than a crash.
        bare = {"client": {"client_id": "test-client-id",
                           "uuid": "no-capabilities"}}

        self.assertRaises(
            exceptions.UnprocessableEntity,
            check_client_list_capabilities,
            SUPPORTED_FREEZER_ACTIONS,
            [bare],
        )

    def test_client_list_capabilities_names_the_failing_record(self):
        error = self.assertRaises(
            exceptions.UnprocessableEntity,
            check_client_list_capabilities,
            SUPPORTED_FREEZER_ACTIONS,
            [TEST_CLIENT, NARROWER_MEMBER],
        )
        # Every record shares the client_id, so the uuid is what tells
        # an operator which scheduler to fix.
        self.assertIn('second-record', error.message)
