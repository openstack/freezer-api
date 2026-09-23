"""
Copyright 2015 Hewlett-Packard

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

"""

import elasticsearch
import logging
import os

from freezer_api.common.check import check_client_capabilities
from freezer_api.common import elasticv2_utils as utils
from freezer_api.common import exceptions as freezer_api_exc

from oslo_config import cfg
from oslo_log import log

CONF = cfg.CONF
LOG = log.getLogger(__name__)


class TypeManagerV2(object):
    def __init__(self, es, index):
        self.es = es
        self.index = index

    @staticmethod
    def get_base_search_filter(project_id, user_id=None, all_projects=False,
                               search=None):
        search = search or {}
        project_id_filter = {"term": {"project_id": project_id}}
        base_filter = [project_id_filter]
        if all_projects:
            base_filter = []

        match_list = [{"match": m} for m in search.get('match', [])]
        match_not_list = [{"match": m} for m in search.get('match_not', [])]
        base_filter.append({"query": {"bool": {"must": match_list,
                                               "must_not": match_not_list}}})
        return base_filter

    @staticmethod
    def get_search_query(project_id, doc_id, user_id=None, all_projects=False,
                         search=None):
        search = search or {}
        try:
            base_filter = TypeManagerV2.get_base_search_filter(
                project_id=project_id,
                user_id=user_id,
                all_projects=all_projects,
                search=search
            )
            query_filter = {"filter": {"bool": {"must": base_filter}}}
            return {'query': {'filtered': query_filter}}
        except Exception:
            raise freezer_api_exc.StorageEngineError(
                message='search operation failed: query not valid')

    def get(self, project_id, doc_id, user_id=None, all_projects=False):
        try:
            res = self.es.get(index=self.index,
                              id=doc_id)
            doc = res['_source']
        except elasticsearch.NotFoundError:
            raise freezer_api_exc.DocumentNotFound(
                message='No document found with ID {0}'.format(doc_id))
        except Exception as e:
            raise freezer_api_exc.StorageEngineError(
                message='Get operation failed: {}'.format(e))
        if not all_projects and doc['project_id'] != project_id:
            raise freezer_api_exc.AccessForbidden("You are not allowed to"
                                                  " access")
        if '_version' in res:
            doc['_version'] = res['_version']
        return doc

    def search(self, project_id, user_id=None, doc_id=None, all_projects=False,
               search=None, offset=0, limit=10):
        search = search or {}
        query_dsl = self.get_search_query(
            project_id=project_id,
            user_id=user_id,
            doc_id=doc_id,
            all_projects=all_projects,
            search=search
        )
        try:
            res = self.es.search(index=self.index,
                                 size=limit, from_=offset, body=query_dsl)
        except elasticsearch.ConnectionError:
            raise freezer_api_exc.StorageEngineError(
                message='unable to connect to db server')
        except Exception as e:
            raise freezer_api_exc.StorageEngineError(
                message='search operation failed: {0}'.format(e))
        hit_list = res['hits']['hits']
        return [x['_source'] for x in hit_list]

    def insert(self, doc, doc_id=None):
        try:
            # remove _version from the document
            doc.pop('_version', None)
            res = self.es.index(index=self.index,
                                body=doc, id=doc_id)
            created = res['created']
            version = res['_version']
            self.es.indices.refresh(index=self.index)
        except elasticsearch.ConflictError as e:
            raise freezer_api_exc.DocumentExists(message=str(e))
        except elasticsearch.TransportError as e:
            raise freezer_api_exc.StorageEngineError(
                message='index operation failed {0}'.format(e))
        except Exception as e:
            raise freezer_api_exc.StorageEngineError(
                message='index operation failed {0}'.format(e))
        return created, version

    def update(self, doc_id, update_doc):
        # remove _version from the document
        update_doc.pop('_version', 0)
        body = {"doc": update_doc}
        try:
            res = self.es.update(index=self.index,
                                 id=doc_id, body=body)
            version = res['_version']
            self.es.indices.refresh(index=self.index)
        except elasticsearch.ConflictError as e:
            raise freezer_api_exc.DocumentExists(message=str(e))
        except elasticsearch.NotFoundError:
            raise freezer_api_exc.DocumentNotFound(
                message='Unable to find document to update with id'
                        ' {0}'.format(doc_id))
        except Exception as e:
            raise freezer_api_exc.StorageEngineError(
                message='Unable to update document with id'
                        ' {0}: {1}'.format(doc_id, e))
        return version

    def delete_by_id(self, doc_id):
        """Delete the one document with this Elasticsearch id."""
        try:
            self.es.delete(index=self.index, id=doc_id)
            self.es.indices.refresh(index=self.index)
        except Exception as e:
            raise freezer_api_exc.StorageEngineError(
                message='Delete operation failed: {0}'.format(e))
        return doc_id

    def delete(self, project_id, doc_id, user_id=None):
        query_dsl = self.get_search_query(
            project_id=project_id,
            doc_id=doc_id
        )
        try:
            results = self.es.search(index=self.index,
                                     body=query_dsl)
            results = results['hits']['hits']
        except Exception as e:
            raise freezer_api_exc.StorageEngineError(
                message='Scan operation failed: {0}'.format(e))
        if not results:
            raise freezer_api_exc.DocumentNotFound(
                message='No document found with ID {0}'.format(doc_id))
        id = None
        for res in results:
            id = self.delete_by_id(res.get('_id'))
        return id


