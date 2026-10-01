# (c) Copyright 2018 ZTE Corporation.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
# implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import copy
import elasticsearch
from unittest import mock
from unittest.mock import patch

from oslo_config import cfg

from freezer_api.common import exceptions
from freezer_api.db.elasticsearch.driver import ElasticSearchDB
from freezer_api.storage import elasticv2 as elastic
from freezer_api.tests.unit import common

CONF = cfg.CONF


class TypeManagerV2(common.FreezerBaseTestCase):
    def setUp(self):
        super().setUp()
        self.mock_es = mock.Mock()
        self.type_manager = elastic.TypeManagerV2(self.mock_es,
                                                  'freezer')

    def test_get_base_search_filter(self):
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        q = self.type_manager.get_base_search_filter(project_id='tecs',
                                                     user_id='my_user_id',
                                                     search=my_search)
        expected_q = [
            {
                'term': {
                    'project_id': 'tecs'
                }
            },
            {
                'query': {
                    'bool': {
                        'must_not': [],
                        'must': [
                            {
                                'match': {
                                    'some_field': 'some text'
                                }
                            },
                            {
                                'match': {
                                    'description': 'some other text'
                                }
                            }
                        ]
                    }
                }
            }
        ]
        self.assertEqual(expected_q, q)

    def test_get_ok(self):
        self.mock_es.get.return_value = common.fake_job_0_elasticsearch_found
        res = self.type_manager.get(project_id='tecs',
                                    user_id=common.fake_job_0_user_id,
                                    doc_id=common.fake_job_0_job_id)
        self.assertEqual(common.fake_job_0, res)

    def test_get_raise_DocumentNotFound_when_doc_not_found(self):
        meta = mock.Mock()
        meta.status = 404
        self.mock_es.get.side_effect = elasticsearch.NotFoundError(
            'regular test failure', meta=meta, body={})
        self.assertRaises(exceptions.DocumentNotFound, self.type_manager.get,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          doc_id=common.fake_job_0_job_id)

    def test_get_raise_StorageEngineError_when_db_raises(self):
        self.mock_es.get.side_effect = Exception('regular test failure')
        self.assertRaises(exceptions.StorageEngineError, self.type_manager.get,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          doc_id=common.fake_job_0_job_id)

    def test_raise_get_search_query(self):
        my_search_error = ['a', 'b']
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.get_search_query,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          doc_id=common.fake_job_0_job_id,
                          search=my_search_error)

    def test_get_raises_AccessForbidden_when_project_id_not_match(self):
        self.mock_es.get.return_value = common.fake_job_0_elasticsearch_found
        self.assertRaises(exceptions.AccessForbidden, self.type_manager.get,
                          project_id='tecs1',
                          doc_id=common.fake_job_0_job_id)

    def test_get_different_user_same_project_success(self):
        self.mock_es.get.return_value = common.fake_job_0_elasticsearch_found
        res = self.type_manager.get(project_id='tecs',
                                    user_id='obluraschi',
                                    doc_id=common.fake_job_0_job_id)
        self.assertEqual(common.fake_job_0, res)

    def test_search_ok(self):
        self.mock_es.search.return_value = common.fake_data_0_elasticsearch_hit
        expected_q = {
            'query': {
                'filtered': {
                    'filter': {
                        'bool': {
                            'must': [
                                {
                                    'term': {
                                        'project_id': 'tecs'
                                    }
                                },
                                {
                                    'query': {
                                        'bool': {
                                            'must_not': [],
                                            'must': [
                                                {
                                                    'match': {
                                                        'some_field':
                                                            'some text'
                                                    }
                                                },
                                                {
                                                    'match': {
                                                        'description':
                                                            'some other text'
                                                    }
                                                }]}}}
                            ]}}}}}
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.type_manager.search(project_id='tecs',
                                       user_id='my_user_id',
                                       doc_id='mydocid',
                                       search=my_search, offset=7, limit=19)
        self.mock_es.search.assert_called_with(index='freezer',
                                               size=19, from_=7,
                                               body=expected_q)
        self.assertEqual([common.fake_data_0_backup_metadata], res)

    def test_search_raise_StorageEngineError_when_search_raises(self):
        self.mock_es.search.side_effect = Exception('regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.search, project_id='tecs',
                          user_id='my_user_id', doc_id='mydocid')

    @patch('freezer_api.storage.elasticv2.elasticsearch.Elasticsearch')
    def test_search_raise_StorageEngineError_when_ConnectionError(self,
                                                                  mock_es):
        self.mock_es.search.side_effect = elasticsearch.ConnectionError(
            'regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.search, project_id='tecs',
                          user_id='my_user_id', doc_id='mydocid')

    def test_insert_ok(self):
        self.mock_es.index.return_value = {'created': True, '_version': 15}
        test_doc = {'test_key_412': 'test_value_412', '_version': 5}
        res = self.type_manager.insert(doc=test_doc)
        self.assertEqual((True, 15), res)
        self.mock_es.index.assert_called_with(index='freezer',
                                              body=test_doc, id=None)

    def test_insert_raise_StorageEngineError_on_ES_Exception(self):
        self.mock_es.index.side_effect = Exception('regular test failure')
        test_doc = {'test_key_412': 'test_value_412', '_version': 5}
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.insert, doc=test_doc)
        self.mock_es.index.assert_called_with(index='freezer',
                                              body=test_doc, id=None)

    def test_insert_raise_StorageEngineError_on_ES_TransportError_exception(
            self):
        self.mock_es.index.side_effect = elasticsearch.TransportError(
            'regular test failure'
        )
        test_doc = {'test_key_412': 'test_value_412', '_version': 5}
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.insert, doc=test_doc)
        self.mock_es.index.assert_called_with(index='freezer',
                                              body=test_doc, id=None)

    def test_insert_raise_DocumentExists_on_ES_TransportError409_exception(
            self):
        meta = mock.Mock()
        meta.status = 409
        self.mock_es.index.side_effect = elasticsearch.ConflictError(
            'regular test failure', meta=meta, body={})
        test_doc = {'test_key_412': 'test_value_412', '_version': 5}
        self.assertRaises(exceptions.DocumentExists, self.type_manager.insert,
                          doc=test_doc)
        self.mock_es.index.assert_called_with(index='freezer',
                                              body=test_doc, id=None)

    @patch('freezer_api.storage.elasticv2.elasticsearch.Elasticsearch')
    def test_delete_raises_StorageEngineError_on_scan_exception(
            self, mock_elasticsearch):
        doc_id = 'mydocid345'
        mock_elasticsearch.search.side_effect = Exception(
            'regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.delete, project_id='tecs',
                          user_id='my_user_id', doc_id=doc_id)

    @patch('freezer_api.storage.elasticv2.elasticsearch.Elasticsearch')
    def test_delete_raises_StorageEngineError_on_delete_exception(
            self, mock_elasticsearch):
        doc_id = 'mydocid345'
        mock_elasticsearch.search.return_value = [
            {'_id': 'cicciopassamilolio'}]
        self.mock_es.delete.side_effect = Exception('regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.delete, project_id='tecs',
                          user_id='my_user_id', doc_id=doc_id)

    def test_delete_raises_StorageEngineError_on_es_delete(
            self):
        results = {'hits': {'hits': [{'_id': mock.Mock}]}}
        self.mock_es.search.return_value = results
        doc_id = 'mydocid345'
        self.mock_es.delete.side_effect = Exception(
            'regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.type_manager.delete, project_id='tecs',
                          user_id='my_user_id', doc_id=doc_id)

    def test_delete_raises_DocumentNotFound_when_nothing_is_deleted(self):
        doc_id = 'mydocid345'
        ret_data = {"hits": {"hits": []}}
        self.mock_es.search.return_value = ret_data
        self.assertRaises(exceptions.DocumentNotFound,
                          self.type_manager.delete,
                          project_id='tecs',
                          user_id='my_user_id', doc_id=doc_id)

    def test_delete_return_correct_id_on_success(self):
        doc_id = 'mydocid345'
        ret_data = {"hits": {"hits": [{
            "_id": "cicciopassamilolio"
        }]}}
        self.mock_es.search.return_value = ret_data
        res = self.type_manager.delete(project_id='tecs',
                                       user_id='my_user_id', doc_id=doc_id)
        self.assertEqual(
            'cicciopassamilolio', res, 'invalid res {0}'.format(res)
        )
        called_body = self.mock_es.search.call_args[1]['body']
        must_filters = (
            called_body['query']['filtered']['filter']['bool']['must']
        )
        self.assertNotIn({'term': {'user_id': 'my_user_id'}}, must_filters)

    def test_delete_raises_DocumentNotFound_when_project_not_match(self):
        doc_id = 'mydocid345'
        ret_data = {"hits": {"hits": []}}
        self.mock_es.search.return_value = ret_data
        self.assertRaises(exceptions.DocumentNotFound,
                          self.type_manager.delete,
                          project_id='other_project',
                          doc_id=doc_id)


