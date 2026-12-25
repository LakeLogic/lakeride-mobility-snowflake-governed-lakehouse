# LakeRide on Snowflake: implementation guide

[Back to the README](../README.md)

## At a glance

|  |  |
| --- | --- |
| Domains | 7: Marketplace, Payments, Operations, Marketing, Business, Reference, Shared |
| Systems | 15: 14 source systems plus Shared, each with a `_system.yaml` registry |
| Contracts | 163: 39 Bronze, 39 Silver, 85 Gold |
| Sources | CSV and JSON files, PDFs, images and Word documents |
| Storage | Snowflake tables, one database per domain (`LAKERIDE_DEV_<DOMAIN>`) |
| Delivery | One task graph per system plus the main one, running a notebook project deployed from Git |
| Runtime | [LakeLogic Core](https://github.com/LakeLogic/LakeLogic) 2.14.5, set in [`project.json`](../platform/snowflake/deploy/project.json). Spec in [Open Lakehouse Contract](https://github.com/LakeLogic/open-lakehouse-contract) |

The contracts are the LakeRide reference contracts, the same 163 as the [Databricks version](https://github.com/LakeLogic/lakeride-mobility-databricks-governed-lakehouse) and the [Microsoft Fabric version](https://github.com/LakeLogic/lakeride-mobility-microsoft-fabric-governed-lakehouse). The platform settings and table paths differ, and four Silver contracts here carry a later fix: the status values Checkr, Twilio and Zendesk really send, and the time printed on expense receipts.

## The systems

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

Bronze holds files as received. Silver holds typed, cleaned and checked rows. Gold holds facts, dimensions and products.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/lakeride_systems_dark.svg">
  <img alt="LakeRide systems: which domains each Shared product reads from" src="images/lakeride_systems_light.svg" width="640">
</picture>

## Where to start

| Your focus | What to inspect |
| --- | --- |
| City operations | [`gold_mart_marketplace_health`](../contracts/shared/shared/contracts/gold/gold_mart_marketplace_health.yaml): requests, completions and cancellations for each city and day |
| Finance | [`gold_fact_revenue_daily`](../contracts/shared/shared/contracts/gold/gold_fact_revenue_daily.yaml): gross revenue to net revenue, with commission, payouts and refunds |
| Driver safety | [`gold_dim_driver_360`](../contracts/shared/shared/contracts/gold/gold_dim_driver_360.yaml): each driver's profile, screening result and payouts in one row |
| Marketing | [`gold_mart_acquisition_cost`](../contracts/shared/shared/contracts/gold/gold_mart_acquisition_cost.yaml): what a new rider cost, by campaign |

## How AI agents work from it

Agents and engineers read and change the same files. The following files supply the context for a proposed change.

| What an agent needs | Where it is declared |
| --- | --- |
| What a field means | `description` on the field, in the contract |
| Who owns it | `ownership` in `_domain.yaml` |
| What is sensitive | `pii: true` on the field |
| How fresh and complete it should be | `slo` in `_domain.yaml` |
| What it depends on | `depends_on` in the system registry, `links` in the contract |
| Business concepts and how they relate | `concepts` and `relationships` in `_domain.yaml` |
| Agreed metrics | `metrics` in the contract |
| What went wrong | Quarantine rows and the `lakelogic` run log |

A relationship the agents can use, with the join columns written down:

```yaml
# contracts/marketplace/_domain.yaml
relationships:
- from: Trip
  verb: is billed by
  to: Charge
  cardinality: one_to_many
  x-columns:
    Trip: trip_id
    Charge: trip_id
```

An agreed metric, defined once:

```yaml
# contracts/business/salesforce/contracts/silver/silver_salesforce_cases.yaml
metrics:
- name: Cases
  expression: COUNT(*)
  of: Case
  description: Support cases logged in Salesforce, one row per case.
```

**The change flow.** You ask for a change in plain English. The agent proposes a diff to the contract. It arrives as a pull request. A person reviews and merges it, and the next run applies it.

The agents are part of LakeLogic Platform, not this repository. The repository holds what they work from and the history they leave. See [PR #74 in the Databricks project](https://github.com/LakeLogic/lakeride-mobility-databricks-governed-lakehouse/pull/74), where the LakeLogic app agreed a business relationship in the marketplace domain.

## Deploy it on Snowflake

Running it uses paid compute. No live source credentials are needed: the test data is made from the Bronze contracts.

You need a Snowflake role that can create databases, a warehouse, a compute pool and tasks, plus Python with `snowflake-connector-python`. Snowflake reads this project from a Git repository, so push it to your own first.

1. Copy [`.env.example`](../platform/snowflake/deploy/.env.example) to `.env` in the same folder and fill in your connection and repository. Git ignores that file. No account identifier is stored anywhere else.
2. Deploy:

   ```bash
   pip install snowflake-connector-python cryptography
   # Once, as an administrator: warehouse, compute pool, databases, Git integration and repository
   python platform/snowflake/deploy/deploy_project.py --step prerequisites --env dev
   # Every deploy: the notebook project and tasks from the newest commit
   python platform/snowflake/deploy/deploy_project.py --step app --env dev --run
   ```

`--run` also runs the main task with made up test data. Schedules are created suspended. To run it again:

```sql
EXECUTE TASK LAKERIDE_DEV."pipeline_data"."pl_data_00_mesh_orchestrator";
```

The notebooks install LakeLogic from PyPI through an external access integration (`SNOWFLAKE_PYPI_INTEGRATION` in `.env`). Without one, they install from wheels staged in `"pipeline"."wheels"`.

## Deploy from GitHub

`.github/workflows/lakehouse.yml` is this repository's one pipeline. On every pull request and every push to `main` it validates the project and scans it for secrets. A merge to `main` deploys to `dev`.

Before the first deploy, set up one Snowflake service user per environment. The pipeline signs in as it through workload identity federation with GitHub's own short-lived token, so no password or key is stored anywhere.

1. Create a role for `dev` (`CREATE ROLE`, then `GRANT ROLE <role> TO ROLE SYSADMIN` so administrators keep access) and a service user CI signs in as: `CREATE USER <dev CI user> TYPE = SERVICE DEFAULT_ROLE = <dev CI role> WORKLOAD_IDENTITY = (TYPE = OIDC ISSUER = 'https://token.actions.githubusercontent.com' SUBJECT = 'repo:LakeLogic/lakeride-mobility-snowflake-governed-lakehouse:environment:dev' OIDC_AUDIENCE_LIST = ('snowflakecomputing.com'))`. Grant it the role. If `gh api repos/<owner>/<repo>/actions/oidc/customization/sub` shows `"use_immutable_subject": true`, use its `sub_claim_prefix` in place of `repo:<owner>/<repo>` in the subject.
2. Run the prerequisites once per environment, by hand as an administrator: `python platform/snowflake/deploy/deploy_project.py --step prerequisites --env <env>` with `REPO_URL`, `SNOWFLAKE_CI_ROLE` (that environment's role) and, for a private repository, `GIT_USER` and `GIT_PAT` in `platform/snowflake/deploy/.env`. It creates the warehouse, the compute pool, the database, the Git API integration and the Git repository, then gives the role the database, its schemas and the repository, USAGE on the warehouse, compute pool and integration, and EXECUTE TASK. CI never needs an account-level privilege.
3. In `LakeLogic/lakeride-mobility-snowflake-governed-lakehouse`: Settings → Environments → **New environment** `dev`. Add the variables `SNOWFLAKE_ACCOUNT` (the account identifier, `<org>-<account>`), `SNOWFLAKE_USER` (that service user) and `SNOWFLAKE_ROLE` (its role). On a public repository add `SNOWFLAKE_ACCOUNT` as an environment **secret** instead: GitHub prints variables in the run log, which anyone can read, and masks secrets.

The deploy runs `platform/snowflake/deploy/deploy_project.py --step app --env <env>`: it fetches the Git repository and creates or replaces every task and notebook from the task files. Schedules are created suspended.

If your security team has not set up federation yet, give the service user a key pair and add an environment secret `SNOWFLAKE_PRIVATE_KEY` (the private key's PEM text) instead; the pipeline then signs in with it.

Until an environment has its variables, its deploy fails and says which are missing; validation and the secret scan still run. LakeLogic does not store these credentials.

## See it in Power BI

`platform/reports/` holds the LakeRide executive report and its semantic model, the same pages as the Fabric reference project. On Snowflake the model imports the Gold tables through Power BI's Snowflake connector (Fabric reads them in place; Direct Lake exists only on Fabric).

```bash
SNOWFLAKE_ACCOUNT=<org>-<account> python platform/reports/deploy_to_powerbi.py --workspace-id <Power BI workspace id>
```

It signs in with the Azure CLI and fills in the server at deploy time, so no account identifier is committed. Then open the semantic model's settings, enter a Snowflake user that can read the `GOLD` schemas under **Data source credentials**, and refresh. The report reads `LAKERIDE_DEV_REFERENCE` and `LAKERIDE_DEV_SHARED`, so run the Reference, Marketplace, Payments and Shared systems first.

## Verify a run

A finished job is not proof. Check accepted and rejected rows in the quarantine tables, run status and quality results in the run log, and freshness and row counts from the service level job.

### Check it without a cloud account

```bash
pip install lakelogic==2.14.5 pytest pyyaml
lakelogic registry validate contracts
python -m pytest platform/snowflake/tests
```

## Limits

- **Nothing has run on Snowflake since this version was rebuilt on 20 December 2026.** Not run: the deploy script, the GitHub deployment, the tasks and notebooks, the test data, the 15 systems, the service level and retention checks, the erasure task, and the Power BI report.
- What was checked, without a cloud account: all 163 contracts are valid, every table a contract reads is written by another contract, and the project structure tests pass.
- Synthetic tests do not prove production performance, security or business correctness.
- Separate databases and declared owners do not create team permissions. Set those yourself.
- The retention and erasure jobs do not make you compliant with any law. See [erasure requests](erasure-requests.md).
- Some products overwrite their output on every run. Do not point this at production tables.
- Sending run records to LakeLogic Platform is not available on Snowflake yet. They stay in your account.