class BackupTypeManagerV2(TypeManagerV2):
    def __init__(self, es, index='freezer'):
        TypeManagerV2.__init__(self, es, index=index)

    @staticmethod
    def get_search_query(project_id, doc_id, user_id=None, all_projects=False,
                         search=None):
        search = search or {}
        base_filter = TypeManagerV2.get_base_search_filter(
            project_id=project_id,
            user_id=user_id,
            all_projects=all_projects,
            search=search
        )
        if doc_id is not None:
            base_filter.append({"term": {"backup_id": doc_id}})

        if 'time_after' in search:
            base_filter.append(
                {"range": {"timestamp": {"gte": int(search['time_after'])}}}
            )

        if 'time_before' in search:
            base_filter.append(
                {"range": {"timestamp": {"lte": int(search['time_before'])}}}
            )
        query_filter = {"filter": {"bool": {"must": base_filter}}}
        return {'query': {'filtered': query_filter}}


class ClientTypeManagerV2(TypeManagerV2):
    def __init__(self, es, index='freezer'):
        TypeManagerV2.__init__(self, es, index=index)

    @staticmethod
    def get_search_query(project_id, doc_id, user_id=None, all_projects=False,
                         search=None):
        search = search or {}
        base_filter = TypeManagerV2.get_base_search_filter(
            project_id=project_id,
            user_id=user_id,
            all_projects=all_projects,
            search=search
        )
        if doc_id is not None:
            base_filter.append({"term": {"client.client_id": doc_id}})
        query_filter = {"filter": {"bool": {"must": base_filter}}}
        return {'query': {'filtered': query_filter}}

    @staticmethod
    def get_uuid_query(project_id, record_uuid, user_id=None,
                       all_projects=False):
        """Match the one document carrying this uuid."""
        base_filter = TypeManagerV2.get_base_search_filter(
            project_id=project_id,
            user_id=user_id,
            all_projects=all_projects
        )
        base_filter.append({"term": {"client.uuid": record_uuid}})
        query_filter = {"filter": {"bool": {"must": base_filter}}}
        return {'query': {'filtered': query_filter}}

    @staticmethod
    def get_identity_query(project_id, client_id, hostname, user_id=None,
                           all_projects=False):
        """Match the record identified by (project_id, client_id, hostname).

        A document without a hostname is the sole unnamed member, so it
        matches only a registration that sends none.
        """
        base_filter = TypeManagerV2.get_base_search_filter(
            project_id=project_id,
            user_id=user_id,
            all_projects=all_projects
        )
        base_filter.append({"term": {"client.client_id": client_id}})
        if hostname is None:
            base_filter.append({"bool": {"must_not": {
                "exists": {"field": "client.hostname"}}}})
        else:
            base_filter.append({"term": {"client.hostname": hostname}})
        query_filter = {"filter": {"bool": {"must": base_filter}}}
        return {'query': {'filtered': query_filter}}