class TestBackupManagerV2(common.FreezerBaseTestCase):
    def setUp(self):
        super().setUp()
        self.mock_es = mock.Mock()
        self.backup_manager = elastic.BackupTypeManagerV2(self.mock_es)

    def test_get_search_query(self):
        my_search = {'match': [{'backup_name': 'my_backup'}, {'mode': 'fs'}],
                     "time_before": 1428510506,
                     "time_after": 1428510506
                     }
        q = self.backup_manager.get_search_query(project_id='tecs',
                                                 user_id='my_user_id',
                                                 doc_id='my_doc_id',
                                                 search=my_search)
        expected_q = {
            'query': {
                'filtered': {
                    'filter': {
                        'bool': {
                            'must': [
                                {
                                    'term': {
                                        'project_id': 'tecs'
                                    }
                                },
                                {
                                    'query': {
                                        'bool': {
                                            'must_not': [],
                                            'must': [
                                                {
                                                    'match': {
                                                        'backup_name':
                                                            'my_backup'
                                                    }
                                                },
                                                {
                                                    'match': {
                                                        'mode': 'fs'
                                                    }
                                                }
                                            ]
                                        }
                                    }
                                },
                                {
                                    'term': {
                                        'backup_id': 'my_doc_id'
                                    }
                                },
                                {
                                    'range': {
                                        'timestamp': {
                                            'gte': 1428510506
                                        }
                                    }
                                },
                                {
                                    'range': {
                                        'timestamp': {
                                            'lte': 1428510506
                                        }
                                    }
                                }
                            ]
                        }
                    }
                }
            }
        }
        self.assertEqual(expected_q, q)


class ClientTypeManagerV2(common.FreezerBaseTestCase):
    def setUp(self):
        super().setUp()
        self.mock_es = mock.Mock()
        self.client_manager = elastic.ClientTypeManagerV2(self.mock_es)

    def test_get_search_query(self):
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        q = self.client_manager.get_search_query(project_id='tecs',
                                                 user_id='my_user_id',
                                                 doc_id='my_doc_id',
                                                 search=my_search)
        expected_q = {
            'query': {
                'filtered': {
                    'filter': {
                        'bool': {
                            'must': [
                                {
                                    'term': {
                                        'project_id': 'tecs'
                                    }
                                },
                                {
                                    'query': {
                                        'bool': {
                                            'must_not': [],
                                            'must': [
                                                {
                                                    'match': {
                                                        'some_field':
                                                            'some text'
                                                    }
                                                },
                                                {
                                                    'match': {
                                                        'description':
                                                            'some other text'
                                                    }
                                                }
                                            ]
                                        }
                                    }
                                },
                                {
                                    'term': {
                                        'client.client_id': 'my_doc_id'
                                    }
                                }
                            ]
                        }
                    }
                }
            }
        }
        self.assertEqual(expected_q, q)


class JobTypeManagerV2(common.FreezerBaseTestCase):
    def setUp(self):
        super().setUp()
        self.mock_es = mock.Mock()
        self.job_manager = elastic.JobTypeManagerV2(self.mock_es)

    def test_get_search_query(self):
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        q = self.job_manager.get_search_query(project_id='tecs',
                                              user_id='my_user_id',
                                              doc_id='my_doc_id',
                                              search=my_search)
        expected_q = {
            'query': {
                'filtered': {
                    'filter': {
                        'bool': {
                            'must': [
                                {
                                    'term': {
                                        'project_id': 'tecs'
                                    }
                                },
                                {
                                    'query': {
                                        'bool': {
                                            'must_not': [],
                                            'must': [
                                                {
                                                    'match': {
                                                        'some_field':
                                                            'some text'
                                                    }
                                                },
                                                {
                                                    'match': {
                                                        'description':
                                                            'some other text'
                                                    }
                                                }
                                            ]
                                        }
                                    }
                                },
                                {'term': {
                                    'job_id': 'my_doc_id'
                                }
                                }
                            ]}}}}}
        self.assertEqual(expected_q, q)

    def test_update_ok(self):
        self.mock_es.update.return_value = {
            u'_id': u'd6c1e00d-b9c1-4eb3-8219-1e83c02af101',
            u'_index': u'freezer',
            u'_type': u'jobs',
            u'_version': 3
        }
        res = self.job_manager.update(job_id=common.fake_job_0_job_id,
                                      job_update_doc={'status': 'sleepy'})
        self.assertEqual(3, res)
        self.mock_es.update.assert_called_with(
            index=self.job_manager.index,
            id=common.fake_job_0_job_id,
            body={"doc": {'status': 'sleepy'}}
        )

    def test_update_raise_DocumentNotFound_when_not_found(self):
        meta = mock.Mock()
        meta.status = 404
        self.mock_es.update.side_effect = elasticsearch.NotFoundError(
            'regular test failure', meta=meta, body={})
        self.assertRaises(exceptions.DocumentNotFound, self.job_manager.update,
                          job_id=common.fake_job_0_job_id,
                          job_update_doc={'status': 'sleepy'})

    def test_update_raise_DocumentExists_when_elasticsearch_returns_409(self):
        meta = mock.Mock()
        meta.status = 409
        self.mock_es.update.side_effect = elasticsearch.ConflictError(
            'regular test failure', meta=meta, body={})
        self.assertRaises(exceptions.DocumentExists, self.job_manager.update,
                          job_id=common.fake_job_0_job_id,
                          job_update_doc={'status': 'sleepy'})

    def test_update_raise_StorageEngineError_when_db_raises(self):
        self.mock_es.update.side_effect = Exception('regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.job_manager.update,
                          job_id=common.fake_job_0_job_id,
                          job_update_doc={'status': 'sleepy'})


class ActionTypeManagerV2(common.FreezerBaseTestCase):
    def setUp(self):
        super().setUp()
        self.mock_es = mock.Mock()
        self.action_manager = elastic.ActionTypeManagerV2(self.mock_es)

    def test_get_search_query(self):
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        q = self.action_manager.get_search_query(project_id='tecs',
                                                 user_id='my_user_id',
                                                 doc_id='my_doc_id',
                                                 search=my_search)
        expected_q = {
            'query': {
                'filtered': {
                    'filter': {
                        'bool': {
                            'must': [
                                {
                                    'term': {
                                        'project_id': 'tecs'
                                    }
                                },
                                {
                                    'query': {
                                        'bool': {
                                            'must_not': [],
                                            'must': [
                                                {
                                                    'match': {
                                                        'some_field':
                                                            'some text'}
                                                },
                                                {
                                                    'match': {
                                                        'description':
                                                            'some other text'}
                                                }
                                            ]
                                        }
                                    }
                                },
                                {
                                    'term': {
                                        'action_id': 'my_doc_id'
                                    }
                                }
                            ]}}}}}
        self.assertEqual(expected_q, q)

    def test_update_ok(self):
        self.mock_es.update.return_value = {
            u'_id': u'd6c1e00d-b9c1-4eb3-8219-1e83c02af101',
            u'_index': u'freezer',
            u'_type': u'actions',
            u'_version': 3
        }
        res = self.action_manager.update(action_id='poiuuiop7890',
                                         action_update_doc={
                                             'status': 'sleepy'})
        self.assertEqual(3, res)
        self.mock_es.update.assert_called_with(
            index=self.action_manager.index,
            id='poiuuiop7890',
            body={"doc": {'status': 'sleepy'}}
        )

    def test_update_raise_DocumentNotFound_when_not_found(self):
        meta = mock.Mock()
        meta.status = 404
        self.mock_es.update.side_effect = elasticsearch.NotFoundError(
            'regular test failure', meta=meta, body={})
        self.assertRaises(exceptions.DocumentNotFound,
                          self.action_manager.update,
                          action_id='asdfsadf',
                          action_update_doc={'status': 'sleepy'})

    def test_update_raise_DocumentExists_when_elasticsearch_returns_409(self):
        meta = mock.Mock()
        meta.status = 409
        self.mock_es.update.side_effect = elasticsearch.ConflictError(
            'regular test failure', meta=meta, body={})
        self.assertRaises(exceptions.DocumentExists,
                          self.action_manager.update,
                          action_id='pepepepepe2321',
                          action_update_doc={'status': 'sleepy'})

    def test_update_raise_StorageEngineError_when_db_raises(self):
        self.mock_es.update.side_effect = Exception('regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.action_manager.update,
                          action_id='pepepepepe2321',
                          action_update_doc={'status': 'sleepy'})


