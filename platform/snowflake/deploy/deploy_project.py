#!/usr/bin/env python
"""Deploy this LakeLogic project as a native Snowflake project, from the GENERATED files.

Two steps (``--step``; the default runs both):

  prerequisites  once per environment, by an administrator: the warehouse, the compute pool, the
                 database, the Git API integration (an account-level object) and the GIT
                 REPOSITORY; with SNOWFLAKE_CI_ROLE set, hands that role what the app step needs
  app            every deploy, and the only step CI runs: fetch the repository, then every task
                 file under tasks/<group>/ (admin, data, monitor, privacy, test), in that order;
                 (--run) EXECUTE TASK on the mesh root

Nothing here names a system: the task files are generated from the contracts, and the object
names come from deploy/project.json (generated from the project's deployment target in
LakeLogic Deliver, one entry per environment) unless overridden in deploy/.env. Credentials are
read from the environment / deploy/.env only — never stored.

Usage:  python deploy/deploy_project.py [--step prerequisites|app] [--env dev] [--branch main] [--run]

Sign-in, in this order: SNOWFLAKE_AUTHENTICATOR=WORKLOAD_IDENTITY with SNOWFLAKE_OIDC_TOKEN (a CI
job's own OIDC token: no key stored), SNOWFLAKE_PRIVATE_KEY (a PEM key's text, for a CI secret),
SNOWFLAKE_PRIVATE_KEY_PATH, then SNOWFLAKE_PASSWORD.

SNOWFLAKE_CI_ROLE (prerequisites only): the role CI deploys as. It is given the database, its
schemas and the Git repository, and USAGE on the warehouse, compute pool and integration, so the
app step needs no account-level privilege.

Optional in deploy/.env: SNOWFLAKE_PYPI_INTEGRATION=<external access integration> so task runs
can install LakeLogic from PyPI.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GROUP_ORDER = ["admin", "data", "monitor", "privacy", "test"]


def load_env() -> None:
    envf = Path(__file__).with_name(".env")
    if envf.exists():
        for line in envf.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.split("#")[0].strip())


def connect(database=None):
    import snowflake.connector

    p = {"account": os.getenv("SNOWFLAKE_ACCOUNT"), "user": os.getenv("SNOWFLAKE_USER"),
         "role": os.getenv("SNOWFLAKE_ROLE"), "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE")}
    key_path = os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH")
    key_text = os.getenv("SNOWFLAKE_PRIVATE_KEY", "").strip()
    oidc = (os.getenv("SNOWFLAKE_AUTHENTICATOR") or "").upper() == "WORKLOAD_IDENTITY"
    if oidc:
        # Workload identity federation: the service user trusts this CI job's issuer and subject.
        token = (os.getenv("SNOWFLAKE_OIDC_TOKEN") or "").strip()
        if not token:
            sys.exit("SNOWFLAKE_AUTHENTICATOR=WORKLOAD_IDENTITY needs SNOWFLAKE_OIDC_TOKEN (the CI job's OIDC token)")
        p.update(authenticator="WORKLOAD_IDENTITY", workload_identity_provider="OIDC", token=token)
    elif key_text or key_path:
        from cryptography.hazmat.primitives import serialization

        pk = serialization.load_pem_private_key(
            pem_bytes(key_text) if key_text else Path(key_path).read_bytes(),
            password=(os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE") or "").encode() or None)
        p["private_key"] = pk.private_bytes(
            encoding=serialization.Encoding.DER, format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption())
    else:
        p["password"] = os.getenv("SNOWFLAKE_PASSWORD")
    if database:
        p["database"] = database
    missing = [k for k in ["account", "user"] + ([] if (oidc or key_text or key_path) else ["password"]) if not p.get(k)]
    if missing:
        sys.exit(f"Missing {', '.join('SNOWFLAKE_' + m.upper() for m in missing)} - set them in deploy/.env")
    return snowflake.connector.connect(**{k: v for k, v in p.items() if v})


def pem_bytes(text):
    """A PEM key from a CI secret: its text, or its base64 (Azure DevOps variables are one line)."""
    if text.startswith("-----"):
        return text.encode()
    import base64

    return base64.b64decode(text)


def run(cur, stmt):
    head = next((l for l in stmt.strip().splitlines() if l.strip()), "")
    print(f"  -> {head[:100]}")
    cur.execute(stmt)


def sql_statements(text):
    """Executable statements from a .sql file (-- comments stripped)."""
    lines = []
    for l in text.splitlines():
        i = l.find("--")
        lines.append(l[:i] if i != -1 else l)
    for stmt in "\n".join(lines).split(";"):
        if stmt.strip():
            yield stmt.strip()


def render(text, names):
    """Fill the task files' {{DB}} / {{WH}} / {{POOL}} / {{REPO}} / {{BRANCH}} / {{ENV}} placeholders."""
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: names.get(m.group(1), m.group(0)), text)


