# bizzdesign-cli (`bzd`)

Interroger un référentiel d'architecture d'entreprise **Bizzdesign Horizzon** depuis
un terminal, y compris derrière une **authentification unique (SSO)** : SAML 2.0,
Entra ID, AD FS, MFA. Le CLI est pensé d'abord pour les **agents IA**, en
particulier **GitHub Copilot** (Copilot CLI, mode agent de VS Code) : sortie JSON
stable, recherche par nom, relations d'un élément en une commande, et un skill
d'agent prêt à l'emploi.

```text
$ bzd search "portail client" -t ArchiMate:ApplicationComponent
2 match(es) for 'portail client'
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ id                                   ┃ name                    ┃ type                           ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ 11111111-1111-4111-8111-111111111111 │ Customer Portal         │ ArchiMate:ApplicationComponent │
│ 9a0c6b1e-0d5e-4e57-b3a5-2f1b8a7f0c42 │ Customer Portal Mobile  │ ArchiMate:ApplicationComponent │
└──────────────────────────────────────┴─────────────────────────┴────────────────────────────────┘

$ bzd related "Customer Portal"
┏━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ direction ┃ relationType                  ┃ otherName      ┃ otherType                      ┃
┡━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ in        │ ArchiMate:RealizationRelation │ Réseau étendu  │ ArchiMate:Node                 │
│ out       │ ArchiMate:FlowRelation        │ CRM            │ ArchiMate:ApplicationComponent │
│ out       │ ArchiMate:ServingRelation     │ Customer       │ ArchiMate:BusinessActor        │
└───────────┴───────────────────────────────┴────────────────┴────────────────────────────────┘
```

`bzd` passe par l'**Open API Bizzdesign** (`https://<tenant>.horizzon.cloud/api/3.0`).
Sa conception repose sur une analyse de la spécification publique et de la
documentation de Bizzdesign avec REA : voir
[docs/reverse-engineering.md](docs/reverse-engineering.md).

## Installation

