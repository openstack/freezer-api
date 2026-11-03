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


import datetime
import threading

from oslo_config import cfg
from oslo_db import api as db_api
from oslo_db import exception as db_exc
from oslo_db.sqlalchemy import enginefacade
from oslo_db.sqlalchemy import utils as sqlalchemyutils
from oslo_log import log
from oslo_utils import timeutils
from sqlalchemy import or_
from typing import NamedTuple
import uuid

from freezer_api.api.common import utils as json_utils
from freezer_api.common._i18n import _
from freezer_api.common.check import check_client_list_capabilities
from freezer_api.common import elasticv2_utils as utilsv2
from freezer_api.common import exceptions as freezer_api_exc
from freezer_api.common.json_schemas import SUPPORTED_ACTIONS
from freezer_api.common.json_schemas import SUPPORTED_ENGINES
from freezer_api.common.json_schemas import SUPPORTED_MODES
from freezer_api.common.json_schemas import SUPPORTED_STORAGES
from freezer_api.db.sqlalchemy import models


CONF = cfg.CONF
LOG = log.getLogger(__name__)


main_context_lock = threading.Lock()
main_context_manager = None
main_context = None


def _get_main_context():
    global main_context
    with main_context_lock:
        if main_context is None:
            main_context = threading.local()
    return main_context


def _get_main_context_manager():
    global main_context_manager

    with main_context_lock:
        if not main_context_manager:
            main_context_manager = enginefacade.transaction_context()
            # NOTE(noonedeadpunk): Disable foreign key enforcement by default
            # to avoid breaking tests that have incomplete data setup.
            main_context_manager.configure(sqlite_fk=False)

    return main_context_manager


def _context_manager_from_context(context):
    if context:
        try:
            return context.db_connection
        except AttributeError:
            pass


def session_for_read():
    reader = _get_main_context_manager().reader
    return reader.using(_get_main_context())


def session_for_write():
    writer = _get_main_context_manager().writer
    return writer.using(_get_main_context())


def clear_db_env():
    """
    Unset global configuration variables for database.
    """
    global main_context_manager
    global main_context

    with main_context_lock:
        main_context_manager = None
        main_context = None


def get_engine():
    """Get a database engine object.
    :param use_slave: Whether to use the slave connection
    :param context: The request context that can contain a context manager
    """
    return _get_main_context_manager().writer.get_engine()


def model_query(session, model,
                args=None,
                read_deleted='no',
                project_id=None):
    """Query helper that accounts for context's `read_deleted` field.

    :param session:     The session to use, sqlalchemy.orm.session.Session
    :param model:       Model to query. Must be a subclass of ModelBase.
    :param args:        Arguments to query. If None - model is used.
    :param read_deleted: If not None, overrides context's read_deleted field.
                        Permitted values are 'no', which does not return
                        deleted values; 'only', which only returns deleted
                        values; and 'yes', which does not filter deleted
                        values.
    :param project_id:  tenant id
    """

    query_kwargs = {}
    if 'no' == read_deleted:
        query_kwargs['deleted'] = False
    elif 'only' == read_deleted:
        query_kwargs['deleted'] = True
    elif 'yes' == read_deleted:
        pass
    else:
        raise ValueError(_("Unrecognized read_deleted value '%s'")
                         % read_deleted)

    query = sqlalchemyutils.model_query(
        model, session, args, **query_kwargs)

    if project_id:
        query = query.filter_by(project_id=project_id)

    return query


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def delete_tuple(tablename, user_id, tuple_id, project_id=None,
                 raise_if_missing=True):
    with session_for_write() as session:
        try:
            query = model_query(session, tablename, project_id=project_id)
            query = query.filter_by(id=tuple_id)
            result = query.all()
            if 1 == len(result):
                result[0].delete(session=session)
                LOG.info('Tuple delete, Tuple_id: '
                         '{0} deleted in Table {1}'.
                         format(tuple_id, tablename))
            else:
                LOG.info('Tuple delete, Tuple_id: '
                         '{0} not found in Table {1}'.
                         format(tuple_id, tablename))
                if raise_if_missing:
                    raise freezer_api_exc.DocumentNotFound(
                        message='Tuple not found with ID {0} in Table {1}'.
                        format(tuple_id, tablename))
        except freezer_api_exc.DocumentNotFound:
            raise
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
    return tuple_id


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def get_tuple(tablename, tuple_id, project_id=None,
              all_projects=False):
    if all_projects:
        project_id = None
    with session_for_read() as session:
        try:
            query = model_query(session, tablename, project_id=project_id)
            query = query.filter_by(id=tuple_id)
            result = query.all()
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
    return result


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def add_tuple(tuple):
    with session_for_write() as session:
        try:
            tuple.save(session=session)
        except db_exc.DBDuplicateEntry as e:
            LOG.warning('Database collision detected: {0}'.format(e))
            raise freezer_api_exc.DocumentExists(
                message='Document with the specified ID already exists.')
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def update_tuple(tablename, user_id, tuple_id, tuple_values, project_id=None):

    tuple_values = dict(tuple_values)
    tuple_values['user_id'] = user_id
    tuple_values['updated_at'] = timeutils.utcnow()

    with session_for_write() as session:
        try:
            query = model_query(session, tablename, project_id=project_id)
            query = query.filter_by(id=tuple_id)
            result = query.update(tuple_values)
        except db_exc.DBDuplicateEntry as e:
            LOG.warning('Database update collision: {0}'.format(e))
            raise freezer_api_exc.DocumentExists(
                message='Update failed: document already exists.')
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)

    if not result:
        raise freezer_api_exc.DocumentNotFound(
            message='Tuple not registered with ID'
                    ' {0} in Table{1} '.format(tuple_id, tablename))

    else:
        LOG.info('Tuple updated, tuple_id: {0}'.format(tuple_id))
        return tuple_id


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def replace_tuple(tablename, user_id, tuple_id, tuple_values, project_id=None):

    tuple_values = dict(tuple_values)
    tuple_values['user_id'] = user_id
    tuple_values['updated_at'] = timeutils.utcnow()

    with session_for_write() as session:
        try:
            query = model_query(session, tablename, project_id=project_id)
            query = query.filter_by(id=tuple_id)
            result = query.update(tuple_values)
            if not result:
                tuplet = tablename()
                tuplet.update(tuple_values)
                tuplet.save(session=session)
        except db_exc.DBDuplicateEntry as e:
            LOG.warning('Database collision detected: {0}'.format(e))
            raise freezer_api_exc.DocumentExists(
                message='Document with the specified ID already exists.')
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
    return tuple_id


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def search_tuple(tablename, project_id=None, all_projects=False,
                 offset=0, limit=100, search=None):
    search = valid_and_get_search_option(search=search)

    if all_projects:
        project_id = None

    with session_for_read() as session:
        try:
            if tablename == models.Client and not all_projects:
                # Special case for clients: include central clients even if
                # project doesn't match the requester
                query = model_query(session, tablename)
                query = query.filter(or_(
                    models.Client.project_id == project_id,
                    models.Client.is_central.is_(True)
                ))
            else:
                query = model_query(session, tablename, project_id=project_id)

            #  If search option isn't valid or set, we use limit and offset
            #  in sqlalchemy level
            if len(search) == 0:
                query = query.offset(offset)
                query = query.limit(limit)
            result = query.all()
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)

    return result, search