class SessionTypeManagerV2(common.FreezerBaseTestCase):
    def setUp(self):
        super().setUp()
        self.mock_es = mock.Mock()
        self.session_manager = elastic.SessionTypeManagerV2(self.mock_es)

    def test_get_search_query(self):
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        q = self.session_manager.get_search_query(project_id='tecs',
                                                  user_id='my_user_id',
                                                  doc_id='my_doc_id',
                                                  search=my_search)
        expected_q = {
            'query': {
                'filtered': {
                    'filter': {
                        'bool': {
                            'must': [
                                {
                                    'term': {
                                        'project_id': 'tecs'
                                    }
                                },
                                {
                                    'query': {
                                        'bool': {
                                            'must_not': [],
                                            'must': [
                                                {
                                                    'match': {
                                                        'some_field':
                                                            'some text'
                                                    }
                                                },
                                                {
                                                    'match': {
                                                        'description':
                                                            'some other text'
                                                    }
                                                }
                                            ]
                                        }
                                    }
                                },
                                {
                                    'term': {
                                        'session_id': 'my_doc_id'
                                    }
                                }
                            ]}}}}}
        self.assertEqual(expected_q, q)

    def test_update_ok(self):
        self.mock_es.update.return_value = {
            u'_id': u'd6c1e00d-b9c1-4eb3-8219-1e83c02af101',
            u'_index': u'freezer',
            u'_type': u'actions',
            u'_version': 3
        }
        res = self.session_manager.update(session_id='poiuuiop7890',
                                          session_update_doc={
                                              'status': 'sleepy'})
        self.assertEqual(3, res)
        self.mock_es.update.assert_called_with(
            index=self.session_manager.index,
            id='poiuuiop7890',
            body={"doc": {'status': 'sleepy'}})

    def test_update_raise_DocumentNotFound_when_not_found(self):
        meta = mock.Mock()
        meta.status = 404
        self.mock_es.update.side_effect = elasticsearch.NotFoundError(
            'regular test failure', meta=meta, body={})
        self.assertRaises(exceptions.DocumentNotFound,
                          self.session_manager.update,
                          session_id='asdfsadf',
                          session_update_doc={'status': 'sleepy'})

    def test_update_raise_DocumentExists_when_elasticsearch_returns_409(self):
        meta = mock.Mock()
        meta.status = 409
        self.mock_es.update.side_effect = elasticsearch.ConflictError(
            'regular test failure', meta=meta, body={})
        self.assertRaises(exceptions.DocumentExists,
                          self.session_manager.update,
                          session_id='pepepepepe2321',
                          session_update_doc={'status': 'sleepy'})

    def test_update_raise_StorageEngineError_when_db_raises(self):
        self.mock_es.update.side_effect = Exception('regular test failure')
        self.assertRaises(exceptions.StorageEngineError,
                          self.session_manager.update,
                          session_id='pepepepepe2321',
                          session_update_doc={'status': 'sleepy'})


class TestElasticSearchEngineV2_backup(
    common.FreezerBaseTestCase, ElasticSearchDB
):

    @patch('freezer_api.storage.elasticv2.logging')
    @patch('freezer_api.storage.elasticv2.elasticsearch')
    def setUp(self, mock_logging, mock_elasticsearch):
        super().setUp()
        backend = 'elasticsearch'
        grp = cfg.OptGroup(backend)
        CONF.register_group(grp)
        CONF.register_opts(self._ES_OPTS, group=backend)
        mock_elasticsearch.Elasticsearch.return_value = mock.Mock()
        kwargs = {'hosts': 'http://elasticservaddr:1997'}
        self.eng = elastic.ElasticSearchEngineV2(backend=backend)
        self.eng.init(index='freezer', **kwargs)
        self.eng.backup_manager = mock.Mock()

    def test_get_backup_userid_and_backup_id_return_ok(self):
        self.eng.backup_manager.get.return_value = (
            common.fake_data_0_wrapped_backup_metadata
        )
        res = self.eng.get_backup(project_id='tecs',
                                  backup_id=common.fake_data_0_backup_id)

        self.assertEqual(common.fake_data_0_wrapped_backup_metadata, res)
        self.eng.backup_manager.get.assert_called_with(
            project_id=common.fake_data_0_wrapped_backup_metadata
            ['project_id'],
            doc_id=common.fake_data_0_wrapped_backup_metadata['backup_id']
        )

    def test_get_backup_list_with_userid_and_search_return_list(self):
        self.eng.backup_manager.search.return_value = [
            common.fake_data_0_wrapped_backup_metadata,
            common.fake_data_1_wrapped_backup_metadata]
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_backup(project_id='tecs',
                                     offset=3, limit=7,
                                     search=my_search)
        self.assertEqual(
            [
                common.fake_data_0_wrapped_backup_metadata,
                common.fake_data_1_wrapped_backup_metadata
            ], res
        )
        self.eng.backup_manager.search.assert_called_with(
            project_id='tecs',
            search=my_search,
            limit=7, offset=3)

    def test_get_backup_list_with_userid_and_search_return_empty(self):
        self.eng.backup_manager.search.return_value = []
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_backup(project_id='tecs',
                                     offset=3, limit=7,
                                     search=my_search)
        self.assertEqual([], res)
        self.eng.backup_manager.search.assert_called_with(
            project_id='tecs',
            search=my_search,
            limit=7, offset=3)

    def test_get_backup_userid_and_backup_id_not_found_returns_empty(self):
        self.eng.backup_manager.get.return_value = None
        res = self.eng.get_backup(project_id='tecs',
                                  backup_id=common.fake_data_0_backup_id)
        self.assertIsNone(res)
        self.eng.backup_manager.get.assert_called_with(
            project_id=common.fake_data_0_wrapped_backup_metadata
            ['project_id'],
            doc_id=common.fake_data_0_wrapped_backup_metadata['backup_id']
        )

    def test_add_backup_raises_when_data_is_malformed(self):
        self.assertRaises(exceptions.BadDataFormat, self.eng.add_backup,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id,
                          doc=common.fake_malformed_data_0_backup_metadata)

    def test_add_backup_ok(self):
        self.eng.backup_manager.search.return_value = []
        res = self.eng.add_backup(project_id='tecs',
                                  user_id=common.fake_data_0_user_id,
                                  doc=common.fake_data_0_backup_metadata)
        self.assertTrue(res)

    def test_add_backup_raises_when_manager_insert_raises(self):
        self.eng.backup_manager.search.return_value = []
        self.eng.backup_manager.insert.side_effect = (
            exceptions.StorageEngineError('regular test failure')
        )
        self.assertRaises(exceptions.StorageEngineError, self.eng.add_backup,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id,
                          doc=common.fake_data_0_backup_metadata)

    def test_delete_backup_ok(self):
        self.eng.backup_manager.delete.return_value = (
            common.fake_data_0_backup_id
        )
        res = self.eng.delete_backup(project_id='tecs',
                                     user_id=common.fake_data_0_user_id,
                                     backup_id=common.fake_data_0_backup_id)
        self.assertEqual(common.fake_data_0_backup_id, res)
        self.eng.backup_manager.delete.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_data_0_backup_id
        )

    def test_delete_backup_raises_when_es_delete_raises(self):
        self.eng.backup_manager.delete.side_effect = (
            exceptions.StorageEngineError()
        )
        self.assertRaises(exceptions.StorageEngineError,
                          self.eng.delete_backup,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id,
                          backup_id=common.fake_data_0_backup_id)

    def test_update_backup_ok(self):
        self.eng.backup_manager.get.return_value = (
            common.fake_data_0_wrapped_backup_metadata
        )
        self.eng.backup_manager.update.return_value = 1
        res = self.eng.update_backup(backup_id=common.fake_data_0_backup_id,
                                     patch_doc={'status': 'available'},
                                     project_id='tecs')
        self.assertEqual(common.fake_data_0_backup_id, res)
        self.eng.backup_manager.update.assert_called_with(
            common.fake_data_0_backup_id,
            {
                'status': 'available',
                'backup_metadata':
                    common.fake_data_0_wrapped_backup_metadata[
                        'backup_metadata']
            }
        )

    def test_add_backup_ignores_user_id_in_doc(self):
        self.eng.backup_manager.search.return_value = []
        doc = copy.deepcopy(common.fake_data_0_backup_metadata)
        doc['user_id'] = 'spoofed_user_id'
        self.eng.add_backup(project_id='tecs',
                            user_id=common.fake_data_0_user_id,
                            doc=doc)
        call_args = self.eng.backup_manager.insert.call_args[0]
        self.assertEqual(common.fake_data_0_user_id, call_args[0]['user_id'])

    def test_update_backup_ignores_user_id_in_patch(self):
        self.eng.backup_manager.get.return_value = (
            common.fake_data_0_wrapped_backup_metadata
        )
        self.eng.backup_manager.update.return_value = 1
        self.eng.update_backup(backup_id=common.fake_data_0_backup_id,
                               patch_doc={'user_id': 'spoofed_user_id',
                                          'status': 'available'},
                               project_id='tecs')
        update_body = self.eng.backup_manager.update.call_args[0][1]
        self.assertNotIn('user_id', update_body)

    def test_update_backup_cross_project_fails(self):
        self.eng.backup_manager.get.side_effect = exceptions.AccessForbidden(
            'Cross-project access forbidden')
        self.assertRaises(exceptions.AccessForbidden,
                          self.eng.update_backup,
                          backup_id=common.fake_data_0_backup_id,
                          patch_doc={'status': 'available'},
                          project_id='other_project')

    def test_delete_backup_cross_project_fails(self):
        self.eng.backup_manager.delete.side_effect = (
            exceptions.DocumentNotFound('Document not found')
        )
        self.assertRaises(exceptions.DocumentNotFound,
                          self.eng.delete_backup,
                          project_id='other_project',
                          user_id=common.fake_data_0_user_id,
                          backup_id=common.fake_data_0_backup_id)

    def test_update_backup_raises_when_not_found(self):
        self.eng.backup_manager.get.return_value = None
        self.assertRaises(exceptions.DocumentNotFound,
                          self.eng.update_backup,
                          backup_id='nonexistent_id',
                          patch_doc={'status': 'available'},
                          project_id='tecs')


