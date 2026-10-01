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

"""Tests for manipulating Backup via the DB API"""


import copy
from unittest.mock import patch

from unittest import mock

from freezer_api.common import exceptions as freezer_api_exc
from freezer_api.tests.unit import common
from freezer_api.tests.unit.sqlalchemy import base


class DbBackupTestCase(base.DbTestCase):

    def setUp(self):
        super().setUp()
        self.fake_backup_metadata = common.get_fake_backup_metadata()
        self.fake_user_id = common.fake_data_0_user_id
        self.fake_project_id = common.fake_data_0_project_id

    def test_add_and_get_backup(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)
        self.assertIsNotNone(backup_id)

        result = self.dbapi.get_backup(project_id=self.fake_project_id,
                                       backup_id=backup_id)
        self.assertIsNotNone(result)

        self.assertEqual(result.get('client_id'),
                         self.fake_backup_metadata.get('client_id'))

        self.assertEqual(result.get('user_id'),
                         self.fake_user_id)

        backup_metadata = result.get('backup_metadata')

        self.assertEqual(backup_metadata,
                         self.fake_backup_metadata)

    def test_add_and_delete_backup(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)

        self.assertIsNotNone(backup_id)

        result = self.dbapi.delete_backup(user_id=self.fake_user_id,
                                          project_id=self.fake_project_id,
                                          backup_id=backup_id)

        self.assertIsNotNone(result)

        self.assertEqual(result, backup_id)

        result = self.dbapi.get_backup(project_id=self.fake_project_id,
                                       backup_id=backup_id)
        self.assertEqual(len(result), 0)

    def test_delete_backup_not_found(self):
        self.assertRaises(freezer_api_exc.DocumentNotFound,
                          self.dbapi.delete_backup,
                          user_id=self.fake_user_id,
                          project_id=self.fake_project_id,
                          backup_id='non-existent-backup-id')

    def test_add_and_search_backup(self):
        count = 0
        backupids = []
        while (count < 20):
            backup_doc = copy.deepcopy(self.fake_backup_metadata)
            backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                              doc=backup_doc,
                                              project_id=self.fake_project_id)

            self.assertIsNotNone(backup_id)
            backupids.append(backup_id)
            count += 1

        result = self.dbapi.search_backup(project_id=self.fake_project_id,
                                          limit=10,
                                          offset=0)

        self.assertIsNotNone(result)

        self.assertEqual(len(result), 10)

        for index in range(len(result)):
            backupmap = result[index]
            self.assertEqual(backupids[index], backupmap['backup_id'])

    @patch('freezer_api.db.sqlalchemy.api.get_backup')
    def test_raise_add_backup_exist(self, mock_get_backup):
        mock_get_backup.return_value = mock.MagicMock()
        self.assertRaises(freezer_api_exc.DocumentExists,
                          self.dbapi.add_backup, self.fake_user_id,
                          self.fake_backup_metadata,
                          project_id=self.fake_project_id)

    @patch('freezer_api.common.elasticv2_utils.BackupMetadataDoc')
    def test_raise_add_backup(self, mock_BackupMetadataDoc):
        mock_BackupMetadataDoc().is_valid.return_value = None
        mock_doc = mock.MagicMock()
        self.assertRaises(freezer_api_exc.BadDataFormat,
                          self.dbapi.add_backup, self.fake_user_id,
                          mock_doc,
                          project_id=self.fake_project_id)

    def test_update_backup(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)
        self.assertIsNotNone(backup_id)

        patch_doc = {
            'status': 'available',
            'backup_metadata': {'cinder_backup_id': 'cinder_123'}
        }
        result = self.dbapi.update_backup(backup_id=backup_id,
                                          patch_doc=patch_doc,
                                          project_id=self.fake_project_id)
        self.assertEqual(result, backup_id)

        updated = self.dbapi.get_backup(project_id=self.fake_project_id,
                                        backup_id=backup_id)
        self.assertEqual(updated.get('status'), 'available')
        backup_metadata = updated.get('backup_metadata', {})
        self.assertEqual(backup_metadata.get('cinder_backup_id'), 'cinder_123')

    def test_update_backup_not_found(self):
        self.assertRaises(freezer_api_exc.DocumentNotFound,
                          self.dbapi.update_backup,
                          'non_existent_id', {'status': 'available'},
                          project_id=self.fake_project_id)

    def test_search_backup_by_status(self):
        doc1 = copy.deepcopy(self.fake_backup_metadata)
        doc1['status'] = 'creating'
        id1 = self.dbapi.add_backup(user_id=self.fake_user_id,
                                    doc=doc1,
                                    project_id=self.fake_project_id)
        self.assertIsNotNone(id1)

        doc2 = copy.deepcopy(self.fake_backup_metadata)
        doc2['status'] = 'available'
        id2 = self.dbapi.add_backup(user_id=self.fake_user_id,
                                    doc=doc2,
                                    project_id=self.fake_project_id)

        search = {'match': [{'status': 'available'}]}
        result = self.dbapi.search_backup(project_id=self.fake_project_id,
                                          search=search)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['backup_id'], id2)
        self.assertEqual(result[0]['status'], 'available')

    def test_add_backup_invalid_status(self):
        doc = copy.deepcopy(self.fake_backup_metadata)
        doc['status'] = 'completed'
        self.assertRaises(freezer_api_exc.BadDataFormat,
                          self.dbapi.add_backup,
                          self.fake_user_id, doc,
                          project_id=self.fake_project_id)

    def test_update_backup_invalid_status(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)
        self.assertIsNotNone(backup_id)
        self.assertRaises(freezer_api_exc.BadDataFormat,
                          self.dbapi.update_backup,
                          backup_id, {'status': 'completed'},
                          project_id=self.fake_project_id)

    def test_update_backup_ignores_user_id_in_patch(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)
        patch_doc = {'user_id': 'spoofed_user_id', 'status': 'available'}
        self.dbapi.update_backup(backup_id,
                                 patch_doc,
                                 project_id=self.fake_project_id)
        updated = self.dbapi.get_backup(project_id=self.fake_project_id,
                                        backup_id=backup_id)
        self.assertEqual(updated.get('user_id'), self.fake_user_id)

    def test_update_backup_does_not_need_user_id(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)
        self.dbapi.update_backup(backup_id, {'status': 'available'},
                                 project_id=self.fake_project_id)
        result = self.dbapi.get_backup(project_id=self.fake_project_id,
                                       backup_id=backup_id)
        self.assertEqual(self.fake_user_id, result.get('user_id'))

    def test_update_backup_cross_project_fails(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)
        patch_doc = {'status': 'available'}
        self.assertRaises(freezer_api_exc.DocumentNotFound,
                          self.dbapi.update_backup,
                          backup_id, patch_doc,
                          project_id='other_project')

    def test_delete_backup_cross_project_fails(self):
        backup_doc = copy.deepcopy(self.fake_backup_metadata)
        backup_id = self.dbapi.add_backup(user_id=self.fake_user_id,
                                          doc=backup_doc,
                                          project_id=self.fake_project_id)
        self.assertRaises(freezer_api_exc.DocumentNotFound,
                          self.dbapi.delete_backup,
                          'user_2', backup_id,
                          project_id='other_project')
        result = self.dbapi.get_backup(project_id=self.fake_project_id,
                                       backup_id=backup_id)
        self.assertIsNotNone(result)
