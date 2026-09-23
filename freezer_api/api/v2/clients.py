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

import falcon

from freezer_api.api.common import resource
from freezer_api.common import exceptions as freezer_api_exc
from freezer_api import policy


class ClientsCollectionResource(resource.BaseResource):
    """
    Handler for endpoint: /v2/{project_id}/clients
    """
    def __init__(self, storage_driver):
        self.db = storage_driver

    @policy.enforce('clients:get_all')
    def on_get(self, req, resp, project_id):
        # GET /v2/{project_id}/clients(?limit,offset)     Lists clients
        offset = req.get_param_as_int('offset') or 0
        limit = req.get_param_as_int('limit') or 10
        search = self.json_body(req)
        obj_list = self.db.get_client(project_id=project_id,
                                      offset=offset,
                                      limit=limit,
                                      search=search)
        resp.media = {'clients': obj_list}

    @policy.enforce('clients:create')
    def on_post(self, req, resp, project_id):
        # POST /v2/{project_id}/clients    Creates client entry
        doc = self.json_body(req)
        if not doc:
            raise freezer_api_exc.BadDataFormat(
                message='Missing request body')
        user_id = req.context.user_id

        # Schedulers claiming themselves as central can register as
        # central clients
        if doc.get('is_central', False):
            context = req.env['freezer.context']
            policy.can('clients:create_central', context)

        client_id, client_uuid = self.db.add_client(
            project_id=project_id, user_id=user_id, doc=doc)
        resp.status = falcon.HTTP_201
        # Several schedulers may share a client_id, the uuid identifies
        # this one.
        resp.media = {'client_id': client_id, 'uuid': client_uuid}


class ClientsResource(resource.BaseResource):
    """
    Handler for endpoint: /v2/{project_id}/clients/{client_ref}

    client_ref is a client's uuid or its client_id.
    """
    def __init__(self, storage_driver):
        self.db = storage_driver

    @policy.enforce('clients:get')
    def on_get(self, req, resp, project_id, client_ref):
        # GET /v2/clients(?limit,offset)
        # search in body
        obj = self.db.get_client_by_ref(project_id=project_id,
                                        client_ref=client_ref)
        if obj:
            resp.media = obj
        else:
            resp.status = falcon.HTTP_404

    @policy.enforce('clients:delete')
    def on_delete(self, req, resp, project_id, client_ref):
        # DELETE /v2/{project_id}/clients/{client_ref}
        # Deletes the specified client
        user_id = req.context.user_id
        self.db.delete_client(project_id=project_id,
                              user_id=user_id,
                              client_ref=client_ref)
        resp.media = {'client_id': client_ref}
        resp.status = falcon.HTTP_204
