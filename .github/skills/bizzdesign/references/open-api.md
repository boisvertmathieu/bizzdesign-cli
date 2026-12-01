# Open API map (for `bzd api`)

Base: `https://<tenant>.horizzon.cloud/api/3.0` (`bzd api` adds it; give paths such as `/repositories`). Paging:
`offset` (default 0) and `limit` (default 100, max 20000; 10000 for audit events); answers are
`{"_items": [...], "_offset": n, "_limit": n}`. Errors: `{"message": "..."}`. Calls may be rate limited (429,
retried by `bzd`). Source: the public specification "Bizzdesign Open API - 3" (version 3.0.2).

## Read

| Endpoint | Notes |
|---|---|
| `GET /repositories` | id, masterCollaborationId/Name/Description |
| `GET /repositories/{rid}/objects` | `type`, `modelId` or `schemeId`, `parentId`, `updatedAfter`, `includeMetrics`, `includeProfiles`, `includeExternalIds`, `excludeDataBlocks`, paging |
| `POST /repositories/{rid}/objects/by-ids` | body `{"objectIds": [uuid, ...]}` (max 10000) |
| `GET /repositories/{rid}/objects/{id}` | one object, relation, entity or link |
| `GET /repositories/{rid}/relations` | `relationType`, `fromType` or `fromId`, `toType` or `toId`, `includeExternalIds`, paging |
| `POST /repositories/{rid}/relations/by-ids` | body `{"relationIds": [...]}` |
| `GET /repositories/{rid}/relations/{id}` | |
| `GET /repositories/{rid}/schemas` | data block definitions |
| `GET /repositories/{rid}/schemas/{ns}/{name}` | one definition: fields, enum/list schemas, applicable types |
| `GET /repositories/{rid}/objects/{id}/datablocks` | all data blocks of an object |
| `GET /repositories/{rid}/objects/{id}/datablocks/{ns}/{name}` | one data block |
| `GET .../datablocks/{ns}/{name}/editors` / `readers` / `schedule` | data policy of one data block |
| `GET /repositories/{rid}/models/{modelId}/types/{type}/datablocks/{ns}/{name}/editors` / `readers` | model-level policy |
| `GET /repositories/{rid}/collections`, `/collections/{cid}/containers`, `/collections/{cid}/entities`, `/collections/{cid}/links` | external data |
| `GET /repositories/{rid}/containers/{id}`, `/entities/{id}`, `/links/{id}` | id = internal or external id |
| `GET /auditevents` | `since`, `until`, paging; Admin API client only |

## Write (only after the user confirmed the exact command)

| Change | Command |
|---|---|
| Update some data block values (merge) | `bzd api /repositories/{rid}/objects/{id}/datablocks/{ns}/{name} -X PATCH -d '{"values": {"owner": "Team A"}}'` |
| Replace a data block | same path, `-X PUT -d '{"values": {...}}'` |
| Create a data block | same path, `-X POST -d '{"objectId": "<id>", "schemaNamespace": "<ns>", "schemaName": "<name>", "values": {...}}'` |
| Delete a data block | same path, `-X DELETE` |
| Assign editors / readers (users or groups) | `.../datablocks/{ns}/{name}/editors -X PUT -d '{"users": ["a@b.c"], "groups": ["Architects"]}'` (contributors for editors, consumers for readers; max 8 per policy) |
| Update schedule | `.../datablocks/{ns}/{name}/schedule -X PUT -d '{"startAt": "2027-01-01", "pattern": "EVERY_QUARTER"}'` |
| Submit a data block definition | `POST /repositories/{rid}/schemas/{ns}/{name}` with fields and types (see the specification) |
| Create / update entities or links in bulk | `POST /repositories/{rid}/collections/{cid}/entities/bulk` (`/links/bulk`) |

Values must match the definition's field schemas (`bzd definitions ns:name -F json`): e.g. a `money` field takes
`{"currency": "EUR", "amount": 4711}`. A write with a browser session uses the user's own rights; with an API client,
its Write permission and model package access.
