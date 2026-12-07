"""Run `dbt build` through dbt-ol, which sends lineage to Marmot. Called by the dbt_build DAG in the project directory:

    dbt_build.py [dbt build arguments]

Without MARMOT_URL and MARMOT_API_KEY, or when Marmot cannot be reached or refuses the key, plain `dbt build` runs.
"""

import logging
import os
import sys
import urllib.error
import urllib.request

from dag_run import run_uuid

log = logging.getLogger(__name__)

DBT = "/opt/dbt/bin/dbt"
DBT_OL = "/opt/dbt/bin/dbt-ol"


def marmot_accepts(url, api_key):
    """An empty event writes nothing: Marmot checks the key first, then answers 400.

    dbt-ol survives a failed send, but would wait for the timeout on every event of an unreachable Marmot.
    """
    request = urllib.request.Request(
        f"{url.rstrip('/')}/api/v1/lineage",
        data=b"{}",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10):
            return True
    except urllib.error.HTTPError as error:
        if error.code == 400:
            return True
        raise


def lineage_env(env):
    """The environment for dbt-ol, or None when lineage is unavailable."""
    url, api_key = env.get("MARMOT_URL"), env.get("MARMOT_API_KEY")
    if not (url and api_key):
        log.warning("lineage: MARMOT_URL or MARMOT_API_KEY is not set")
        return None
    try:
        marmot_accepts(url, api_key)
    except Exception:
        log.warning("lineage: Marmot is not available", exc_info=True)
        return None
    namespace = env.get("OPENLINEAGE_NAMESPACE", "prod")
    result = {
        **env,
        "OPENLINEAGE_NAMESPACE": namespace,
        "OPENLINEAGE__TRANSPORT__TYPE": "http",
        "OPENLINEAGE__TRANSPORT__URL": url,
        "OPENLINEAGE__TRANSPORT__TIMEOUT": "5",
        "OPENLINEAGE__TRANSPORT__RETRY__TOTAL": "0",
        "OPENLINEAGE__TRANSPORT__AUTH__TYPE": "api_key",
        "OPENLINEAGE__TRANSPORT__AUTH__API_KEY": api_key,
    }
    # Links every dbt job to this DAG run in Marmot.
    if env.get("DAG_RUN_ID"):
        result["OPENLINEAGE_PARENT_ID"] = f"{namespace}/{env.get('DAG_NAME', 'dbt_build')}/{run_uuid(env['DAG_RUN_ID'])}"
    return result


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    env = lineage_env(dict(os.environ))
    if env is not None:
        try:
            os.execve(DBT_OL, [DBT_OL, "build", *args], env)
        except OSError:
            log.warning("lineage: could not start dbt-ol", exc_info=True)
    print("Running dbt build without lineage", flush=True)
    os.execv(DBT, [DBT, "build", *args])


if __name__ == "__main__":
    main()