def get_recursively(source_dict, search_keys):
    """
    Takes a dict with nested lists and dicts,
    and searches all dicts for a key of the search_keys
    provided.
    """
    search_keys_found = {}
    for key, value in source_dict.items():
        if key in search_keys.keys():
            search_keys_found[key] = value
        elif isinstance(value, dict):
            results = get_recursively(value, search_keys)
            for keytmp in results.keys():
                search_keys_found[keytmp] = results.get(keytmp)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    more_results = get_recursively(item, search_keys)
                    for key_another in more_results.keys():
                        search_keys_found[key_another] = \
                            more_results.get(key_another)

    return search_keys_found


def valid_and_get_search_option(search=None):
    if not search:
        return {}
    match_opt = search.get('match', {})
    match_not_opt = search.get('match_not', {})

    if not match_opt and not match_not_opt:
        return {}
    if len(match_opt) and '_all' in match_opt[0].keys():
        error_msg = '''
        Freezer-api supported by sqlalchemy:
        The option --search in freezer cmd needs a list about {key, value},
        such as:
        '[{"client_id": "node1_2"}]'
        '[{"client_id": "node1_2"}, {"status": "completed"}]'
        '''
        search = match_opt[0].get('_all')
        try:
            search = json_utils.json_decode(search)
        except Exception as e:
            msg = "{0} \n json_decode error: {1}".\
                format(error_msg, e)
            LOG.error(msg)
            return {}
        if not isinstance(search, list):
            LOG.error(error_msg)
            return {}
        search = {'match': search}
    if not isinstance(search, dict):
        return {}
    return search


def filter_tuple_by_search_opt(tuples, offset=0, limit=100, search=None):
    search = search or {}
    search_key = {}
    result_last = []
    # search opt is null, all tuples will be filtered in.
    if len(search) == 0:
        return tuples
    for m in search.get('match', []):
        for key, value in m.items():
            search_key[key] = value
    for m in search.get('match_not', []):
        for key, value in m.items():
            search_key[key] = value

    jobs_search_offset = 0
    jobs_search_count = 0
    for tuple in tuples:
        if jobs_search_count >= limit:
            return result_last
        filter_out = False
        search_keys_found = get_recursively(tuple, search_key)
        # If all keys and values are in search_keys_found, this tuple will be
        # filtered in, otherwise filtered out
        for m in search.get('match', []):
            for key, value in m.items():
                if value != search_keys_found.get(key):
                    filter_out = True
                    break
        # If one keys and values are in search_keys_found, this tuple will be
        # filtered out, otherwise filtered in.
        for m in search.get('match_not', []):
            for key, value in m.items():
                if value == search_keys_found.get(key):
                    filter_out = True
                    break
        if not filter_out:
            jobs_search_offset += 1
            if jobs_search_offset > offset:
                jobs_search_count += 1
                result_last.append(tuple)
    return result_last


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def get_client_byid(client_id, project_id=None):

    with session_for_read() as session:
        try:
            query = model_query(session, models.Client)
            if client_id:
                # Allow retrieval if user's project owns it OR if it
                # is a central client
                query = query.filter(or_(
                    models.Client.project_id == project_id,
                    models.Client.is_central.is_(True)
                ))
                query = query.filter_by(client_id=client_id)
                result = query.all()
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)

    return result


def decode_capability(db_field):
    decoded = []
    if db_field:
        decoded = json_utils.json_decode(db_field)
    return decoded


def _client_document(client):
    return {'project_id': client.project_id,
            'user_id': client.user_id,
            'client': {'uuid': client.uuid,
                       'hostname': client.hostname,
                       'client_id': client.client_id,
                       'is_central': client.is_central,
                       'description': client.description,
                       'supported_actions': decode_capability(
                           client.supported_actions),
                       'supported_modes': decode_capability(
                           client.supported_modes),
                       'supported_storages': decode_capability(
                           client.supported_storages),
                       'supported_engines': decode_capability(
                           client.supported_engines)}}


def get_client(project_id=None, client_id=None, offset=0,
               limit=100, search=None):

    clients = []
    search_key = {}
    if client_id:
        result = get_client_byid(client_id, project_id=project_id)
    else:
        result, search_key = search_tuple(tablename=models.Client,
                                          project_id=project_id, offset=offset,
                                          limit=limit, search=search)

    for client in result:
        clients.append(_client_document(client))

    # If search opt is wrong, filter will not work,
    # return all tuples.
    if not client_id:
        clients = filter_tuple_by_search_opt(clients, offset=offset,
                                             limit=limit, search=search_key)
    return clients


def get_client_by_ref(project_id, client_ref):
    """The client client_ref names, as a client_id or a uuid, or None.

    Only for showing a client: jobs name their client by client_id
    alone, so they use get_client.
    """
    records = _client_records(client_ref, project_id=project_id,
                              with_central=True)
    if len(records) > 1:
        raise freezer_api_exc.UnprocessableEntity(
            message='Multiple clients found for client_id {0}. Use uuid '
                    'to identify the client.'.format(client_ref))
    return _client_document(records[0]) if records else None


def _client_records(client_ref, project_id=None, with_central=False):
    """Records named by client_ref, as either their client_id or their uuid.

    Only project_id's records, plus every central one if with_central;
    all projects' when project_id is None.
    """
    with session_for_read() as session:
        query = model_query(session, models.Client).filter(or_(
            models.Client.client_id == client_ref,
            models.Client.uuid == client_ref))
        if project_id is not None:
            in_scope = models.Client.project_id == project_id
            if with_central:
                in_scope = or_(in_scope, models.Client.is_central.is_(True))
            query = query.filter(in_scope)
        return query.all()


