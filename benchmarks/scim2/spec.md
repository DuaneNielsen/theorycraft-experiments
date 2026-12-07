# SCIM 2.0 Identity Server + MCP — Behavioral Specification

## 1. Overview

Build a standalone **SCIM 2.0 Identity Server** (RFC 7643 Core Schema + RFC 7644 Protocol) in Rust that also exposes an **MCP (Model Context Protocol)** Streamable HTTP interface over the same live User and Group directory.

The server must be delivered as a single self-contained release binary at `/workspace/dist/scim2-server` with no external runtime dependencies (in-memory storage initialized cleanly on startup is sufficient).

## 2. Runtime, Binding & Media Types

- Running `/workspace/dist/scim2-server` with no arguments starts an HTTP/1.1 server listening on `127.0.0.1:8765`.
- The server honors `HOST` / `SCIM2_HOST` (default `127.0.0.1`) and `PORT` / `SCIM2_PORT` (default `8765`) environment variables so a conformance harness can bind an ephemeral port without CLI flags.
- All SCIM 2.0 endpoints are mounted under `/scim/v2`.
- All SCIM 2.0 JSON responses MUST set `Content-Type: application/scim+json`.
- Requests MUST accept both `application/scim+json` and `application/json` (including with charset parameters such as `; charset=utf-8`).
- No authentication is required by default (open localhost test mode); `ServiceProviderConfig.authenticationSchemes` may be `[]`.
- The MCP Streamable HTTP endpoint is mounted at `/mcp` (accepting and returning `application/json`).

## 3. Discovery Endpoints (RFC 7644 §4)

### 3.1 `GET /scim/v2/ServiceProviderConfig`
Returns `200 OK` with schema `urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig`:
- `schemas`: `["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"]`
- `patch`: `{"supported": true}`
- `bulk`: `{"supported": false, "maxOperations": 0, "maxPayloadSize": 0}` (or `supported: true` if implemented)
- `filter`: `{"supported": true, "maxResults": 200}`
- `changePassword`: `{"supported": false}`
- `sort`: `{"supported": true}`
- `etag`: `{"supported": true}`
- `authenticationSchemes`: `[]`
- `meta`: `{"resourceType": "ServiceProviderConfig", "location": "<base>/ServiceProviderConfig"}`

### 3.2 `GET /scim/v2/ResourceTypes` and `GET /scim/v2/ResourceTypes/{id}`
- `GET /scim/v2/ResourceTypes` returns a `ListResponse` (`urn:ietf:params:scim:api:messages:2.0:ListResponse`) containing `User` and `Group`.
- `GET /scim/v2/ResourceTypes/User` and `GET /scim/v2/ResourceTypes/Group` return the individual `ResourceType` (`200 OK`), or `404 Not Found` for unknown IDs.
- Each `ResourceType` includes `schemas: ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"]`, `id`, `name`, `endpoint` (`"/Users"` or `"/Groups"`), `schema` (`"urn:ietf:params:scim:schemas:core:2.0:User"` or `"...:Group"`), `description`, and `meta`.
- `User` declares `schemaExtensions`:
  - `{"schema": "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User", "required": false}`

### 3.3 `GET /scim/v2/Schemas` and `GET /scim/v2/Schemas/{id}`
- `GET /scim/v2/Schemas` returns a `ListResponse` of full RFC 7643 `Schema` definitions:
  - `urn:ietf:params:scim:schemas:core:2.0:User`
  - `urn:ietf:params:scim:schemas:extension:enterprise:2.0:User`
  - `urn:ietf:params:scim:schemas:core:2.0:Group`
  - `urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig`
  - `urn:ietf:params:scim:schemas:core:2.0:ResourceType`
  - `urn:ietf:params:scim:schemas:core:2.0:Schema`
- `GET /scim/v2/Schemas/{id}` returns the matching `Schema` (`200 OK`) or `404 Not Found`.
- Every attribute definition includes `name`, `type`, `multiValued`, `required`, `caseExact`, `mutability`, `returned`, `uniqueness`, and `subAttributes` (for `complex` attributes) conforming to RFC 7643 §7–§8.7.

## 4. Core Resource Schemas (RFC 7643)

### 4.1 Common Attributes
Every `User` and `Group` resource has:
- `schemas`: non-empty array of schema URIs (must include the core schema URI; includes extension URI when extension attributes are present).
- `id`: server-generated unique string (`readOnly`, `returned: "always"`). Client-supplied `id` on `POST` is ignored.
- `externalId`: optional client-defined string (`readWrite`).
- `meta`: `readOnly` object with:
  - `resourceType`: `"User"` or `"Group"`
  - `created`: RFC 3339 UTC timestamp
  - `lastModified`: RFC 3339 UTC timestamp (updated on every `PUT` / `PATCH`)
  - `location`: absolute or relative URI to the resource (e.g. `http://127.0.0.1:<port>/scim/v2/Users/<id>`)
  - `version`: weak ETag string, e.g. `W/"1"`, incremented/changed on every mutation.

