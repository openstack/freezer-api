# (c) Copyright 2018 ZTE Corporation.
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

"""Tests for manipulating  Client via the DB API"""


import copy
from unittest import mock

from freezer_api.common import exceptions
from freezer_api.db.sqlalchemy import models
from freezer_api.tests.unit import common
from freezer_api.tests.unit.sqlalchemy import base


class DbClientTestCase(base.DbTestCase):

    def setUp(self):
        super().setUp()
        self.fake_client_0 = common.get_fake_client_0()
        self.fake_client_doc = self.fake_client_0.get('client')
        self.fake_user_id = self.fake_client_0.get('user_id')
        self.fake_project_id = self.fake_client_doc.get('project_id')

    def test_registration_answers_with_the_record_uuid(self):
        # The scheduler keeps this and polls for its jobs by it, so a
        # client_id covering several schedulers is not enough.
        client_id, client_uuid = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=copy.deepcopy(self.fake_client_doc),
            project_id=self.fake_project_id)

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       client_id=client_id)
        self.assertEqual(result[0]['client']['uuid'], client_uuid)

    def test_registering_again_answers_with_the_same_uuid(self):
        # Nothing changed, so the record is untouched -- but a restarted
        # scheduler still has to learn which record is its own.
        doc = copy.deepcopy(self.fake_client_doc)
        _, first = self.dbapi.add_client(
            user_id=self.fake_user_id, doc=doc,
            project_id=self.fake_project_id)
        _, again = self.dbapi.add_client(
            user_id=self.fake_user_id, doc=copy.deepcopy(doc),
            project_id=self.fake_project_id)

        self.assertEqual(first, again)

    def test_registration_ignores_a_uuid_the_caller_picked(self):
        # The API names the record. A caller choosing the name could
        # take another record's, or bring a deleted one back.
        doc = copy.deepcopy(self.fake_client_doc)
        doc['hostname'] = 'node1'
        _, first = self.dbapi.add_client(
            user_id=self.fake_user_id, doc=doc,
            project_id=self.fake_project_id)

        second = copy.deepcopy(self.fake_client_doc)
        second['hostname'] = 'node2'
        second['uuid'] = first
        self.assertRaises(
            exceptions.DocumentNotFound, self.dbapi.add_client,
            user_id=self.fake_user_id, doc=second,
            project_id=self.fake_project_id)

    def test_a_deleted_record_is_replaced_by_registering_again(self):
        # The recovery path: the record is gone, the scheduler's poll is
        # answered 404, and registering without the uuid it kept gives
        # it a new record under the same identity.
        client_id, first = self._register('node1')
        self.dbapi.delete_client(user_id=self.fake_user_id,
                                 client_ref=first,
                                 project_id=self.fake_project_id)

        _, second = self._register('node1')

        self.assertIsNotNone(second)
        self.assertNotEqual(first, second)
        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       client_id=client_id)
        self.assertEqual([second],
                         [r['client']['uuid'] for r in result])

    def test_registration_with_a_stale_uuid_is_refused(self):
        # The record it names was deleted, so the scheduler is told
        # rather than handed a new record under the old name.
        doc = copy.deepcopy(self.fake_client_doc)
        doc['uuid'] = 'a-record-that-is-gone'

        self.assertRaises(
            exceptions.DocumentNotFound, self.dbapi.add_client,
            user_id=self.fake_user_id, doc=doc,
            project_id=self.fake_project_id)

    def test_registering_does_not_write_a_uuid_into_the_request(self):
        # The caller is left holding what it sent, so a retry does not
        # read as a claim on the record the first call created.
        doc = copy.deepcopy(self.fake_client_doc)
        self.dbapi.add_client(
            user_id=self.fake_user_id, doc=doc,
            project_id=self.fake_project_id)

        self.assertNotIn('uuid', doc)

    def test_get_client_returns_every_record_of_a_client_id(self):
        # One entry per scheduler.
        for host in ('node1', 'node2'):
            self.dbapi.add_client(
                user_id=self.fake_user_id, project_id=self.fake_project_id,
                doc={'client_id': 'backup-cluster', 'hostname': host})

        records = self.dbapi.get_client(project_id=self.fake_project_id,
                                        client_id='backup-cluster')
        self.assertEqual(
            ['node1', 'node2'],
            sorted(r['client']['hostname'] for r in records))

    def test_delete_client_soft_deletes_the_record(self):
        client_id, client_uuid = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=copy.deepcopy(self.fake_client_doc),
            project_id=self.fake_project_id)

        self.dbapi.delete_client(user_id=self.fake_user_id,
                                 client_ref=client_id,
                                 project_id=self.fake_project_id)

        with self.dbapi.session_for_read() as session:
            record = self.dbapi.model_query(
                session, models.Client, read_deleted='yes').filter_by(
                    uuid=client_uuid).one()
        self.assertTrue(record.deleted)
        self.assertIsNotNone(record.deleted_at)

    def test_decode_capability_none(self):
        result = self.dbapi.decode_capability(None)
        self.assertEqual([], result)

    def test_decode_capability_value(self):
        result = self.dbapi.decode_capability('["backup"]')
        self.assertEqual(['backup'], result)

    def test_add_and_get_client(self):
        client_doc = copy.deepcopy(self.fake_client_doc)
        client_id, _ = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=client_doc,
            project_id=self.fake_project_id)
        self.assertIsNotNone(client_id)

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       client_id=client_id)

        self.assertIsNotNone(result)

        self.assertEqual(len(result), 1)

        self.assertEqual(result[0].get('user_id'),
                         self.fake_user_id)

        client = result[0].get('client')

        self.assertEqual(client.get('client_id'),
                         self.fake_client_doc.get('client_id'))

        self.assertEqual(client.get('description'),
                         self.fake_client_doc.get('description'))
        self.assertEqual(client.get('supported_actions'),
                         self.fake_client_doc.get('supported_actions'))
        self.assertEqual(client.get('supported_modes'),
                         self.fake_client_doc.get('supported_modes'))
        self.assertEqual(client.get('supported_storages'),
                         self.fake_client_doc.get('supported_storages'))
        self.assertEqual(client.get('supported_engines'),
                         self.fake_client_doc.get('supported_engines'))

    def test_add_and_delete_client(self):
        client_doc = copy.deepcopy(self.fake_client_doc)
        client_id, _ = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=client_doc,
            project_id=self.fake_project_id)
        self.assertIsNotNone(client_id)

        result = self.dbapi.delete_client(user_id=self.fake_user_id,
                                          project_id=self.fake_project_id,
                                          client_ref=client_id)

        self.assertIsNotNone(result)

        self.assertEqual(result, client_id)

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       client_id=client_id)

        self.assertEqual(len(result), 0)

    def test_delete_client_not_found(self):
        self.assertRaises(exceptions.DocumentNotFound,
                          self.dbapi.delete_client,
                          user_id=self.fake_user_id,
                          project_id=self.fake_project_id,
                          client_ref='non-existent-client-id')

    def test_add_and_search_client(self):
        count = 0
        clientids = []
        while (count < 20):
            client_doc = copy.deepcopy(self.fake_client_doc)
            clientid = common.get_fake_client_id()
            client_doc['client_id'] = clientid
            client_id, _ = self.dbapi.add_client(
                user_id=self.fake_user_id,
                doc=client_doc,
                project_id=self.fake_project_id)
            self.assertIsNotNone(client_id)
            self.assertEqual(clientid, client_id)
            clientids.append(client_id)
            count += 1

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=10,
                                       offset=0)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 10)

        for index in range(len(result)):
            clientmap = result[index]
            clientid = clientmap['client'].get('client_id')
            self.assertEqual(clientids[index], clientid)

    def test_add_and_search_client_with_search_match_and_match_not(self):
        count = 0
        clientids = []
        while (count < 20):
            client_doc = copy.deepcopy(self.fake_client_doc)
            clientid = common.get_fake_client_id()
            client_doc['client_id'] = clientid
            client_doc['hostname'] = "node1"
            if count in [0, 4, 8, 12, 16]:
                client_doc['description'] = "tecs"
                if count in [4, 12]:
                    client_doc['hostname'] = 'node2'

            client_id, _ = self.dbapi.add_client(
                user_id=self.fake_user_id,
                doc=client_doc,
                project_id=self.fake_project_id)
            self.assertIsNotNone(client_id)
            self.assertEqual(clientid, client_id)
            clientids.append(client_id)
            count += 1

        search_opt = {'match_not': [{'hostname': 'node2'}],
                      'match': [{'description': 'tecs'}]}

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=20,
                                       offset=0,
                                       search=search_opt)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 3)

        for index in range(len(result)):
            clientmap = result[index]
            hostname = clientmap['client'].get('hostname')
            description = clientmap['client'].get('description')
            self.assertEqual('node1', hostname)
            self.assertEqual('tecs', description)

    def test_add_and_search_client_with_search_match_list(self):
        count = 0
        clientids = []
        while (count < 20):
            client_doc = copy.deepcopy(self.fake_client_doc)
            clientid = common.get_fake_client_id()
            client_doc['client_id'] = clientid
            client_doc['hostname'] = "node1"
            if count in [0, 4, 8, 12, 16]:
                client_doc['description'] = "tecs"
                if count in [4, 12]:
                    client_doc['hostname'] = 'node2'

            client_id, _ = self.dbapi.add_client(
                user_id=self.fake_user_id,
                doc=client_doc,
                project_id=self.fake_project_id)
            self.assertIsNotNone(client_id)
            self.assertEqual(clientid, client_id)
            clientids.append(client_id)
            count += 1

        search_opt = {'match': [{'hostname': 'node2'},
                                {'description': 'tecs'}]}

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=20,
                                       offset=0,
                                       search=search_opt)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 2)

        for index in range(len(result)):
            clientmap = result[index]
            hostname = clientmap['client'].get('hostname')
            description = clientmap['client'].get('description')
            self.assertEqual('node2', hostname)
            self.assertEqual('tecs', description)

    def test_add_and_search_client_with_search_match_not_list(self):
        count = 0
        clientids = []
        while (count < 20):
            client_doc = copy.deepcopy(self.fake_client_doc)
            clientid = common.get_fake_client_id()
            client_doc['client_id'] = clientid
            client_doc['hostname'] = "node1"
            if count in [0, 4, 8, 12, 16]:
                client_doc['description'] = "tecs"
                if count in [4, 12]:
                    client_doc['hostname'] = 'node2'

            client_id, _ = self.dbapi.add_client(
                user_id=self.fake_user_id,
                doc=client_doc,
                project_id=self.fake_project_id)
            self.assertIsNotNone(client_id)
            self.assertEqual(clientid, client_id)
            clientids.append(client_id)
            count += 1

        search_opt = {'match_not': [{'hostname': 'node2'},
                                    {'description': 'some usefule text here'}]}

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=20,
                                       offset=0,
                                       search=search_opt)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 3)

        for index in range(len(result)):
            clientmap = result[index]
            hostname = clientmap['client'].get('hostname')
            description = clientmap['client'].get('description')
            self.assertEqual('node1', hostname)
            self.assertEqual('tecs', description)

    def test_add_and_search_client_with_all_opt_one_match(self):
        count = 0
        clientids = []
        while (count < 20):
            client_doc = copy.deepcopy(self.fake_client_doc)
            clientid = common.get_fake_client_id()
            client_doc['client_id'] = clientid
            client_doc['hostname'] = "node1"
            if count in [0, 4, 8, 12, 16]:
                client_doc['description'] = "tecs"

            client_id, _ = self.dbapi.add_client(
                user_id=self.fake_user_id,
                doc=client_doc,
                project_id=self.fake_project_id)
            self.assertIsNotNone(client_id)
            self.assertEqual(clientid, client_id)
            clientids.append(client_id)
            count += 1

        search_opt = {'match': [{'_all': '[{"description": "tecs"}]'}]}

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=20,
                                       offset=0,
                                       search=search_opt)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 5)

        for index in range(len(result)):
            clientmap = result[index]
            description = clientmap['client'].get('description')
            self.assertEqual('tecs', description)

    def test_add_and_search_client_with_all_opt_two_match(self):
        count = 0
        clientids = []
        while (count < 20):
            client_doc = copy.deepcopy(self.fake_client_doc)
            clientid = common.get_fake_client_id()
            client_doc['client_id'] = clientid
            client_doc['hostname'] = "node1"
            if count in [0, 4, 8, 12, 16]:
                client_doc['hostname'] = "node2"
            if count in [4, 12]:
                client_doc['description'] = "tecs"

            client_id, _ = self.dbapi.add_client(
                user_id=self.fake_user_id,
                doc=client_doc,
                project_id=self.fake_project_id)
            self.assertIsNotNone(client_id)
            self.assertEqual(clientid, client_id)
            clientids.append(client_id)
            count += 1

        search_opt = {'match':
                      [{'_all':
                        '[{"description": "tecs"}, '
                        '{"hostname": "node2"}]'}]}

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=20,
                                       offset=0,
                                       search=search_opt)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 2)

        for index in range(len(result)):
            clientmap = result[index]
            description = clientmap['client'].get('description')
            hostname = clientmap['client'].get('hostname')
            self.assertEqual('tecs', description)
            self.assertEqual('node2', hostname)

    def test_add_and_search_client_with_error_all_opt_return_alltuples(self):
        count = 0
        clientids = []
        while (count < 20):
            client_doc = copy.deepcopy(self.fake_client_doc)
            clientid = common.get_fake_client_id()
            client_doc['client_id'] = clientid
            client_doc['hostname'] = "node1"
            if count in [0, 4, 8, 12, 16]:
                client_doc['hostname'] = "node2"

            client_id, _ = self.dbapi.add_client(
                user_id=self.fake_user_id,
                doc=client_doc,
                project_id=self.fake_project_id)
            self.assertIsNotNone(client_id)
            self.assertEqual(clientid, client_id)
            clientids.append(client_id)
            count += 1

        search_opt = {'match': [{'_all': '{"hostname": "node2"}'}]}
        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=20,
                                       offset=0,
                                       search=search_opt)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 20)

        search_opt = {'match': [{'_all': 'hostname=node2'}]}
        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       limit=20,
                                       offset=0,
                                       search=search_opt)

        self.assertIsNotNone(result)
        self.assertEqual(len(result), 20)

    def test_add_client_update(self):
        client_doc = copy.deepcopy(self.fake_client_doc)
        client_id, _ = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=client_doc,
            project_id=self.fake_project_id)
        self.assertIsNotNone(client_id)

        # Update description
        client_doc['description'] = 'Updated description'
        updated_client_id, _ = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=client_doc,
            project_id=self.fake_project_id)

        self.assertEqual(client_id, updated_client_id)

        result = self.dbapi.get_client(project_id=self.fake_project_id,
                                       client_id=client_id)

        self.assertEqual(
            result[0]['client'].get('description'),
            'Updated description'
        )

    def test_add_client_update_forbidden(self):
        client_doc = copy.deepcopy(self.fake_client_doc)
        client_doc['is_central'] = True
        # Register in project 1
        self.dbapi.add_client(user_id=self.fake_user_id,
                              doc=client_doc,
                              project_id='project_1')

        # Try to update in project 2 (hijack)
        self.assertRaises(exceptions.DocumentExists, self.dbapi.add_client,
                          user_id=self.fake_user_id,
                          doc=client_doc,
                          project_id='project_2')

    def test_add_client_update_ignores_owner_change(self):
        client_doc = copy.deepcopy(self.fake_client_doc)
        client_id, _ = self.dbapi.add_client(
            user_id='original_user',
            doc=client_doc,
            project_id='original_project')

        # Try to update, but provide different owner info in doc
        # (The API should ignore these and use the authenticated project/user)
        update_doc = copy.deepcopy(client_doc)
        update_doc['project_id'] = 'malicious_project'
        update_doc['user_id'] = 'malicious_user'
        update_doc['description'] = 'Updated description'

        self.dbapi.add_client(user_id='original_user',
                              doc=update_doc,
                              project_id='original_project')

        # Verify record still belongs to original project/user
        res = self.dbapi.get_client_byid(client_id=client_id,
                                         project_id='original_project')
        self.assertEqual(1, len(res))
        self.assertEqual('original_project', res[0].project_id)
        self.assertEqual('original_user', res[0].user_id)
        self.assertEqual('Updated description', res[0].description)

    def test_add_client_different_projects_same_id(self):
        client_id = self.fake_client_doc['client_id']

        # Register in project 1 (using unique copy)
        self.dbapi.add_client(user_id='user_1',
                              doc=copy.deepcopy(self.fake_client_doc),
                              project_id='project_1')

        # Register same client_id in project 2 (using unique copy)
        self.dbapi.add_client(user_id='user_2',
                              doc=copy.deepcopy(self.fake_client_doc),
                              project_id='project_2')

        # Verify they are separate records
        res1 = self.dbapi.get_client_byid(client_id=client_id,
                                          project_id='project_1')
        res2 = self.dbapi.get_client_byid(client_id=client_id,
                                          project_id='project_2')

        self.assertEqual(1, len(res1))
        self.assertEqual(1, len(res2))
        self.assertEqual('project_1', res1[0].project_id)
        self.assertEqual('project_2', res2[0].project_id)
        self.assertNotEqual(res1[0].uuid, res2[0].uuid)

    def test_add_client_no_change_no_update(self):
        client_doc = copy.deepcopy(self.fake_client_doc)
        # Ensure description is present
        client_doc['description'] = 'same description'

        # First registration
        self.dbapi.add_client(user_id=self.fake_user_id,
                              doc=client_doc,
                              project_id=self.fake_project_id)

        # Second registration with same data
        with mock.patch(
                'freezer_api.db.sqlalchemy.api._update_client_by_uuid') as \
                mock_upd:
            self.dbapi.add_client(user_id=self.fake_user_id,
                                  doc=client_doc,
                                  project_id=self.fake_project_id)
            mock_upd.assert_not_called()

    def _hostnames(self, client_id):
        records = self.dbapi.get_client(project_id=self.fake_project_id,
                                        client_id=client_id)
        return sorted((record['client']['hostname'] for record in records),
                      key=lambda hostname: hostname or '')

    def _register(self, hostname, **kwargs):
        doc = {'client_id': 'backup-cluster'}
        if hostname is not None:
            # The schema has no null hostname: an unnamed member omits it.
            doc['hostname'] = hostname
        doc.update(kwargs)
        return self.dbapi.add_client(user_id=self.fake_user_id, doc=doc,
                                     project_id=self.fake_project_id)

    def test_add_client_gives_each_scheduler_its_own_record(self):
        # Schedulers of one client share its client_id and are told
        # apart by their hostname.
        self._register('node1')
        self._register('node2')

        self.assertEqual(['node1', 'node2'], self._hostnames('backup-cluster'))

    def test_add_client_updates_the_record_of_the_same_hostname(self):
        self._register('node1', description='first')
        self._register('node2', description='second')

        self._register('node1', description='updated')

        records = self.dbapi.get_client(project_id=self.fake_project_id,
                                        client_id='backup-cluster')
        self.assertEqual(
            [('node1', 'updated'), ('node2', 'second')],
            sorted((r['client']['hostname'], r['client']['description'])
                   for r in records))

    def test_add_client_without_hostname_owns_the_unnamed_record(self):
        self._register(None, description='first')
        self._register(None, description='updated')

        records = self.dbapi.get_client(project_id=self.fake_project_id,
                                        client_id='backup-cluster')
        self.assertEqual(1, len(records))
        self.assertEqual('updated', records[0]['client']['description'])

    def test_add_client_leaves_the_unnamed_record_alone(self):
        # An upgraded deployment has records without a hostname; a
        # scheduler that reports one registers beside them.
        self._register(None)
        self._register('node1')

        self.assertEqual([None, 'node1'], self._hostnames('backup-cluster'))

    def test_add_client_refuses_a_client_id_owned_by_another_project(self):
        central = copy.deepcopy(self.fake_client_doc)
        central['is_central'] = True
        central['hostname'] = 'node1'
        self.dbapi.add_client(user_id=self.fake_user_id, doc=central,
                              project_id='project_1')

        # Another hostname, so no record is taken over, but the client
        # itself belongs to project_1.
        other = copy.deepcopy(central)
        other['hostname'] = 'node2'
        self.assertRaises(exceptions.DocumentExists, self.dbapi.add_client,
                          user_id=self.fake_user_id, doc=other,
                          project_id='project_2')

    def test_add_client_refuses_another_projects_central_client_id(self):
        # A central client is visible to every project, so a private
        # record under its client_id would be mixed up with it.
        central = copy.deepcopy(self.fake_client_doc)
        central['is_central'] = True
        self.dbapi.add_client(user_id=self.fake_user_id, doc=central,
                              project_id='project_1')

        private = copy.deepcopy(self.fake_client_doc)
        private['hostname'] = 'node2'
        self.assertRaises(exceptions.DocumentExists, self.dbapi.add_client,
                          user_id=self.fake_user_id, doc=private,
                          project_id='project_2')

    def test_check_job_client_needs_every_scheduler_to_support_it(self):
        # The ring may hand the job to either scheduler, so a job the
        # narrower one cannot run is refused for the whole client.
        self._register('node1', supported_modes=['fs', 'cindernative'])
        self._register('node2', supported_modes=['fs'])

        self.dbapi.check_job_client(
            project_id=self.fake_project_id,
            freezer_actions=[{'action': 'backup', 'mode': 'fs'}],
            client_id='backup-cluster')

        self.assertRaises(
            exceptions.UnprocessableEntity,
            self.dbapi.check_job_client,
            project_id=self.fake_project_id,
            freezer_actions=[{'action': 'backup', 'mode': 'cindernative'}],
            client_id='backup-cluster')

    def test_delete_client_refuses_a_client_id_with_several_records(self):
        # Asking to remove a scheduler must never remove its siblings,
        # so a shared client_id is not enough to name one.
        self._register('node1')
        self._register('node2')

        self.assertRaises(exceptions.UnprocessableEntity,
                          self.dbapi.delete_client,
                          user_id=self.fake_user_id,
                          client_ref='backup-cluster',
                          project_id=self.fake_project_id)

        self.assertEqual(['node1', 'node2'], self._hostnames('backup-cluster'))

    def test_delete_client_removes_the_record_named_by_uuid(self):
        self._register('node1')
        self._register('node2')
        records = self.dbapi.get_client(project_id=self.fake_project_id,
                                        client_id='backup-cluster')
        node2 = next(r for r in records
                     if r['client']['hostname'] == 'node2')

        self.dbapi.delete_client(user_id=self.fake_user_id,
                                 client_ref=node2['client']['uuid'],
                                 project_id=self.fake_project_id)

        self.assertEqual(['node1'], self._hostnames('backup-cluster'))

    def test_get_client_by_uuid(self):
        self._register('node1')
        _, node2_uuid = self._register('node2')

        record = self.dbapi.get_client_by_ref(
            project_id=self.fake_project_id, client_ref=node2_uuid)

        self.assertEqual('node2', record['client']['hostname'])

    def test_get_client_by_ref_takes_a_client_id(self):
        self._register('node1')

        record = self.dbapi.get_client_by_ref(
            project_id=self.fake_project_id, client_ref='backup-cluster')

        self.assertEqual('node1', record['client']['hostname'])

    def test_get_client_by_ref_refuses_a_client_id_with_several_records(self):
        self._register('node1')
        self._register('node2')

        self.assertRaises(exceptions.UnprocessableEntity,
                          self.dbapi.get_client_by_ref,
                          project_id=self.fake_project_id,
                          client_ref='backup-cluster')

    def test_get_client_by_ref_returns_none_when_not_found(self):
        self.assertIsNone(self.dbapi.get_client_by_ref(
            project_id=self.fake_project_id, client_ref='backup-cluster'))

    def test_a_job_cannot_name_its_client_by_uuid(self):
        # Schedulers poll for jobs by client_id, so a job naming a uuid
        # would never run.
        _, client_uuid = self._register('node1')

        self.assertRaises(exceptions.UnprocessableEntity,
                          self.dbapi.check_job_client,
                          self.fake_project_id, [], client_uuid)

    def test_delete_client_hides_another_projects_private_client(self):
        self._register('node1')

        self.assertRaises(exceptions.DocumentNotFound,
                          self.dbapi.delete_client,
                          user_id=self.fake_user_id,
                          client_ref='backup-cluster',
                          project_id='another_project')
        self.assertEqual(['node1'], self._hostnames('backup-cluster'))

    def test_delete_client_removes_a_lone_record_by_client_id(self):
        self._register('node1')

        self.dbapi.delete_client(user_id=self.fake_user_id,
                                 client_ref='backup-cluster',
                                 project_id=self.fake_project_id)

        self.assertEqual([], self._hostnames('backup-cluster'))

    def test_delete_client_refuses_another_projects_record_by_uuid(self):
        central = copy.deepcopy(self.fake_client_doc)
        central['is_central'] = True
        client_id, _ = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=central,
            project_id='project_1')
        record = self.dbapi.get_client(project_id='project_1',
                                       client_id=client_id)[0]

        self.assertRaises(exceptions.AccessForbidden,
                          self.dbapi.delete_client,
                          user_id=self.fake_user_id,
                          client_ref=record['client']['uuid'],
                          project_id='project_2')

    def test_delete_client_refuses_another_projects_client(self):
        central = copy.deepcopy(self.fake_client_doc)
        central['is_central'] = True
        client_id, _ = self.dbapi.add_client(
            user_id=self.fake_user_id,
            doc=central,
            project_id='project_1')

        # Visible from everywhere, deletable only by its owner.
        self.assertRaises(exceptions.AccessForbidden,
                          self.dbapi.delete_client,
                          user_id=self.fake_user_id, client_ref=client_id,
                          project_id='project_2')
        self.assertEqual(1, len(self.dbapi.get_client(
            project_id='project_1', client_id=client_id)))

    def test_add_client_fails_to_update_if_duplicated_hostname(self):
        # Soft-deleted rows rule out a unique index, so a registration
        # race can insert two records for one hostname. They are
        # indistinguishable, so registration refuses instead of picking.
        self._register('node1', description='first')
        duplicate = models.Client()
        duplicate.update({'id': 'duplicate', 'uuid': 'duplicate',
                          'project_id': self.fake_project_id,
                          'user_id': self.fake_user_id,
                          'client_id': 'backup-cluster',
                          'hostname': 'node1'})
        self.dbapi.add_tuple(tuple=duplicate)

        self.assertRaises(exceptions.DocumentExists,
                          self._register, 'node1', description='updated')

        # Neither record was touched
        records = self.dbapi.get_client(project_id=self.fake_project_id,
                                        client_id='backup-cluster')
        self.assertEqual({'first', None},
                         {r['client']['description'] for r in records})
