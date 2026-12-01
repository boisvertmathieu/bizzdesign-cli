# Référence des commandes `bzd`

Toutes les commandes de lecture acceptent `-F table|json|csv|tsv` (tableau par
défaut ; **json** pour les scripts et les agents). Les options globales se placent
avant la commande : `bzd -P <profil> --debug <commande> ...`.

| Option globale | Effet |
|---|---|
| `-P, --profile <nom>` | Profil de configuration (un tenant et une identité par profil). Variable : `BZD_PROFILE`. |
| `--debug` | Chaque requête HTTP sur stderr : méthode, URL, statut, taille, durée. Variable : `BZD_DEBUG=1`. |

Options communes aux commandes qui lisent un référentiel :

| Option | Effet |
|---|---|
| `-r, --repo <id\|nom>` | Référentiel : identifiant ou nom du paquet de modèles (exact, sinon partiel et unique). Par défaut : `bzd configure --repository`, `BZD_REPOSITORY`, ou le seul référentiel visible. |
| `-t, --type <type>` | Type complet, sensible à la casse : `ArchiMate:ApplicationComponent`. Voir `bzd types`. |
| `-n, --limit <N>` | Nombre maximal de résultats ; `0` = tout. |
| `-f, --fields a,b` | Colonnes à garder (tableau, CSV, TSV ; aussi le JSON de `objects` et de `get`). |

Codes de sortie : `0` succès, `1` erreur (authentification, objet introuvable ou
ambigu, erreur HTTP avec son message), `2` erreur d'utilisation.

## Profils et session

```bash
bzd configure --instance acme                     # https://acme.horizzon.cloud
bzd configure --instance ea.example.com           # nom d'hôte propre (Horizzon sur site)
bzd configure --repository 171 --language fr      # référentiel par défaut, langue des noms
bzd configure --auth-method client --client-id mon-client
bzd configure --show                              # configuration effective (aucun secret)
bzd -P sandbox configure --instance acme-test --make-default
```

| Commande | Effet |
|---|---|
| `login [-m browser\|client\|token]` | Connexion. `browser` : SSO dans une fenêtre Chromium (`--timeout`, 300 s). `client` : client API nommé (`--client-id`, secret par `BZD_CLIENT_SECRET` ou saisie masquée). `token` : jeton collé (`--token` ou saisie masquée ; le préfixe `Bearer` est accepté). Vérifie ensuite l'Open API. |
| `logout [--forget-browser]` | Efface les identifiants du profil (et le profil de navigateur). |
| `status` | Hors ligne : instance, référentiel, type d'authentification, identité lue dans le JWT, expiration, renouvelable ou non. |
| `whoami` | Une requête : identité et nombre de référentiels visibles. |

## Référentiels et objets

### `repos`

```bash
bzd repos -F json
# [{"id": 171, "name": "ACME Production", "description": "...", "collaborationId": 185}]
```

### `search <texte>`

Recherche par nom. L'Open API n'a pas de recherche textuelle : `bzd` liste les
objets (sans blocs de données, par pages de 5 000) et compare les noms dans toutes
les langues, sans tenir compte de la casse ni des accents. Classement : nom exact,
début du nom, sous-chaîne, tous les mots présents.

```bash
bzd search "portail client"
bzd search crm -t ArchiMate:ApplicationComponent -n 5 -F json
bzd search "Customer Portal" --exact
```

| Option | Effet |
|---|---|
| `-t, --type` | Filtre côté serveur : beaucoup plus rapide sur un gros référentiel. |
| `--model <uuid>` | Objets d'un modèle ou d'une collection. |
| `--exact` | Nom exact seulement. |
| `-n` | Correspondances renvoyées (20 ; `0` = toutes). |
| `--max-scan N` | Arrête après N objets parcourus (`truncated: true` dans le JSON). |

JSON : `{"repository", "query", "type", "scanned", "truncated", "total_matches",
"rows": [{"id", "name", "type", "parentId", "updatedAt"}]}`.

### `get <uuid|nom>`

Un objet complet : noms par langue, type, parent, profils (attributs
Enterprise Studio), métriques, blocs de données (`documents[]`). Un nom doit
désigner un seul objet ; sinon `bzd` sort en erreur 1 avec la liste des candidats
(identifiant, type, nom). `-t` lève l'ambiguïté.

```bash
bzd get "Customer Portal" -F json
bzd get 11111111-1111-4111-8111-111111111111 -f id,objectName,profiles -F json
```

### `related <uuid|nom>`

Relations d'un objet, entrantes et sortantes, avec le nom et le type de l'autre
extrémité (deux requêtes : `fromId`, puis `toId`).

```bash
bzd related "Customer Portal"
bzd related <uuid> -d in -R ArchiMate:FlowRelation -F json
bzd related <uuid> --other-type ArchiMate:ApplicationComponent -F csv
```

JSON : `{"repository", "objectId", "relations": [{"direction": "in|out",
"relationType", "relationName", "otherId", "otherName", "otherType", "relationId"}]}`.