class JobTypeManagerV2(TypeManagerV2):
    def __init__(self, es, index='freezer'):
        TypeManagerV2.__init__(self, es, index=index)

    @staticmethod
    def get_search_query(project_id, doc_id, user_id=None, all_projects=False,
                         search=None):
        search = search or {}
        base_filter = TypeManagerV2.get_base_search_filter(
            project_id=project_id,
            user_id=user_id,
            all_projects=all_projects,
            search=search
        )
        if doc_id is not None:
            base_filter.append({"term": {"job_id": doc_id}})
        query_filter = {"filter": {"bool": {"must": base_filter}}}
        return {'query': {'filtered': query_filter}}

    def update(self, job_id, job_update_doc):
        # remove _version from the document
        job_update_doc.pop('_version', 0)
        update_doc = {"doc": job_update_doc}
        try:
            res = self.es.update(index=self.index,
                                 id=job_id, body=update_doc)
            version = res['_version']
            self.es.indices.refresh(index=self.index)
        except elasticsearch.ConflictError as e:
            raise freezer_api_exc.DocumentExists(message=str(e))
        except elasticsearch.NotFoundError:
            raise freezer_api_exc.DocumentNotFound(
                message='Unable to find job to update with id'
                        ' {0}'.format(job_id))
        except Exception:
            raise freezer_api_exc.StorageEngineError(
                message='Unable to update job with id {0}'.format(job_id))
        return version


class ActionTypeManagerV2(TypeManagerV2):
    def __init__(self, es, index='freezer'):
        TypeManagerV2.__init__(self, es, index=index)

    @staticmethod
    def get_search_query(project_id, doc_id, user_id=None, all_projects=False,
                         search=None):
        search = search or {}
        base_filter = TypeManagerV2.get_base_search_filter(
            project_id=project_id,
            user_id=user_id,
            all_projects=all_projects,
            search=search
        )
        if doc_id is not None:
            base_filter.append({"term": {"action_id": doc_id}})
        query_filter = {"filter": {"bool": {"must": base_filter}}}
        return {'query': {'filtered': query_filter}}

    def update(self, action_id, action_update_doc):
        # remove _version from the document
        action_update_doc.pop('_version', 0)
        update_doc = {"doc": action_update_doc}
        try:
            res = self.es.update(index=self.index,
                                 id=action_id, body=update_doc)
            version = res['_version']
            self.es.indices.refresh(index=self.index)
        except elasticsearch.ConflictError as e:
            raise freezer_api_exc.DocumentExists(message=str(e))
        except elasticsearch.NotFoundError:
            raise freezer_api_exc.DocumentNotFound(
                message='Unable to find action to update with id'
                        ' {0}'.format(action_id))
        except Exception:
            raise freezer_api_exc.StorageEngineError(
                message='Unable to update action with id'
                        ' {0}'.format(action_id))
        return version


class SessionTypeManagerV2(TypeManagerV2):
    def __init__(self, es, index='freezer'):
        TypeManagerV2.__init__(self, es, index=index)

    @staticmethod
    def get_search_query(project_id, doc_id, user_id=None, all_projects=False,
                         search=None):
        search = search or {}
        base_filter = TypeManagerV2.get_base_search_filter(
            project_id=project_id,
            user_id=user_id,
            all_projects=all_projects,
            search=search
        )
        if doc_id is not None:
            base_filter.append({"term": {"session_id": doc_id}})
        query_filter = {"filter": {"bool": {"must": base_filter}}}
        return {'query': {'filtered': query_filter}}

    def update(self, session_id, session_update_doc):
        # remove _version from the document
        session_update_doc.pop('_version', 0)
        update_doc = {"doc": session_update_doc}
        try:
            res = self.es.update(index=self.index,
                                 id=session_id, body=update_doc)
            version = res['_version']
            self.es.indices.refresh(index=self.index)
        except elasticsearch.ConflictError as e:
            raise freezer_api_exc.DocumentExists(message=str(e))
        except elasticsearch.NotFoundError:
            raise freezer_api_exc.DocumentNotFound(
                message='Unable to update session ID: {0}'.format(session_id))
        except Exception:
            raise freezer_api_exc.StorageEngineError(
                message='Unable to update session with id'
                        ' {0}'.format(session_id))
        return version