def _listed(value):
    """A DESC INTEGRATION list ('a,b' or '[a, b]') as its items."""
    return [v.strip().strip("'\"") for v in (value or "").strip("[]").split(",") if v.strip().strip("'\"")]


def _secret_name(name):
    """A secret name from DESC INTEGRATION, re-quoted: it reports "pipeline" without quotes."""
    parts = name.split(".")
    if len(parts) == 3 and parts[1].islower() and not parts[1].startswith('"'):
        return f'{parts[0]}."{parts[1]}".{parts[2]}'
    return name


def ensure_git_integration(cur, integration, prefix, secret):
    """The Git API integration is one per ACCOUNT, shared by every environment. It is created
    once and then ALTERed to add this environment's prefix and secret: CREATE OR REPLACE per
    environment dropped the USAGE the previous environment's CI role was granted (and that
    environment's secret), live 2026-12-07."""
    try:
        cur.execute(f"DESC INTEGRATION {integration}")
        props = {r[0]: r[2] for r in cur.fetchall()}
    except Exception:
        props = None
    if not props:
        clause = f" ALLOWED_AUTHENTICATION_SECRETS = ({secret})" if secret else ""
        run(cur, f"CREATE API INTEGRATION {integration} API_PROVIDER = git_https_api "
                 f"API_ALLOWED_PREFIXES = ('{prefix}'){clause} ENABLED = TRUE")
        return
    prefixes = _listed(props.get("API_ALLOWED_PREFIXES"))
    secrets = [_secret_name(s) for s in _listed(props.get("ALLOWED_AUTHENTICATION_SECRETS"))]
    if prefix not in prefixes:
        prefixes.append(prefix)
    if secret and secret.replace('"', "").upper() not in {s.replace('"', "").upper() for s in secrets}:
        secrets.append(secret)
    sets = ["API_ALLOWED_PREFIXES = (" + ", ".join(f"'{p}'" for p in prefixes) + ")"]
    if secrets:
        sets.append("ALLOWED_AUTHENTICATION_SECRETS = (" + ", ".join(secrets) + ")")
    run(cur, f"ALTER API INTEGRATION {integration} SET {' '.join(sets)} ENABLED = TRUE")


def with_external_access(stmt, eai):
    """Add the PyPI integration to a notebook run. EXECUTE NOTEBOOK PROJECT is always the
    statement's last clause (a task's body), so the clause goes on the end."""
    if eai and "EXECUTE NOTEBOOK PROJECT" in stmt and "EXTERNAL_ACCESS_INTEGRATIONS" not in stmt:
        return f"{stmt} EXTERNAL_ACCESS_INTEGRATIONS = ({eai})"
    return stmt


def task_files():
    """tasks/<group>/*.sql in the layout's group order; within a group, operational files first."""
    out = []
    for group in GROUP_ORDER:
        out += sorted((REPO / "tasks" / group).glob("*.sql"), key=lambda p: (not p.name.startswith("_"), p.name))
    # Setup first: it creates the notebooks every other task runs.
    return sorted(out, key=lambda p: p.name != "_setup.sql")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=["all", "prerequisites", "app"], default="all",
                    help="prerequisites: once, by an administrator; app: every deploy (what CI runs)")
    ap.add_argument("--branch", default="main")
    ap.add_argument("--run", action="store_true", help="EXECUTE TASK on the mesh root after deploy")
    ap.add_argument("--env", default=None,
                    help="Environment from deploy/project.json 'environments' (default: the first)")
    args = ap.parse_args()
    load_env()
    project = json.loads((REPO / "deploy" / "project.json").read_text(encoding="utf-8"))
    if args.env:
        envs = project.get("environments") or {}
        if args.env not in envs:
            sys.exit(f"No deployment target for environment {args.env!r} "
                     f"(set: {', '.join(envs) or 'none'}). Set it in LakeLogic Deliver.")
        project = envs[args.env]
    env_name = args.env or project.get("environment") or next(iter(project.get("environments") or {"dev": 0}))
    names = {
        "DB": (os.getenv("SNOWFLAKE_DATABASE") or "").strip() or project["database"],
        "WH": (os.getenv("SNOWFLAKE_WAREHOUSE") or "").strip() or project["warehouse"],
        "POOL": (os.getenv("SNOWFLAKE_COMPUTE_POOL") or "").strip() or project["compute_pool"],
        "REPO": project["git_repository"],
        # A branch with `/` in its name (`feat/x`) must be double-quoted in a repository path:
        # `/branches/"feat/x"/...`. Unquoted, Snowflake reads `feat` as the branch (2026-11-01).
        "BRANCH": f'"{args.branch}"' if "/" in args.branch else args.branch,
        # The environment every task passes its notebook (its _system.yaml environments key).
        "ENV": env_name,
    }
    conn = connect()
    cur = conn.cursor()
    if args.step in ("all", "prerequisites"):
        prerequisites(cur, project, names)
    if args.step in ("all", "app"):
        app(cur, names, args.run)
    conn.commit()
    print("Prerequisites done. Deploy with --step app." if args.step == "prerequisites"
          else "Deployed. Snowsight -> Monitoring -> Task History for runs.")