### `objects`

```bash
bzd objects -t ArchiMate:ApplicationComponent --all -f id,name -F tsv
bzd objects -t ArchiMate:ApplicationComponent -c                 # un nombre
bzd objects --parent <uuid> -F json                              # enfants directs
bzd objects --updated-after 2026-11-01T00:00:00Z --all -F json   # objet ou un de ses blocs modifié
bzd objects -t ArchiMate:ApplicationComponent --profiles --with-blocks -n 10 -F json
bzd objects -t ArchiMate:Node --raw                              # objets tels que l'API les renvoie
```

| Option | Paramètre de l'API |
|---|---|
| `-t, --type` | `type` |
| `--model <uuid>` | `modelId` (modèle ou collection) |
| `--scheme <uuid>` | `schemeId` (scheme ou conteneur) |
| `--parent <uuid>` | `parentId` |
| `--updated-after <ISO>` | `updatedAfter` |
| `--with-blocks` | sans `excludeDataBlocks` (par défaut, `bzd` exclut les blocs pour aller plus vite) |
| `--profiles`, `--metrics` | `includeProfiles`, `includeMetrics` |
| `-n`, `-a/--all`, `-c/--count` | pagination `offset` / `limit` suivie automatiquement |

Lignes JSON : `{"id", "name", "type", "parentId", "externalId"?, "dataBlocks"?:
["ns:nom"], "updatedAt", "profiles"?, "metrics"?}`.

### `relations`

```bash
bzd relations -t ArchiMate:FlowRelation -c
bzd relations --from-type ArchiMate:ApplicationComponent --to-type ArchiMate:ApplicationComponent -n 0 -F json
bzd relations --from <uuid> -F json
```

`--from-type` ne se combine pas avec `--from`, ni `--to-type` avec `--to`
(contrainte de l'API). Lignes : `{"relationId", "relationType", "relationName",
"fromId", "fromName", "fromType", "toId", "toName", "toType"}`.

### `types`

```bash
bzd types -F json                          # [{"type": "ArchiMate:ApplicationComponent", "count": 412}, ...]
bzd types --prefix ArchiMate:Application
bzd types --model <uuid>
```

## Blocs de données

```bash
bzd datablocks "Customer Portal" -F json                          # {"objectId", "dataBlocks": [...]}
bzd datablocks <uuid> -b default:applicationinfo
bzd definitions                                                   # définitions du référentiel
bzd definitions default:applicationinfo -F json                   # champs, schémas, types applicables
```

## Données externes et audit

```bash
bzd collections                     # collections importées par des intégrations
bzd collections <id> -F json        # leurs conteneurs
bzd audit --since 2026-11-01T00:00:00Z --name "Login Success" -n 0 -F json
```

`audit` exige un client API avec la permission *Admin* (sinon `HTTP 403`).
`--name` filtre après lecture : combinez-le avec `-n 0` pour tout parcourir.

## `api` : n'importe quel endpoint

Le chemin est relatif à `/api/<version>` (sauf s'il commence par `/api/`).

```bash
bzd api /repositories
bzd api /repositories/171/objects -p type=ArchiMate:Node -p limit=5
bzd api /repositories/171/objects/by-ids -X POST -d '{"objectIds": ["<uuid>"]}'
bzd api /repositories/171/objects/<uuid>/datablocks/default/applicationinfo -X PATCH -d '{"values": {"owner": "Équipe A"}}'
bzd api /repositories/171/schemas/default/applicationinfo -X POST -d @definition.json
```

`-X POST|PUT|PATCH|DELETE` **modifie** le référentiel partagé. Endpoints et corps
de requête : [`.github/skills/bizzdesign/references/open-api.md`](../.github/skills/bizzdesign/references/open-api.md)
et la spécification publique de Bizzdesign.

## Variables d'environnement

| Variable | Effet |
|---|---|
| `BZD_INSTANCE`, `BZD_REPOSITORY`, `BZD_PROFILE` | Remplacent la configuration du profil. |
| `BZD_CLIENT_ID` + `BZD_CLIENT_SECRET` | Client API nommé, sans rien stocker. |
| `BZD_TOKEN` | Jeton d'accès déjà obtenu, sans rien stocker. |
| `BZD_CA_BUNDLE` (ou `REQUESTS_CA_BUNDLE`, `SSL_CERT_FILE`) | Autorité de certification interne (proxy qui inspecte le TLS). |
| `BZD_BROWSER_CHANNEL`, `BZD_BROWSER_PATH`, `BZD_BROWSER_NO_SANDBOX` | Navigateur utilisé par `bzd login`. |
| `BZD_CONFIG_DIR`, `BZD_STATE_DIR` | Emplacements (défaut : `~/.config/bzdcli`, `~/.local/state/bzdcli`). |
| `BZD_NO_KEYRING=1` | Ne pas utiliser le trousseau système. |
| `BZD_DEBUG=1` | Comme `--debug`. |