class ElasticSearchEngineV2(object):

    def __init__(self, backend):
        """backend: name of the section in the config file to load
        elasticsearch opts
        """
        self.index = None
        self.es = None
        self.backup_manager = None
        self.client_manager = None
        self.job_manager = None
        self.action_manager = None
        self.session_manager = None
        self.conf = dict(CONF.get(backend))
        self.backend = backend
        self._validate_opts()
        self.init(**self.conf)

    def _validate_opts(self):
        if self.conf.get('ca_certs'):
            if not os.path.isfile(self.conf.get('ca_certs')):
                raise Exception("File not found: ca_certs file ({0}) not "
                                "found".format(self.conf.get('ca_certs')))

    def init(self, index='freezer', **kwargs):
        self.index = index
        self.es = elasticsearch.Elasticsearch(**kwargs)
        logging.info('Storage backend: Elasticsearch at'
                     ' {0}'.format(kwargs['hosts']))
        self.backup_manager = BackupTypeManagerV2(self.es, self.index)
        self.client_manager = ClientTypeManagerV2(self.es, self.index)
        self.job_manager = JobTypeManagerV2(self.es, self.index)
        self.action_manager = ActionTypeManagerV2(self.es, self.index)
        self.session_manager = SessionTypeManagerV2(self.es, self.index)

    def get_backup(self, backup_id, project_id=None):
        return self.backup_manager.get(
            project_id=project_id,
            doc_id=backup_id
        )

    def search_backup(self, offset=0, limit=10, search=None,
                      project_id=None):
        search = search or {}
        return self.backup_manager.search(project_id=project_id,
                                          search=search,
                                          offset=offset,
                                          limit=limit)

    def add_backup(self, project_id, user_id, doc):
        # raises if data is malformed (HTTP_400) or already present (HTTP_409)
        backup_metadata_doc = utils.BackupMetadataDoc(
            project_id,
            user_id,
            doc
        )
        if not backup_metadata_doc.is_valid():
            raise freezer_api_exc.BadDataFormat(
                message='Bad Data Format')
        backup_id = backup_metadata_doc.backup_id
        self.backup_manager.insert(backup_metadata_doc.serialize(), backup_id)
        return backup_id

    def delete_backup(self, project_id, user_id, backup_id):
        return self.backup_manager.delete(project_id=project_id,
                                          doc_id=backup_id)

    def update_backup(self, user_id, backup_id, patch_doc, project_id=None):
        backup = self.get_backup(project_id=project_id, backup_id=backup_id)
        if not backup:
            raise freezer_api_exc.DocumentNotFound(
                message=f'Backup not registered with ID {backup_id}')
        valid_patch = utils.BackupMetadataDoc.create_patch(patch_doc)
        existing_metadata = backup.get('backup_metadata', {})
        patch_metadata = valid_patch.get('backup_metadata', {})
        if isinstance(patch_metadata, dict):
            existing_metadata.update(patch_metadata)

        status = valid_patch.get('status', backup.get('status', 'available'))
        doc_body = {
            'user_id': user_id,
            'status': status,
            'backup_metadata': existing_metadata
        }
        if 'job_id' in existing_metadata:
            doc_body['job_id'] = existing_metadata['job_id']

        self.backup_manager.update(backup_id, doc_body)
        LOG.info('Backup updated, backup_id: {0}'.format(backup_id))
        return backup_id

    def get_client(self, project_id, client_id=None,
                   offset=0, limit=10, search=None):
        search = search or {}
        return self.client_manager.search(project_id=project_id,
                                          doc_id=client_id,
                                          search=search,
                                          offset=offset,
                                          limit=limit)

    def get_client_by_ref(self, project_id, client_ref):
        """The client client_ref names, as a client_id or a uuid, or None.

        Only for showing a client: jobs name their client by client_id
        alone, so they use get_client.
        """
        clients = self.get_client(project_id, client_id=client_ref)
        if not clients:
            clients = [hit['_source'] for hit in self._search_clients(
                self.client_manager.get_uuid_query(project_id=project_id,
                                                   record_uuid=client_ref))]
        if len(clients) > 1:
            raise freezer_api_exc.UnprocessableEntity(
                message='Multiple clients found for client_id {0}. Use uuid '
                        'to identify the client.'.format(client_ref))
        return clients[0] if clients else None

    def add_client(self, project_id, user_id, doc):
        # Read before ClientDoc.create, which fills one in when none was
        # sent, so this is the caller's own uuid or nothing.
        requested_uuid = doc.get('uuid')
        client_doc = utils.ClientDoc.create(doc, project_id, user_id)
        client_id = client_doc['client']['client_id']

        is_central = doc.get('is_central', False)
        # Same rule as the SQLAlchemy driver: another project may not hold
        # a central client_id, and a central registration may not take a
        # client_id another project holds.
        query_dsl = self.client_manager.get_search_query(
            project_id=project_id, doc_id=client_id, all_projects=True,
            search={'match_not': [{'project_id': project_id}],
                    'match': [] if is_central else [
                        {'client.is_central': True}]})
        for hit in self._search_clients(query_dsl, size=1):
            source = hit['_source']
            if source.get('project_id') != project_id and (
                    is_central or source.get('client', {}).get('is_central')):
                raise freezer_api_exc.DocumentExists(
                    message='Client {0} is already registered by another '
                            'project'.format(client_id))

        hits = self._search_clients(self.client_manager.get_identity_query(
            project_id=project_id,
            client_id=client_id,
            hostname=client_doc['client'].get('hostname')))
        if len(hits) > 1:
            # Same rule as the SQLAlchemy driver: the documents are
            # indistinguishable, so none of them is updated.
            raise freezer_api_exc.DocumentExists(
                message='More than one client record found for client {0}. '
                        'Remove the duplicate records to update.'
                        .format(client_id))

        doc_id = hits[0]['_id'] if hits else None

        if doc_id is None and requested_uuid:
            # Same rule as the SQLAlchemy driver: the record a uuid names
            # is gone, and the caller is told rather than handed a new
            # one under the old name.
            raise freezer_api_exc.DocumentNotFound(
                message='No client record with uuid {0}. Register without '
                        'a uuid to be given a new record.'
                        .format(requested_uuid))

        if doc_id:
            existing_doc = hits[0]['_source']
            # Only update description and capabilities, NOT the owner or
            # identity
            client = client_doc['client']
            update_values = {
                'description': client.get('description'),
                'supported_actions': client.get('supported_actions'),
                'supported_modes': client.get('supported_modes'),
                'supported_storages': client.get('supported_storages'),
                'supported_engines': client.get('supported_engines'),
            }

            # Check if anything actually changed to avoid unnecessary updates
            existing_client_data = existing_doc.get('client', existing_doc)
            changed = any(existing_client_data.get(k) != v
                          for k, v in update_values.items())
            if not changed:
                logging.info('Client registration unchanged, '
                             'client_id: {0}'.format(client_id))
                return client_id, existing_client_data.get('uuid')

            self.client_manager.update(doc_id, {'client': update_values})
            logging.info('Client updated, client_id: {0}'.format(client_id))
            client_uuid = existing_client_data.get('uuid')
        else:
            self.client_manager.insert(client_doc)
            logging.info('Client registered, client_id: {0}'.format(client_id))
            client_uuid = client_doc['client'].get('uuid')
        return client_id, client_uuid

    def _search_clients(self, query_dsl, **kwargs):
        try:
            res = self.es.search(index=self.index, body=query_dsl, **kwargs)
            return res['hits']['hits']
        except Exception as e:
            raise freezer_api_exc.StorageEngineError(
                message='Search operation failed: {0}'.format(e))

    def delete_client(self, project_id, user_id, client_ref):
        """Delete one record, named by its client_id or by its uuid.

        Several schedulers may share a client_id, and removing one of
        them must never remove its siblings, so a shared client_id is
        refused and the caller names the record by uuid instead.
        """
        hits = self._search_clients(
            self.client_manager.get_search_query(project_id=project_id,
                                                 doc_id=client_ref))
        if len(hits) > 1:
            raise freezer_api_exc.UnprocessableEntity(
                message='Multiple clients found for client_id {0}. Use uuid '
                        'to identify the client to remove.'.format(client_ref))

        if not hits:
            # Try by uuid
            hits = self._search_clients(
                self.client_manager.get_uuid_query(project_id=project_id,
                                                   record_uuid=client_ref))
            if not hits:
                logging.info('Client delete, {0} not found'
                             .format(client_ref))
                raise freezer_api_exc.DocumentNotFound(
                    message='Client {0} not found'.format(client_ref))

        self.client_manager.delete_by_id(hits[0]['_id'])
        logging.info('Client delete, record {0} deleted'
                     .format(hits[0]['_id']))
        return client_ref

    def check_job_client(self, project_id, job_actions, client_id):
        client_list = self.get_client(project_id, client_id)
        if not client_list:
            raise freezer_api_exc.UnprocessableEntity(
                message='Client not found with ID {0}'.format(client_id))
        client = client_list[0]
        check_client_capabilities(
            [a['freezer_action'] for a in (job_actions or [])
             if a.get('freezer_action')],
            client)

    def get_job(self, project_id, job_id, all_projects=False):
        return self.job_manager.get(
            project_id=project_id,
            doc_id=job_id,
            all_projects=all_projects
        )

    def search_job(self, project_id, all_projects=False,
                   offset=0, limit=10, search=None):
        search = search or {}
        return self.job_manager.search(project_id=project_id,
                                       all_projects=all_projects,
                                       search=search,
                                       offset=offset,
                                       limit=limit)

    def add_job(self, user_id, doc, project_id):
        jobdoc = utils.JobDoc.create(doc, project_id, user_id)
        job_id = jobdoc['job_id']
        self.check_job_client(
            project_id=project_id,
            job_actions=jobdoc.get('job_actions'),
            client_id=jobdoc['client_id'])
        self.job_manager.insert(jobdoc, job_id)
        logging.info('Job registered, job id: {0}'.format(job_id))
        return job_id

    def delete_job(self, user_id, job_id, project_id):
        return self.job_manager.delete(doc_id=job_id,
                                       project_id=project_id)

    def update_job(self, user_id, job_id, patch_doc, project_id):
        valid_patch = utils.JobDoc.create_patch(patch_doc)
        valid_patch['user_id'] = user_id

        # check that document exists
        assert (self.job_manager.get(project_id=project_id,
                                     doc_id=job_id
                                     )
                )

        if 'job_actions' in valid_patch:
            client_id = valid_patch.get(
                'client_id',
                self.get_job(
                    project_id=project_id,
                    job_id=job_id).get('client_id')
            )
            self.check_job_client(
                project_id=project_id,
                job_actions=valid_patch.get('job_actions', []),
                client_id=client_id)

        version = self.job_manager.update(job_id, valid_patch)
        logging.info('Job id {0} updated to version'
                     ' {1}'.format(job_id, version))
        return version

    def replace_job(self, user_id, job_id, doc, project_id):
        try:
            self.job_manager.get(project_id=project_id,
                                 doc_id=job_id)
        except freezer_api_exc.DocumentNotFound:
            pass

        valid_doc = utils.JobDoc.update(doc, project_id, user_id, job_id)

        self.check_job_client(
            project_id=project_id,
            job_actions=valid_doc.get('job_actions'),
            client_id=valid_doc['client_id'])

        (created, version) = self.job_manager.insert(valid_doc, job_id)
        if created:
            logging.info('Job {0} created'.format(job_id))
        else:
            logging.info('Job {0} replaced with version'
                         ' {1}'.format(job_id, version))
        return version

    def get_action(self, action_id, project_id):
        return self.action_manager.get(doc_id=action_id,
                                       project_id=project_id
                                       )

    def search_action(self, offset=0, limit=10, search=None,
                      project_id=None):
        search = search or {}
        return self.action_manager.search(project_id=project_id,
                                          search=search,
                                          offset=offset,
                                          limit=limit)

    def add_action(self, user_id, doc, project_id):
        actiondoc = utils.ActionDoc.create(doc, user_id, project_id)
        action_id = actiondoc['action_id']
        self.action_manager.insert(actiondoc, action_id)
        logging.info('Action registered, action id: {0}'.format(action_id))
        return action_id

    def delete_action(self, user_id, action_id, project_id):
        return self.action_manager.delete(doc_id=action_id,
                                          project_id=project_id
                                          )

    def update_action(self, user_id, action_id, patch_doc, project_id):
        valid_patch = utils.ActionDoc.create_patch(patch_doc)
        valid_patch['user_id'] = user_id

        # check that document exists
        assert (self.action_manager.get(project_id=project_id,
                                        doc_id=action_id))

        version = self.action_manager.update(action_id, valid_patch)
        logging.info('Action {0} updated to version'
                     ' {1}'.format(action_id, version))
        return version

    def replace_action(self, user_id, action_id, doc, project_id):
        # check that no document exists with
        # same action_id and different user_id
        try:
            self.action_manager.get(doc_id=action_id,
                                    project_id=project_id
                                    )
        except freezer_api_exc.DocumentNotFound:
            pass

        valid_doc = utils.ActionDoc.update(doc, user_id, action_id, project_id)

        (created, version) = self.action_manager.insert(valid_doc, action_id)
        if created:
            logging.info('Action {0} created'.format(action_id))
        else:
            logging.info('Action {0} replaced with version'
                         ' {1}'.format(action_id, version))
        return version

    def get_session(self, session_id, project_id):
        return self.session_manager.get(doc_id=session_id,
                                        project_id=project_id)

    def search_session(self, offset=0, limit=10, search=None,
                       project_id=None):
        search = search or {}
        return self.session_manager.search(project_id=project_id,
                                           search=search,
                                           offset=offset,
                                           limit=limit)

    def add_session(self, user_id, doc, project_id):
        session_doc = utils.SessionDoc.create(doc=doc,
                                              user_id=user_id,
                                              project_id=project_id)
        session_id = session_doc['session_id']
        self.session_manager.insert(session_doc, session_id)
        logging.info('Session registered, session id: {0}'.format(session_id))
        return session_id

    def delete_session(self, user_id, session_id, project_id):
        return self.session_manager.delete(doc_id=session_id,
                                           project_id=project_id)

    def update_session(self, user_id, session_id, patch_doc, project_id):
        valid_patch = utils.SessionDoc.create_patch(patch_doc)
        valid_patch['user_id'] = user_id

        # check that document exists
        assert (self.session_manager.get(doc_id=session_id,
                                         project_id=project_id))

        version = self.session_manager.update(session_id, valid_patch)
        logging.info('Session {0} updated to version'
                     ' {1}'.format(session_id, version))
        return version

    def replace_session(self, user_id, session_id, doc, project_id):
        # check that no document exists with
        # same session_id and different user_id
        try:
            self.session_manager.get(doc_id=session_id,
                                     project_id=project_id)
        except freezer_api_exc.DocumentNotFound:
            pass

        valid_doc = utils.SessionDoc.update(doc, user_id, session_id,
                                            project_id)

        (created, version) = self.session_manager.insert(valid_doc, session_id)
        if created:
            logging.info('Session {0} created'.format(session_id))
        else:
            logging.info('Session {0} replaced with version'
                         ' {1}'.format(session_id, version))
        return version
