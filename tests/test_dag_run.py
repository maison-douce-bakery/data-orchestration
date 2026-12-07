import dag_run
import pytest

RUN_ID = "035AUhU7KM7htioIrHWcvf"  # a real Dagu run id: not a UUID


def test_run_uuid_is_the_one_data_ingestion_derives():
    assert dag_run.run_uuid(RUN_ID) == "ad5f8a2b-c25d-5acc-8a9f-a94581567a52"


@pytest.mark.parametrize("phase,status,state", [
    ("start", None, "START"),
    ("end", "succeeded", "COMPLETE"),
    ("end", "partially_succeeded", "COMPLETE"),
    ("end", "aborted", "ABORT"),
    ("end", "failed", "FAIL"),
])
def test_event_state(phase, status, state):
    event = dag_run.build_event(phase, {"DAG_NAME": "dbt_build", "DAG_RUN_ID": RUN_ID, "DAG_RUN_STATUS": status})
    assert event.eventType.value == state
    assert (event.job.namespace, event.job.name) == ("prod", "dbt_build")
    assert event.run.runId == dag_run.run_uuid(RUN_ID)


def test_event_names_the_calling_dag_as_parent():
    event = dag_run.build_event("start", {"DAG_NAME": "dbt_build", "DAG_RUN_ID": RUN_ID,
                                          "PARENT_DAG_RUN": "daily_pipeline/abc"})
    assert event.run.facets["parent"].job.name == "daily_pipeline"
    assert event.run.facets["parent"].run.runId == dag_run.run_uuid("abc")


def test_sends_the_api_key_without_logging_in(monkeypatch):
    from openlineage.client import OpenLineageClient

    sent = []
    monkeypatch.setattr(OpenLineageClient, "emit", lambda self, event: sent.append(
        (self.transport.url, self.transport.config.auth.get_bearer(), event)))
    dag_run.send("event", "https://marmot.example", "test-key")
    assert sent == [("https://marmot.example", "Bearer test-key", "event")]


def test_off_without_an_api_key(monkeypatch):
    monkeypatch.setenv("MARMOT_URL", "https://marmot.example")
    monkeypatch.delenv("MARMOT_API_KEY", raising=False)
    monkeypatch.setattr(dag_run, "send", lambda *a: pytest.fail("nothing must be sent"))
    dag_run.main(["start"])


def test_a_broken_marmot_never_fails_the_dag(monkeypatch):
    def refused(*args):
        raise ConnectionError("refused")

    monkeypatch.setenv("MARMOT_URL", "https://marmot.example")
    monkeypatch.setenv("MARMOT_API_KEY", "test-key")
    monkeypatch.setenv("DAG_NAME", "dbt_build")
    monkeypatch.setenv("DAG_RUN_ID", RUN_ID)
    monkeypatch.setattr(dag_run, "send", refused)
    dag_run.main(["start"])
