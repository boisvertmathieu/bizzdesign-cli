---
name: bizzdesign
description: Query Bizzdesign Horizzon (enterprise architecture repository built with Enterprise Studio) from the terminal with the bzd CLI and the Bizzdesign Open API. Use whenever the user asks about architecture content stored in Bizzdesign or Horizzon - an application, application component, business actor, process, capability, node or any ArchiMate / BPMN / UML element; what an element is connected to (flows, serving, realization, access, triggering relations), impact or dependency analysis, which applications use or feed another one, counting elements by type, element attributes and profiles, data blocks and their definitions, model packages and repositories, external data collections, or the Horizzon audit log. Triggers on French requests too (architecture d'entreprise, application, composant applicatif, acteur, processus, capacité, relation, flux, dépendances, analyse d'impact, paquet de modèles, référentiel, bloc de données, attributs, Bizzdesign, Horizzon, Enterprise Studio, ArchiMate).
license: MIT
compatibility: Needs bash and uv or python3 >= 3.10 (the CLI is bundled in scripts/ and prepares itself), network access to the Horizzon tenant, and a session opened by the user with `bzd login` (browser SSO) or a named API client. Meant for local agent sessions (GitHub Copilot CLI, VS Code agent mode, Claude Code) on Linux, macOS or WSL; cloud agents have no SSO session.
allowed-tools: shell(bzd:*) Bash(bzd:*)
---

# Bizzdesign Horizzon with `bzd`

`bzd` reads the architecture stored in a Bizzdesign Horizzon tenant through the **Bizzdesign Open API** (`https://<tenant>.horizzon.cloud/api/3.0`), with the user's own rights (browser SSO) or those of a named API client. All commands below only read, except `bzd api -X POST|PUT|PATCH|DELETE`.

Vocabulary: a **repository** holds one **model package** (what Enterprise Studio users open). Everything in it is an **object**: models, schemes (layers / folders), elements (e.g. an application component), relations, views. Relations are objects too. **Profiles** are attributes set in Enterprise Studio (read-only in Horizzon). **Data blocks** are editable attribute sets attached to objects, each conforming to a **data block definition** named `namespace:name`. **Collections / containers / entities / links** are the same notions for data imported from outside Enterprise Studio.

## 1. Run the CLI and check the session

Use `bzd` if `command -v bzd` finds it. Otherwise the CLI is **bundled in this skill**: run `bash <this skill's folder>/scripts/bzd.sh` (absolute path of the folder holding this `SKILL.md`; always call it through `bash`). Both share the same configuration and session. In this document, `bzd` means either.

- First run of the bundled script prepares a Python environment (uv if present, else a venv). Exit code 127 with "uv or python3 >= 3.10 is needed": suggest `curl -LsSf https://astral.sh/uv/install.sh | sh` to the user.
- Windows terminal (PowerShell or cmd, e.g. VS Code opened outside WSL) and the CLI lives in WSL: run every command as `wsl -e bash -lc '<command>'`, pipes inside the quotes.

Then, once per task:

```bash
bzd status                 # offline: instance, repository, auth type, token expiry
bzd whoami -F json         # one request: identity + number of visible repositories
```

- `"instance": null`: ask the user for their Horizzon address (`<tenant>.horizzon.cloud` or tenant name), then `bzd configure --instance <value>`.
- `not signed in`, `Session expired`, `Not authorised (401)`: **stop** and ask the user to run `bzd login` **in their own terminal**. The sign-in goes through their identity provider (SSO, MFA) in a browser window: an agent cannot do it. Do not try `login -m token` or `login -m client` yourself.
- Never ask for, read, print or store a token or an API client secret, and never read `~/.local/state/bzdcli/credentials/`. A user who prefers an API client runs `BZD_CLIENT_SECRET=... bzd login -m client --client-id <id>` themselves (see the repository README).
- 401 right after a successful `bzd login` with a browser session: the tenant may not accept user sign-in tokens on the Open API. Tell the user; the fix is a named API client created by a Horizzon administrator.

## 2. Pick the repository

```bash
bzd repos -F json          # [{id, name, description, collaborationId}]
```

Commands use the profile's default repository, or the only one visible. If several exist and none is set, commands exit 1 with `Several repositories are available` and the list: choose from the user's wording (model package name) or ask, then pass `-r <id>` (or `-r "<model package name>"`) on each command. Suggest `bzd configure --repository <id>` if the user always works in the same one.

## 3. Rules for efficient queries

