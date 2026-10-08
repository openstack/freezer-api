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

"""Tests for purging soft deleted rows"""

import datetime

from oslo_utils import timeutils

from freezer_api.db.sqlalchemy import api as sqla_api
from freezer_api.db.sqlalchemy import models
from freezer_api.tests.unit.sqlalchemy import base


class DbPurgeTestCase(base.DbTestCase):

    def _add(self, model, deleted_days=None, **values):
        if hasattr(model, 'user_id'):
            values.setdefault('user_id', 'user')
        if deleted_days is not None:
            values['deleted'] = True
            values['deleted_at'] = (
                timeutils.utcnow() - datetime.timedelta(days=deleted_days))
        with sqla_api.session_for_write() as session:
            session.add(model(**values))

    def _ids(self, model):
        with sqla_api.session_for_read() as session:
            return {row.id for row in session.query(model).all()}

    def _populate(self, deleted_days):
        self._add(models.Client, deleted_days, id='c', client_id='c',
                  uuid='c')
        self._add(models.Session, deleted_days, id='s')
        self._add(models.Action, deleted_days, id='a', action='backup')
        self._add(models.Job, deleted_days, id='j', client_id='c',
                  session_id='s')
        self._add(models.JobAction, deleted_days, id='ja', job_id='j',
                  action_id='a')
        self._add(models.UserCredentials, deleted_days, id='uc',
                  trust_id='t', trustor_user_id='u', job_id='j')
        self._add(models.ActionReport, deleted_days, id='ar')
        self._add(models.Backup, deleted_days, id='b')

    def test_purge_old_deleted_rows(self):
        self._populate(deleted_days=10)
        sqla_api.purge_deleted_rows(age_in_days=5)
        for model in (models.Client, models.Session, models.Action,
                      models.Job, models.JobAction, models.UserCredentials,
                      models.ActionReport, models.Backup):
            self.assertEqual(set(), self._ids(model), model.__tablename__)

    def test_keep_recently_deleted_rows(self):
        self._populate(deleted_days=1)
        sqla_api.purge_deleted_rows(age_in_days=5)
        self.assertEqual({'j'}, self._ids(models.Job))
        self.assertEqual({'c'}, self._ids(models.Client))
        self.assertEqual({'b'}, self._ids(models.Backup))

    def test_keep_not_deleted_rows(self):
        self._populate(deleted_days=None)
        sqla_api.purge_deleted_rows(age_in_days=0)
        self.assertEqual({'j'}, self._ids(models.Job))
        self.assertEqual({'a'}, self._ids(models.Action))
        self.assertEqual({'ja'}, self._ids(models.JobAction))

    def test_purge_job_removes_live_children(self):
        self._populate(deleted_days=None)
        with sqla_api.session_for_write() as session:
            job = session.query(models.Job).filter_by(id='j').one()
            job.deleted = True
            job.deleted_at = timeutils.utcnow() - datetime.timedelta(days=10)
        sqla_api.purge_deleted_rows(age_in_days=5)
        self.assertEqual(set(), self._ids(models.Job))
        self.assertEqual(set(), self._ids(models.JobAction))
        self.assertEqual(set(), self._ids(models.UserCredentials))
        self.assertEqual({'a'}, self._ids(models.Action))

    def test_keep_session_and_client_used_by_live_job(self):
        self._populate(deleted_days=None)
        with sqla_api.session_for_write() as session:
            for model, id_ in ((models.Session, 's'), (models.Client, 'c')):
                row = session.query(model).filter_by(id=id_).one()
                row.deleted = True
                row.deleted_at = (
                    timeutils.utcnow() - datetime.timedelta(days=10))
        sqla_api.purge_deleted_rows(age_in_days=5)
        self.assertEqual({'s'}, self._ids(models.Session))
        self.assertEqual({'c'}, self._ids(models.Client))