class TestElasticSearchEngine_client(
    common.FreezerBaseTestCase, ElasticSearchDB
):
    @patch('freezer_api.storage.elasticv2.logging')
    @patch('freezer_api.storage.elasticv2.elasticsearch')
    def setUp(self, mock_logging, mock_elasticsearch):
        super().setUp()
        backend = 'elasticsearch'
        grp = cfg.OptGroup(backend)
        CONF.register_group(grp)
        CONF.register_opts(self._ES_OPTS, group=backend)
        mock_elasticsearch.Elasticsearch.return_value = mock.Mock()
        kwargs = {'hosts': 'http://elasticservaddr:1997'}
        self.eng = elastic.ElasticSearchEngineV2(backend=backend)
        self.eng.init(index='freezer', **kwargs)
        self.eng.client_manager = mock.Mock()

    def test_get_client_userid_and_client_id_return_1elem_list_(self):
        self.eng.client_manager.search.return_value = [
            common.fake_client_entry_0]
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.get_client(
            project_id='tecs',
            client_id=common.fake_client_info_0['client_id'],
            offset=6, limit=15,
            search=my_search)
        self.assertEqual([common.fake_client_entry_0], res)
        self.eng.client_manager.search.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_client_info_0['client_id'],
            search=my_search,
            limit=15, offset=6)

    def test_get_client_by_record_uuid(self):
        # Nothing answers to that client_id, so it is read as a uuid.
        self.eng.client_manager.search.return_value = []
        self.eng.es.search.return_value = {
            'hits': {'hits': [self._client_hit('node2-uuid', 'node2')]}}

        res = self.eng.get_client_by_ref(project_id='tecs',
                                         client_ref='node2-uuid')

        self.assertEqual('node2', res['client']['hostname'])
        self.eng.client_manager.get_uuid_query.assert_called_once_with(
            project_id='tecs', record_uuid='node2-uuid')

    def test_get_client_by_ref_refuses_a_client_id_with_several_records(self):
        self.eng.client_manager.search.return_value = [
            common.fake_client_entry_0, common.fake_client_entry_1]

        self.assertRaises(exceptions.UnprocessableEntity,
                          self.eng.get_client_by_ref,
                          project_id='tecs',
                          client_ref=common.fake_client_info_0['client_id'])

    def test_get_client_list_with_userid_and_search_return_list(self):
        self.eng.client_manager.search.return_value = [
            common.fake_client_entry_0, common.fake_client_entry_1]
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.get_client(
            project_id='tecs',
            offset=6, limit=15,
            search=my_search)
        self.assertEqual(
            [
                common.fake_client_entry_0,
                common.fake_client_entry_1
            ], res)
        self.eng.client_manager.search.assert_called_with(
            project_id='tecs',
            doc_id=None,
            search=my_search,
            limit=15, offset=6)

    def test_get_client_list_with_userid_and_search_return_empty_list(self):
        self.eng.client_manager.search.return_value = []
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.get_client(
            project_id='tecs',
            offset=6, limit=15,
            search=my_search)
        self.assertEqual([], res)
        self.eng.client_manager.search.assert_called_with(
            project_id='tecs',
            doc_id=None,
            search=my_search,
            limit=15, offset=6)

    def test_add_client_raises_when_data_is_malformed(self):
        doc = common.fake_client_info_0.copy()
        doc.pop('client_id')
        self.assertRaises(exceptions.BadDataFormat, self.eng.add_client,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_name,
                          doc=doc)

    def test_add_client_update(self):
        # Mocking es.search to return an existing document with ID
        # 'existing_id' and matching project_id
        self.eng.es.search.return_value = {
            'hits': {
                'hits': [
                    {
                        '_id': 'existing_id',
                        '_source': {'project_id': 'tecs',
                                    'client': {'uuid': 'uuid-1'}}
                    }
                ]
            }
        }
        res = self.eng.add_client(project_id='tecs',
                                  user_id=common.fake_data_0_user_id,
                                  doc=common.fake_client_info_0)

        # Registration answers with the record's uuid beside its id.
        self.assertEqual(
            (common.fake_client_info_0['client_id'], 'uuid-1'), res)
        # Verify it was updated with partial document
        self.eng.client_manager.update.assert_called_with(
            'existing_id', mock.ANY)

    def test_add_client_update_by_different_user_in_same_project(self):
        self.eng.es.search.return_value = {
            'hits': {
                'hits': [
                    {
                        '_id': 'existing_id',
                        '_source': {
                            'project_id': 'tecs',
                            'user_id': 'user_1',
                            'client': {'description': 'old description'}
                        }
                    }
                ]
            }
        }
        doc = common.fake_client_info_0.copy()
        doc['description'] = 'new description'
        res, _ = self.eng.add_client(project_id='tecs',
                                     user_id='user_2',
                                     doc=doc)
        self.assertEqual(common.fake_client_info_0['client_id'], res)
        self.eng.client_manager.update.assert_called_with(
            'existing_id', mock.ANY)

    def test_add_client_update_forbidden(self):
        # Mocking es.search to return an existing document with different
        # project_id
        self.eng.es.search.return_value = {
            'hits': {
                'hits': [
                    {
                        '_id': 'existing_id',
                        '_source': {'project_id': 'other_project'}
                    }
                ]
            }
        }
        doc = common.fake_client_info_0.copy()
        doc['is_central'] = True
        self.assertRaises(exceptions.DocumentExists, self.eng.add_client,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id,
                          doc=doc)

    def test_add_client_ok(self):
        self.eng.es.search.return_value = {'hits': {'hits': []}}
        res = self.eng.add_client(project_id='tecs',
                                  user_id=common.fake_data_0_user_id,
                                  doc=common.fake_client_info_0)
        client_id, client_uuid = res
        self.assertEqual(common.fake_client_info_0['client_id'], client_id)
        # A new record is named by the uuid the response carries.
        self.assertTrue(client_uuid)
        self.eng.client_manager.insert.assert_called_with(
            mock.ANY)

    def test_add_client_raises_when_manager_insert_raises(self):
        self.eng.es.search.return_value = {'hits': {'hits': []}}
        self.eng.client_manager.insert.side_effect = (
            exceptions.StorageEngineError('regular test failure')
        )
        self.assertRaises(exceptions.StorageEngineError, self.eng.add_client,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id,
                          doc=common.fake_client_info_0)

    def test_add_client_update_ignores_owner_change(self):
        # Mocking es.search to return an existing document
        self.eng.es.search.return_value = {
            'hits': {
                'hits': [
                    {
                        '_id': 'existing_id',
                        '_source': {
                            'project_id': 'original_project',
                            'user_id': 'original_user'
                        }
                    }
                ]
            }
        }
        doc = common.fake_client_info_0.copy()
        doc['project_id'] = 'malicious_project'
        doc['user_id'] = 'malicious_user'
        doc['is_central'] = True  # Trigger global search to find existing

        self.eng.add_client(project_id='original_project',
                            user_id='original_user',
                            doc=doc)

        # Verify update was called with only safe fields
        # Note: the update body should NOT contain project_id or user_id
        call_args = self.eng.client_manager.update.call_args
        update_body = call_args[0][1]
        self.assertNotIn('project_id', update_body)
        self.assertNotIn('user_id', update_body)
        self.assertIn('client', update_body)
        self.assertNotIn('project_id', update_body['client'])

    def test_add_client_different_projects_same_id(self):
        # Another project's private record of the client_id is left
        # alone, and this project gets its own.
        self.eng.es.search.return_value = {'hits': {'hits': []}}
        doc = common.fake_client_info_0.copy()

        self.eng.add_client(project_id='project_2', user_id='user_2',
                            doc=doc)

        # Only another project's central record would conflict
        self.eng.client_manager.get_search_query.assert_called_with(
            project_id='project_2', doc_id=doc['client_id'],
            all_projects=True,
            search={'match_not': [{'project_id': 'project_2'}],
                    'match': [{'client.is_central': True}]})
        self.eng.client_manager.get_identity_query.assert_called_with(
            project_id='project_2', client_id=doc['client_id'],
            hostname=None)
        self.eng.client_manager.update.assert_not_called()
        self.eng.client_manager.insert.assert_called_with(mock.ANY)

    def test_add_client_refuses_another_projects_central_client_id(self):
        hit = self._client_hit('other', None, project_id='project_1')
        hit['_source']['client']['is_central'] = True
        self.eng.es.search.return_value = {'hits': {'hits': [hit]}}

        self.assertRaises(exceptions.DocumentExists, self.eng.add_client,
                          project_id='project_2', user_id='user_2',
                          doc=common.fake_client_info_0.copy())
        self.eng.client_manager.insert.assert_not_called()

    def test_identity_query_selects_one_member_of_a_client(self):
        must = elastic.ClientTypeManagerV2.get_identity_query(
            project_id='tecs', client_id='backup-cluster',
            hostname='node2')['query']['filtered']['filter']['bool']['must']

        self.assertIn({"term": {"client.client_id": 'backup-cluster'}}, must)
        self.assertIn({"term": {"client.hostname": 'node2'}}, must)

    def test_identity_query_without_hostname_matches_the_unnamed_member(self):
        must = elastic.ClientTypeManagerV2.get_identity_query(
            project_id='tecs', client_id='backup-cluster',
            hostname=None)['query']['filtered']['filter']['bool']['must']

        # Not "any hostname": a registration sending none owns the
        # document that has none.
        self.assertIn({"bool": {"must_not": {
            "exists": {"field": "client.hostname"}}}}, must)

    def test_add_client_no_change_no_update(self):
        # Mocking es.search to return an existing document
        doc = common.get_fake_client_0()['client']
        self.eng.es.search.return_value = {
            'hits': {
                'hits': [
                    {
                        '_id': 'existing_id',
                        '_source': {
                            'project_id': 'tecs',
                            'user_id': common.fake_data_0_user_id,
                            'client': doc
                        }
                    }
                ]
            }
        }

        self.eng.add_client(project_id='tecs',
                            user_id=common.fake_data_0_user_id,
                            doc=doc)

        # Verify update was NOT called
        self.eng.client_manager.update.assert_not_called()

    def test_add_client_refuses_duplicate_records_of_one_hostname(self):
        # Same rule as the SQLAlchemy driver: two documents for one
        # identity are indistinguishable, so neither is updated.
        doc = common.get_fake_client_0()['client']
        source = {'project_id': 'tecs',
                  'user_id': common.fake_data_0_user_id,
                  'client': doc}
        self.eng.es.search.return_value = {
            'hits': {'hits': [{'_id': 'first', '_source': source},
                              {'_id': 'second', '_source': source}]}
        }

        self.assertRaises(exceptions.DocumentExists, self.eng.add_client,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id, doc=doc)
        self.eng.client_manager.update.assert_not_called()
        self.eng.client_manager.insert.assert_not_called()

    def _client_hit(self, doc_id, hostname, project_id='tecs'):
        client = dict(common.get_fake_client_0()['client'],
                      hostname=hostname, uuid=doc_id)
        return {'_id': doc_id,
                '_source': {'project_id': project_id,
                            'user_id': common.fake_data_0_user_id,
                            'client': client}}

    def test_delete_client_ok(self):
        self.eng.es.search.return_value = {
            'hits': {'hits': [self._client_hit('only', 'node1')]}}

        res = self.eng.delete_client(project_id='tecs',
                                     user_id=common.fake_data_0_user_id,
                                     client_ref=common.fake_client_info_0[
                                         'client_id'])

        self.assertEqual(common.fake_client_info_0['client_id'], res)
        self.eng.client_manager.delete_by_id.assert_called_once_with('only')

    def test_add_client_ignores_user_id_in_doc(self):
        self.eng.es.search.return_value = {'hits': {'hits': []}}
        doc = common.fake_client_info_0.copy()
        doc['user_id'] = 'spoofed_user_id'
        self.eng.add_client(project_id='tecs',
                            user_id=common.fake_data_0_user_id,
                            doc=doc)
        call_args = self.eng.client_manager.insert.call_args[0]
        self.assertEqual(common.fake_data_0_user_id, call_args[0]['user_id'])

    def test_delete_client_cross_project_fails(self):
        self.eng.es.search.return_value = {'hits': {'hits': []}}
        self.assertRaises(exceptions.DocumentNotFound,
                          self.eng.delete_client,
                          project_id='other_project',
                          user_id='user_2',
                          client_ref=common.fake_client_info_0['client_id'])
        self.eng.client_manager.delete_by_id.assert_not_called()

    def test_delete_client_refuses_a_client_id_with_several_records(self):
        # Removing one scheduler must never remove its siblings.
        self.eng.es.search.return_value = {
            'hits': {'hits': [self._client_hit('first', 'node1'),
                              self._client_hit('second', 'node2')]}}

        self.assertRaises(exceptions.UnprocessableEntity,
                          self.eng.delete_client,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id,
                          client_ref=common.fake_client_info_0['client_id'])
        self.eng.client_manager.delete_by_id.assert_not_called()

    def test_delete_client_by_record_uuid(self):
        # Nothing answers to that client_id, so it is read as a uuid.
        self.eng.es.search.side_effect = [
            {'hits': {'hits': []}},
            {'hits': {'hits': [self._client_hit('node2-uuid', 'node2')]}}]

        self.eng.delete_client(project_id='tecs',
                               user_id=common.fake_data_0_user_id,
                               client_ref='node2-uuid')

        self.eng.client_manager.delete_by_id.assert_called_once_with(
            'node2-uuid')

    def test_delete_client_raises_when_es_delete_raises(self):
        self.eng.es.search.return_value = {
            'hits': {'hits': [self._client_hit('only', 'node1')]}}
        self.eng.client_manager.delete_by_id.side_effect = (
            exceptions.StorageEngineError()
        )
        self.assertRaises(exceptions.StorageEngineError,
                          self.eng.delete_client,
                          project_id='tecs',
                          user_id=common.fake_data_0_user_id,
                          client_ref=common.fake_client_info_0['client_id'])


