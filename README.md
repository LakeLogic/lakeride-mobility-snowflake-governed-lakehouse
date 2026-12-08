# LakeRide: A governed data mesh on Snowflake

**Build a decentralised Snowflake lakehouse with shared governance.**

A runnable reference project for reporting, analytics and AI, powered by LakeLogic and executable data contracts.

Every new source adds engineering work. When teams build ingestion, transformation and quality checks differently, maintenance grows, governance drifts, and reports and AI applications inherit the gaps.

**LakeLogic Core standardises ingestion, transformation, validation and materialisation through executable data contracts.** Schemas, ownership, quality rules and service levels sit alongside processing definitions. Agreed metrics and business concepts give people and AI agents shared definitions to work from.

LakeRide is a fictional ride-hailing business spanning seven domains and Bronze, Silver and Gold layers. It processes CSV, JSON, PDFs, images and Word documents through a Snowflake notebook project on a compute pool, using internal stages for landing, Snowflake Tasks for orchestration and a Git repository object for deployment. The contracts are the same ones that run in the [Databricks reference project](https://github.com/LakeLogic/lakeride-mobility-databricks-governed-lakehouse); only the platform layer differs.

> LakeRide is a fictional business using synthetic data. This is a community reference from the LakeLogic team, not an official Snowflake product.

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/lakeride_architecture_dark.png">
  <img alt="LakeRide architecture: one set of contracts drives domain databases, shared Gold, quarantine and run metadata on Snowflake" src="docs/images/lakeride_architecture_light.png">
</picture>

Domains maintain their own contract trees and publish products in separate databases (`LAKERIDE_DEV_<DOMAIN>`). Shared Gold products consume outputs across domain boundaries; reusable notebooks and deployment tooling provide the common platform.

**Why this is a mesh pattern:** domain-local definitions, consumer-facing products, reusable platform execution and shared governance conventions. Database separation and declared owners do not automatically establish team permissions; grant roles on each domain database explicitly.

Domains: Marketplace, Payments, Operations, Marketing, Business, Reference and Shared. The contract tree is authoritative. [Explore the architecture](docs/architecture.md)

![One database per domain in Snowsight: LAKERIDE_DEV_MARKETPLACE with BRONZE, SILVER, GOLD, QUARANTINE, LAKELOGIC and FILES schemas](docs/images/snowflake_domain_databases.png)

*LakeRide reference project · synthetic data. In Snowsight after a run: a database per domain, each with its own layer, quarantine, run-log and landing schemas.*

| Path | Contents |
| --- | --- |
| `contracts/` | Domain and system registries plus the same 158 contracts as Databricks |
| `platform/snowflake/notebooks/` | Setup, pipeline driver, test data, SLO checks, maintenance, erasure and retention |
| `platform/snowflake/tasks/` | One task graph per system, the mesh orchestrator and admin, monitor, privacy and test tasks |
| `platform/snowflake/sql/` | One-time bootstrap (database, warehouse, Git repository) and setup |
| `platform/snowflake/deploy/` | Deploys everything from the Git repository; object names per environment |

## What you can learn

| Your focus | What to inspect |
| --- | --- |
| Architecture | Domain boundaries, inherited settings and cross-domain dependencies |
| Engineering | Contract-driven ingestion, transformations, incremental processing and orchestration |
| Analytics | Gold facts, dimensions and a shared city/day marketplace-health product |
| Governance | Ownership, quality rules, privacy operations, service expectations and their evidence |
| Platform delivery | A Snowflake notebook project and Tasks deployed from Git by GitHub Actions, with validation and a secret scan |
| Reporting | A Power BI report on the Gold tables, imported from Snowflake |

## Run the example

Use an isolated demo account or database. You need a Snowflake role that can create databases, a warehouse, a compute pool and tasks, plus Python with `snowflake-connector-python`.

**Before deploying:** review the [deployment target](platform/snowflake/deploy/deployment_targets.json) and copy [`.env.example`](platform/snowflake/deploy/.env.example) to `.env` with your connection. Warehouse and compute-pool usage incurs costs; synthetic inputs need no live source-system credentials.

**Runs stay in your account.** Inspect run metadata and quality results in each domain database's `LAKELOGIC` schema. Sending run metadata to LakeLogic Platform is not yet available on Snowflake.

```bash
# Once, as an administrator: warehouse, compute pool, databases, Git integration and repository
python platform/snowflake/deploy/deploy_project.py --step prerequisites --env dev
# Every deploy: the notebook project and tasks from the repository's newest commit
python platform/snowflake/deploy/deploy_project.py --step app --env dev --run
```

Without `--run`, it deploys only; then execute the **`pl_data_00_mesh_orchestrator`** task. Its daily schedule (03:00 UTC) is created suspended; resume it only if you want scheduled runs. To deploy from GitHub Actions instead, see [Deploy from GitHub](#deploy-from-github).

![The LakeRide mesh running as a Snowflake task graph](docs/images/snowflake_task_graph_run.png)

*LakeRide reference project · synthetic data. A mesh run in Snowsight.*

<details>
<summary>The mesh orchestrator task graph</summary>

![The pl_data_00_mesh_orchestrator task graph: one task per system, ordered by cross-domain dependencies](docs/images/snowflake_mesh_orchestrator.png)

</details>

**Notebooks need LakeLogic.** They install it from PyPI through an external access integration (`SNOWFLAKE_PYPI_INTEGRATION` in `.env`). Without one, they install from wheels staged in the `"pipeline"."wheels"` stage.

**Test without live sources.** The `pl_test_synthetic_seed` task generates synthetic inputs from Bronze contracts, including PDFs, images and Word documents. Synthetic rows carry a `_synthetic` marker through Silver and Gold.

**Check before rerunning:** some products overwrite their outputs on every run. Do not point the demo at production tables.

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

## Follow one data product

**How do trip demand, completion and revenue vary by city and day?**

Follow Marketplace requests and completed trips, join Payments charges, and inspect the Shared marketplace-health mart. Its grain is one row per `(kpi_date, city_code)`. Inspect accepted and rejected rows alongside run status, not just whether the task finished.

## Evidence and limitations

![Task run history in Snowsight](docs/images/snowflake_task_run_history.png)

*LakeRide reference project · synthetic data. Use your deployment's tables and logs to verify the revision you run.*

- Configured row failures may enter quarantine; dataset gates and execution errors can stop a run.

![Quarantined rows in Snowsight, each with the failed rule and its category](docs/images/snowflake_quarantine_rows.png)

*LakeRide reference project · synthetic data, seeded with deliberately invalid rows. Each rejected row keeps the rule it failed in `_LAKELOGIC_ERRORS`.*
- Contract definitions and CI checks are distinct from successful Snowflake execution. Use dated runs and output checks for the exact revision deployed.
- Synthetic tests do not establish production performance, security or business correctness. Retention and erasure tasks do not establish end-to-end GDPR compliance.
- Review permissions, realistic SLOs, recovery and operating costs before production use.

## Explore further

[Contract specification](https://github.com/LakeLogic/open-lakehouse-contract) | [LakeLogic Core runtime](https://github.com/LakeLogic/LakeLogic) | [Databricks reference project](https://github.com/LakeLogic/lakeride-mobility-databricks-governed-lakehouse) | [Fabric reference project](https://github.com/LakeLogic/lakeride-mobility-microsoft-fabric-governed-lakehouse) | [Architecture reference](docs/architecture.md)

<sub>Platform layer generated by LakeLogic Lakehouse Studio from the Databricks reference contracts.</sub>
