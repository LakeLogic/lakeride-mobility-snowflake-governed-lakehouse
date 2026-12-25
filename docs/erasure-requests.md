# Erasure requests

[Back to the README](../README.md)

> Use made up people in the demo. Review authorisation, tables and scope before any real request. A dry run is not a completed erasure, and nothing here proves deletion from the source systems or backups.

`pl_privacy_erasure` reads its requests from the table `"pipeline"."erasure_requests"` and looks in every system.

| Column | Meaning |
| --- | --- |
| `SUBJECT_COLUMN` | The column that identifies a person, for example `rider_id` |
| `SUBJECT_IDS` | Comma separated ids |
| `DRY_RUN` | `'true'` by default |
| `CONFIRM` | Must be exactly `ERASE` to change data |
| `CASE_REF` | The request this answers, for example a ticket id |

## Plan first

```sql
INSERT INTO LAKERIDE_DEV."pipeline"."erasure_requests" (SUBJECT_COLUMN, SUBJECT_IDS) VALUES ('rider_id', 'rid_123');
EXECUTE TASK LAKERIDE_DEV."pipeline_privacy"."pl_privacy_erasure";
```

A dry run counts the matching rows in each table. Nothing is changed.

## Apply

```sql
INSERT INTO LAKERIDE_DEV."pipeline"."erasure_requests" (SUBJECT_COLUMN, SUBJECT_IDS, DRY_RUN, CONFIRM, CASE_REF)
VALUES ('rider_id', 'rid_123', 'false', 'ERASE', 'CASE-1');
EXECUTE TASK LAKERIDE_DEV."pipeline_privacy"."pl_privacy_erasure";
```

Data changes only when all three are set: the instruction to change data, `ERASE` and a case reference. Otherwise the job refuses. It sets the fields a contract marks as personal data to empty, in every table that has the subject column, and keeps the row.

## Evidence

Applying writes a row per table to the domain's erasure evidence table in the `LAKELOGIC` schema, with the case reference, the rows matched and the outcome. The request row, with its ids, stays in `erasure_requests` until you delete it.