def _find_client_record(client_id, project_id, hostname, is_central):
    """The record of this project this registration refers to, or None.

    Every record of the client_id is read at once, because the same rows
    answer both of a registration's questions: whether the client_id is
    another project's, and which record it owns. A client_id names one
    cluster, so this is a handful of rows. Of other projects' records only
    central ones are read, unless this registration is central itself.
    """
    records = _client_records(client_id,
                              project_id=None if is_central else project_id,
                              with_central=True)

    # A central client is visible to every project, so its client_id is
    # one client everywhere: no other project may register it, and it
    # may not be registered centrally while another project holds it.
    if any(is_central or r.is_central
           for r in records if r.project_id != project_id):
        raise freezer_api_exc.DocumentExists(
            message='Client {0} is already registered by another '
                    'project'.format(client_id))

    identity = (project_id, client_id, hostname)
    owned = [r for r in records
             if (r.project_id, r.client_id, r.hostname) == identity]
    if len(owned) > 1:
        # Only a registration race can produce this. The records are
        # indistinguishable, so updating one would leave the other
        # stale.
        raise freezer_api_exc.DocumentExists(
            message='More than one client record found for client {0}. '
                    'Remove the duplicate records to update.'
                    .format(client_id))
    return owned[0] if owned else None


def _update_existing_client(existing, values, client_id, user_id, project_id):
    update_values = {
        'description': values['description'],
        'supported_actions': values['supported_actions'],
        'supported_modes': values['supported_modes'],
        'supported_storages': values['supported_storages'],
        'supported_engines': values['supported_engines'],
    }

    changed = any(getattr(existing, k) != v
                  for k, v in update_values.items())
    if not changed:
        LOG.info('Client registration unchanged, '
                 'client_id: {0}'.format(client_id))
        return existing.uuid

    _update_client_by_uuid(existing.uuid, project_id,
                           dict(update_values, user_id=user_id))
    LOG.info('Client updated, client_id: {0}'.format(client_id))
    return existing.uuid


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def _update_client_by_uuid(record_uuid, project_id, values):
    values = dict(values, updated_at=timeutils.utcnow())
    try:
        with session_for_write() as session:
            result = model_query(
                session, models.Client, project_id=project_id).filter_by(
                    uuid=record_uuid).update(values)
    except db_exc.DBError:
        message = "Database operation failed."
        LOG.exception(message)
        raise freezer_api_exc.StorageEngineError(message=message)
    if not result:
        raise freezer_api_exc.DocumentNotFound(
            message='Client {0} not found'.format(record_uuid))


def _create_new_client(values, client_id):
    client = models.Client()
    # 'uuid' names one record and is what the API answers with; a
    # cluster's members share a client_id, not this. 'id' is the
    # primary key, kept equal to it, and the caller picks neither.
    client_uuid = uuid.uuid4().hex
    values['id'] = client_uuid
    values['uuid'] = client_uuid
    client.update(values)
    add_tuple(tuple=client)
    LOG.info('Client registered, client_id: {0}'.format(client_id))
    return client_uuid


def add_client(user_id, doc, project_id=None):
    """
    Register a new client. If the client already exists, update it.
    """
    # Read before ClientDoc.create, which fills one in when none was
    # sent, so this is the caller's own uuid or nothing.
    requested_uuid = doc.get('uuid')
    client_doc = utilsv2.ClientDoc.create(doc, project_id, user_id)
    client_id = client_doc['client']['client_id']
    client_json = client_doc.get('client', {})
    is_central = doc.get('is_central', False)
    hostname = client_json.get('hostname', None)
    existing = _find_client_record(client_id, project_id, hostname, is_central)
    if existing is None and requested_uuid:
        # A scheduler sends the uuid it was given; no record answering to
        # it means that record is gone, which it has to be told rather
        # than handed a new one under the old name.
        raise freezer_api_exc.DocumentNotFound(
            message='No client record with uuid {0}. Register without a '
                    'uuid to be given a new record.'.format(requested_uuid))

    values = {}
    values['project_id'] = project_id
    values['client_id'] = client_id
    values['user_id'] = user_id
    values['hostname'] = hostname
    values['description'] = client_json.get('description', None)
    values['supported_actions'] = json_utils.json_encode(
        client_json.get('supported_actions', SUPPORTED_ACTIONS))
    values['supported_modes'] = json_utils.json_encode(
        client_json.get('supported_modes', SUPPORTED_MODES))
    values['supported_storages'] = json_utils.json_encode(
        client_json.get('supported_storages', SUPPORTED_STORAGES))
    values['supported_engines'] = json_utils.json_encode(
        client_json.get('supported_engines', SUPPORTED_ENGINES))
    values['is_central'] = is_central

    if existing:
        # We do NOT update the owner or identity
        client_uuid = _update_existing_client(
            existing, values, client_id, user_id, project_id)
    else:
        client_uuid = _create_new_client(values, client_id)

    return client_id, client_uuid


def delete_client(user_id, client_ref, project_id=None):
    """Delete one client record, named by its client_id or by its uuid.

    A client_id shared by several records is refused, so deleting one
    scheduler never deletes its siblings.
    """
    # Only records the caller can already see are read, so another
    # project's private client reads as missing.
    records = _client_records(client_ref, project_id=project_id,
                              with_central=True)
    if not records:
        LOG.info('Client delete, {0} not found'.format(client_ref))
        raise freezer_api_exc.DocumentNotFound(
            message='Client {0} not found'.format(client_ref))

    owned = [r for r in records if r.project_id == project_id]
    if not owned:
        raise freezer_api_exc.AccessForbidden(
            'You are not permitted to delete client {0}'.format(client_ref))
    if len(owned) > 1:
        raise freezer_api_exc.UnprocessableEntity(
            message='Multiple clients found for client_id {0}. Use uuid '
                    'to identify the client to remove.'.format(client_ref))

    _update_client_by_uuid(owned[0].uuid, project_id,
                           models.Client.delete_values())
    LOG.info('Client delete, record {0} deleted'.format(owned[0].uuid))
    return client_ref


