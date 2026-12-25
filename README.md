# LakeRide: a governed mobility lakehouse on Snowflake

**Can you trust yesterday's ride revenue?**

A payment arrives before the completed trip it belongs to. The pipeline finishes successfully.
Does that payment appear in yesterday's revenue?

LakeRide is a fictional ride-hailing business built with synthetic data. Follow a trip from booking
to payment and see how data contracts govern what reaches a report.

[Run on Snowflake](#quick-start) · [Trace the revenue figure](#how-ride-revenue-is-calculated) · [Browse the contracts](contracts/)

## The business in one picture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/lakeride_ontology_dark.svg">
  <img alt="LakeRide business ontology: 11 core concepts. Riders take trips, drivers carry them out, charges bill them, and refunds come off net revenue" src="docs/images/lakeride_ontology_light.svg" width="760">
</picture>

*The core concepts and how they relate. Circle size shows how many Silver contracts hold each one.
The [business case](docs/business-case.md#business-ontology) lists every concept, its owner and the columns that join them.*

## Architecture

| Domains | Source systems | Data contracts | Source task graphs |
| ---: | ---: | ---: | ---: |
| 7 | 14 | 163 | 14 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/lakeride_systems_dark.svg">
  <img alt="LakeRide domains and the shared data products that read from them" src="docs/images/lakeride_systems_light.svg" width="640">
</picture>

Each domain has its own database (`LAKERIDE_DEV_<DOMAIN>`). Tasks run a notebook project deployed from Git. Shared products combine data across domains.
The [Open Lakehouse Contract](https://github.com/LakeLogic/open-lakehouse-contract) defines the
specification. [LakeLogic Core](https://github.com/LakeLogic/LakeLogic) executes the pipelines.

## How ride revenue is calculated

1. **Marketplace** validates [completed trips](contracts/marketplace/lakeride/contracts/silver/silver_lakeride_trip_completed.yaml).
   For example, a negative fare fails the minimum fare check.
2. **Payments** supplies [charges](contracts/payments/stripe/contracts/silver/silver_stripe_charges.yaml), linked to trips by `trip_id`.
3. **Shared** joins succeeded charges to completed trips in the [daily revenue contract](contracts/shared/shared/contracts/gold/gold_fact_revenue_daily.yaml),
   converts them to GBP and takes off refunds, by city, vehicle type and day.

**The unmatched payment is excluded.** The join requires a matching completed trip.
Before signing off the figure, reconcile unmatched charges and check for late or quarantined trips.
A row with a missing exchange rate fails the `revenue_fx_complete` check and is held in quarantine, not published short.

Quarantine explains configured row failures. A missing match in a join is a separate issue.
The [worked example](docs/data-product-walkthrough.md) follows another shared product, with a rule change to try.

## Quick start

Running this uses paid compute. The input is synthetic, so you do not need credentials for live
ride-hailing or payment systems.

> **Nothing has run on Snowflake since this version was rebuilt on 20 December 2026.** The contracts are valid and the project structure tests pass.
> The [limits](docs/implementation-guide.md#limits) list what is untested.

**Before deploying**

- A Snowflake role that can create databases, a warehouse, a compute pool and tasks.
- Your own copy of this repository. Snowflake reads the project from Git.
- Your connection and repository in `.env`. Copy [`.env.example`](platform/snowflake/deploy/.env.example) in the same folder. Git ignores the copy.

From the repository root:

```bash
pip install snowflake-connector-python cryptography
# Once, as an administrator
python platform/snowflake/deploy/deploy_project.py --step prerequisites --env dev
# Every deploy
python platform/snowflake/deploy/deploy_project.py --step app --env dev --run
```

`--run` also runs the main task with synthetic data. Schedules are created suspended.

### Verify the run

- Inspect accepted rows in the destination tables and rejected rows in the quarantine tables.
- Check run status and quality results in the run log.
- Query the revenue figure. In Snowsight, with default naming:

```sql
SELECT kpi_date, city_code, vehicle_type,
       gross_revenue_amount, refund_amount, net_revenue_amount
FROM LAKERIDE_DEV_SHARED.GOLD.GOLD_FACT_REVENUE_DAILY
ORDER BY kpi_date DESC, city_code;
```

To check the project without a cloud account:

```bash
pip install lakelogic==2.14.5 pytest pyyaml
lakelogic registry validate contracts
python -m pytest platform/snowflake/tests
```

## Business definitions and AI agents

**Your team and AI agents work from the same contracts.**

For example, [Marketplace](contracts/marketplace/_domain.yaml) describes business relationships,
ownership and service levels. System registries define dependencies. Table contracts specify
fields, transformations and validation rules. Together they give a catalogue or an AI agent
context for interpreting a metric and tracing its inputs.

LakeLogic Platform agents can propose changes through pull requests for human review.
The agents are separate from this repository. See [an example change in the Databricks project](https://github.com/LakeLogic/lakeride-mobility-databricks-governed-lakehouse/pull/74)
and the [agent metadata guide](docs/implementation-guide.md#how-ai-agents-work-from-it).

## Documentation

| Goal | Guide |
| --- | --- |
| Understand the business, its owners and every concept | [Business case](docs/business-case.md) |
| Deploy, run again and see what is untested | [Implementation guide](docs/implementation-guide.md) |
| Add a source or adapt the architecture | [Architecture reference](docs/architecture-reference.md) |
| Follow one product from source to SQL | [Data product walkthrough](docs/data-product-walkthrough.md) |
| Deploy from GitHub | [GitHub setup](docs/implementation-guide.md#deploy-from-github) |
| Publish the Power BI report | [Report guide](docs/implementation-guide.md#see-it-in-power-bi) · [Report files](platform/reports/) |
| See options that are not built yet | [External storage](docs/external-storage-setup.md) · [Iceberg roadmap](docs/iceberg-roadmap.md) |
| Review privacy operations | [Erasure workflow](docs/erasure-requests.md) |

Synthetic runs demonstrate the design. Before production use, validate permissions, recovery,
performance and business rules in your environment. Review the [limitations](docs/implementation-guide.md#limits).

<sub>A community reference from the LakeLogic team, not an official Snowflake product. The same contracts also run on [Databricks](https://github.com/LakeLogic/lakeride-mobility-databricks-governed-lakehouse). [Apache 2.0 licensed](LICENSE).</sub>