class TestElasticSearchEngine_job(common.FreezerBaseTestCase, ElasticSearchDB):
    @patch('freezer_api.storage.elasticv2.logging')
    @patch('freezer_api.storage.elasticv2.elasticsearch')
    def setUp(self, mock_elasticsearch, mock_logging):
        super().setUp()
        backend = 'elasticsearch'
        grp = cfg.OptGroup(backend)
        CONF.register_group(grp)
        CONF.register_opts(self._ES_OPTS, group=backend)
        mock_elasticsearch.Elasticsearch.return_value = mock.Mock()
        kwargs = {'hosts': 'http://elasticservaddr:1997'}
        self.eng = elastic.ElasticSearchEngineV2(backend=backend)
        self.eng.init(index='freezer', **kwargs)
        self.eng.job_manager = mock.Mock()
        self.eng.client_manager = mock.Mock()

    def test_get_job_userid_and_job_id_return_doc(self):
        self.eng.job_manager.get.return_value = common.get_fake_job_0()
        res = self.eng.get_job(project_id='tecs',
                               job_id=common.fake_job_0['job_id'])
        self.assertEqual(common.fake_job_0, res)
        self.eng.job_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_job_0['job_id'], all_projects=False)

    def test_get_job_userid_and_job_id_return_none(self):
        self.eng.job_manager.get.return_value = None
        res = self.eng.get_job(project_id='tecs',
                               job_id=common.fake_job_0['job_id'])
        self.assertIsNone(res)
        self.eng.job_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_job_0['job_id'], all_projects=False)

    def test_get_job_with_userid_and_search_return_list(self):
        self.eng.job_manager.search.return_value = \
            [common.fake_job_0, common.fake_job_0]
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_job(project_id='tecs',
                                  offset=6, limit=15,
                                  search=my_search)
        self.assertEqual([common.fake_job_0, common.fake_job_0], res)
        self.eng.job_manager.search.assert_called_with(
            project_id='tecs',
            all_projects=False,
            search=my_search,
            limit=15, offset=6)

    def test_get_job_with_userid_and_search_return_empty_list(self):
        self.eng.job_manager.search.return_value = []
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_job(project_id='tecs',
                                  offset=6, limit=15,
                                  search=my_search)
        self.assertEqual([], res)
        self.eng.job_manager.search.assert_called_with(
            project_id='tecs',
            all_projects=False,
            search=my_search,
            limit=15, offset=6)

    @patch('freezer_api.common.elasticv2_utils.JobDoc')
    def test_add_job_ok(self, mock_jobdoc):
        mock_jobdoc.create.return_value = common.get_fake_job_0()
        self.eng.job_manager.insert.return_value = (True, 1)
        self.eng.client_manager.search.return_value = [
            common.get_fake_client_job_0()]
        res = self.eng.add_job(project_id='tecs',
                               user_id=common.fake_job_0_user_id,
                               doc=common.get_fake_job_0())
        self.assertEqual(common.fake_job_0_job_id, res)
        self.eng.job_manager.insert.assert_called_with(
            common.fake_job_0, common.fake_job_0_job_id
        )

    def test_add_job_raises_StorageEngineError_when_manager_insert_raises(
            self):
        self.eng.job_manager.get.return_value = None
        self.eng.job_manager.insert.side_effect = (
            exceptions.StorageEngineError('regular test failure')
        )
        self.eng.client_manager.search.return_value = [
            common.get_fake_client_job_0()]
        self.assertRaises(exceptions.StorageEngineError, self.eng.add_job,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          doc=common.get_fake_job_0())

    def test_delete_job_ok(self):
        self.eng.job_manager.delete.return_value = common.fake_job_0['job_id']
        res = self.eng.delete_job(project_id='tecs',
                                  user_id=common.fake_job_0_user_id,
                                  job_id=common.fake_job_0_job_id)
        self.assertEqual(common.fake_job_0_job_id, res)
        self.eng.job_manager.delete.assert_called_with(
            doc_id=common.fake_job_0_job_id,
            project_id='tecs'
        )

    def test_delete_client_raises_StorageEngineError_when_es_delete_raises(
            self):
        self.eng.job_manager.delete.side_effect = (
            exceptions.StorageEngineError()
        )
        self.assertRaises(exceptions.StorageEngineError, self.eng.delete_job,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          job_id=common.fake_job_0_job_id)

    def test_update_job_raises_DocumentNotFound_when_doc_not_exists(self):
        self.eng.job_manager.get.side_effect = exceptions.DocumentNotFound(
            'regular test failure')
        patch = {'job_id': 'black_milk'}
        self.assertRaises(exceptions.DocumentNotFound, self.eng.update_job,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          job_id=common.fake_job_0_job_id,
                          patch_doc=patch)

    def test_update_job_raises_DocumentNotFound_when_update_raises(
            self):
        self.eng.job_manager.get.return_value = common.get_fake_job_0()
        patch = {'job_id': 'black_milk'}
        self.eng.job_manager.update.side_effect = exceptions.DocumentNotFound(
            'regular test failure')
        self.assertRaises(exceptions.DocumentNotFound, self.eng.update_job,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          job_id=common.fake_job_0_job_id,
                          patch_doc=patch)

    def test_update_job_returns_new_doc_version(self):
        self.eng.job_manager.get.return_value = common.get_fake_job_0()
        patch = {'job_id': 'group_four'}
        self.eng.job_manager.update.return_value = 11
        res = self.eng.update_job(project_id='tecs',
                                  user_id=common.fake_job_0_user_id,
                                  job_id=common.fake_job_0_job_id,
                                  patch_doc=patch)
        self.assertEqual(11, res)
        self.eng.job_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_job_0_job_id
        )
        self.eng.job_manager.update.assert_called_with(
            common.fake_job_0_job_id, {})

    def test_add_job_ignores_user_id_in_doc(self):
        doc = copy.deepcopy(common.get_fake_job_0())
        doc['user_id'] = 'spoofed_user_id'
        self.eng.job_manager.insert.return_value = (True, 1)
        self.eng.client_manager.search.return_value = [
            common.get_fake_client_job_0()]
        self.eng.add_job(user_id=common.fake_job_0_user_id,
                         doc=doc,
                         project_id='tecs')
        call_args = self.eng.job_manager.insert.call_args[0]
        self.assertEqual(common.fake_job_0_user_id, call_args[0]['user_id'])

    def test_update_job_ignores_user_id_in_patch(self):
        self.eng.job_manager.get.return_value = common.get_fake_job_0()
        patch = {'user_id': 'spoofed_user_id', 'description': 'updated_desc'}
        self.eng.job_manager.update.return_value = 11
        res = self.eng.update_job(project_id='tecs',
                                  user_id='user_2',
                                  job_id=common.fake_job_0_job_id,
                                  patch_doc=patch)
        self.assertEqual(11, res)
        self.eng.job_manager.update.assert_called_with(
            common.fake_job_0_job_id,
            {'description': 'updated_desc'}
        )

    def test_replace_job_keeps_owner(self):
        doc = copy.deepcopy(common.get_fake_job_0())
        doc['user_id'] = 'spoofed_user_id'
        self.eng.job_manager.get.return_value = common.get_fake_job_0()
        self.eng.job_manager.insert.return_value = (False, 3)
        self.eng.client_manager.search.return_value = [
            common.get_fake_client_job_0()]
        self.eng.replace_job(project_id='tecs',
                             user_id='user_2',
                             job_id=common.fake_job_0_job_id,
                             doc=doc)
        call_args = self.eng.job_manager.insert.call_args[0]
        self.assertEqual(common.fake_job_0_user_id, call_args[0]['user_id'])

    def test_replace_job_not_existing_sets_requester_as_owner(self):
        self.eng.job_manager.get.side_effect = exceptions.DocumentNotFound(
            'not found')
        self.eng.job_manager.insert.return_value = (True, 1)
        self.eng.client_manager.search.return_value = [
            common.get_fake_client_job_0()]
        self.eng.replace_job(project_id='tecs',
                             user_id='user_2',
                             job_id=common.fake_job_0_job_id,
                             doc=common.get_fake_job_0())
        call_args = self.eng.job_manager.insert.call_args[0]
        self.assertEqual('user_2', call_args[0]['user_id'])

    def test_update_job_cross_project_fails(self):
        self.eng.job_manager.get.side_effect = exceptions.AccessForbidden(
            'Cross-project access forbidden')
        self.assertRaises(exceptions.AccessForbidden,
                          self.eng.update_job,
                          project_id='other_project',
                          user_id='user_2',
                          job_id=common.fake_job_0_job_id,
                          patch_doc={'description': 'hijack'})

    def test_replace_job_cross_project_fails(self):
        self.eng.job_manager.get.side_effect = exceptions.AccessForbidden(
            'Cross-project access forbidden')
        self.assertRaises(exceptions.AccessForbidden,
                          self.eng.replace_job,
                          project_id='other_project',
                          user_id='user_2',
                          job_id=common.fake_job_0_job_id,
                          doc=common.get_fake_job_0())

    def test_delete_job_cross_project_fails(self):
        self.eng.job_manager.delete.side_effect = (
            exceptions.DocumentNotFound('Document not found')
        )
        self.assertRaises(exceptions.DocumentNotFound,
                          self.eng.delete_job,
                          project_id='other_project',
                          user_id='user_2',
                          job_id=common.fake_job_0_job_id)

    def test_replace_job_raises_AccessForbidden_when_job_manager_raises(
            self):
        self.eng.job_manager.get.side_effect = exceptions.AccessForbidden(
            'regular test failure')
        self.eng.job_manager.insert.return_value = (True, 3)
        self.assertRaises(exceptions.AccessForbidden, self.eng.replace_job,
                          project_id='tecs',
                          user_id=common.fake_job_0_user_id,
                          job_id=common.fake_job_0_job_id,
                          doc=common.get_fake_job_0())

    def test_replace_job_returns_ok_when_doc_is_new(self):
        self.eng.job_manager.get.side_effect = exceptions.DocumentNotFound(
            'regular test failure')
        self.eng.job_manager.insert.return_value = (True, 1)
        self.eng.client_manager.search.return_value = [
            common.get_fake_client_job_0()]
        res = self.eng.replace_job(project_id='tecs',
                                   user_id=common.fake_job_0_user_id,
                                   job_id=common.fake_job_0_job_id,
                                   doc=common.get_fake_job_0())
        self.assertEqual(1, res)

    def test_replace_job_returns_version_1_when_doc_is_overwritten(self):
        self.eng.job_manager.get.return_value = common.get_fake_job_0()
        self.eng.job_manager.insert.return_value = (False, 3)
        self.eng.client_manager.search.return_value = [
            common.get_fake_client_job_0()]
        res = self.eng.replace_job(project_id='tecs',
                                   user_id=common.fake_job_0_user_id,
                                   job_id=common.fake_job_0_job_id,
                                   doc=common.get_fake_job_0())
        self.assertEqual(3, res)
        self.eng.job_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_job_0_job_id
        )


