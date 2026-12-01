# Type names

Every object has a fully qualified, case-sensitive **type name** `<Metamodel>:<Type>`. Filters (`-t`, `--type`,
`--from-type`, `--to-type`, `-R`, `--other-type`) need the exact name. The metamodel can be customized per tenant,
so **read the names from the repository** instead of assuming them:

```bash
bzd types -F json                                # every type present, with counts (elements, relations, views...)
bzd types --prefix ArchiMate:Application -F json # a family
bzd types --prefix BPMN: -F json
bzd types --model <model uuid> -F json           # one model only
```

`types` scans the whole repository once (data blocks left out); reuse its answer for the rest of the conversation.

## Shapes seen in Bizzdesign documentation

| Kind | Examples |
|---|---|
| ArchiMate elements | `ArchiMate:ApplicationComponent`, `ArchiMate:BusinessActor` |
| ArchiMate relations | `ArchiMate:FlowRelation`, `ArchiMate:TriggeringRelation`, `ArchiMate:AccessRelation`, `ArchiMate:AssociationRelation` |
| ArchiMate schemes (layers / folders) | `ArchiMate:BusinessScheme`, `ArchiMate:ApplicationScheme`, `ArchiMate:StrategyScheme` |
| BPMN | `BPMN:BPMN_Task`, `BPMN:BPMN_LibraryTask` (reusable object) |
| UML | `UML:UML_ClassDiagram` |

Other ArchiMate types usually follow the ArchiMate element name without spaces (`ArchiMate:ApplicationService`,
`ArchiMate:BusinessProcess`, `ArchiMate:Capability`, `ArchiMate:Node`, `ArchiMate:DataObject`...) and relations end in
`Relation` (`ArchiMate:RealizationRelation`, `ArchiMate:CompositionRelation`...). The serving relation may carry a
historical name on some metamodels: confirm with `bzd types --prefix ArchiMate: -F json` before filtering on it.

## Mapping user words to types

| User says (EN / FR) | Look for |
|---|---|
| application, system, app / application, système | `ArchiMate:ApplicationComponent` |
| interface, API / interface | `ArchiMate:ApplicationInterface` |
| service (IT) / service applicatif | `ArchiMate:ApplicationService` |
| data, database table / donnée, objet de données | `ArchiMate:DataObject` |
| server, platform / serveur, plateforme | `ArchiMate:Node`, `ArchiMate:SystemSoftware`, `ArchiMate:Device` |
| team, department, role / équipe, direction, rôle | `ArchiMate:BusinessActor`, `ArchiMate:BusinessRole` |
| process / processus | `ArchiMate:BusinessProcess` (or BPMN types) |
| capability / capacité | `ArchiMate:Capability` |
| depends on, calls, sends data to / dépend de, appelle, alimente | `ArchiMate:FlowRelation`, `ArchiMate:ServingRelation`, `ArchiMate:TriggeringRelation`, `ArchiMate:AccessRelation` |

Always check the candidate exists in `bzd types` output; if it does not, show the closest names to the user.