def repo_prefix(repo_url):
    """The allowed prefix for the Git API integration: the host and the owner (GitHub, GitLab,
    Bitbucket) or organization (Azure DevOps). Snowflake fetches from any of them over HTTPS."""
    m = re.match(r"(https://[^/]+/[^/]+)/", repo_url)
    if not m:
        sys.exit("Set REPO_URL=https://<host>/<owner>/<repo> in deploy/.env (GITHUB_REPO_URL also works)")
    return m.group(1)


def prerequisites(cur, project, names):
    """Once per environment, by an administrator: the API integration needs CREATE INTEGRATION on
    the account, which a CI role should not hold."""
    integration = project["git_api_integration"]
    repo_url = (os.getenv("REPO_URL") or os.getenv("GITHUB_REPO_URL") or "").strip()
    prefix = repo_prefix(repo_url)
    git_user = (os.getenv("GIT_USER") or os.getenv("GITHUB_USER") or "").strip()
    pat = (os.getenv("GIT_PAT") or os.getenv("GITHUB_PAT") or "").strip()
    db = names["DB"]
    # The warehouse the notebooks and tasks run on. bootstrap.sql created it by hand once, so a
    # deploy to a fresh account failed creating the first notebook (2026-11-01).
    run(cur, f"CREATE WAREHOUSE IF NOT EXISTS {names['WH']} WAREHOUSE_SIZE = XSMALL "
             "AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE")
    # The pool the notebooks run on. Creating one needs CREATE COMPUTE POOL on the account, so it
    # is a prerequisite: the app step used to create it and failed under a CI role (2026-12-07).
    run(cur, f"CREATE COMPUTE POOL IF NOT EXISTS {names['POOL']} MIN_NODES = 1 MAX_NODES = 8 "
             "INSTANCE_FAMILY = CPU_X64_XS AUTO_SUSPEND_SECS = 300 INITIALLY_SUSPENDED = TRUE")
    run(cur, f"CREATE DATABASE IF NOT EXISTS {db}")
    # A database per domain: the CI role holds no account privilege, so it cannot create them.
    for suffix in project.get("domain_databases") or []:
        run(cur, f"CREATE DATABASE IF NOT EXISTS {db}_{suffix}")
    run(cur, f"USE DATABASE {db}")
    run(cur, 'CREATE SCHEMA IF NOT EXISTS "pipeline"')
    run(cur, 'USE SCHEMA "pipeline"')
    if git_user and pat:
        print("  -> CREATE OR REPLACE SECRET GIT_PAT (value not printed)")
        cur.execute(f"CREATE OR REPLACE SECRET GIT_PAT TYPE=PASSWORD USERNAME='{git_user}' PASSWORD='{pat}'")
        secret = f'{db}."pipeline".GIT_PAT'
        ensure_git_integration(cur, integration, prefix, secret)
        run(cur, f"CREATE OR REPLACE GIT REPOSITORY {names['REPO']} API_INTEGRATION = {integration} "
                 f"GIT_CREDENTIALS = {secret} ORIGIN = '{repo_url}'")
    else:
        ensure_git_integration(cur, integration, prefix, None)
        run(cur, f"CREATE OR REPLACE GIT REPOSITORY {names['REPO']} API_INTEGRATION = {integration} "
                 f"ORIGIN = '{repo_url}'")
    ci_role = (os.getenv("SNOWFLAKE_CI_ROLE") or "").strip()
    if ci_role:
        grant_ci_role(cur, ci_role, names, integration, project.get("domain_databases") or [])