class TestElasticSearchEngine_action(
    common.FreezerBaseTestCase, ElasticSearchDB
):
    @patch('freezer_api.storage.elasticv2.logging')
    @patch('freezer_api.storage.elasticv2.elasticsearch')
    def setUp(self, mock_elasticsearch, mock_logging):
        super().setUp()
        backend = 'elasticsearch'
        grp = cfg.OptGroup(backend)
        CONF.register_group(grp)
        CONF.register_opts(self._ES_OPTS, group=backend)
        mock_elasticsearch.Elasticsearch.return_value = mock.Mock()
        kwargs = {'hosts': 'http://elasticservaddr:1997'}
        self.eng = elastic.ElasticSearchEngineV2(backend=backend)
        self.eng.init(index='freezer', **kwargs)
        self.eng.action_manager = mock.Mock()

    def test_get_action_userid_and_action_id_return_doc(self):
        self.eng.action_manager.get.return_value = common.get_fake_action_0()
        res = self.eng.get_action(project_id='tecs',
                                  action_id=common.fake_action_0['action_id'])
        self.assertEqual(common.fake_action_0, res)
        self.eng.action_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_action_0['action_id'])

    def test_get_action_userid_and_action_id_return_none(self):
        self.eng.action_manager.get.return_value = None
        res = self.eng.get_action(project_id='tecs',
                                  action_id=common.fake_action_0['action_id'])
        self.assertIsNone(res)
        self.eng.action_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_action_0['action_id'])

    def test_get_action_with_userid_and_search_return_list(self):
        self.eng.action_manager.search.return_value = \
            [common.fake_action_0, common.fake_action_0]
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_action(project_id='tecs',
                                     offset=6, limit=15,
                                     search=my_search)
        self.assertEqual([common.fake_action_0, common.fake_action_0], res)
        self.eng.action_manager.search.assert_called_with(
            project_id='tecs',
            search=my_search,
            limit=15, offset=6)

    def test_get_action_with_userid_and_search_return_empty_list(self):
        self.eng.action_manager.search.return_value = []
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_action(project_id='tecs',
                                     offset=6, limit=15,
                                     search=my_search)
        self.assertEqual([], res)
        self.eng.action_manager.search.assert_called_with(
            project_id='tecs',
            search=my_search,
            limit=15, offset=6)

    @patch('freezer_api.common.elasticv2_utils.ActionDoc')
    def test_add_action_ok(self, mock_actiondoc):
        mock_actiondoc.create.return_value = common.get_fake_action_0()
        self.eng.action_manager.insert.return_value = (True, 1)
        res = self.eng.add_action(project_id='tecs',
                                  user_id=common.fake_action_0['user_id'],
                                  doc=common.get_fake_action_0())
        self.assertEqual(common.fake_action_0['action_id'], res)
        self.eng.action_manager.insert.assert_called_with(
            common.fake_action_0, common.fake_action_0['action_id']
        )

    def test_add_action_raises_StorageEngineError_when_manager_insert_raises(
            self):
        self.eng.action_manager.get.return_value = None
        self.eng.action_manager.insert.side_effect = (
            exceptions.StorageEngineError('regular test failure')
        )
        self.assertRaises(exceptions.StorageEngineError, self.eng.add_action,
                          project_id='tecs',
                          user_id=common.fake_action_0['user_id'],
                          doc=common.get_fake_action_0())

    def test_delete_action_ok(self):
        self.eng.action_manager.delete.return_value = common.fake_action_0[
            'action_id']
        res = self.eng.delete_action(
            project_id='tecs',
            user_id=common.fake_action_0['user_id'],
            action_id=common.fake_action_0['action_id'])
        self.assertEqual(common.fake_action_0['action_id'], res)
        self.eng.action_manager.delete.assert_called_with(
            doc_id=common.fake_action_0['action_id'],
            project_id='tecs'
        )

    def test_delete_client_raises_StorageEngineError_when_es_delete_raises(
            self):
        self.eng.action_manager.delete.side_effect = (
            exceptions.StorageEngineError()
        )
        self.assertRaises(exceptions.StorageEngineError,
                          self.eng.delete_action,
                          project_id='tecs',
                          user_id=common.fake_action_0['action_id'],
                          action_id=common.fake_action_0['action_id'])

    def test_update_action_raises_DocumentNotFound_when_doc_not_exists(self):
        self.eng.action_manager.get.side_effect = exceptions.DocumentNotFound(
            'regular test failure')
        patch = {'action_id': 'black_milk'}
        self.assertRaises(exceptions.DocumentNotFound, self.eng.update_action,
                          project_id='tecs',
                          action_id=common.fake_action_0['action_id'],
                          patch_doc=patch)

    def test_update_action_raises_DocumentNotFound_when_update_raises(
            self):
        self.eng.action_manager.get.return_value = common.get_fake_action_0()
        patch = {'action_id': 'black_milk'}
        self.eng.action_manager.update.side_effect = (
            exceptions.DocumentNotFound('regular test failure')
        )
        self.assertRaises(exceptions.DocumentNotFound, self.eng.update_action,
                          project_id='tecs',
                          action_id=common.fake_action_0['action_id'],
                          patch_doc=patch)

    def test_update_action_returns_new_doc_version(self):
        self.eng.action_manager.get.return_value = common.get_fake_action_0()
        patch = {'action_id': 'group_four'}
        self.eng.action_manager.update.return_value = 11
        res = self.eng.update_action(
            project_id='tecs',
            action_id=common.fake_action_0['action_id'],
            patch_doc=patch)
        self.assertEqual(11, res)
        self.eng.action_manager.update.assert_called_with(
            common.fake_action_0['action_id'], {})

    def test_add_action_ignores_user_id_in_doc(self):
        doc = copy.deepcopy(common.get_fake_action_0())
        doc['user_id'] = 'spoofed_user_id'
        self.eng.action_manager.insert.return_value = (True, 1)
        res = self.eng.add_action(project_id='tecs',
                                  user_id=common.fake_action_0['user_id'],
                                  doc=doc)
        self.assertEqual(common.fake_action_0['action_id'], res)
        call_args = self.eng.action_manager.insert.call_args[0]
        self.assertEqual(common.fake_action_0['user_id'],
                         call_args[0]['user_id'])

    def test_update_action_ignores_user_id_in_patch(self):
        self.eng.action_manager.get.return_value = common.get_fake_action_0()
        patch = {'user_id': 'spoofed_user_id', 'action': 'backup'}
        self.eng.action_manager.update.return_value = 11
        res = self.eng.update_action(
            project_id='tecs',
            action_id=common.fake_action_0['action_id'],
            patch_doc=patch)
        self.assertEqual(11, res)
        self.eng.action_manager.update.assert_called_with(
            common.fake_action_0['action_id'],
            {'action': 'backup'}
        )

    def test_replace_action_keeps_owner(self):
        doc = copy.deepcopy(common.get_fake_action_0())
        doc['user_id'] = 'spoofed_user_id'
        self.eng.action_manager.get.return_value = common.get_fake_action_0()
        self.eng.action_manager.insert.return_value = (False, 3)
        self.eng.replace_action(project_id='tecs',
                                user_id='user_2',
                                action_id=common.fake_action_0['action_id'],
                                doc=doc)
        call_args = self.eng.action_manager.insert.call_args[0]
        self.assertEqual(common.fake_action_0['user_id'],
                         call_args[0]['user_id'])

    def test_replace_action_not_existing_sets_requester_as_owner(self):
        self.eng.action_manager.get.side_effect = (
            exceptions.DocumentNotFound('not found'))
        self.eng.action_manager.insert.return_value = (True, 1)
        self.eng.replace_action(project_id='tecs',
                                user_id='user_2',
                                action_id=common.fake_action_0['action_id'],
                                doc=common.get_fake_action_0())
        call_args = self.eng.action_manager.insert.call_args[0]
        self.assertEqual('user_2', call_args[0]['user_id'])

    def test_update_action_cross_project_fails(self):
        self.eng.action_manager.get.side_effect = exceptions.AccessForbidden(
            'Cross-project access forbidden')
        self.assertRaises(exceptions.AccessForbidden,
                          self.eng.update_action,
                          project_id='other_project',
                          action_id=common.fake_action_0['action_id'],
                          patch_doc={'action': 'backup'})

    def test_replace_action_cross_project_fails(self):
        self.eng.action_manager.get.side_effect = exceptions.AccessForbidden(
            'Cross-project access forbidden')
        self.assertRaises(exceptions.AccessForbidden,
                          self.eng.replace_action,
                          project_id='other_project',
                          user_id='user_2',
                          action_id=common.fake_action_0['action_id'],
                          doc=common.get_fake_action_0())

    def test_delete_action_cross_project_fails(self):
        self.eng.action_manager.delete.side_effect = (
            exceptions.DocumentNotFound('Document not found')
        )
        self.assertRaises(exceptions.DocumentNotFound,
                          self.eng.delete_action,
                          project_id='other_project',
                          user_id='user_2',
                          action_id=common.fake_action_0['action_id'])

    def test_replace_action_raises_AccessForbidden_when_action_manager_raises(
            self):
        self.eng.action_manager.get.side_effect = exceptions.AccessForbidden(
            'regular test failure')
        self.eng.action_manager.insert.return_value = (True, 3)
        self.assertRaises(exceptions.AccessForbidden, self.eng.replace_action,
                          project_id='tecs',
                          user_id=common.fake_action_0['action_id'],
                          action_id=common.fake_action_0['action_id'],
                          doc=common.get_fake_action_0())

    # def test_replace_action_returns_ok_when_doc_is_new(self):
    #     self.eng.action_manager.get.side_effect = (
    #         exceptions.DocumentNotFound('regular test failure')
    #     )
    #     self.eng.action_manager.insert.return_value = (True, 1)
    #     res = self.eng.replace_action(
    #
    #         action_id=common.fake_action_0['action_id'],
    #         doc=common.get_fake_action_0())
    #     self.assertEqual(res, 1)
    #
    # def test_replace_action_returns_version_1_when_doc_is_overwritten(
    #         self):
    #     self.eng.action_manager.get.return_value = common.get_fake_action_0()
    #     self.eng.action_manager.insert.return_value = (False, 3)
    #     res = self.eng.replace_action(
    #
    #         action_id=common.fake_action_0['action_id'],
    #         doc=common.get_fake_action_0())
    #     self.assertEqual(res, 3)