def delete_action(user_id: str, action_id: str,
                  project_id: str | None = None) -> str:
    # An action may still be referenced by jobs. Soft-delete those JobAction
    # rows in the same transaction so the jobs stop listing a deleted action
    # (the Job.job_actions relationship filters out deleted rows) instead of
    # keeping a dangling reference.
    with session_for_write() as session:
        job_actions = model_query(
            session, models.JobAction).filter_by(action_id=action_id).all()
        for job_action in job_actions:
            job_action.delete(session)

        delete_tuple(tablename=models.Action, user_id=user_id,
                     tuple_id=action_id, project_id=project_id,
                     raise_if_missing=True)
        delete_tuple(tablename=models.ActionReport, user_id=user_id,
                     tuple_id=action_id, project_id=project_id,
                     raise_if_missing=False)
    return action_id


def add_action(user_id: str, doc: dict,
               project_id: str | None = None) -> str:

    action_doc = utilsv2.ActionDoc.create(doc, user_id, project_id)

    keyt = ['action', 'backup_name',
            'container', 'path_to_backup', 'timeout',
            'priority', 'mandatory', 'log_file']
    freezer_action = action_doc.get('freezer_action', {})

    action_id = action_doc.get('action_id')
    # Check globally to avoid primary Key collision
    existing = get_tuple(tablename=models.Action,
                         tuple_id=action_id, project_id=None,
                         all_projects=True)
    if existing:
        raise freezer_api_exc.DocumentExists(
            message='Action already registered with ID'
                    ' {0}'.format(action_id))

    action = models.Action()

    actionvalue = {}
    actionreportvalue = {}
    actionvalue['project_id'] = project_id
    actionvalue['id'] = action_id
    actionvalue['user_id'] = user_id
    actionvalue['max_retries'] = action_doc.get('max_retries', 5)
    actionvalue['max_retries_interval'] = action_doc.\
        get('max_retries_interval', 6)
    actionvalue['actionmode'] = freezer_action.get('mode', None)

    for key in freezer_action.keys():
        if key in keyt:
            actionvalue[key] = freezer_action.get(key)

    actionreportvalue['result'] = freezer_action.get('result', None)
    actionreportvalue['time_elapsed'] = freezer_action.\
        get('time_elapsed', None)
    actionreportvalue['report_date'] = freezer_action.\
        get('report_date', None)
    actionvalue['backup_metadata'] = json_utils.json_encode(freezer_action)

    action.update(actionvalue)

    add_tuple(tuple=action)

    LOG.info('Action registered, action_id: {0}'.format(action_id))

    actionReport = models.ActionReport()

    actionreportvalue['project_id'] = project_id
    actionreportvalue['id'] = action_id
    actionreportvalue['user_id'] = user_id

    actionReport.update(actionreportvalue)

    add_tuple(tuple=actionReport)
    LOG.info('Action Reports registered, action_id: {0}'.
             format(action_id))
    return action_id


def convert_action_to_dict(action: models.Action) -> dict:
    values = dict()
    values['project_id'] = action.get('project_id')
    values['action_id'] = action.get('id')
    values['user_id'] = action.get('user_id')
    values['max_retries'] = action.get('max_retries')
    values['max_retries_interval'] = action.\
        get('max_retries_interval')
    values['freezer_action'] = json_utils.\
        json_decode(action.get('backup_metadata') or '{}') or {}
    values['freezer_action']['backup_name'] = action.\
        get('backup_name')
    values['freezer_action']['action'] = action.get('action')
    values['freezer_action']['mode'] = action.get('actionmode')
    values['freezer_action']['container'] = action.\
        get('container')
    values['freezer_action']['timeout'] = action.get('timeout')
    values['freezer_action']['priority'] = action.get('priority')
    values['freezer_action']['path_to_backup'] = action.\
        get('path_to_backup')
    values['freezer_action']['log_file'] = action.get('log_file')
    return values


def get_action(action_id: str, project_id: str | None = None) -> dict:
    actions = get_tuple(tablename=models.Action,
                        tuple_id=action_id, project_id=project_id)
    if len(actions) == 1:
        return convert_action_to_dict(actions[0])
    return {}


def _get_actions_by_id(action_ids: list[str],
                       project_id: str | None = None) -> dict:
    """Fetch the given actions in a single query (avoids an N+1).

    Returns ``{action_id: action dict}`` (see convert_action_to_dict). Rows are
    converted inside the session to avoid detached-instance access afterwards.
    """
    if not action_ids:
        return {}
    with session_for_read() as session:
        actions = model_query(
            session, models.Action, project_id=project_id
        ).filter(models.Action.id.in_(action_ids))
        return {action.get('id'): convert_action_to_dict(action)
                for action in actions}


def search_action(project_id=None, offset=0,
                  limit=100, search=None):

    actions = []

    result, search_key = search_tuple(tablename=models.Action,
                                      project_id=project_id, offset=offset,
                                      limit=limit, search=search)
    for action in result:
        actionmap = {}
        actionmap['project_id'] = project_id
        actionmap['user_id'] = action.user_id
        actionmap['timeout'] = action.timeout
        actionmap['max_retries_interval'] = action.max_retries_interval
        actionmap['max_retries'] = action.max_retries
        actionmap['action_id'] = action.id
        actionmap['mandatory'] = action.mandatory

        actionmap['freezer_action'] = json_utils.\
            json_decode(action.get('backup_metadata'))
        actionmap['freezer_action']['backup_name'] = action.\
            get('backup_name')
        actionmap['freezer_action']['mode'] = action.get('actionmode')
        actionmap['freezer_action']['action'] = action.get('action')
        actionmap['freezer_action']['container'] = action.\
            get('container')
        actionmap['freezer_action']['timeout'] = action.get('timeout')
        actionmap['freezer_action']['priority'] = action.get('priority')
        actionmap['freezer_action']['path_to_backup'] = action.\
            get('path_to_backup')
        actionmap['freezer_action']['log_file'] = action.get('log_file')

        actions.append(actionmap)
    # If search opt is wrong, filter will not work,
    # return all tuples.
    actions = filter_tuple_by_search_opt(actions, offset=offset, limit=limit,
                                         search=search_key)
    return actions


def update_action(user_id, action_id, patch_doc, project_id=None):
    # changes in user_id or action_id are not allowed
    valid_patch = utilsv2.ActionDoc.create_patch(patch_doc)

    keyt = ['action', 'backup_name', 'container',
            'path_to_backup', 'timeout', 'priority', 'mandatory', 'log_file']

    values = {}

    freezer_action = valid_patch.get('freezer_action', {})

    values['project_id'] = project_id
    values['id'] = action_id
    values['user_id'] = user_id

    values['max_retries'] = valid_patch.get('max_retries', None)
    values['max_retries_interval'] = valid_patch.\
        get('max_retries_interval', None)

    for key in freezer_action.keys():
        if key in keyt:
            values[key] = freezer_action.get(key)

    values['actionmode'] = freezer_action.get('mode', None)
    values['backup_metadata'] = json_utils.json_encode(freezer_action)

    update_tuple(tablename=models.Action, user_id=user_id, tuple_id=action_id,
                 tuple_values=values, project_id=project_id)

    return action_id