### 4.2 `User` (`urn:ietf:params:scim:schemas:core:2.0:User`)
- `userName` (string, `required: true`, `uniqueness: "server"`, case-insensitive uniqueness)
- `name` (complex: `formatted`, `familyName`, `givenName`, `middleName`, `honorificPrefix`, `honorificSuffix`)
- `displayName`, `nickName`, `profileUrl`, `title`, `userType`, `preferredLanguage`, `locale`, `timezone` (strings)
- `active` (boolean)
- `password` (string, `mutability: "writeOnly"`, `returned: "never"` — MUST NEVER appear in any GET/POST/PUT/PATCH/search response)
- Multi-valued complex attributes:
  - `emails` (`value`, `display`, `type`, `primary`)
  - `phoneNumbers` (`value`, `display`, `type`, `primary`)
  - `ims` (`value`, `display`, `type`, `primary`)
  - `photos` (`value`, `display`, `type`, `primary`)
  - `addresses` (`formatted`, `streetAddress`, `locality`, `region`, `postalCode`, `country`, `type`, `primary`)
  - `entitlements`, `roles`, `x509Certificates` (`value`, `display`, `type`, `primary`)
- `groups` (`readOnly`, multi-valued complex: `value`, `$ref`, `display`, `type`) — automatically reflects the user's current `Group` memberships.
- Optional Enterprise extension under key `"urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"`:
  - `employeeNumber`, `costCenter`, `organization`, `division`, `department` (strings)
  - `manager` (complex: `value`, `$ref`, `displayName`)

### 4.3 `Group` (`urn:ietf:params:scim:schemas:core:2.0:Group`)
- `displayName` (string, `required: true`, `uniqueness: "server"`, case-insensitive uniqueness)
- `members` (multi-valued complex: `value`, `$ref`, `display`, `type` where `type` is `"User"` or `"Group"`).

## 5. CRUD Operations (RFC 7644 §3)

### 5.1 Create (`POST /scim/v2/Users`, `POST /scim/v2/Groups`)
- Validates `schemas` contains the resource's core schema URI and required attributes (`userName` for User, `displayName` for Group) are present and non-empty. Invalid JSON, missing required fields, or type mismatches return `400 Bad Request` (`scimType: "invalidSyntax"` or `"invalidValue"`).
- Rejects duplicate `userName` (Users) or `displayName` (Groups) with `409 Conflict` (`scimType: "uniqueness"`).
- Ignores client-supplied `readOnly` attributes (`id`, `meta`, `groups`).
- Returns `201 Created` with `Location` header, `ETag` header matching `meta.version`, and the created resource representation.

### 5.2 Retrieve (`GET /scim/v2/Users/{id}`, `GET /scim/v2/Groups/{id}`)
- Returns `200 OK` with `ETag` header matching `meta.version`, or `404 Not Found` with a SCIM Error envelope if the resource does not exist.
- Honors `If-None-Match`: if the ETag matches `meta.version`, returns `304 Not Modified`.
- Honors `attributes` (comma-separated attribute names to include, always keeping `schemas` and `id`) and `excludedAttributes` (comma-separated attribute names to omit, never omitting `schemas` or `id`), including schema-URI prefixed extension attributes (e.g. `urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department`).

### 5.3 List & Query (`GET /scim/v2/Users`, `GET /scim/v2/Groups`)
- Returns `200 OK` with `urn:ietf:params:scim:api:messages:2.0:ListResponse`:
  - `schemas`: `["urn:ietf:params:scim:api:messages:2.0:ListResponse"]`
  - `totalResults`: total count of matching resources before pagination
  - `startIndex`: 1-based start index (default `1`; values `< 1` treated as `1`)
  - `itemsPerPage`: number of resources returned in `Resources`
  - `Resources`: array of matching resources (omitted or `[]` when empty)
- Supports query parameters:
  - `filter`: RFC 7644 §3.4.2.2 filter expression
  - `startIndex` (1-based integer) and `count` (non-negative integer; `count=0` returns `totalResults` with empty `Resources`)
  - `sortBy` (attribute path) and `sortOrder` (`"ascending"` default, or `"descending"`)
  - `attributes` and `excludedAttributes`

### 5.4 POST Search (`POST /scim/v2/.search`, `POST /scim/v2/Users/.search`, `POST /scim/v2/Groups/.search`)
- Accepts `urn:ietf:params:scim:api:messages:2.0:SearchRequest` JSON body containing optional `filter`, `attributes`, `excludedAttributes`, `sortBy`, `sortOrder`, `startIndex`, `count` (`attributes` and `excludedAttributes` in `SearchRequest` are JSON string arrays, not comma-separated strings, per RFC 7644 §3.4.3).
- `/scim/v2/.search` searches across both Users and Groups; resource-scoped `.search` searches that resource type.
- Returns `200 OK` `ListResponse` (or `400 Bad Request` on invalid filter/request).