def grant_ci_role(cur, role, names, integration, domain_databases=()):
    """What the app step needs, and no account-level privilege. Owning the database alone is not
    enough: the "pipeline" schema and the Git repository keep the owner that created them, so the
    app step could not even USE SCHEMA "pipeline" (found live, 2026-12-07)."""
    db = names["DB"]
    for owned in [db] + [f"{db}_{suffix}" for suffix in domain_databases]:
        run(cur, f"GRANT OWNERSHIP ON DATABASE {owned} TO ROLE {role} COPY CURRENT GRANTS")
        run(cur, f"GRANT OWNERSHIP ON ALL SCHEMAS IN DATABASE {owned} TO ROLE {role} COPY CURRENT GRANTS")
    run(cur, f'GRANT OWNERSHIP ON ALL GIT REPOSITORIES IN SCHEMA {db}."pipeline" TO ROLE {role} COPY CURRENT GRANTS')
    run(cur, f'GRANT OWNERSHIP ON ALL SECRETS IN SCHEMA {db}."pipeline" TO ROLE {role} COPY CURRENT GRANTS')
    run(cur, f"GRANT USAGE ON INTEGRATION {integration} TO ROLE {role}")
    run(cur, f"GRANT USAGE ON WAREHOUSE {names['WH']} TO ROLE {role}")
    run(cur, f"GRANT USAGE ON COMPUTE POOL {names['POOL']} TO ROLE {role}")
    # Only ACCOUNTADMIN may grant EXECUTE TASK; an administrator running this as SYSADMIN is
    # refused. Say what to hand to an account admin rather than stop half-way (live, 2026-12-07).
    grant = f"GRANT EXECUTE TASK ON ACCOUNT TO ROLE {role}"
    try:
        run(cur, grant)
    except Exception as exc:  # noqa: BLE001 - any refusal: the rest is done, this one needs ACCOUNTADMIN
        print(f"  ! not granted ({str(exc).splitlines()[-1][:120]}). Ask an ACCOUNTADMIN to run: {grant}")


def app(cur, names, execute):
    """Every deploy: the newest commit of the repository, then the task files and notebooks."""
    db = names["DB"]
    run(cur, f"USE DATABASE {db}")
    run(cur, 'USE SCHEMA "pipeline"')
    run(cur, f"ALTER GIT REPOSITORY {names['REPO']} FETCH")

    # Clean slate for tasks: suspend + drop every task in PIPELINE and the per-group task schemas
    # (PIPELINE_DATA, PIPELINE_ADMIN, ... — Fabric's pipeline folders), leaves first.
    cur.execute(f"SHOW SCHEMAS LIKE 'PIPELINE%' IN DATABASE {db}")
    schemas = [r[1] for r in cur.fetchall()]
    for schema in schemas:
        cur.execute(f'SHOW TASKS IN SCHEMA {db}."{schema}"')
        for t in [r[1] for r in cur.fetchall()]:
            try:
                cur.execute(f'ALTER TASK IF EXISTS {db}."{schema}"."{t}" SUSPEND')
            except Exception:
                pass
        for _ in range(6):
            cur.execute(f'SHOW TASKS IN SCHEMA {db}."{schema}"')
            left = [r[1] for r in cur.fetchall()]
            if not left:
                break
            for t in left:
                try:
                    cur.execute(f'DROP TASK IF EXISTS {db}."{schema}"."{t}"')
                except Exception:
                    pass

    # The notebooks install LakeLogic from PyPI. A task run (headless) reaches PyPI only through
    # an external access integration an account admin creates once (see README); name it in
    # SNOWFLAKE_PYPI_INTEGRATION. A notebook project takes it on each run, so it is added to every
    # EXECUTE NOTEBOOK PROJECT. Without one, the install falls back to wheels staged in
    # "pipeline"."wheels".
    eai = os.getenv("SNOWFLAKE_PYPI_INTEGRATION", "").strip()
    if not eai:
        print("  note: no SNOWFLAKE_PYPI_INTEGRATION set, so task runs install LakeLogic from "
              "\"pipeline\".\"wheels\" (headless notebooks cannot reach PyPI without one).")

    # Everything else comes from the generated files, in the layout's group order.
    for path in task_files():
        print(f"== {path.relative_to(REPO).as_posix()}")
        for stmt in sql_statements(render(path.read_text(encoding="utf-8"), names)):
            run(cur, with_external_access(stmt, eai))

    if execute:
        run(cur, f'EXECUTE TASK {db}."pipeline_data"."pl_data_00_mesh_orchestrator"')


if __name__ == "__main__":
    main()