Avec [uv](https://docs.astral.sh/uv/), qui fournit aussi Python au besoin :

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # si uv n'est pas déjà installé
uv tool install "bizzdesign-cli[browser] @ git+https://github.com/boisvertmathieu/bizzdesign-cli.git"
uv tool update-shell                                 # ajoute ~/.local/bin au PATH, puis rouvrez le terminal
# Navigateur utilisé pour la connexion SSO (installe aussi les bibliothèques système) :
"$(uv tool dir)/bizzdesign-cli/bin/playwright" install --with-deps chromium
```

Mise à jour : `uv tool upgrade bizzdesign-cli`. Désinstallation : `uv tool uninstall bizzdesign-cli`.

Sans installation permanente :

```bash
uvx --from "bizzdesign-cli[browser] @ git+https://github.com/boisvertmathieu/bizzdesign-cli.git" bzd --help
```

Le CLI fonctionne sous Linux, macOS et **WSL** (la fenêtre de connexion s'affiche
par WSLg ; testez avec `sudo apt install x11-apps && xeyes`).

## Démarrage

```bash
bzd configure --instance acme       # => https://acme.horizzon.cloud (ou un nom d'hôte / une URL complète)
bzd login                           # fenêtre de navigateur -> votre page de connexion habituelle (SSO, MFA)
bzd whoami
bzd repos                           # un référentiel par paquet de modèles
bzd configure --repository 171      # référentiel par défaut, si vous en voyez plusieurs
```

## Utilisation avec GitHub Copilot

Le dépôt contient un skill au format ouvert [Agent Skills](https://agentskills.io),
[`.github/skills/bizzdesign/`](.github/skills/bizzdesign/SKILL.md), qui apprend à un
agent à interroger Horizzon avec `bzd` : vérifier la session, choisir le
référentiel, trouver les noms de types exacts, chercher un élément, lire ses
attributs (profils, blocs de données) et ses relations, faire une analyse
d'impact ou un inventaire, et restituer la réponse. Le skill est **en lecture
seule par défaut** : toute écriture (`bzd api -X PATCH ...`) exige la
confirmation de l'utilisateur.

```
.github/skills/bizzdesign/        emplacement lu par GitHub Copilot
├── SKILL.md                      instructions principales
├── references/
│   ├── recipes.md                analyse d'impact, dépendances, inventaires, couverture des attributs
│   ├── types.md                  noms de types (ArchiMate, BPMN, UML) et correspondance avec le langage courant
│   └── open-api.md               carte des endpoints et corps des requêtes d'écriture
└── scripts/
    ├── bzd.sh                    lanceur : prépare Python au premier appel
    ├── bzd.py                    point d'entrée
    └── bzdcli/                   copie du CLI (le skill est autonome)
.claude/skills/bizzdesign ->      lien symbolique pour Claude Code (même contenu)
```

### Installer le skill

**Le CLI est embarqué dans le skill** : un skill copié seul fonctionne, sans autre
installation. Au premier appel, `scripts/bzd.sh` prépare l'environnement Python
(avec `uv` s'il est présent, sinon un venv `python3` 3.10+ dans
`~/.local/state/bzdcli/skill-venv`). Un `bzd` installé avec `uv tool` partage la
même configuration et la même session.

Pour tous vos projets (skill personnel), avec [GitHub CLI](https://cli.github.com/) 2.90 ou plus récent :

```bash
gh skill install boisvertmathieu/bizzdesign-cli bizzdesign --allow-hidden-dirs --scope user
```

Sans `gh`, copiez le dossier `.github/skills/bizzdesign` dans `~/.copilot/skills/`
(skill personnel) ou dans le `.github/skills/` d'un projet. Mise à jour :
`gh skill update`.

Ensuite, une fois, dans votre terminal (le chemin dépend de l'emplacement choisi) :

```bash
bash ~/.copilot/skills/bizzdesign/scripts/bzd.sh setup      # Chromium + commande `bzd` dans ~/.local/bin
bzd configure --instance <tenant>
bzd login
```

Sur une Ubuntu/WSL neuve, ajoutez `--with-deps` à `setup` pour installer les
bibliothèques système du navigateur (sudo). `setup --no-browser` saute Chromium
(client API ou jeton collé seulement).

### Dans Copilot

- **Copilot CLI** : `/skills reload` recharge les skills, `/skills list` doit afficher
  `bizzdesign`. Posez vos questions en langage naturel (« de quelles applications
  dépend le Portail client ? », « combien de composants applicatifs n'ont pas de
  responsable dans leur bloc de données ? », « qu'est-ce qui a changé dans le
  référentiel depuis le 1er novembre ? ») ou invoquez le skill avec `/bizzdesign`.
- **VS Code (mode agent)** : **Chat: Open Customizations > Skills** liste les skills
  détectés.

### Approbation des commandes

- **Copilot CLI** et **Claude Code** : le champ `allowed-tools` du skill
  (`shell(bzd:*) Bash(bzd:*)`) autorise l'agent à exécuter `bzd` sans confirmation,
  et seulement `bzd`. La règle s'applique quand `bzd` est dans le `PATH`
  (`uv tool install` ou `bzd.sh setup`) ; l'appel par `bash .../bzd.sh` reste soumis
  à confirmation.
- **VS Code** ignore `allowed-tools`. Ajoutez une règle dans vos paramètres **utilisateur** :

  ```json
  "chat.tools.terminal.autoApprove": { "bzd": true, "jq": true }
  ```

  Gardez l'approbation manuelle pour `bzd api`, qui peut écrire.

L'agent ne se connecte jamais à votre place : si la session est absente ou expirée,
il vous demande de lancer `bzd login`. Il ne manipule ni jeton ni secret.

### Dans les instructions d'un projet

Pour qu'un agent pense à Horizzon dans un projet donné, ajoutez par exemple à
`.github/copilot-instructions.md` ou `AGENTS.md` :

```markdown
L'architecture de référence (applications, flux, technologies) est dans Bizzdesign
Horizzon. Pour toute question d'architecture, utilisez le skill `bizzdesign` (CLI `bzd`,
lecture seule ; aucune écriture sans confirmation).
```

Les agents infonuagiques (Copilot cloud agent, revue de code) voient le skill mais
n'ont pas de session SSO : le skill est fait pour les sessions locales.

## Commandes

| Commande | Description |
|---|---|
| `repos` | Référentiels (paquets de modèles) visibles |
| `search <texte>` | Recherche par nom, toutes langues, sans tenir compte de la casse ni des accents (`-t` pour filtrer par type) |
| `get <uuid\|nom>` | Un objet : noms, type, parent, profils, métriques, blocs de données |
| `related <uuid\|nom>` | Relations entrantes et sortantes d'un objet, avec le nom et le type de l'autre extrémité |
| `objects` | Objets filtrés côté serveur (`--type`, `--model`, `--scheme`, `--parent`, `--updated-after`), `-c` pour compter |
| `relations` | Relations filtrées (`--type`, `--from-type`, `--to-type`, `--from`, `--to`) |
| `types` | Types présents dans le référentiel, avec leur nombre |
| `datablocks <objet>` | Blocs de données d'un objet |
| `definitions [ns:nom]` | Définitions de blocs de données (champs, types applicables) |
| `collections [id]` | Données externes : collections et leurs conteneurs |
| `audit` | Journal d'audit de Horizzon (client API avec la permission Admin) |
| `api <chemin>` | N'importe quel endpoint de l'Open API (`-X`, `-p`, `-d`) |
| `configure`, `login`, `logout`, `status`, `whoami` | Profils et session |

`-F json|csv|tsv` sur toutes les commandes de lecture, `-r <id|nom>` pour choisir le
référentiel, `-P <profil>` pour un autre tenant ou une autre identité, `--debug`
pour voir chaque requête HTTP. Options, formats JSON et exemples :
[docs/reference.md](docs/reference.md).

## Méthodes de connexion

| Méthode | Commande | Admin Horizzon requis | Quand l'utiliser |
|---|---|---|---|
| **Navigateur SSO** (défaut) | `bzd login` | non | Cas général. Vous vous connectez comme d'habitude ; `bzd` garde les jetons que reçoit l'application web Horizzon et les renouvelle seul. Vous avez vos droits habituels. |
| **Client API nommé** | `bzd login -m client --client-id <id>` | oui (création du client) | Automatisation, ou si votre tenant n'accepte pas les jetons utilisateur sur l'Open API. Méthode documentée par Bizzdesign. |
| **Jeton collé** | `bzd login -m token` | non | Pas de navigateur possible (pas de WSLg) ou dépannage : collez le jeton `Authorization: Bearer` copié depuis les DevTools. Valide quelques minutes, non renouvelé. |

### Navigateur SSO : fonctionnement

L'application web Horizzon est un client OAuth public du serveur d'autorisation de
votre tenant : après votre connexion (SSO, MFA), elle échange un code contre un
jeton d'accès (JWT, 5 minutes par défaut) et un jeton de rafraîchissement (1 jour
par défaut) sur `/oauth/token`. `bzd` ouvre une fenêtre Chromium, vous laisse vous
connecter, puis conserve :

1. la réponse de cet échange (jetons, URL du jeton, identifiant du client public),
   pour renouveler ensuite le jeton d'accès lui-même avec le jeton de rafraîchissement ;
2. à défaut, le jeton que l'application envoie à `/api/...` ;
3. à défaut, le jeton conservé par l'application dans le stockage de la page.

Seuls les jetons émis par le domaine du tenant sont retenus ; votre mot de passe
n'est jamais vu par `bzd`. Un profil de navigateur dédié est gardé
(`~/.local/state/bzdcli/browser-profile/`) : quand le jeton de rafraîchissement a
expiré et que votre IdP garde la session (« Rester connecté »), `bzd` refait la
connexion **sans fenêtre** à la commande suivante. Sinon, il vous demande de
relancer `bzd login`.

> L'Open API est documentée pour des clients API nommés. Qu'elle accepte aussi les
> jetons de l'application web dépend de la configuration du tenant ; `bzd login`
> le vérifie aussitôt (« Open API reachable »). Si ce n'est pas le cas, utilisez un
> client API nommé.

Variables : `BZD_BROWSER_CHANNEL=chrome|msedge` (navigateur installé dans WSL),
`BZD_BROWSER_PATH=/chemin/vers/chrome`, `bzd configure --login-path <chemin>` si la
connexion ne démarre pas depuis la page d'accueil.

### Client API nommé : configuration côté Horizzon

Un administrateur Horizzon : menu latéral **Clients > Create API client**, saisir un
*Client ID*, choisir les permissions (*Read*, et *Write* ou *Admin* au besoin),
limiter l'accès aux paquets de modèles nécessaires, puis copier le secret affiché
(il n'est montré qu'une fois). Une liste d'adresses IP autorisées peut aussi
restreindre l'accès à l'Open API.

```bash
bzd configure --auth-method client --client-id mon-client
BZD_CLIENT_SECRET='...' bzd login        # ou laissez bzd demander le secret (saisie masquée)
```

`bzd` conserve le secret (trousseau système ou fichier `0600`) pour obtenir de
nouveaux jetons sans intervention.

## Automatisation / CI

Sans rien stocker localement :

```bash
export BZD_INSTANCE=acme BZD_REPOSITORY=171
export BZD_CLIENT_ID=mon-client BZD_CLIENT_SECRET=...    # client API nommé
# ou
export BZD_TOKEN=eyJ...                                  # jeton déjà obtenu
bzd objects -t ArchiMate:ApplicationComponent --all -F csv > applications.csv
```

Autres variables : `BZD_PROFILE`, `BZD_CA_BUNDLE` (autorité de certification
interne, si un proxy inspecte le TLS), `BZD_DEBUG=1`.

## Sécurité

* Les identifiants sont stockés dans le trousseau système s'il y en a un
  (extra `keyring` : `uv tool install --force "bizzdesign-cli[browser,keyring] @ git+https://github.com/boisvertmathieu/bizzdesign-cli.git"`),
  sinon dans `~/.local/state/bzdcli/credentials/<profil>.json` (permissions `0600`).
* `bzd logout --forget-browser` efface les jetons **et** le profil de navigateur.
* Avec la connexion SSO, `bzd` n'a que vos droits Horizzon ; avec un client API,
  ceux du client. Il n'y a aucun contournement d'authentification. Vérifiez que
  l'usage d'un client en ligne de commande respecte la politique de votre
  organisation.
* Toutes les commandes sont en lecture, sauf `bzd api` avec `-X POST|PUT|PATCH|DELETE`.

## Développement

```bash
uv sync                                   # .venv avec le projet et le groupe dev
uv run playwright install chromium
uv run pytest
uv run bzd --help                         # CLI depuis les sources
```

Les tests démarrent un **faux tenant Horizzon et un faux IdP**
(`tests/fake_horizzon.py`) : serveur OAuth (client credentials, code + PKCE,
rafraîchissement), application web qui fait l'échange de code sur `/callback`,
endpoints de l'Open API. Ils couvrent la connexion SSO dans un vrai Chromium
headless, la capture des jetons, le rafraîchissement, la reconnexion silencieuse
par la session de l'IdP, les clients API, la pagination, les 429, la recherche,
les relations, les blocs de données, l'audit et le skill.

> `.github/skills/bizzdesign/scripts/bzdcli/` est une copie de `src/bzdcli/`. Après
> toute modification du CLI : `uv run python tools/sync_skill_cli.py`
> (`tests/test_skill.py` échoue tant que la copie n'est pas à jour).

Licence : MIT. Bizzdesign, Horizzon et Enterprise Studio sont des marques de leurs
propriétaires ; ce projet n'est ni affilié à Bizzdesign ni approuvé par Bizzdesign.