def replace_action(user_id, action_id, doc, project_id=None):

    valid_doc = utilsv2.ActionDoc.update(doc, user_id, action_id, project_id)
    values = {}
    keyt = ['action', 'backup_name', 'container',
            'path_to_backup', 'timeout', 'priority', 'mandatory', 'log_file']

    freezer_action = valid_doc.get('freezer_action', {})

    values['project_id'] = project_id
    values['id'] = action_id
    values['user_id'] = user_id

    values['max_retries'] = valid_doc.get('max_retries', None)
    values['max_retries_interval'] = valid_doc.\
        get('max_retries_interval', None)

    for key in freezer_action.keys():
        if key in keyt:
            values[key] = freezer_action.get(key)
    values['actionmode'] = freezer_action.get('mode', None)
    values['backup_metadata'] = json_utils.json_encode(freezer_action)
    replace_tuple(tablename=models.Action, user_id=user_id,
                  tuple_id=action_id, tuple_values=values,
                  project_id=project_id)

    LOG.info('action replaced, action_id: {0}'.format(action_id))
    return action_id


def check_job_client(project_id: str, freezer_actions: list[dict],
                     client_id: str) -> None:
    client_list = get_client(
        project_id=project_id,
        client_id=client_id)
    if not client_list:
        raise freezer_api_exc.UnprocessableEntity(
            message='Client not found with ID {0}'.format(client_id))
    check_client_list_capabilities(freezer_actions, client_list)


class ResolvedAction(NamedTuple):
    action_id: str
    freezer_action: dict


def _resolve_actions_from_job_actions(
        job_actions: list[dict], user_id: str,
        project_id: str) -> list[ResolvedAction]:
    """Resolve each job_actions entry to a ResolvedAction.

    Entries that reference an existing action by ``action_id`` take their
    definition from the actions table (fetched in one query to avoid an N+1);
    inline entries create the action from their ``freezer_action``. The
    original order is preserved and an unknown ``action_id`` is rejected.
    """
    # Fetch every referenced action up front in a single query. The read
    # session is closed before any add_action() below, since oslo.db forbids
    # upgrading a reader transaction to a writer mid-scope.
    action_ids = [job_action['action_id'] for job_action in job_actions
                  if job_action.get('action_id')]
    referenced_actions = _get_actions_by_id(action_ids, project_id)

    resolved_actions = []
    for job_action in job_actions:
        action_id = job_action.get('action_id')
        if action_id:
            action = referenced_actions.get(action_id)
            if action is None:
                raise freezer_api_exc.UnprocessableEntity(
                    message='Action id: {0} not found.'.format(action_id))
            freezer_action = action['freezer_action']
        else:
            action_id = add_action(user_id=user_id, doc=job_action,
                                   project_id=project_id)
            freezer_action = job_action.get('freezer_action') or {}
        resolved_actions.append(
            ResolvedAction(action_id=action_id, freezer_action=freezer_action))

    return resolved_actions


def _build_job_action_rows(
        job_id: str,
        resolved_actions: list[ResolvedAction]) -> list[models.JobAction]:
    """Build the ordered JobAction rows from the resolved actions."""
    return [
        models.JobAction(
            id=uuid.uuid4().hex,
            job_id=job_id,
            action_id=r.action_id,
            position=position,
        )
        for position, r in enumerate(resolved_actions)
    ]


def _job_actions_from_rows(rows: list[models.JobAction],
                           project_id: str | None = None) -> list[dict]:
    """Rebuild the ``job_actions`` list from a job's JobAction rows.

    Rows are already ordered by ``position``. The referenced actions are
    loaded in a single query (avoiding an N+1); a row whose action is missing
    (e.g. soft-deleted) is logged rather than dropped silently.
    """
    action_ids = [row.action_id for row in rows]
    actions_by_id = _get_actions_by_id(action_ids, project_id)

    job_actions = []
    for row in rows:
        action = actions_by_id.get(row.action_id)
        if action is None:
            LOG.warning('JobAction %s references missing action %s; '
                        'skipping', row.id, row.action_id)
            continue
        job_actions.append(action)
    return job_actions


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def _replace_job_actions(job_id: str,
                         resolved: list[ResolvedAction]) -> None:
    """Replace all of a job's JobAction rows with a fresh set."""
    rows = _build_job_action_rows(job_id, resolved)
    with session_for_write() as session:
        try:
            session.query(models.JobAction).\
                filter_by(job_id=job_id).delete()
            for row in rows:
                session.add(row)
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)


def delete_job(user_id, job_id, project_id=None):
    trust_id = None
    with session_for_write() as session:
        try:
            job = model_query(session, models.Job, project_id=project_id).\
                filter_by(id=job_id).first()
            if job:
                if job.user_credentials:
                    trust_id = job.user_credentials.trust_id
                    job.user_credentials.delete(session)
                job.job_actions = []
                job.delete(session)
            else:
                raise freezer_api_exc.DocumentNotFound(
                    message='Job not registered with ID {0}'.format(job_id))
        except freezer_api_exc.DocumentNotFound:
            raise
        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
        except Exception:
            message = "An unexpected error occurred."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)
    return job_id, trust_id


def _log_count(model, count):
    LOG.info('Purged {0} row(s) from {1}'.format(count, model.__tablename__))


@db_api.wrap_db_retry(max_retries=50, retry_interval=0.5,
                      inc_retry_interval=False, retry_on_deadlock=True)
