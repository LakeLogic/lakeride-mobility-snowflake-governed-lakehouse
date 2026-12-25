"""Shared LakeLogic-on-Snowflake medallion runtime.

The in-Snowflake Notebooks import this module so every task runs the medallion identically. It runs each contract with
LakeLogic's `snowflake` engine (schema casts, row rules, quarantine, transforms, gold
SQL, SCD2) on a caller-supplied `snowflake.connector` connection and persists the
result — the engine computes but does not persist non-Spark `table:` targets, so this
writes good rows to `<DOMAIN>.<table>` and rejected rows to `<DOMAIN>.QUARANTINE_<table>`.

In a Snowflake Notebook:

    from snowflake.snowpark.context import get_active_session
    from lakelogic.engines.snowflake import SnowflakeAdapter
    from snowflake.project.medallion import run_layer

    session = get_active_session()
    SnowflakeAdapter.set_shared_connection(session.connection)   # run on this session
    run_layer(session.connection, "<DATABASE>",
              "_contracts/<domain>/<system>/_system.yaml", "bronze")
"""
from __future__ import annotations

import os
from datetime import datetime, timezone


def _coerce_datetimes(df, cd):
    """write_pandas maps pandas datetimes to NUMBER (epoch), which breaks Gold's
    CAST/TRY_CAST to DATE/TIMESTAMP. Write date/timestamp fields as ISO strings so
    Snowflake stores VARCHAR and parses them correctly in downstream SQL."""
    import pandas as pd
    if df is None or not len(df):
        return df
    ftypes = {f["name"].upper(): str(f.get("type", "")).lower()
              for f in (cd.get("model", {}) or {}).get("fields", []) if f.get("name")}
    for col in df.columns:
        t = ftypes.get(str(col).upper(), "")
        is_dt = pd.api.types.is_datetime64_any_dtype(df[col])
        if t == "date":
            df[col] = pd.to_datetime(df[col], errors="coerce").dt.strftime("%Y-%m-%d")
        elif t in ("timestamp", "datetime") or is_dt:
            df[col] = pd.to_datetime(df[col], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def _writes_scd2_in_place(adapter) -> bool:
    """True when the installed Core's Snowflake adapter writes SCD2 history in place (it takes
    ``scd2=``). An older Core keeps the first-load-only path below."""
    import inspect

    try:
        return "scd2" in inspect.signature(adapter.write_in_place).parameters
    except (TypeError, ValueError):
        return False


def _apply_scd2_first_load(df, cd):
    """SCD2 effective-dating is normally applied by the engine's write/merge path, which
    is skipped for non-Spark table: targets — so effective_from/to/is_current arrive
    all-NULL. On a first load every row is the current version, so synthesise them."""
    if df is None or not len(df):
        return df
    write = cd.get("materialization", cd.get("write", {})) or {}
    if str(write.get("strategy", "")).lower() != "scd2":
        return df
    s = write.get("scd2", {}) or {}
    ef = (s.get("effective_from_field") or "effective_from").upper()
    et = (s.get("effective_to_field") or "effective_to").upper()
    cf = (s.get("current_flag_field") or "is_current").upper()
    sk = (s.get("surrogate_key") or "").upper()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    cols = {c.upper(): c for c in df.columns}
    if ef in cols: df[cols[ef]] = now
    # Open-ended high-date sentinel (valid timestamp string → VARCHAR, not an all-NULL
    # column write_pandas would mistype as NUMBER; year 9999 is fine for Snowflake).
    if et in cols: df[cols[et]] = "9999-12-31 23:59:59"
    if cf in cols: df[cols[cf]] = True
    if sk and sk in cols:
        # Surrogate key (normally computed by the engine's SCD2 write path, skipped here):
        # a stable hash of the business columns.
        import hashlib
        biz = [c for c in df.columns if c.upper() not in {ef, et, cf, sk} and not str(c).startswith("_")]
        # A missing value joins as "": pandas 3 leaves it a float NaN after astype(str), and the
        # join failed ("expected str instance, float found", 2026-11-02).
        df[cols[sk]] = df[biz].apply(
            lambda row: "|".join("" if v is None or v != v else str(v) for v in row), axis=1).map(
            lambda x: hashlib.md5(x.encode()).hexdigest())
    return df


#: The landing formats Snowflake's COPY INTO loads into the landing table. Every other OLC
#: format (xml, excel, pdf / image / docx documents, ...) is read locally by Core (_landing_route).
#: NDJSON / JSONL is TYPE = JSON without STRIP_OUTER_ARRAY: Snowflake reads one document per
#: line natively, and INFER_SCHEMA + MATCH_BY_COLUMN_NAME turn its top-level keys into columns
#: exactly as they do for json. LakeFreight's ndjson systems were refused outright (2026-12-10).
_FILE_FORMAT_SQL = {
    "csv": "TYPE = CSV PARSE_HEADER = TRUE FIELD_OPTIONALLY_ENCLOSED_BY = '\"' "
           "ERROR_ON_COLUMN_COUNT_MISMATCH = FALSE",
    "json": "TYPE = JSON STRIP_OUTER_ARRAY = TRUE",
    "ndjson": "TYPE = JSON",
    "jsonl": "TYPE = JSON",
    "parquet": "TYPE = PARQUET",
}


#: OLC ``encoding`` -> Snowflake ENCODING. Anything else is passed upper-cased.
_ENCODINGS = {
    "utf-8": "UTF8", "utf8": "UTF8", "utf8-lossy": "UTF8",
    "latin-1": "ISO-8859-1", "latin1": "ISO-8859-1", "iso-8859-1": "ISO-8859-1",
    "cp1252": "WINDOWS1252", "windows-1252": "WINDOWS1252",
    "utf-16": "UTF16", "utf-16le": "UTF16LE", "utf-16be": "UTF16BE",
}


def _sql_str(v):
    """A Snowflake string literal: backslash and quote escaped."""
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _csv_has_header(options):
    opts = options or {}
    v = opts.get("has_header", opts.get("header", True))
    if isinstance(v, str):
        v = v.strip().lower() not in ("false", "0", "no")
    return bool(v)


def _csv_file_format(options=None):
    """The csv COPY file format with the contract's ``source.options`` applied (OLC CsvOptions:
    ``delimiter``, ``has_header`` (alias ``header``), ``skip_rows``, ``encoding``, ``quote_char``,
    ``null_values``; plus ``escape`` / ``escape_char``). Before 2026-12-10 none were passed, so
    ``delimiter: "|"`` was parsed as comma-separated and every row was quarantined
    (LakeConform silver_alpha_delim_flow).

    With a header the columns are named from it (PARSE_HEADER); Snowflake refuses SKIP_HEADER
    beside PARSE_HEADER, so ``skip_rows`` applies only without a header (SKIP_HEADER = n).
    ``comment_prefix`` has no Snowflake equivalent and is not applied."""
    opts = options or {}
    delim = opts.get("delimiter", opts.get("sep"))
    quote = opts.get("quote_char", opts.get("quote", '"'))
    escape = opts.get("escape_char", opts.get("escape"))
    enc = opts.get("encoding")
    nulls = opts.get("null_values")
    parts = ["TYPE = CSV"]
    if _csv_has_header(opts):
        parts.append("PARSE_HEADER = TRUE")
    else:
        parts.append("PARSE_HEADER = FALSE")
        if opts.get("skip_rows"):
            parts.append(f"SKIP_HEADER = {int(opts['skip_rows'])}")
    if delim:
        delim = "\t" if str(delim).lower() in ("\\t", "tab") else str(delim)
        parts.append(f"FIELD_DELIMITER = {_sql_str(delim)}")
    if quote:
        parts.append(f"FIELD_OPTIONALLY_ENCLOSED_BY = {_sql_str(quote)}")
    if escape:
        parts.append(f"ESCAPE = {_sql_str(escape)}")
    if enc:
        key = str(enc).strip().lower()
        parts.append(f"ENCODING = {_sql_str(_ENCODINGS.get(key, str(enc).upper()))}")
        if key == "utf8-lossy":
            parts.append("REPLACE_INVALID_CHARACTERS = TRUE")
    if nulls:
        if isinstance(nulls, str):
            nulls = [nulls]
        parts.append("NULL_IF = (" + ", ".join(_sql_str(n) for n in nulls) + ")")
    parts.append("ERROR_ON_COLUMN_COUNT_MISMATCH = FALSE")
    return " ".join(parts)


def _file_format_sql(fmt, options=None):
    """The COPY / INFER_SCHEMA file format for ``fmt``; csv carries the source options."""
    return _csv_file_format(options) if fmt == "csv" else _FILE_FORMAT_SQL[fmt]


def _landing_route(fmt):
    """``"copy"`` when Snowflake loads the format (COPY INTO the landing table), else
    ``"local"``: the files are downloaded and Core's polars engine reads them (run_source),
    with the contract's ``source.options`` (``row_tag``, ``sheet_name``, ``header_row`` ...)
    applied by Core's own readers. Documents (pdf, image, docx) are read there by pdfplumber /
    easyocr, as they always were. xml and excel have no COPY file format that keeps their
    records as rows, so they go the documents' way (2026-12-10). No format means csv, as
    before."""
    fmt = (fmt or "csv").lower()
    return "copy" if fmt in _FILE_FORMAT_SQL else "local"


def _split_root(root):
    """``db.schema`` (any quoting) -> (DB, SCHEMA), upper-cased as Snowflake stores them."""
    parts = [p.strip('`"') for p in str(root).split(".") if p]
    if len(parts) != 2:
        raise ValueError(f"expected <database>.<schema>, got {root!r}")
    return parts[0].upper(), parts[1].upper()


def _stage_location(path):
    """``@stage/dir/**/*.csv`` -> (``@stage/dir``, ``.*[.]csv``); a plain folder has no pattern."""
    path = str(path)
    if "*" not in path:
        return path.rstrip("/"), None
    head, tail = path.split("*", 1)
    last = tail.rsplit("/", 1)[-1]
    ext = last.rsplit(".", 1)[-1] if "." in last else None
    return head.rstrip("/"), (f".*[.]{ext}" if ext else None)


def _stage_folder(loc):
    """A stage location as a FOLDER: ``<loc>/``. Snowflake matches a location as a key
    PREFIX, so ``@stage/claims/claim`` also read ``claims/claim_photo/*.jpg`` (INFER_SCHEMA
    and COPY failed on a jpg's "invalid UTF8") and ``partner_carriers/partner`` read
    ``partner_carriers/partner_status_api/`` (LakeFreight, 2026-12-10). Every statement that
    names a landing folder goes through here."""
    return str(loc).rstrip("/") + "/"


def _stage_to_table(conn, path, fmt, entity, options=None, fields=None):
    """Load the NEW files of a landing folder into the contract's landing table; return
    ``(table, rows_loaded)``.

    The table is permanent (``<stage database>.<stage schema>.LL_LANDING_<ENTITY>``), so
    ``COPY INTO`` skips every file Snowflake has already loaded into it (its load history,
    kept 64 days): a run processes what arrived since the last one, as Spark's
    ``available_now`` file stream does on Databricks and Fabric. A fresh temporary table per
    run re-read the whole folder every time, so an appending Bronze table gained every file
    again (2026-11-02). The table is emptied after a successful write (_clear_landing),
    with DELETE so the load history is kept. ``LAKELOGIC_RELOAD_LANDING=1`` reloads every file.

    The snowflake engine reads TABLES; landing is files. Every column is loaded as text — the
    bronze contract casts — matched to the header by name, so a reordered file still lands.
    csv ``options`` shape the file format, used by INFER_SCHEMA and COPY alike. A csv with
    ``has_header: false`` has no names to match: its columns are named from the model
    ``fields`` (by position, as OLC says) and COPY loads by position.
    """
    import os

    fmt = (fmt or "csv").lower()
    if fmt not in _FILE_FORMAT_SQL:
        raise ValueError(f"landing format {fmt!r} is not loaded by COPY on Snowflake "
                         f"({', '.join(sorted(_FILE_FORMAT_SQL))}); it is read locally")
    loc, pattern = _stage_location(path)
    folder = _stage_folder(loc)
    stage = loc.lstrip("@").split("/", 1)[0]                # DB.SCHEMA.STAGE
    home = stage.rsplit(".", 1)[0] if stage.count(".") == 2 else None
    name = "LL_LANDING_" + "".join(ch if ch.isalnum() else "_" for ch in str(entity)).upper()
    table = f"{home}.{name}" if home else name
    reload = os.environ.get("LAKELOGIC_RELOAD_LANDING", "").strip().lower() in ("1", "true", "yes")
    cur = conn.cursor()
    try:
        cur.execute(f"CREATE OR REPLACE TEMPORARY FILE FORMAT {name}_FF {_file_format_sql(fmt, options)}")
        cols = [r[0] for r in cur.execute(
            f"SELECT COLUMN_NAME FROM TABLE(INFER_SCHEMA(LOCATION => '{folder}', FILE_FORMAT => '{name}_FF'))"
        ).fetchall()]
        if not cols:
            raise FileNotFoundError(f"no {fmt} files under {folder}")
        by_position = fmt == "csv" and not _csv_has_header(options)
        if by_position and fields:
            # INFER_SCHEMA names a headerless file's columns c1..cn; the model names them.
            cols = list(fields)[:len(cols)] + cols[len(fields):]
        coldefs = ", ".join(f'"{c.upper()}" VARCHAR' for c in cols)
        cur.execute(f"CREATE TABLE IF NOT EXISTS {table} ({coldefs})")
        have = {d[0] for d in cur.execute(f"SELECT * FROM {table} LIMIT 0").description}
        for c in cols:
            if c.upper() not in have:
                cur.execute(f'ALTER TABLE {table} ADD COLUMN "{c.upper()}" VARCHAR')
        if reload:
            cur.execute(f"TRUNCATE TABLE {table}")
        if by_position:
            # MATCH_BY_COLUMN_NAME needs PARSE_HEADER; a headerless file loads by position.
            target = ", ".join(f'"{c.upper()}"' for c in cols)
            copy = (f"COPY INTO {table} ({target}) FROM '{folder}' "
                    f"FILE_FORMAT = (FORMAT_NAME = '{name}_FF') ON_ERROR = CONTINUE")
        else:
            copy = (f"COPY INTO {table} FROM '{folder}' FILE_FORMAT = (FORMAT_NAME = '{name}_FF') "
                    "MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE ON_ERROR = CONTINUE")
        if pattern:
            copy += f" PATTERN = '{pattern}'"
        if reload:
            copy += " FORCE = TRUE"
        cur.execute(copy)
        # Rows waiting: this run's new files, plus any a failed run left behind (retried now).
        waiting = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        cur.close()
    return table, int(waiting or 0)


def _clear_landing(conn, table):
    """Empty a landing table once its rows are written. DELETE, not TRUNCATE: TRUNCATE also
    clears the table's load history, and every file loaded again on the next run (2026-11-02)."""
    if table:
        cur = conn.cursor()
        try:
            cur.execute(f"DELETE FROM {table}")
        finally:
            cur.close()


def _stage_to_local(conn, path):
    """Download a stage folder's files to a local temp dir; return the local glob.

    The GET names the folder with its trailing slash (_stage_folder), so a sibling folder
    sharing the name as a prefix is not downloaded with it (2026-12-10)."""
    import calendar
    import hashlib
    import os
    import shutil
    import tempfile
    from datetime import datetime

    loc, _pattern = _stage_location(path)
    # ONE folder per stage location, not a new random one per run (2026-12-11): the path is in
    # every document row's `file_path`, the documents' key, so a new folder each run gave the
    # same document a new key and silver added it again. Emptied first, so a file removed
    # from the stage is not read from an earlier download.
    local = os.path.join(tempfile.gettempdir(), "ll_landing", hashlib.sha1(loc.encode()).hexdigest()[:16])
    shutil.rmtree(local, ignore_errors=True)
    os.makedirs(local, exist_ok=True)
    folder = _stage_folder(loc)
    cur = conn.cursor()
    try:
        cur.execute(f"GET '{folder}' 'file://{local}/'")
        listed = cur.execute(f"LIST '{folder}'").fetchall()
    finally:
        cur.close()
    # GET stamps every file with the download time, so Core's incremental check (new files by
    # modified time) took every file as new on every run and an appending bronze table loaded
    # them again. Each file gets the stage's last_modified back.
    for row in listed:
        name, modified = str(row[0]), row[3] if len(row) > 3 else None
        if not modified:
            continue
        try:
            ts = calendar.timegm(datetime.strptime(str(modified), "%a, %d %b %Y %H:%M:%S %Z").timetuple())  # noqa: DTZ007  GMT
        except ValueError:
            continue
        for root, _dirs, files in os.walk(local):
            for f in files:
                full = os.path.join(root, f)
                rel = os.path.relpath(full, local).replace("\\", "/")
                if name.endswith("/" + rel) or name == rel:
                    os.utime(full, (ts, ts))
    tail = str(path)[len(loc):].lstrip("/") or "**/*"
    return os.path.join(local, tail).replace("\\", "/")


def _write_frame(conn, frame, db, schema, table, strategy, keys, cd, contract):
    """Write a frame read on the driver (files read locally: xlsx, fixed width, documents) by
    the contract's strategy. It was always ``write_pandas(overwrite=True)``, so an appending
    bronze table kept only the last run's rows and quarantine only the last run's rejects
    (conformance, 2026-12-11). The frame lands in a staging table and Core's
    ``write_in_place`` appends, overwrites, merges or closes SCD2 versions from there."""
    from lakelogic.engines.snowflake import SnowflakeAdapter
    from snowflake.connector.pandas_tools import write_pandas

    strategy = (strategy or "append").lower()
    target = f'"{db}"."{schema}"."{table}"'
    adapter = SnowflakeAdapter(contract)
    if strategy == "scd2" and not _writes_scd2_in_place(adapter):
        frame = _apply_scd2_first_load(frame, cd)
        write_pandas(conn, frame, table_name=table, schema=schema, database=db,
                     auto_create_table=True, overwrite=True, quote_identifiers=False)
        return
    stage = f"{table}__LL_FRAME"
    write_pandas(conn, frame, table_name=stage, schema=schema, database=db,
                 auto_create_table=True, overwrite=True, quote_identifiers=False)
    try:
        sql, cols = _stamped(conn, f'"{db}"."{schema}"."{stage}"', cd)
        extra = {}
        if strategy == "scd2":
            extra["scd2"] = ((cd.get("materialization") or cd.get("write") or {}).get("scd2")) or {}
        adapter.write_in_place(conn, sql, target, strategy, merge_keys=keys, columns=cols, **extra)
    finally:
        cur = conn.cursor()
        try:
            cur.execute(f'DROP TABLE IF EXISTS "{db}"."{schema}"."{stage}"')
        finally:
            cur.close()


def _stamped(conn, table, cd):
    """SELECT over a result table that writes the way the frame path does: dates and timestamps
    as ISO text (_coerce_datetimes) and the engine's load time when the row has none
    (_stamp_load_time). Downstream layers read these tables as they always have."""
    from lakelogic.core.constants import META_PROCESSED_AT
    from snowflake.connector.constants import FIELD_ID_TO_NAME

    cur = conn.cursor()
    try:
        cur.execute(f"SELECT * FROM {table} LIMIT 0")
        desc = list(cur.description)
    finally:
        cur.close()
    from lakelogic.engines.snowflake import _column_type

    out, cols = [], []
    for d in desc:
        kind = FIELD_ID_TO_NAME.get(d[1], "")
        if kind == "DATE":
            out.append(f"TO_VARCHAR(\"{d[0]}\", 'YYYY-MM-DD') AS \"{d[0]}\"")
            cols.append((d[0], "VARCHAR"))
        elif kind.startswith("TIMESTAMP"):
            out.append(f"TO_VARCHAR(\"{d[0]}\", 'YYYY-MM-DD HH24:MI:SS') AS \"{d[0]}\"")
            cols.append((d[0], "VARCHAR"))
        else:
            out.append(f'"{d[0]}"')
            cols.append((d[0], _column_type(d)))
    if META_PROCESSED_AT.upper() not in {d[0].upper() for d in desc}:
        out.append(f"TO_VARCHAR(CURRENT_TIMESTAMP(), 'YYYY-MM-DD HH24:MI:SS') AS {META_PROCESSED_AT.upper()}")
        cols.append((META_PROCESSED_AT.upper(), "VARCHAR"))
    # The columns too, so the write does not look them up again.
    return f"SELECT {', '.join(out)} FROM {table}", cols


def _stamp_load_time(df):
    """Every written row carries the engine's load time (`_lakelogic_processed_at`), as the Spark
    write path stamps it on Databricks and Fabric. Silver deduplicates on it (latest wins), so a
    bronze table without it fails silver (live run 2026-10-18: invalid identifier
    '_LAKELOGIC_PROCESSED_AT'). An existing value is kept: it is the original load time."""
    from lakelogic.core.constants import META_PROCESSED_AT

    if df is None or not len(df):
        return df
    if META_PROCESSED_AT.upper() not in {str(c).upper() for c in df.columns}:
        df[META_PROCESSED_AT] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return df


def quality_verdict(proc, good, quarantined):
    """``(run status, run-log outcome, error)`` for a contract that ran, judged by its rejected rows.

    The same rules as LakeLogic's pipeline runner on Databricks, Fabric, Glue and Dataproc:

    - ``quarantine.fail_on_quarantine`` (the system file or the contract): one rejected row fails it;
    - always: more rows rejected than kept, or every row rejected, fails it.

    The rows are already written when this is asked: good ones in the table, rejected ones in
    quarantine with their reasons. This runtime calls the processor directly, so until 2026-12-12
    it checked neither, and a load that kept 6 of 200 rows passed."""
    if not quarantined:
        return "ok", "success", None
    setting = getattr(getattr(proc, "contract", None), "quarantine", None)
    total = good + quarantined
    if getattr(setting, "fail_on_quarantine", False):
        msg = f"{quarantined} of {total} rows were rejected, and fail_on_quarantine is on"
        return f"failed: {msg}", "failed", ValueError(msg)
    if quarantined > good:
        msg = (f"all {total} rows were rejected" if not good
               else f"{quarantined} of {total} rows were rejected, more than were kept")
        return f"failed: {msg}; the quarantine table has the reasons", (
            "mostly_quarantined" if good else "all_rows_quarantined"), None
    return "ok", "success", None


def _log_run(proc, error, log=print, good=0, quarantined=0):
    """One run-log row per contract, as LakeLogic's pipeline runner writes on Databricks and
    Fabric: this runtime calls the processor directly, so without it the domain's
    LAKELOGIC.lakelogic_run_log stayed empty (live run 2026-10-18). Core's own writer, so the
    row has the same columns everywhere. A log that cannot be written never fails the run."""
    report = getattr(proc, "last_report", None) if proc is not None else None
    if not report:
        return
    try:
        from lakelogic.core.run_log import capture_failure, write_run_log

        if error is not None:
            report["status"] = "failed"
            report.update(capture_failure(error))
        else:
            # The runner's own mapping (succeeded / partial when every row was quarantined),
            # so a Snowflake row means what a Databricks or Fabric row means.
            from lakelogic.pipeline.runner import run_log_status

            outcome = quality_verdict(proc, good, quarantined)[1]
            report["status"] = run_log_status(outcome)
            if outcome == "all_rows_quarantined":
                report["all_rows_quarantined"] = True
        write_run_log(report, proc.contract, engine_name=proc.engine_name,
                      run_log_mode=getattr(proc, "_run_log_mode", None))
    except Exception as exc:  # noqa: BLE001 - logging must not fail the pipeline
        log(f"    (run log not written: {str(exc)[:160]})")


def _judged(proc, entity, layer, good, quarantined, log):
    """The contract's run status after its rows are written; printed when it failed, and logged."""
    status, _outcome, rejected = quality_verdict(proc, good, quarantined)
    if status != "ok":
        log(f"    {entity:<42} {layer:<7} FAILED{status[6:]}")
    _log_run(proc, rejected, log, good=good, quarantined=quarantined)
    return status


def _topo(contracts):
    """Order contracts within a layer by intra-layer depends_on (entity names)."""
    by_entity = {c.entity: c for c in contracts}
    ordered, seen = [], set()

    def visit(c):
        if c.entity in seen:
            return
        seen.add(c.entity)
        for dep in (c.depends_on or []):
            if dep in by_entity:
                visit(by_entity[dep])
        ordered.append(c)

    for c in contracts:
        visit(c)
    return ordered


#: Worker sessions kept between layers (and systems) of one run; see run_layer.
import atexit as _atexit
import threading as _threading

_SESSIONS: list = []
_SESSIONS_LOCK = _threading.Lock()
_CAN_CONNECT: dict = {}


@_atexit.register
def _close_sessions():
    for c in _SESSIONS:
        try:
            c.close()
        except Exception:  # noqa: BLE001
            pass


def _container_connect():
    """A new session from inside Snowflake: a notebook on the container runtime runs as a
    service, which is given a login token at /snowflake/session/token."""
    import snowflake.connector

    with open("/snowflake/session/token") as f:
        token = f.read()
    return snowflake.connector.connect(
        host=os.environ["SNOWFLAKE_HOST"], account=os.environ["SNOWFLAKE_ACCOUNT"],
        authenticator="oauth", token=token, port=os.environ.get("SNOWFLAKE_PORT", 443),
        protocol="https")


def _can_connect(new_conn, log):
    """Whether worker sessions can be opened here; if not, the layer runs one contract at a time.
    Asked once per process."""
    if new_conn in _CAN_CONNECT:
        return _CAN_CONNECT[new_conn]
    try:
        new_conn().close()
        _CAN_CONNECT[new_conn] = True
    except Exception as exc:  # noqa: BLE001
        log(f"    (contracts run one at a time: no extra session available: {str(exc)[:120]})")
        _CAN_CONNECT[new_conn] = False
    return _CAN_CONNECT[new_conn]


def run_layer(conn, database, sys_yaml, layer, log=print, environment="dev", connect=None):
    """Run + persist a single medallion layer for one system on `conn`.

    Returns a list of (entity, status, good_count, quarantined_count) tuples.
    """
    from lakelogic.core.processor import DataProcessor
    from lakelogic.core.registry import DomainRegistry, table_root
    from lakelogic.engines.snowflake import SnowflakeAdapter

    SnowflakeAdapter.set_shared_connection(conn)   # engine runs on the caller's session
    reg = DomainRegistry.from_yaml(str(sys_yaml), environment=environment, storage_mode="catalog")
    results = []
    # One session per worker: the engine's temp views are session-wide (see _worker_conn).
    new_conn = connect or _container_connect
    import threading
    _tl = threading.local()
    cur = conn.cursor()
    try:
        wh, cdb, csch = cur.execute("SELECT CURRENT_WAREHOUSE(), CURRENT_DATABASE(), CURRENT_SCHEMA()").fetchone()
    finally:
        cur.close()

    def _worker_conn():
        c = getattr(_tl, "c", None)
        if c is None:
            with _SESSIONS_LOCK:
                c = _SESSIONS.pop() if _SESSIONS else None
            if c is None:
                c = new_conn()
                for q in ([f"USE WAREHOUSE {wh}"] if wh else []) + ([f'USE DATABASE "{cdb}"'] if cdb else [])                         + ([f'USE SCHEMA "{cdb}"."{csch}"'] if cdb and csch else []):
                    c.cursor().execute(q)
            _tl.c = c
            opened.append(c)
        SnowflakeAdapter.set_shared_connection(c, this_thread=True)
        return c

    opened = []

    def _one(rc):
        conn = _worker_conn() if parallel else outer_conn
        results = []
        cd = rc.contract_dict or {}
        info = cd.get("info", {})
        table = (info.get("table_name") or rc.entity)
        # Where this layer's tables live, from the registry: `<DB>.<DOMAIN>` (one database) or
        # `<PREFIX>_<DOMAIN>.<LAYER>` (a database per domain). `database` is the fallback.
        root = table_root(reg.storage, layer)
        db, schema = _split_root(root) if root else (database, (info.get("domain") or "").upper())
        q_root = getattr(reg.storage, "quarantine_root", None)
        q_db, q_schema = _split_root(q_root) if q_root else (db, schema)
        src = cd.get("source", {}) or {}
        source_ref = src.get("path", "")
        engine = "snowflake"
        if cd.get("external_logic"):
            # ROWS FROM ITS OWN GENERATOR (the date dimension). Its source is a landing seed
            # folder, which Snowflake has no volume for; the generator replaces the input rows
            # anyway, so it starts from zero rows carrying the model's columns.
            import pandas as _pd

            fields = (cd.get("model") or {}).get("fields") or []
            source_ref = _pd.DataFrame(columns=[f["name"] for f in fields])
        proc = None
        landing = None
        read_files = False
        try:
            fmt = str(src.get("format") or "").lower()
            if isinstance(source_ref, str) and source_ref.startswith("@"):
                if _landing_route(fmt) == "local":
                    # Documents, xml, excel: downloaded, then READ by Core (run_source below).
                    source_ref, engine, read_files = _stage_to_local(conn, source_ref), "polars", True
                else:
                    fields = [f.get("name") for f in ((cd.get("model") or {}).get("fields") or [])
                              if isinstance(f, dict) and f.get("name")]
                    landing, waiting = _stage_to_table(conn, source_ref, fmt, rc.entity,
                                                       src.get("options") or {}, fields)
                    if not waiting:
                        log(f"    {rc.entity:<42} {layer:<7} no new files")
                        results.append((rc.entity, "ok", 0, 0))
                        return results[0]
                    source_ref = landing
            proc = DataProcessor(cd, engine=engine)
            strategy = str(((cd.get("materialization") or cd.get("write") or {}).get("strategy")) or "append").lower()
            adapter = getattr(proc, "adapter", None)
            in_place = engine == "snowflake" and hasattr(adapter, "write_in_place") and (
                strategy != "scd2" or _writes_scd2_in_place(adapter))
            if in_place:
                # Results stay in Snowflake and are counted there: written below, never read here.
                adapter.keep_results_in_warehouse = True
                # An incremental source reads only what is newer than this target's latest.
                adapter.incremental_target = f'"{db}"."{schema}"."{table.upper()}"'
            # A local path goes to run_source, which reads the files. `run` takes a FRAME:
            # handed the path string, Core's extraction hook iterated its characters as rows
            # and `dict(row)` raised "dictionary update sequence element #0 has length 1; 2 is
            # required" on every pdf / image contract (LakeFreight, 2026-12-10).
            good, bad = proc.run_source(source_ref) if read_files else proc.run(source_ref)
            if in_place and getattr(adapter, "good_table", None):
                # IN PLACE: the results are already tables in this session. Written by the
                # contract's own strategy (append / overwrite / merge on its primary key), and
                # rejected rows appended to quarantine. The rows used to come to the driver and
                # go back through write_pandas(overwrite=True): seven statements a table, and
                # every strategy turned into an overwrite (2026-11-02).
                counts = getattr(adapter, "deferred_counts", None) or {}
                ng = int(counts.get("good", 0 if good is None else len(good)))
                nb = int(counts.get("bad", 0 if bad is None else len(bad)))
                if ng:
                    sql, cols = _stamped(conn, adapter.good_table, cd)
                    extra = {}
                    if strategy == "scd2":
                        # Core 2.11.2+: closes the changed row and inserts the next version. Before,
                        # every run rebuilt the dimension from the latest batch (no version 2 ever).
                        extra["scd2"] = ((cd.get("materialization") or cd.get("write") or {}).get("scd2")) or {}
                    adapter.write_in_place(conn, sql, f'"{db}"."{schema}"."{table.upper()}"', strategy,
                                           merge_keys=list(cd.get("primary_key") or []), columns=cols, **extra)
                if nb:
                    _qname = str(getattr(reg.storage, "quarantine_table_name", None) or "quarantine_{table}")
                    sql, cols = _stamped(conn, adapter.bad_table, cd)
                    adapter.write_in_place(conn, sql,
                                           f'"{q_db}"."{q_schema}"."{_qname.format(table=table, domain=schema.lower()).upper()}"',
                                           "append", columns=cols)
                log(f"    {rc.entity:<42} {layer:<7} good={ng:<6} quarantined={nb}")
                _clear_landing(conn, landing)
                results.append((rc.entity, _judged(proc, rc.entity, layer, ng, nb, log), ng, nb))
                return results[0]
            if engine == "polars":
                good = None if good is None else good.to_pandas()
                bad = None if bad is None else bad.to_pandas()
            good = _coerce_datetimes(good, cd)
            good = _stamp_load_time(good)
            ng = 0 if good is None else len(good)
            nb = 0 if bad is None else len(bad)
            if ng:
                # Unquoted, so the columns fold to UPPER like every other Snowflake name and
                # the next layer's contract (lowercase) matches them.
                _write_frame(conn, good, db, schema, table.upper(), strategy,
                             list(cd.get("primary_key") or []), cd, proc.contract)
            if nb:
                # Rejected rows sit in the DOMAIN schema as quarantine_<table> (every platform),
                # appended like the in-place path's.
                _qname = str(getattr(reg.storage, "quarantine_table_name", None) or "quarantine_{table}")
                _write_frame(conn, bad, q_db, q_schema,
                             _qname.format(table=table, domain=schema.lower()).upper(), "append", [], cd,
                             proc.contract)
            log(f"    {rc.entity:<42} {layer:<7} good={ng:<6} quarantined={nb}")
            _clear_landing(conn, landing)
            results.append((rc.entity, _judged(proc, rc.entity, layer, ng, nb, log), ng, nb))
        except Exception as e:
            log(f"    {rc.entity:<42} {layer:<7} FAILED: {str(e)[:180]}")
            results.append((rc.entity, f"failed: {str(e)[:180]}", 0, 0))
            _log_run(proc, e, log)
        return results[0]

    # Contracts that do not depend on each other within the layer run at the same time, on
    # the one session. Each statement costs ~0.3 s whatever the row count, so run one by one a
    # 9-contract layer took ~65 s; in waves it takes about as long as its slowest contract.
    contracts = _topo(reg.get_active_contracts(layer=layer))
    names = {c.entity for c in contracts}
    level = {}
    for c in contracts:  # _topo order: a contract's dependencies come before it
        level[c.entity] = 1 + max([level[d] for d in (c.depends_on or []) if d in names] or [-1])
    # No cap by default (owner, 2026-12-11): a wave's tables all start, and the warehouse queues
    # what it cannot run yet. LAKELOGIC_PARALLEL_CONTRACTS still sets one (1 = one at a time).
    cap = os.environ.get("LAKELOGIC_PARALLEL_CONTRACTS", "")
    workers = max(1, int(cap)) if cap.strip() else max(1, len(contracts))
    outer_conn = conn
    parallel = workers > 1 and new_conn is not None and _can_connect(new_conn, log)
    from concurrent.futures import ThreadPoolExecutor
    results = []
    for wave in sorted(set(level.values())):
        batch = [c for c in contracts if level[c.entity] == wave]
        if not parallel:
            results += [_one(c) for c in batch]
            continue
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(batch)))) as pool:
            results += list(pool.map(_one, batch))
    # Back to the pool for the next layer: opening and setting up a session per worker per
    # layer was ~80 statements a system (2026-11-02). Closed when the process ends.
    with _SESSIONS_LOCK:
        _SESSIONS.extend(opened)
    return results
