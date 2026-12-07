"""Report a Dagu DAG run to Marmot as an OpenLineage job. Called by the DAG's init and exit handlers:

    dag_run.py start | end

The jobs a DAG runs name this run as their parent (same UUID), so Marmot shows them under the DAG. PARENT_DAG_RUN
("<dag>/<run id>", passed by a DAG that calls another) does the same one level up. Without MARMOT_URL and
MARMOT_ADMIN_PASSWORD nothing is sent. Lineage never fails a DAG: errors are logged and the exit code stays 0.
"""

import json
import logging
import os
import sys
import urllib.request
import uuid
from datetime import datetime, timezone

PRODUCER = "https://github.com/maison-douce-bakery/data-orchestration"
END_STATES = {"succeeded": "COMPLETE", "partially_succeeded": "COMPLETE", "aborted": "ABORT"}


def run_uuid(run_id):
    """OpenLineage run ids are UUIDs and Dagu's are not. data-ingestion and dbt_build derive the same one."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"dagu:{run_id}"))


def build_event(phase, env):
    from openlineage.client.event_v2 import Job, Run, RunEvent, RunState
    from openlineage.client.facet_v2 import job_type_job, parent_run

    namespace = env.get("OPENLINEAGE_NAMESPACE", "prod")
    state = "START" if phase == "start" else END_STATES.get(env.get("DAG_RUN_STATUS"), "FAIL")
    facets = {}
    dag, _, parent_id = env.get("PARENT_DAG_RUN", "").partition("/")
    if dag and parent_id:
        facets["parent"] = parent_run.ParentRunFacet(
            run=parent_run.Run(runId=run_uuid(parent_id)), job=parent_run.Job(namespace=namespace, name=dag))
    return RunEvent(
        eventType=getattr(RunState, state),
        eventTime=datetime.now(timezone.utc).isoformat(),
        run=Run(runId=run_uuid(env["DAG_RUN_ID"]), facets=facets),
        job=Job(namespace=namespace, name=env["DAG_NAME"], facets={
            "jobType": job_type_job.JobTypeJobFacet(processingType="BATCH", integration="DAGU", jobType="DAG")}),
        producer=PRODUCER,
    )


def send(event, url, password):
    from openlineage.client import OpenLineageClient

    request = urllib.request.Request(
        f"{url.rstrip('/')}/api/v1/users/login",
        data=json.dumps({"username": "admin", "password": password}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        token = json.load(response)["access_token"]
    OpenLineageClient(config={"transport": {
        "type": "http", "url": url, "timeout": 5, "auth": {"type": "api_key", "apiKey": token},
    }}).emit(event)


def main(argv=None):
    phase = (argv or sys.argv[1:])[0]
    url, password = os.environ.get("MARMOT_URL"), os.environ.get("MARMOT_ADMIN_PASSWORD")
    if not (url and password):
        return
    try:
        send(build_event(phase, os.environ), url, password)
    except Exception:
        logging.warning("lineage: could not report the %s of this DAG run", phase, exc_info=True)


if __name__ == "__main__":
    main()