def purge_deleted_rows(age_in_days):
    """Hard delete rows soft deleted more than age_in_days days ago."""
    if age_in_days < 0:
        raise ValueError('Age in days must be a non-negative integer')
    cutoff = timeutils.utcnow() - datetime.timedelta(days=age_in_days)
    with session_for_write() as session:
        try:
            jobs_to_remove = session.query(models.Job).filter(
                models.Job.deleted.is_(True),
                models.Job.deleted_at < cutoff)
            action_jobs_count = session.query(models.JobAction).filter(
                models.JobAction.job_id.in_(
                    jobs_to_remove.with_entities(models.Job.id))
            ).delete(synchronize_session=False)
            _log_count(models.JobAction, action_jobs_count)
            user_credentials_count = session.query(
                models.UserCredentials).filter(
                models.UserCredentials.job_id.in_(
                    jobs_to_remove.with_entities(models.Job.id))
            ).delete(synchronize_session=False)
            _log_count(models.UserCredentials, user_credentials_count)
            jobs_count = jobs_to_remove.delete(synchronize_session=False)
            _log_count(models.Job, jobs_count)
            sessions_in_use = session.query(models.Job.session_id)
            sessions_count = session.query(models.Session).filter(
                models.Session.deleted.is_(True),
                models.Session.deleted_at < cutoff,
                models.Session.id.not_in(sessions_in_use)
            ).delete(synchronize_session=False)
            _log_count(models.Session, sessions_count)
            clients_in_use = session.query(models.Job.client_id)
            clients_count = session.query(models.Client).filter(
                models.Client.deleted.is_(True),
                models.Client.deleted_at < cutoff,
                models.Client.id.not_in(clients_in_use)
            ).delete(synchronize_session=False)
            _log_count(models.Client, clients_count)
            for model in [models.JobAction, models.UserCredentials,
                          models.ActionReport,
                          models.Action, models.Backup,]:
                count = session.query(model).filter(
                    model.deleted.is_(True),
                    model.deleted_at < cutoff
                ).delete(synchronize_session=False)
                _log_count(model, count)

        except db_exc.DBError:
            message = "Database operation failed."
            LOG.exception(message)
            raise freezer_api_exc.StorageEngineError(message=message)


def add_job(user_id, doc, project_id=None):
    job_doc = utilsv2.JobDoc.create(doc, project_id, user_id)

    job_id = job_doc.get('job_id')
    # Check globally to avoid primary Key collision
    existing = get_job(project_id=None,
                       job_id=job_id, all_projects=True)
    if existing:
        raise freezer_api_exc.\
            DocumentExists(message='Job already registered with ID {0}'.
                           format(job_id))
    job = models.Job()
    jobvalue = {}
    jobvalue['id'] = job_id
    jobvalue['project_id'] = project_id
    jobvalue['user_id'] = user_id
    jobvalue['schedule'] = json_utils.\
        json_encode(job_doc.pop('job_schedule', ''))
    jobvalue['client_id'] = job_doc.get('client_id', '')
    jobvalue['session_id'] = job_doc.pop('session_id', '')
    jobvalue['session_tag'] = job_doc.pop('session_tag', 0)
    jobvalue['description'] = job_doc.pop('description', '')
    job.update(jobvalue)

    job_actions = job_doc.pop('job_actions', []) or []
    # A single write transaction so that the actions created for inline
    # entries, the job row and its JobAction rows either all commit or all
    # roll back together. Nested session_for_write()/session_for_read() calls
    # in the helpers below join this transaction (oslo.db enginefacade).
    with session_for_write():
        resolved_actions = _resolve_actions_from_job_actions(
            job_actions, user_id, project_id)

        check_job_client(
            project_id=project_id,
            freezer_actions=[r.freezer_action for r in resolved_actions],
            client_id=job_doc.get('client_id'))

        job.job_actions = _build_job_action_rows(job_id, resolved_actions)

        if 'user_credentials' in job_doc:
            job.user_credentials = models.UserCredentials(
                id=uuid.uuid4().hex,
                trust_id=job_doc['user_credentials']['trust_id'],
                trustor_user_id=job_doc['user_credentials'][
                    'trustor_user_id'],
                job_id=job_id)

        add_tuple(tuple=job)

    LOG.info('Job registered, job_id: {0}'.format(job_id))

    return job_id


def get_job(job_id, project_id=None, all_projects=False):

    result = get_tuple(tablename=models.Job,
                       tuple_id=job_id, project_id=project_id,
                       all_projects=all_projects)
    values = {}
    if 1 == len(result):
        values['job_id'] = result[0].get('id')
        values['project_id'] = result[0].get('project_id')
        values['user_id'] = result[0].get('user_id')
        values['job_schedule'] = json_utils.\
            json_decode(result[0].get('schedule'))
        values['client_id'] = result[0].get('client_id')
        values['session_id'] = result[0].get('session_id')
        values['session_tag'] = result[0].get('session_tag')
        values['description'] = result[0].get('description')
        values['job_actions'] = _job_actions_from_rows(
            result[0].job_actions, project_id=result[0].get('project_id'))
        user_credentials = result[0].get('user_credentials', None)
        if user_credentials:
            values['user_credentials'] = {
                'trust_id': user_credentials.get('trust_id'),
                'trustor_user_id': user_credentials.get('trustor_user_id'),
            }
    return values


def trust_in_use(trust_id):
    with session_for_read() as session:
        query = model_query(session, models.UserCredentials)
        query = query.filter_by(trust_id=trust_id)
        return query.count() > 0


def search_job(project_id=None, all_projects=False, offset=0,
               limit=100, search=None):
    jobs = []
    result, search_key = search_tuple(tablename=models.Job,
                                      project_id=project_id,
                                      all_projects=all_projects,
                                      offset=offset, limit=limit,
                                      search=search)
    for job in result:
        jobmap = {}
        jobmap['job_id'] = job.get('id')
        jobmap['project_id'] = job.get('project_id')
        jobmap['user_id'] = job.get('user_id')
        jobmap['job_schedule'] = json_utils.json_decode(job.get('schedule'))
        jobmap['client_id'] = job.get('client_id')
        jobmap['session_id'] = job.get('session_id')
        jobmap['session_tag'] = job.get('session_tag')
        jobmap['description'] = job.get('description')
        jobmap['job_actions'] = _job_actions_from_rows(
            job.job_actions, project_id=job.get('project_id'))
        user_credentials = job.get('user_credentials', None)
        if user_credentials:
            jobmap['user_credentials'] = {
                'trust_id': user_credentials.get('trust_id'),
                'trustor_user_id': user_credentials.get('trustor_user_id'),
            }

        jobs.append(jobmap)
    # If search opt is wrong, filter will not work,
    # return all tuples.
    jobs = filter_tuple_by_search_opt(jobs, offset=offset, limit=limit,
                                      search=search_key)
    return jobs


