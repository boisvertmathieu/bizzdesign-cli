# Recipes

`bzd` stands for the command found on PATH or `bash <skill folder>/scripts/bzd.sh`. Add `-r <repository>` when
several repositories exist and no default is configured.

## Find an element and describe it

```bash
bzd search "customer portal" -t ArchiMate:ApplicationComponent -F json      # -> id
bzd get <id> -F json                                                         # names, profiles, data blocks
bzd related <id> -F json                                                     # neighbours (run in parallel with get)
```

`get` returns profiles (Enterprise Studio attributes such as lifecycle or owner, depending on the metamodel) and data
blocks (`documents[].values`). Use `bzd definitions <ns:name> -F json` to explain a data block's fields.

## Impact analysis: what depends on X?

1. `bzd related <X> -d in -F json`: what points **to** X (flows into X, things X serves are `out` for serving).
2. `bzd related <X> -d out -F json`: what X points to.
3. For a second level, repeat on each `otherId` of interest (run them in parallel), and stop at the depth the user
   asked for. Report the path: `A -FlowRelation-> X -ServingRelation-> Customer`.

Direction matters per relation type: for serving and flow, `from` is the provider/sender and `to` the
consumer/receiver; for realization, `from` realizes `to`; for access, `from` (behaviour) accesses `to` (data).

## Dependencies between applications

```bash
bzd relations --from-type ArchiMate:ApplicationComponent --to-type ArchiMate:ApplicationComponent -n 0 -F json
bzd relations -t ArchiMate:FlowRelation --from <app id> -F json          # what one application sends
```

Group the rows by `relationType` and by pair to summarize; mention the count.

## Portfolio counts

```bash
bzd types --prefix ArchiMate: -F json                # inventory by type
bzd objects -t ArchiMate:ApplicationComponent -c     # one number
bzd objects -t ArchiMate:ApplicationComponent --all -f id,name -F tsv   # full list, compact
```

## Attribute coverage: which applications lack a data block?

```bash
bzd definitions -F json                              # find the definition and its applicable types
bzd objects -t ArchiMate:ApplicationComponent --all -F json
```

Rows of `objects` carry `dataBlocks: ["ns:name", ...]` when the object has some (the listing includes data blocks only
with `--with-blocks`; add it here). Report the objects whose list lacks the definition, and the ratio.

```bash
bzd objects -t ArchiMate:ApplicationComponent --all --with-blocks -F json
```

For profile attributes (set in Enterprise Studio), use `--profiles` and read `profiles` in each row.

## What changed recently?

```bash
bzd objects --updated-after 2026-11-01T00:00:00Z --all -F json      # object or one of its data blocks changed
```

## Elements of one model or view folder

```bash
bzd objects -t ArchiMate:ArchimateModel -F json      # (check the model type name with `bzd types`)
bzd objects --model <model id> -t ArchiMate:ApplicationComponent -F json
bzd objects --parent <scheme or folder id> -F json
```

## External data (collections)

```bash
bzd collections -F json                    # collections imported by integrations
bzd collections <collection id> -F json    # its containers
bzd api /repositories/<rid>/collections/<collection id>/entities -p limit=50
```

## Audit log (API client with Admin permission)

```bash
bzd audit --since 2026-11-01T00:00:00Z --name "Login Success" -F json
bzd audit --since 2026-11-01T00:00:00Z -n 0 -F json
```

Audit events contain e-mail addresses: summarize (counts per event, per day) unless the user needs the detail.
