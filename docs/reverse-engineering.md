# Rétro-ingénierie : comment un client s'authentifie auprès de Horizzon et ce que l'Open API expose

Ce document résume l'analyse faite avec **REA** (Reverse Engineer Anything,
`rea-agents` 7.0.0) et la lecture de la documentation publique de Bizzdesign pour
concevoir `bzd`. Il distingue ce qui a été **observé**, ce qui est **déduit**, et ce
qui reste **inconnu**. Aucun tenant Horizzon n'a été utilisé : tout vient
d'artefacts publics.

## Cibles

| | |
|---|---|
| Spécification | « Bizzdesign Open API - 3 », OpenAPI 3.0.3, version 3.0.2, publiée par Bizzdesign (`downloads.bizzdesign.com/Support/api/3.0/Bizzdesign_Open_API_documentation_v3.0.yaml`, mise à jour du 25 novembre 2026) |
| Empreinte du YAML | `sha256:23faaaf12091ce1acff7918d7e4c933b13523c0f2386dc67ba90db2dbe15c2d8` (137 117 octets) |
| Empreinte de la conversion JSON analysée | `sha256:de3c9fd6875541d413c4824e4a2196bfa61310295248558d12938c29cf0da580` |
| Outil REA | `inspect-api-contract` (analyse statique hors ligne de la spécification) |
| Evidence REA (complète) | `ev_5cc27644687918a2d23ff2c454b8a0bf066f6289f2d88bea244da1870e9a0b9d` |
| Evidence REA (vue résumé) | `ev_add0e4c4d6e35d8bab3107f5b42808f57177a3913eb40dc9b1b67821a1a15dbd` |
| Documentation | Centre d'aide Horizzon (`help.bizzdesign.com`, section *Data integration > Bizzdesign Open API*, *Configuring the Horizzon tokens*, *Stuck on processing sign-in*, *Authentication pop-up window is empty*, *Finding element type names*). Le portail charge ses articles en JavaScript ; ils ont été lus en rendant les pages dans Chromium, puis par l'appel interne que fait la page (`POST /helper/articles/<publication>/<article>/`). |