def update_job(user_id: str, job_id: str, patch_doc: dict,
               project_id: str | None = None) -> int:

    valid_patch = utilsv2.JobDoc.create_patch(patch_doc)

    values = {}
    for key in valid_patch.keys():
        if key == 'job_schedule':
            values['schedule'] = json_utils.\
                json_encode(valid_patch.get(key, None))
        elif key == 'job_actions':
            # actions are stored as JobAction rows, handled below
            continue
        else:
            values[key] = valid_patch.get(key, None)

    # Single write transaction: created actions, the job update and the
    # replaced JobAction rows commit or roll back together.
    with session_for_write():
        resolved_actions = None
        if 'job_actions' in valid_patch:
            client_id = valid_patch.get(
                'client_id',
                get_job(project_id=project_id, job_id=job_id
                        ).get('client_id')
            )
            resolved_actions = _resolve_actions_from_job_actions(
                valid_patch.get('job_actions') or [], user_id, project_id)
            check_job_client(
                project_id=project_id,
                freezer_actions=[r.freezer_action for r in resolved_actions],
                client_id=client_id)

        update_tuple(tablename=models.Job, user_id=user_id, tuple_id=job_id,
                     tuple_values=values, project_id=project_id)

        if resolved_actions is not None:
            _replace_job_actions(job_id, resolved_actions)

    return 0


def replace_job(user_id: str, job_id: str, doc: dict,
                project_id: str | None = None) -> str:

    valid_doc = utilsv2.JobDoc.update(doc, user_id, job_id, project_id)

    job_actions = valid_doc.pop('job_actions', []) or []

    values = {}
    valuesnew = {}

    values['id'] = job_id
    values['project_id'] = project_id
    values['user_id'] = user_id
    values['schedule'] = json_utils.\
        json_encode(valid_doc.pop('job_schedule', ''))
    values['client_id'] = valid_doc.get('client_id', '')
    values['session_id'] = valid_doc.pop('session_id', '')
    values['session_tag'] = valid_doc.pop('session_tag', 0)
    values['description'] = valid_doc.pop('description', '')

    for key in values:
        if values[key] is not None:
            valuesnew[key] = values[key]

    # Single write transaction: created actions, the job replacement and the
    # replaced JobAction rows commit or roll back together.
    with session_for_write():
        resolved_actions = _resolve_actions_from_job_actions(
            job_actions, user_id, project_id)

        check_job_client(
            project_id=project_id,
            freezer_actions=[r.freezer_action for r in resolved_actions],
            client_id=valid_doc.get('client_id'))

        replace_tuple(tablename=models.Job, user_id=user_id,
                      tuple_id=job_id, tuple_values=valuesnew,
                      project_id=project_id)

        _replace_job_actions(job_id, resolved_actions)

    LOG.info('job replaced, job_id: {0}'.format(job_id))
    return job_id


def get_backup(backup_id, project_id=None):
    result = get_tuple(tablename=models.Backup,
                       tuple_id=backup_id, project_id=project_id)
    values = {}
    if 1 == len(result):
        values['project_id'] = result[0].get('project_id')
        values['backup_id'] = result[0].get('id')
        values['user_id'] = result[0].get('user_id')
        values['status'] = result[0].get('status')
        values['backup_metadata'] = json_utils.\
            json_decode(result[0].get('backup_metadata'))
    return values


def add_backup(user_id, doc, project_id=None):

    metadatadoc = utilsv2.BackupMetadataDoc(project_id, user_id, doc)
    if not metadatadoc.is_valid():
        raise freezer_api_exc.BadDataFormat(
            message='Bad Data Format')
    backup_id = metadatadoc.backup_id
    backupjson = metadatadoc.serialize()
    backup_metadata = backupjson.get('backup_metadata')

    existing = get_backup(project_id=project_id,
                          backup_id=backup_id)
    if existing:
        raise freezer_api_exc.DocumentExists(
            message='Backup already registered with ID'
                    ' {0}'.format(backup_id))

    backup = models.Backup()
    backupvalue = {}
    backupvalue['project_id'] = project_id
    backupvalue['id'] = backup_id
    backupvalue['user_id'] = user_id
    backupvalue['job_id'] = backup_metadata.get('job_id')
    backupvalue['status'] = backupjson.get('status', 'available')
    # The field backup_metadata is json, including :
    # hostname , backup_name , container etc
    backupvalue['backup_metadata'] = json_utils.json_encode(backup_metadata)
    backup.update(backupvalue)

    add_tuple(tuple=backup)
    LOG.info('Backup registered, backup_id: {0}'.format(backup_id))
    return backup_id


def delete_backup(user_id, backup_id, project_id=None):

    tupleid = delete_tuple(tablename=models.Backup, user_id=user_id,
                           tuple_id=backup_id, project_id=project_id)
    return tupleid


def update_backup(user_id, backup_id, patch_doc, project_id=None):

    valid_patch = utilsv2.BackupMetadataDoc.create_patch(patch_doc)

    existing = get_backup(project_id=project_id, backup_id=backup_id)
    if not existing:
        raise freezer_api_exc.DocumentNotFound(
            message=f'Backup not registered with ID {backup_id}')

    existing_metadata = existing.get('backup_metadata', {})
    patch_metadata = valid_patch.get('backup_metadata', {})
    if isinstance(patch_metadata, dict):
        existing_metadata.update(patch_metadata)

    values = {
        'status': valid_patch.get('status') or existing.get('status'),
        'backup_metadata': json_utils.json_encode(existing_metadata)
    }
    if 'job_id' in existing_metadata:
        values['job_id'] = existing_metadata['job_id']

    update_tuple(tablename=models.Backup, user_id=user_id,
                 tuple_id=backup_id, tuple_values=values,
                 project_id=project_id)

    LOG.info('Backup updated, backup_id: {0}'.format(backup_id))
    return backup_id


def search_backup(project_id=None, offset=0,
                  limit=100, search=None):
    backups = []

    result, search_key = search_tuple(tablename=models.Backup,
                                      project_id=project_id, offset=offset,
                                      limit=limit, search=search)
    for backup in result:
        backupmap = {}
        backupmap['project_id'] = project_id
        backupmap['user_id'] = backup.user_id
        backupmap['backup_id'] = backup.id
        backupmap['status'] = backup.status
        backupmap['backup_metadata'] = json_utils.\
            json_decode(backup.get('backup_metadata'))
        backups.append(backupmap)
    # If search opt is wrong, filter will not work,
    # return all tuples.
    backups = filter_tuple_by_search_opt(backups, offset=offset, limit=limit,
                                         search=search_key)
    return backups