1. **Always `-F json`** when you read the result yourself. Tables are for humans (folded columns, notes on stderr).
2. **Learn the exact type names first** with `bzd types -F json` (counts per type, relations included) or `bzd types --prefix ArchiMate:Application -F json`. Type names are fully qualified and case-sensitive: `ArchiMate:ApplicationComponent`, `ArchiMate:FlowRelation`, `BPMN:BPMN_Task`, `UML:UML_Class`. Never guess a type in a filter: a wrong name silently returns nothing. See [references/types.md](./references/types.md).
3. **The Open API has no text search.** `bzd search` lists objects and matches names locally (every language of the name, case and accents ignored, exact > prefix > substring > all words). On a large repository always add `-t <type>`: it filters on the server and is much faster.
4. **Identify once, then reuse the UUID** (`id` field) in every later command: it never matches more than one object. A name passed to `get`, `related` or `datablocks` must match exactly one object; otherwise `bzd` exits 1 with `ambiguous` and prints candidates (id, type, name) on stderr: pick one if the context makes it obvious (add `-t <type>`), or ask.
5. **Keep results small**: `-f id,name,type` to choose columns, `-n N` for samples, `-c` when only a number is needed (`objects -c`, `relations -c`). Lists stop at `-n` (default 100 for `objects`, 20 for `search`); add `-n 0` / `--all` when completeness matters and say when a result was truncated.
6. **Relations**: `bzd related <object>` gives every relation of one object with the other end's name and type, in both directions, in two requests. Use `relations` with `--type/--from-type/--to-type` for repository-wide questions. Do not rebuild a graph object by object when one `relations` call answers it.
7. Run independent commands in parallel (e.g. `get` and `related` on the same id).
8. `jq` may not be installed (`command -v jq`). Fallback: `python3 -c 'import json,sys; d=json.load(sys.stdin); ...'`.
9. Exit codes: 0 success, 1 error (auth, not found, ambiguous, HTTP error with the message), 2 usage error. `HTTP 403`: the identity has no access to that repository or operation (audit events need an API client with the Admin permission): report it, do not work around it. `429` is retried automatically.

## 4. Commands

| Need | Command |
|---|---|
| Repositories (model packages) | `bzd repos -F json` |
| Find objects by name | `bzd search "<text>" [-t <type>] [--exact] [-n 0] -F json` |
| One object: names, type, parent, profiles, metrics, data blocks | `bzd get <uuid\|exact name> [-t <type>] -F json` |
| Everything connected to an object | `bzd related <uuid\|name> [-d in\|out] [-R <relation type>] [--other-type <type>] -F json` |
| List objects with server-side filters | `bzd objects [-t <type>] [--model <uuid>] [--scheme <uuid>] [--parent <uuid>] [--updated-after <ISO>] [--profiles] [--with-blocks] [-n N\|--all] -F json` |
| Count objects | `bzd objects -t <type> -c` |
| Relations repository-wide | `bzd relations [-t <relation type>] [--from-type T] [--to-type T] [--from <uuid>] [--to <uuid>] [-n N] [-c] -F json` |
| Types present, with counts | `bzd types [--prefix <text>] [--model <uuid>] -F json` |
| Data blocks of an object | `bzd datablocks <uuid\|name> [-b namespace:name] -F json` |
| Data block definitions (fields, applicable types) | `bzd definitions [namespace:name] -F json` |
| External data collections / their containers | `bzd collections [<collection id>] -F json` |
| Audit log (Admin API client only) | `bzd audit [--since ISO] [--until ISO] [--name "<event>"] [-n N] -F json` |
| Any other Open API endpoint | `bzd api <path> [-p key=value ...]` (path relative to `/api/3.0`) |

Global flags: `-r/--repo <id|name>` on repository commands, `-P <profile>` before the command for another tenant or identity, `--debug` before the command to print each HTTP request, status and duration on stderr.

JSON shapes: `search` → `{repository, query, scanned, truncated, total_matches, rows:[{id, name, type, parentId, updatedAt}]}`; `objects` → rows of the same shape (`dataBlocks: ["ns:name"]` when present); `get` → the raw API object (`objectName` per language, `documents` = data blocks with `values`, `profiles`, `metrics`); `related` → `{repository, objectId, relations:[{direction, relationType, relationName, otherId, otherName, otherType, relationId}]}`; `relations` → rows `{relationId, relationType, fromId, fromName, fromType, toId, toName, toType}`.

## 5. Writing (only on explicit request)

Reads are free. Changes go through `bzd api` and modify the shared architecture for everyone (data block values, data block definitions, external collections, editors and readers, update schedules). Only do it when the user explicitly asks; show the exact command and the JSON body, and wait for confirmation before running it. Prefer `PATCH` (merge) over `PUT` (replace) for data blocks. Never delete without a second confirmation. Payloads and endpoints: [references/open-api.md](./references/open-api.md).

## 6. Answering

- Name objects by their **name and type** (e.g. "Customer Portal (application component)"); give UUIDs only when the user will reuse them.
- Say which repository (model package) the answer comes from.
- State the limits: truncated lists (`-n`), `search` scanned with a type filter only, objects without the expected data block, access errors.
- Audit events and data block values may contain personal data (e-mail addresses, owners): quote only what the question needs.

More examples (impact analysis, dependencies between applications, portfolio counts, attribute coverage, recent changes): [references/recipes.md](./references/recipes.md).
