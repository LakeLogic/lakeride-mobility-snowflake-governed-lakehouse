# Architecture and reference

[Back to the README](../README.md)

Every table is defined once, in a contract. People, AI agents and the pipeline all read that contract.

## The estate

| Domain | System | Bronze | Silver | Gold |
| --- | --- | --- | --- | --- |
| Business | salesforce | 5 | 5 | 10 |
| Marketing | google ads | 1 | 1 | 3 |
| Marketing | google analytics | 2 | 2 | 7 |
| Marketing | hubspot | 2 | 2 | 4 |
| Marketing | meta ads | 1 | 1 | 2 |
| Marketplace | lakeride | 7 | 7 | 14 |
| Operations | checkr | 2 | 2 | 5 |
| Operations | onboarding | 2 | 2 | 3 |
| Operations | trust safety | 1 | 1 | 3 |
| Operations | twilio | 1 | 1 | 4 |
| Operations | zendesk | 1 | 1 | 5 |
| Payments | driver expenses | 1 | 1 | 3 |
| Payments | stripe | 3 | 3 | 6 |
| Reference | internal | 10 | 10 | 9 |
| Shared | shared | 0 | 0 | 7 |

Storage: Snowflake tables, one database per domain (`LAKERIDE_DEV_<DOMAIN>`). Databases are named `LAKERIDE_DEV_<DOMAIN>`, with schemas `FILES`, `BRONZE`, `SILVER`, `GOLD`, `QUARANTINE` and `LAKELOGIC`. `LAKERIDE_DEV` holds the notebooks, tasks and logs.

![Bronze, Silver and Gold with quarantine beside them](images/medallion_quarantine_flow.svg)

*Quarantine is a failure path, not another layer. A rejected row keeps the rule it broke while valid rows continue. Dataset gates can still stop a run.*

### What reads across systems

| System | Reads from |
| --- | --- |
| Marketing / hubspot | Marketplace / lakeride |
| Marketing / meta ads | Reference / internal |
| Marketplace / lakeride | Reference / internal |
| Operations / checkr | Marketplace / lakeride |
| Operations / onboarding | Marketplace / lakeride |
| Operations / trust safety | Marketplace / lakeride |
| Operations / twilio | Reference / internal |
| Operations / zendesk | Marketplace / lakeride |
| Payments / driver expenses | Marketplace / lakeride, Reference / internal |
| Payments / stripe | Marketplace / lakeride, Reference / internal |
| Shared / shared | Marketing / google ads, Marketing / meta ads, Marketing / hubspot, Marketplace / lakeride, Operations / checkr, Payments / stripe, Marketing / google analytics, Reference / internal |

![Shared products read data owned by other domains](images/cross_domain_lineage.svg)

### Run order

A system runs after every system it reads from. There are four waves.

| Wave | Systems |
| --- | --- |
| 1 | business/salesforce, marketing/google_ads, marketing/google_analytics, reference/internal |
| 2 | marketing/meta_ads, marketplace/lakeride, operations/twilio |
| 3 | marketing/hubspot, operations/checkr, operations/onboarding, operations/trust_safety, operations/zendesk, payments/driver_expenses, payments/stripe |
| 4 | shared/shared |

Inside a system, `depends_on` sets the order of its contracts.

## Where things live

| Path | What it holds |
| --- | --- |
| `contracts/<domain>/_domain.yaml` | Owner, service levels, data products, concepts and relationships |
| `contracts/<domain>/<system>/_system.yaml` | Storage, write strategy and the list of contracts |
| `contracts/<domain>/<system>/contracts/<layer>/` | One contract per table |
| `platform/snowflake/notebooks/` | Setup, pipeline, test data, service levels, maintenance, erasure and retention |
| `platform/snowflake/runtime/` | The code the notebooks call |
| `platform/snowflake/tasks/` | One task graph per system, the main one, and setup, service level, retention, erasure and test data |
| `platform/snowflake/sql/` | One time bootstrap and setup |
| `platform/snowflake/deploy/` | `deploy_project.py` and the object names in `project.json` |
| `platform/reports/` | A Power BI report and its model on the Gold tables |
| `.github/workflows/` | Checks every change, then deploys main to `dev` |
| `platform/snowflake/tests/` | Project structure tests |
| `docs/` | These guides |

Settings are inherited: domain, then system, then contract. Each level overrides the one above.

## Naming

| Item | Pattern | Example |
| --- | --- | --- |
| Contract | `<layer>_<system>_<entity>` | `silver_stripe_charges` |
| Gold | `gold_dim_`, `gold_fact_`, `gold_mart_` | `gold_mart_marketplace_health` |
| Pipeline | `pl_data_<domain>_<system>` | `pl_data_payments_stripe` |
| Added columns | `_lakelogic_*` | `_lakelogic_run_id` |

## Adapt it: add a source system

1. Copy a `_system.yaml` to `contracts/<domain>/<system>/` and set its storage.
2. Add Bronze, Silver and Gold contracts, and list each with its `depends_on`.
3. Copy `platform/snowflake/tasks/data/<domain>_<system>.sql` and change the domain and system.
4. Add it to `platform/snowflake/tasks/data/_mesh_orchestrator.sql` after the systems it reads.
5. Run `python -m pytest platform/snowflake/tests`.
