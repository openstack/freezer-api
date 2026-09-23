"""
(c) Copyright 2014,2015 Hewlett-Packard Development Company, L.P.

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

import copy
import time
import uuid

import jsonschema

from freezer_api.common import exceptions as freezer_api_exc
from freezer_api.common import json_schemas
from oslo_log import log

LOG = log.getLogger(__name__)


class BackupMetadataDoc(object):
    """
    Wraps a backup_metadata dict and adds some utility methods,
    and fields
    """
    backup_doc_validator = jsonschema.Draft7Validator(
        schema=json_schemas.backup_schema)
    backup_patch_validator = jsonschema.Draft4Validator(
        schema=json_schemas.backup_patch_schema)

    def __init__(self, project_id='', user_id='', data=None):
        self.project_id = project_id
        self.user_id = user_id
        self.backup_id = uuid.uuid4().hex
        self.data = data if data is not None else {}

    @staticmethod
    def validate_patch(doc):
        try:
            BackupMetadataDoc.backup_patch_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    def is_valid(self):
        try:
            assert (self.project_id != '')
            assert (self.backup_id != '')
            assert (self.user_id != '')
            BackupMetadataDoc.backup_doc_validator.validate(self.data)
        except Exception as e:
            LOG.warning("BackupMetadataDoc validation failed: %s; data=%s",
                        e, self.data)
            return False
        return True

    def serialize(self):
        data = copy.deepcopy(self.data)
        status = data.pop('status', 'available')
        return {'backup_id': self.backup_id,
                'user_id': self.user_id,
                'project_id': self.project_id,
                'status': status,
                'backup_metadata': data}

    @staticmethod
    def create_patch(doc):
        doc.pop('user_id', None)
        doc.pop('backup_id', None)
        doc.pop('project_id', None)
        BackupMetadataDoc.validate_patch(doc)
        return doc


class JobDoc(object):
    job_doc_validator = jsonschema.Draft4Validator(
        schema=json_schemas.job_schema)
    job_patch_validator = jsonschema.Draft4Validator(
        schema=json_schemas.job_patch_schema)

    @staticmethod
    def validate(doc):
        try:
            JobDoc.job_doc_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    @staticmethod
    def validate_patch(doc):
        try:
            JobDoc.job_patch_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    @staticmethod
    def create_patch(doc):
        # changes in user_id, job_id or user_credentials are not allowed
        doc.pop('user_id', None)
        doc.pop('job_id', None)
        doc.pop('user_credentials', None)
        JobDoc.validate_patch(doc)
        return doc

    @staticmethod
    def create(doc, project_id, user_id):
        job_schedule = doc.get('job_schedule', {})
        job_schedule.update({
            'time_created': int(time.time()),
            'time_started': -1,
            'time_ended': -1
        })
        job_id = doc.get('job_id') or uuid.uuid4().hex
        doc.update({
            'user_id': user_id,
            'project_id': project_id,
            'job_id': job_id,
            'job_schedule': job_schedule
        })
        JobDoc.validate(doc)
        return doc

    @staticmethod
    def update(doc, project_id, user_id, job_id):
        doc.update({
            'user_id': user_id,
            'job_id': job_id,
            'project_id': project_id
        })
        JobDoc.validate(doc)
        return doc


class ActionDoc(object):
    action_doc_validator = jsonschema.Draft4Validator(
        schema=json_schemas.action_schema)
    action_patch_validator = jsonschema.Draft4Validator(
        schema=json_schemas.action_patch_schema)

    @staticmethod
    def validate(doc):
        try:
            ActionDoc.action_doc_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    @staticmethod
    def validate_patch(doc):
        try:
            ActionDoc.action_patch_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    @staticmethod
    def create_patch(doc):
        # changes in user_id or action_id are not allowed
        doc.pop('user_id', None)
        doc.pop('action_id', None)
        ActionDoc.validate_patch(doc)
        return doc

    @staticmethod
    def create(doc, user_id, project_id):
        action_id = doc.get('action_id') or uuid.uuid4().hex
        doc.update({
            'user_id': user_id,
            'project_id': project_id,
            'action_id': action_id,
        })
        ActionDoc.validate(doc)
        return doc

    @staticmethod
    def update(doc, user_id, action_id, project_id):
        doc.update({
            'user_id': user_id,
            'project_id': project_id,
            'action_id': action_id,
        })
        ActionDoc.validate(doc)
        return doc


class SessionDoc(object):
    session_doc_validator = jsonschema.Draft4Validator(
        schema=json_schemas.session_schema)
    session_patch_validator = jsonschema.Draft4Validator(
        schema=json_schemas.session_patch_schema)

    @staticmethod
    def validate(doc):
        LOG.debug("Debugging Session validate: {0}".format(doc))
        try:
            SessionDoc.session_doc_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    @staticmethod
    def validate_patch(doc):
        try:
            SessionDoc.session_patch_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    @staticmethod
    def create_patch(doc):
        # changes in user_id or session_id are not allowed
        doc.pop('user_id', None)
        doc.pop('session_id', None)
        SessionDoc.validate_patch(doc)
        return doc

    @staticmethod
    def create(doc, user_id, project_id, hold_off=30):
        doc.update({
            'user_id': user_id,
            'project_id': project_id,
            'session_id': uuid.uuid4().hex,
            'session_tag': doc.get('session_tag', 0),
            'status': 'active',
            'last_start': '',
            'jobs': []
        })
        doc['hold_off'] = doc.get('hold_off', hold_off)
        SessionDoc.validate(doc)
        return doc

    @staticmethod
    def update(doc, user_id, session_id, project_id):
        doc.update({
            'user_id': user_id,
            'project_id': project_id,
            'session_id': session_id,
        })
        SessionDoc.validate(doc)
        return doc


class ClientDoc(object):
    client_doc_validator = jsonschema.Draft4Validator(
        schema=json_schemas.client_schema)

    @staticmethod
    def validate(doc):
        try:
            ClientDoc.client_doc_validator.validate(doc)
        except Exception as e:
            raise freezer_api_exc.BadDataFormat(str(e).splitlines()[0])

    @staticmethod
    def create(doc, project_id, user_id):
        # A copy: filling the uuid in is this document's business, and
        # writing it back would leave the caller holding a uuid it never
        # sent, which registration reads as a claim on a record.
        doc = dict(doc)
        if 'uuid' not in doc:
            doc['uuid'] = uuid.uuid4().hex
        doc = {
            'client': doc,
            'user_id': user_id,
            'project_id': project_id
        }
        ClientDoc.validate(doc)
        return doc