def get_session(session_id, project_id=None):
    jobt = {}
    values = {}
    result = get_tuple(tablename=models.Session,
                       tuple_id=session_id, project_id=project_id)
    if 1 == len(result):
        values['project_id'] = result[0].get('project_id')
        values['session_id'] = result[0].get('id')
        values['user_id'] = result[0].get('user_id')
        values['description'] = result[0].get('description')
        values['session_tag'] = result[0].get('session_tag')
        values['result'] = result[0].get('result')
        values['hold_off'] = result[0].get('hold_off')
        values['status'] = result[0].get('status')
        values['time_ended'] = result[0].get('time_ended')
        values['time_started'] = result[0].get('time_started')
        values['time_end'] = result[0].get('time_end')
        values['time_start'] = result[0].get('time_start')

        values['schedule'] = json_utils.json_decode(result[0].
                                                    get('schedule'))
        jobt = result[0].get('job')
        if jobt is not None:
            values['jobs'] = json_utils.json_decode(result[0].get('job'))

    return values


def delete_session(user_id, session_id, project_id=None):

    tupleid = delete_tuple(tablename=models.Session, user_id=user_id,
                           tuple_id=session_id, project_id=project_id)
    return tupleid


def add_session(user_id, doc, project_id=None):

    session_doc = utilsv2.SessionDoc.create(doc=doc,
                                            user_id=user_id,
                                            project_id=project_id)

    session_id = session_doc['session_id']
    schedulingjson = session_doc.get('schedule')
    existing = get_session(project_id=project_id,
                           session_id=session_id)
    if existing:
        raise freezer_api_exc.DocumentExists(
            message='Session already registered with ID'
                    ' {0}'.format(session_id))

    sessiont = models.Session()
    sessionvalue = {}
    sessionvalue['project_id'] = project_id
    sessionvalue['id'] = session_id
    sessionvalue['user_id'] = user_id
    sessionvalue['description'] = session_doc.get('description', None)
    sessionvalue['hold_off'] = session_doc.get('hold_off', 30)
    sessionvalue['session_tag'] = session_doc.get('session_tag', 0)
    sessionvalue['status'] = session_doc.get('status')
    sessionvalue['time_ended'] = session_doc.get('time_ended', -1)
    sessionvalue['time_started'] = session_doc.get('time_started', -1)
    sessionvalue['time_end'] = session_doc.get('time_end', -1)
    sessionvalue['time_start'] = session_doc.get('time_start', -1)
    sessionvalue['result'] = session_doc.get('result', None)

    # The field scheduling is json
    sessionvalue['schedule'] = json_utils.json_encode(schedulingjson)
    sessiont.update(sessionvalue)

    add_tuple(tuple=sessiont)
    LOG.info('Session registered, session_id: {0}'.format(session_id))

    return session_id


def update_session(user_id, session_id, patch_doc, project_id=None):

    valid_patch = utilsv2.SessionDoc.create_patch(patch_doc)

    sessiont = get_session(project_id=project_id,
                           session_id=session_id)
    if not sessiont:
        raise freezer_api_exc.DocumentNotFound(
            message='Session not register with ID'
                    ' {0}'.format(session_id))

    values = {}
    for key in valid_patch.keys():
        if key == 'jobs':
            jobintable = sessiont.get('jobs', None)
            jobinpatch = valid_patch.get('jobs', None)
            if jobintable:
                jobintable.update(jobinpatch)
                jobinpatch.update(jobintable)
            values['job'] = json_utils.json_encode(valid_patch.get(key, None))
        elif key == 'schedule':
            values[key] = json_utils.json_encode(valid_patch.get(key, None))
        else:
            values[key] = valid_patch.get(key, None)

    update_tuple(tablename=models.Session, user_id=user_id,
                 tuple_id=session_id, tuple_values=values,
                 project_id=project_id)

    return 0


def replace_session(user_id, session_id, doc, project_id=None):

    valid_doc = utilsv2.SessionDoc.update(doc, user_id, session_id,
                                          project_id)
    values = {}
    valuesnew = {}

    values['id'] = session_id
    values['project_id'] = project_id
    values['user_id'] = user_id
    values['schedule'] = json_utils.\
        json_encode(valid_doc.get('schedule', None))
    values['job'] = json_utils.json_encode(valid_doc.get('jobs', None))
    values['session_tag'] = valid_doc.get('session_tag', None)
    values['description'] = valid_doc.get('description', None)
    values['status'] = valid_doc.get('status')
    values['time_ended'] = valid_doc.get('time_ended', None)
    values['time_started'] = valid_doc.get('time_started', None)
    values['time_end'] = valid_doc.get('time_end', None)
    values['time_start'] = valid_doc.get('time_start', None)
    values['result'] = valid_doc.get('result', None)
    values['hold_off'] = valid_doc.get('hold_off', None)

    for key in values:
        if values[key] is not None:
            valuesnew[key] = values[key]

    replace_tuple(tablename=models.Session, user_id=user_id,
                  tuple_id=session_id,
                  tuple_values=valuesnew,
                  project_id=project_id)
    LOG.info('session replaced, session_id: {0}'.format(session_id))
    return session_id


def search_session(project_id=None, offset=0,
                   limit=100, search=None):
    sessions = []
    jobt = {}

    result, search_key = search_tuple(tablename=models.Session,
                                      project_id=project_id, offset=offset,
                                      limit=limit, search=search)
    for sessiont in result:
        sessionmap = {}
        sessionmap['project_id'] = project_id
        sessionmap['user_id'] = sessiont.get('user_id')
        sessionmap['session_id'] = sessiont.get('id')
        sessionmap['description'] = sessiont.get('description')
        sessionmap['session_tag'] = sessiont.get('session_tag')
        sessionmap['result'] = sessiont.get('result')
        sessionmap['hold_off'] = sessiont.get('hold_off')
        sessionmap['status'] = sessiont.get('status')
        sessionmap['time_ended'] = sessiont.get('time_ended')
        sessionmap['time_end'] = sessiont.get('time_end')
        sessionmap['time_started'] = sessiont.get('time_started')
        sessionmap['time_start'] = sessiont.get('time_start')
        sessionmap['schedule'] = json_utils.\
            json_decode(sessiont.get('schedule'))
        jobt = sessiont.get('job')
        if jobt is not None:
            sessionmap['jobs'] = json_utils.json_decode(sessiont.get('job'))
        sessions.append(sessionmap)
    # If search opt is wrong, filter will not work,
    # return all tuples.
    sessions = filter_tuple_by_search_opt(sessions, offset=offset,
                                          limit=limit, search=search_key)

    return sessions
