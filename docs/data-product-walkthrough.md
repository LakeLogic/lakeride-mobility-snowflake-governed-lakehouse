# Follow a cross-domain data product

[Back to the README](../README.md)

**Read this when** you want to follow one product from contract to query, and see how a change is reviewed.

## The product

**Business question: how do trip demand, completion and revenue vary by city and day?**

The Shared marketplace-health mart combines Marketplace activity with the daily revenue product. Domain teams retain their source definitions; the Shared contract defines the combined product.

| Step | Inspect | Learn |
| --- | --- | --- |
| Ingestion | [Marketplace registry](../contracts/marketplace/lakeride/_system.yaml) | Contract selection, bindings and environment settings |
| Clean requests | [Silver trip requests](../contracts/marketplace/lakeride/contracts/silver/silver_lakeride_trip_requests.yaml) | Field checks, request key deduplication and incremental loading |
| Revenue | [Daily revenue](../contracts/shared/shared/contracts/gold/gold_fact_revenue_daily.yaml) | The one definition of revenue: succeeded charges for completed trips, in GBP |
| Shared output | [Marketplace-health mart](../contracts/shared/shared/contracts/gold/gold_mart_marketplace_health.yaml) | Cross domain links, aggregation, consistency rules and full-refresh overwrite |

Each run processes the input that has arrived since the last one. Read the mart SQL and `links` together: the output grain is **one row per `(kpi_date, city_code)`**, activity is dated by the trip request, and revenue by the day the charge was created. A late charge can therefore fall on a different day from its trip.

### Query the result

After a successful run, in Snowsight, with default naming:

```sql
SELECT kpi_date, city_code, requested_trips, completed_trips,
       cancellation_rate, gross_revenue_amount
FROM LAKERIDE_DEV_SHARED.GOLD.GOLD_MART_MARKETPLACE_HEALTH
ORDER BY kpi_date DESC, city_code
LIMIT 20;
```

Adjust identifiers for your deployment. A successful query or green workflow alone does not establish correctness: inspect measures, row counts and rule outcomes.

### Try a reviewed change

Both routes end in a pull request that a person reviews.

**Route A: edit the contract yourself**

1. Create a branch and inspect `trip_type_accepted_values` in the Silver request contract.
2. Propose an accepted-value change and identify affected synthetic rows.
3. Run configured validation, then execute the affected pipeline in an isolated demo environment.
4. Compare accepted rows, quarantine and run status before and after. Review before merging.

**Route B: ask a data agent (LakeLogic Platform)**

1. Describe the change in plain English, for example "accept a new trip type".
2. Review the diff the agent proposes to the contract.
3. Merge the pull request after review, run the affected pipeline, then compare accepted rows, quarantine and run status as in Route A.

A quality-rule change is not necessarily a breaking schema change. Inspect [CI](../.github/workflows/lakehouse.yml) and installed PR checks to see which assessments actually ran.

## Inspect controls and evidence

| Control | Definition | Evidence after execution |
| --- | --- | --- |
| Row quality | Allowed values, ranges and required identifiers in contracts | Accepted/rejected counts and reasons |
| Shared-product consistency | Mart rules such as `requested_ge_completed` | Actual rule outcomes and rejected output |
| Ownership and inherited policies | Domain/system/contract metadata | Resolved settings and review records; not implied access grants |
| Service expectations | Domain SLOs and monitoring jobs | Evaluated timestamps, thresholds and monitoring output |
| Privacy operations | [Erasure workflow](erasure-requests.md), retention jobs and settings | Request handling and execution evidence for the configured scope |

Configured row failures may enter quarantine while valid rows continue. Dataset gates, parsing errors or runtime failures can stop a run. Reconciliation must distinguish rejected rows from intentional deduplication, filtering and aggregation; counts need not remain equal across transformations.

## Adapt the pattern

Start with one source and one consumer-facing product. Follow [Adapt it: add a source system](architecture-reference.md#adapt-it-add-a-source-system) for the steps, then:

- Review its `_system.yaml`, contract tree and inherited defaults.
- Replace synthetic bindings with approved locations and runtime-managed secrets.
- Agree grain, owner, consumers, quality and service expectations.
- Review new dependencies, permissions and orchestration.
- Verify behaviour on the target platform.

## Verification and operating boundaries

- **Defined:** contracts, notebooks, jobs and CI are inspectable in the repository.
- **Validated:** use check results for your exact revision; structural checks do not execute anything on Snowflake.
- **Runtime verified:** use dated runs and output checks for the revision and environment deployed.
- Synthetic tests do not prove production performance, resilience, regulatory compliance or business correctness.
- Retention and erasure jobs support configured operations, not end-to-end GDPR compliance across sources, exports and backups.
- Review costs, checkpoints, schema evolution, recovery, permissions, maintenance and exit before production use. Demo SLO thresholds may be deliberately permissive.