class TestElasticSearchEngine_session(
    common.FreezerBaseTestCase, ElasticSearchDB
):
    @patch('freezer_api.storage.elasticv2.logging')
    @patch('freezer_api.storage.elasticv2.elasticsearch')
    def setUp(self, mock_elasticsearch, mock_logging):
        super().setUp()
        backend = 'elasticsearch'
        grp = cfg.OptGroup(backend)
        CONF.register_group(grp)
        CONF.register_opts(self._ES_OPTS, group=backend)
        mock_elasticsearch.Elasticsearch.return_value = mock.Mock()
        kwargs = {'hosts': 'http://elasticservaddr:1997'}
        self.eng = elastic.ElasticSearchEngineV2(backend=backend)
        self.eng.init(index='freezer', **kwargs)
        self.eng.session_manager = mock.Mock()

    def test_get_session_userid_and_session_id_return_doc(self):
        self.eng.session_manager.get.return_value = common.get_fake_session_0()
        res = self.eng.get_session(project_id='tecs',
                                   session_id=common.fake_session_0[
                                       'session_id'])
        self.assertEqual(common.fake_session_0, res)
        self.eng.session_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_session_0['session_id'])

    def test_get_session_userid_and_session_id_return_none(self):
        self.eng.session_manager.get.return_value = None
        res = self.eng.get_session(project_id='tecs',
                                   session_id=common.fake_session_0[
                                       'session_id'])
        self.assertIsNone(res)
        self.eng.session_manager.get.assert_called_with(
            project_id='tecs',
            doc_id=common.fake_session_0['session_id'])

    def test_get_session_with_userid_and_search_return_list(self):
        self.eng.session_manager.search.return_value = \
            [common.fake_session_0, common.fake_session_0]
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_session(
            project_id='tecs',
            offset=6, limit=15,
            search=my_search)
        self.assertEqual([common.fake_session_0, common.fake_session_0], res)
        self.eng.session_manager.search.assert_called_with(
            project_id='tecs',
            search=my_search,
            limit=15, offset=6)

    def test_get_session_with_userid_and_search_return_empty_list(self):
        self.eng.session_manager.search.return_value = []
        my_search = {'match': [{'some_field': 'some text'},
                               {'description': 'some other text'}]}
        res = self.eng.search_session(
            project_id='tecs',
            offset=6, limit=15,
            search=my_search)
        self.assertEqual([], res)
        self.eng.session_manager.search.assert_called_with(
            project_id='tecs',
            search=my_search,
            limit=15, offset=6)

    @patch('freezer_api.common.elasticv2_utils.SessionDoc')
    def test_add_session_ok(self, mock_sessiondoc):
        mock_sessiondoc.create.return_value = common.get_fake_session_0()
        self.eng.session_manager.insert.return_value = (True, 1)
        res = self.eng.add_session(project_id='tecs',
                                   user_id=common.fake_session_0['user_id'],
                                   doc=common.get_fake_session_0())
        self.assertEqual(common.fake_session_0['session_id'], res)
        self.eng.session_manager.insert.assert_called_with(
            common.fake_session_0,
            common.fake_session_0['session_id'])

    def test_add_session_raises_StorageEngineError_when_manager_insert_raises(
            self):
        self.eng.session_manager.get.return_value = None
        self.eng.session_manager.insert.side_effect = (
            exceptions.StorageEngineError('regular test failure')
        )
        self.assertRaises(exceptions.StorageEngineError, self.eng.add_session,
                          project_id='tecs',
                          user_id=common.fake_session_0['user_id'],
                          doc=common.get_fake_session_0())

    def test_delete_session_ok(self):
        self.eng.session_manager.delete.return_value = common.fake_session_0[
            'session_id']
        res = self.eng.delete_session(
            project_id='tecs',
            user_id=common.fake_session_0['user_id'],
            session_id=common.fake_session_0['session_id'])
        self.assertEqual(common.fake_session_0['session_id'], res)
        self.eng.session_manager.delete.assert_called_with(
            doc_id=common.fake_session_0['session_id'],
            project_id='tecs'
        )

    def test_delete_client_raises_StorageEngineError_when_es_delete_raises(
            self):
        self.eng.session_manager.delete.side_effect = (
            exceptions.StorageEngineError()
        )
        self.assertRaises(exceptions.StorageEngineError,
                          self.eng.delete_session,
                          project_id='tecs',
                          user_id=common.fake_session_0['session_id'],
                          session_id=common.fake_session_0['session_id'])

    def test_update_session_raises_DocumentNotFound_when_doc_not_exists(self):
        self.eng.session_manager.get.side_effect = exceptions.DocumentNotFound(
            'regular test failure')
        patch = {'session_id': 'black_milk'}
        self.assertRaises(exceptions.DocumentNotFound, self.eng.update_session,
                          project_id='tecs',
                          session_id=common.fake_session_0['session_id'],
                          patch_doc=patch)

    def test_update_session_raises_DocumentNotFound_when_update_raises(
            self):
        self.eng.session_manager.get.return_value = common.get_fake_session_0()
        patch = {'session_id': 'black_milk'}
        self.eng.session_manager.update.side_effect = (
            exceptions.DocumentNotFound('regular test failure')
        )
        self.assertRaises(exceptions.DocumentNotFound, self.eng.update_session,
                          project_id='tecs',
                          session_id=common.fake_session_0['session_id'],
                          patch_doc=patch)

    def test_update_session_returns_new_doc_version(self):
        self.eng.session_manager.get.return_value = common.get_fake_session_0()
        patch = {'session_id': 'group_four'}
        self.eng.session_manager.update.return_value = 11
        res = self.eng.update_session(
            project_id='tecs',
            session_id=common.fake_session_0['session_id'],
            patch_doc=patch)
        self.assertEqual(11, res)
        self.eng.session_manager.update.assert_called_with(
            common.fake_session_0['session_id'], {})

    def test_add_session_ignores_user_id_in_doc(self):
        doc = copy.deepcopy(common.get_fake_session_0())
        doc['user_id'] = 'spoofed_user_id'
        self.eng.session_manager.insert.return_value = (True, 1)
        res = self.eng.add_session(project_id='tecs',
                                   user_id=common.fake_session_0['user_id'],
                                   doc=doc)
        call_args = self.eng.session_manager.insert.call_args[0]
        self.assertEqual(res, call_args[0]['session_id'])
        self.assertEqual(common.fake_session_0['user_id'],
                         call_args[0]['user_id'])

    def test_update_session_ignores_user_id_in_patch(self):
        self.eng.session_manager.get.return_value = common.get_fake_session_0()
        patch = {'user_id': 'spoofed_user_id', 'description': 'updated_desc'}
        self.eng.session_manager.update.return_value = 11
        res = self.eng.update_session(
            project_id='tecs',
            session_id=common.fake_session_0['session_id'],
            patch_doc=patch)
        self.assertEqual(11, res)
        self.eng.session_manager.update.assert_called_with(
            common.fake_session_0['session_id'],
            {'description': 'updated_desc'}
        )

    def test_replace_session_keeps_owner(self):
        doc = copy.deepcopy(common.get_fake_session_0())
        doc['user_id'] = 'spoofed_user_id'
        self.eng.session_manager.get.return_value = common.get_fake_session_0()
        self.eng.session_manager.insert.return_value = (False, 3)
        self.eng.replace_session(
            project_id='tecs',
            user_id='user_2',
            session_id=common.fake_session_0['session_id'],
            doc=doc)
        call_args = self.eng.session_manager.insert.call_args[0]
        self.assertEqual(common.fake_session_0['user_id'],
                         call_args[0]['user_id'])

    def test_replace_session_not_existing_sets_requester_as_owner(self):
        self.eng.session_manager.get.side_effect = (
            exceptions.DocumentNotFound('not found'))
        self.eng.session_manager.insert.return_value = (True, 1)
        self.eng.replace_session(
            project_id='tecs',
            user_id='user_2',
            session_id=common.fake_session_0['session_id'],
            doc=common.get_fake_session_0())
        call_args = self.eng.session_manager.insert.call_args[0]
        self.assertEqual('user_2', call_args[0]['user_id'])

    def test_update_session_cross_project_fails(self):
        self.eng.session_manager.get.side_effect = exceptions.AccessForbidden(
            'Cross-project access forbidden')
        self.assertRaises(exceptions.AccessForbidden,
                          self.eng.update_session,
                          project_id='other_project',
                          session_id=common.fake_session_0['session_id'],
                          patch_doc={'description': 'hijack'})

    def test_replace_session_cross_project_fails(self):
        self.eng.session_manager.get.side_effect = exceptions.AccessForbidden(
            'Cross-project access forbidden')
        self.assertRaises(exceptions.AccessForbidden,
                          self.eng.replace_session,
                          project_id='other_project',
                          user_id='user_2',
                          session_id=common.fake_session_0['session_id'],
                          doc=common.get_fake_session_0())

    def test_delete_session_cross_project_fails(self):
        self.eng.session_manager.delete.side_effect = (
            exceptions.DocumentNotFound('Document not found')
        )
        self.assertRaises(exceptions.DocumentNotFound,
                          self.eng.delete_session,
                          project_id='other_project',
                          user_id='user_2',
                          session_id=common.fake_session_0['session_id'])

    def test_replace_session_raises_AccessForbidden_when_session_manager_raise(
            self):
        self.eng.session_manager.get.side_effect = exceptions.AccessForbidden(
            'regular test failure')
        self.eng.session_manager.insert.return_value = (True, 3)
        self.assertRaises(exceptions.AccessForbidden, self.eng.replace_session,
                          project_id='tecs',
                          user_id=common.fake_session_0['session_id'],
                          session_id=common.fake_session_0['session_id'],
                          doc=common.get_fake_session_0())

    def test_replace_session_returns_ok_when_doc_is_new(self):
        self.eng.session_manager.get.side_effect = exceptions.DocumentNotFound(
            'regular test failure')
        self.eng.session_manager.insert.return_value = (True, 1)
        res = self.eng.replace_session(
            project_id='tecs',
            user_id=common.fake_session_0['user_id'],
            session_id=common.fake_session_0['session_id'],
            doc=common.get_fake_session_0())
        self.assertEqual(1, res)

    def test_replace_session_returns_version_1_when_doc_is_overwritten(self):
        self.eng.session_manager.get.return_value = common.get_fake_session_0()
        self.eng.session_manager.insert.return_value = (False, 3)
        res = self.eng.replace_session(
            project_id='tecs',
            user_id=common.fake_session_0['user_id'],
            session_id=common.fake_session_0['session_id'],
            doc=common.get_fake_session_0())
        self.assertEqual(3, res)


class TestElasticSearchEngineV2(common.FreezerBaseTestCase, ElasticSearchDB):

    @patch('freezer_api.storage.elasticv2.logging')
    @patch('freezer_api.storage.elasticv2.elasticsearch')
    def setUp(self, mock_logging, mock_elasticsearch):
        super().setUp()
        backend = 'elasticsearch'
        grp = cfg.OptGroup(backend)
        CONF.register_group(grp)
        CONF.register_opts(self._ES_OPTS, group=backend)
        mock_elasticsearch.Elasticsearch.return_value = mock.Mock()
        kwargs = {'hosts': 'http://elasticservaddr:1997'}
        self.eng = elastic.ElasticSearchEngineV2(backend=backend)
        self.eng.init(index='freezer', **kwargs)

    def test_raise_validate_opts_when_ca_certs_file_not_exist(self):
        self.eng.conf.update({'ca_certs': 'invalid_ca_certs_file'})
        self.assertRaises(Exception,
                          self.eng._validate_opts)