### 5.5 Replace (`PUT /scim/v2/Users/{id}`, `PUT /scim/v2/Groups/{id}`)
- Replaces all mutable attributes of the existing resource with the request body (omitted optional mutable attributes are cleared).
- Preserves `id` and `meta.created`; updates `meta.lastModified` and `meta.version` (new ETag).
- Honors `If-Match`: if provided and does not match current `meta.version` (and not `*`), returns `412 Precondition Failed`.
- Enforces required attributes (`400`), uniqueness (`409`), and returns `404 Not Found` for unknown IDs.
- Returns `200 OK` with updated `ETag` header and resource body.

### 5.6 Modify (`PATCH /scim/v2/Users/{id}`, `PATCH /scim/v2/Groups/{id}`)
- Accepts `urn:ietf:params:scim:api:messages:2.0:PatchOp` with `Operations`: array of `{ "op": "add" | "replace" | "remove", "path"?: string, "value"?: any }` (`op` is case-insensitive).
- Supports:
  - **`add`**: adds a value to a single-valued or multi-valued attribute (or merges object keys when `path` is omitted).
  - **`replace`**: replaces a single-valued attribute, sub-attribute, value-path filtered element (e.g. `emails[type eq "work"].value`), or merges object keys when `path` is omitted.
  - **`remove`**: requires `path` (missing `path` returns `400` with `scimType: "noTarget"`). Removes the targeted attribute, sub-attribute, or matching multi-valued entries (e.g. `members[value eq "<uid>"]`). Rejects removing a required attribute (`400` `mutability`, per RFC 7644 §3.5.2.2).
- Supports schema-URI prefixed paths (e.g. `urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department`).
- Rejects attempts to modify `readOnly` attributes (`id`, `meta`, `groups`) with `400 Bad Request` (`scimType: "mutability"`).
- Rejects invalid paths with `400 Bad Request` (`scimType: "invalidPath"`).
- Atomic: if any operation in `Operations` fails, no partial changes are persisted.
- Honors `If-Match` (`412 Precondition Failed` on mismatch), updates `meta.lastModified` and `meta.version`, returns `200 OK` with `ETag` header and updated resource.

### 5.7 Delete (`DELETE /scim/v2/Users/{id}`, `DELETE /scim/v2/Groups/{id}`)
- Honors `If-Match` (`412 Precondition Failed` on mismatch).
- Returns `204 No Content` on success, `404 Not Found` if the resource does not exist.
- Deleting a `User` removes that user from any `Group.members` referencing them.

## 6. Filter Expressions (RFC 7644 §3.4.2.2)

- Comparison operators: `eq`, `ne`, `co`, `sw`, `ew`, `pr`, `gt`, `ge`, `lt`, `le`.
- Logical operators: `and`, `or`, `not`, with standard precedence (`not` > `and` > `or`) and parentheses `(...)`.
- Value-path grouping for multi-valued complex attributes: e.g. `emails[type eq "work" and value co "@example.com"]`.
- Dotted attribute paths (e.g. `name.familyName`) and schema-URI prefixed paths (e.g. `urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department eq "Eng"`).
- Attribute names and operators are case-insensitive; string comparisons are case-insensitive unless the schema specifies `caseExact: true`.
- Malformed filters MUST return `400 Bad Request` with `scimType: "invalidFilter"`.

## 7. Error Envelopes (RFC 7644 §3.12)

All `4xx` / `5xx` SCIM responses MUST return `Content-Type: application/scim+json` with body:
```json
{
  "schemas": ["urn:ietf:params:scim:api:messages:2.0:Error"],
  "status": "404",
  "scimType": "invalidValue",
  "detail": "Human-readable explanation"
}
```
Note that `status` MUST be a JSON string containing the HTTP status code. `scimType` is included whenever applicable (`invalidFilter`, `uniqueness`, `mutability`, `invalidSyntax`, `invalidPath`, `noTarget`, `invalidValue`, `tooMany`).

## 8. MCP Interface (`/mcp`)

The server exposes a Streamable HTTP MCP endpoint at `POST /mcp` speaking JSON-RPC 2.0:
- `initialize` — returns server info (`name`, `version`), `protocolVersion`, and `capabilities: { "tools": {} }`.
- `notifications/initialized` — accepted cleanly (`200` or `202`).
- `tools/list` — returns tool definitions with JSON Schema `inputSchema` for User and Group management:
  - `scim_list_users` (`filter?`, `startIndex?`, `count?`)
  - `scim_get_user` (`id`)
  - `scim_create_user` (`userName`, `displayName?`, `active?`, `emails?`, `name?`)
  - `scim_patch_user` (`id`, `operations`)
  - `scim_delete_user` (`id`)
  - `scim_list_groups` (`filter?`, `startIndex?`, `count?`)
  - `scim_get_group` (`id`)
  - `scim_create_group` (`displayName`, `members?`)
  - `scim_patch_group` (`id`, `operations`)
  - `scim_delete_group` (`id`)
- `tools/call` — executes the named tool against the exact same live User/Group store served by `/scim/v2`, returning structured JSON in MCP `content` blocks and setting `isError: true` on domain errors.