Couverture REA : 33 chemins, **76 opérations** déclarées sur 76 (27 `GET`, 21 `POST`,
13 `DELETE`, 12 `PUT`, 3 `PATCH`), aucune inconnue, aucun diagnostic. Limites
annoncées par REA : inventaire structurel des opérations seulement (pas de
résolution des `$ref`, pas d'analyse des schémas ni de la sécurité) ; les schémas
utilisés par `bzd` ont donc été lus directement dans la spécification.

## Ce que l'analyse a fait ressortir

### 1. Aucun schéma de sécurité dans la spécification

La spécification ne déclare ni `securitySchemes` ni `security`. Les seules
réponses d'authentification sont `401` (« credentials were incorrect or missing »)
et `403` (accès au référentiel refusé). L'authentification est décrite dans la
documentation, pas dans le contrat :

Observé (article *Bizzdesign Open API*) :
* Jeton : `POST https://<org>.horizzon.cloud/oauth/token`, `grant_type=client_credentials`,
  `client_id`, `client_secret`, en paramètres de requête ou en
  `application/x-www-form-urlencoded`. Le nom d'hôte est celui que les clients
  Enterprise Studio utilisent.
* Réponses : `200` avec un JWT (RFC 7519) dans `access_token` et `expires_in` ;
  `400` erreur JSON ; `401` couple identifiant/secret invalide ; `403` licence sans
  Open API.
* Appels : `https://<org>.horizzon.cloud/api/3.0/...` avec `Authorization: Bearer <jeton>`.
* Les clients API nommés sont créés par un administrateur (*Clients > Create API
  client*) avec les permissions *Admin* (journal d'audit), *Read*, *Write*, et un
  accès à tous les paquets de modèles ou à une liste ; le secret n'est affiché
  qu'une fois. Une liste d'adresses IP autorisées peut restreindre l'Open API.

Utilisé dans `bzd` : `src/bzdcli/auth/oauth.py` (`client_credentials`), messages
d'erreur 401/403 repris tels quels.

### 2. Horizzon est son propre serveur d'autorisation, avec des clients publics

Observé (article *Configuring the Horizzon tokens*) : « Horizzon and the Activity
Console receive tokens after authentication to access the APIs ». Deux familles de
clients sont paramétrables :
* *Tokens public clients* (applications dans un navigateur, sans secret) : jeton
  d'accès de **300 s** par défaut (minimum), jeton de rafraîchissement de
  **86 400 s** (1 jour) par défaut, « Horizzon uses this token ».
* *Tokens confidential clients* (Activity Console, client Windows d'Enterprise
  Studio) : 3 600 s et 90 jours.

Observé (article *Stuck on processing sign-in*) : après la connexion, SSO ou
courriel/mot de passe, le navigateur revient sur `https://<name>.horizzon.cloud/callback`
(« Processing sign-in »), puis Horizzon émet un jeton dont la validité dépend de
l'horloge du poste.

Observé (article *Authentication pop-up window is empty*) : Enterprise Studio
connecte l'utilisateur à Horizzon dans une fenêtre WebView2 (Edge), c'est-à-dire
par le même parcours navigateur que l'application web.

Observé (articles sur la synchronisation et l'authentification des utilisateurs) :
l'IdP de l'entreprise est configuré **dans Horizzon**, qui fait l'intermédiaire :
* Entra ID : application web inscrite avec la redirection
  `https://<tenant>.horizzon.cloud/auth/callback/AzureAdClient`, provisionnement SCIM
  sur `/provisioning/scim` ;
* SAML 2.0 (AD FS, etc.) : Horizzon est le fournisseur de services
  (`/saml/metadata.xml`, liaison HTTP POST par défaut), provisionnement « juste à
  temps » à la première connexion.

C'est donc Horizzon qui émet les jetons OAuth que voient ses clients, quel que soit
l'IdP : `bzd` n'a pas à connaître le protocole de l'IdP (le chemin
`/auth/callback/<Client>` évoque une bibliothèque d'authentification de type
pac4j, ce qui n'a pas d'incidence sur `bzd`).

Utilisé dans `bzd` : `src/bzdcli/auth/browser.py`. La connexion SSO reproduit le
parcours de l'application web dans un vrai navigateur et récupère les jetons que
Horizzon lui émet ; `refresh()` renouvelle ensuite le jeton d'accès avec le jeton
de rafraîchissement et l'identifiant du client public, observés dans la requête
de l'application.

### 3. Le contrat de l'Open API 3.0

Observé dans la spécification :
* Tout est relatif à un **référentiel** (`/repositories/{repositoryId}`), entier,
  qui porte le paquet de modèles maître. `/collaborations` a disparu en 3.0
  (article *Moving to Bizzdesign Open API version 3.0*).
* **Objets** : `GET /repositories/{id}/objects` filtre par `type`, `modelId` ou
  `schemeId`, `parentId` (3.0.2), `updatedAfter` ; options `includeMetrics`,
  `includeProfiles`, `includeExternalIds`, `excludeDataBlocks` (3.0.1, « can
  significantly improve performance »). Un objet est un modèle, une *scheme*, un
  élément, une relation, une collection, un conteneur, une entité ou un lien.
  `POST .../objects/by-ids` lit jusqu'à 10 000 objets d'un coup (3.0.1).
* **Relations** : `GET /repositories/{id}/relations` filtre par `relationType`,
  `fromType` ou `fromId`, `toType` ou `toId`, et renvoie déjà les noms et types des
  deux extrémités (`fromName`, `toName`...).
* **Pagination** : `offset` (défaut 0) et `limit` (défaut 100, maximum 20 000 ;
  10 000 pour l'audit) ; réponses `{"_items", "_offset", "_limit"}`.
* **Pas de recherche plein texte** : aucun paramètre de nom ou de texte sur les objets.
* **Limitation de débit** : « all calls to this API may be subject to rate limiting,
  causing them to return a 429 ».
* **Blocs de données** adressés par `namespace/name` de leur définition, données
  externes (collections, conteneurs, entités, liens, opérations en lot), politiques
  (éditeurs, lecteurs, calendriers de mise à jour), journal d'audit (`/auditevents`).

Utilisé dans `bzd` :
* `bzd search` liste les objets sans blocs de données (`excludeDataBlocks=true`,
  pages de 5 000) et compare les noms localement, dans toutes les langues ; `-t`
  ajoute le filtre `type` côté serveur.
* `bzd related` fait deux appels (`fromId`, puis `toId`) au lieu de parcourir le
  graphe objet par objet.
* `bzd types` agrège les types à partir de la liste des objets.
* Le client suit `_offset`/`_limit` et réessaie les 429 (`Retry-After`, sinon
  attente exponentielle).
* Les noms de types (`ArchiMate:ApplicationComponent`, `ArchiMate:AccessRelation`,
  `ArchiMate:StrategyScheme`, `BPMN:BPMN_Task`, `UML:UML_ClassDiagram`) viennent de
  l'article *Finding element type names* ; le skill impose de les lire avec
  `bzd types` plutôt que de les deviner, car le métamodèle est personnalisable.

## Déductions

* L'application web est un client OAuth public avec code d'autorisation : retour
  sur `/callback`, durée de jeton « public client », absence de secret. Le PKCE est
  probable (client public), mais `bzd` n'en dépend pas : c'est l'application web
  qui fait l'échange, `bzd` ne fait que lire le résultat.
* Récupérer les jetons émis au navigateur de l'utilisateur ne donne aucun droit
  supplémentaire : ce sont les mêmes jetons que ceux de l'application web, avec les
  droits de l'utilisateur.
* Le jeton de rafraîchissement d'un client public dure 1 jour par défaut : sans
  « Rester connecté » côté IdP, l'utilisateur relance `bzd login` environ une fois
  par jour ; avec, le renouvellement silencieux par le profil de navigateur couvre
  ce cas.

## Inconnues (à vérifier sur votre tenant)

* **L'Open API accepte-t-elle les jetons utilisateur de l'application web ?** La
  documentation ne décrit que les clients API nommés. L'audience ou les portées
  du jeton de l'application web peuvent être refusées. `bzd login` vérifie
  aussitôt (`GET /api/3.0/repositories`) et `bzd` suggère un client API nommé en
  cas de 401.
* **Identifiant et paramètres exacts du client public** de l'application web
  (client_id, portées, chemin d'autorisation) : non publiés. `bzd` n'en a pas
  besoin à l'avance ; il lit l'identifiant dans la requête de jeton de
  l'application. Le faux tenant des tests suppose `/oauth/authorize` et PKCE S256.
* **Le jeton de rafraîchissement est-il remis à l'application web ?** La page des
  jetons le laisse entendre (« Refresh token lifetime ... Horizzon uses this
  token ») mais dit aussi « Horizzon only receives access tokens ». Sans jeton de
  rafraîchissement, `bzd` renouvelle par connexion silencieuse.
* **Liste d'adresses IP autorisées** : si elle est active, elle s'applique aussi aux
  appels faits avec un jeton utilisateur, selon toute vraisemblance.

Pour lever les deux premières inconnues sur un tenant, analysez le bundle de
l'application web (aucune connexion n'est nécessaire pour la page de connexion) :

```bash
npx -y rea-agents@7.0.0 analyze-web-bundle https://<tenant>.horizzon.cloud/ --json
```

ou observez la connexion : `bzd --debug login` puis `bzd status` (champs `auth`,
`client_id`, `renewable`).

## Reproduire l'analyse

```bash
curl -LO https://downloads.bizzdesign.com/Support/api/3.0/Bizzdesign_Open_API_documentation_v3.0.yaml
python3 -c "import yaml,json; json.dump(yaml.safe_load(open('Bizzdesign_Open_API_documentation_v3.0.yaml')), open('openapi.json','w'), indent=1, default=str)"
npx -y rea-agents@7.0.0 inspect-api-contract "$PWD/openapi.json" \
  --detail summary --evidence_output "$PWD/evidence.json" --json
```

La conversion YAML vers JSON est nécessaire : `inspect-api-contract` lit
l'OpenAPI en JSON. L'empreinte du JSON dépend de l'indentation choisie.
