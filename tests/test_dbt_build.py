import io
import urllib.error
import urllib.request

import dag_run
import dbt_build
import pytest

ENV = {"MARMOT_URL": "https://marmot.example", "MARMOT_API_KEY": "test-key",
       "DAG_NAME": "dbt_build", "DAG_RUN_ID": "035AUhU7KM7htioIrHWcvf"}


class Executed(Exception):
    pass


def answer(monkeypatch, status):
    requests = []

    def urlopen(request, timeout):
        requests.append(request)
        if status is None:
            raise urllib.error.URLError("unreachable")
        if status >= 300:
            raise urllib.error.HTTPError(request.full_url, status, "", {}, io.BytesIO())
        return io.BytesIO()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return requests


def run(monkeypatch, env, argv):
    """What main() would replace the process with: (command, environment or None)."""
    def execute(path, command, environment=None):
        raise Executed(command, environment)

    monkeypatch.setattr(dbt_build.os, "environ", env)
    monkeypatch.setattr(dbt_build.os, "execve", execute)
    monkeypatch.setattr(dbt_build.os, "execv", execute)
    with pytest.raises(Executed) as executed:
        dbt_build.main(argv)
    return executed.value.args


@pytest.mark.parametrize("status", [200, 400])
def test_runs_dbt_ol_linked_to_the_dag_run(monkeypatch, status):
    requests = answer(monkeypatch, status)
    command, env = run(monkeypatch, ENV, ["--select", "a+", "b"])

    assert command == ["/opt/dbt/bin/dbt-ol", "build", "--select", "a+", "b"]
    assert env["OPENLINEAGE_PARENT_ID"] == f"prod/dbt_build/{dag_run.run_uuid(ENV['DAG_RUN_ID'])}"
    assert [r.full_url for r in requests] == ["https://marmot.example/api/v1/lineage"]
    assert requests[0].get_header("Authorization") == "Bearer test-key"


def test_the_openlineage_client_reads_the_environment(monkeypatch):
    from openlineage.client import OpenLineageClient

    answer(monkeypatch, 400)
    for name, value in dbt_build.lineage_env(ENV).items():
        monkeypatch.setenv(name, value)
    transport = OpenLineageClient().transport
    assert transport.url == "https://marmot.example"
    assert transport.config.auth.get_bearer() == "Bearer test-key"


@pytest.mark.parametrize("status", [None, 401, 403, 500])
def test_plain_dbt_when_marmot_is_unavailable(monkeypatch, status):
    answer(monkeypatch, status)
    command, env = run(monkeypatch, ENV, [])
    assert command == ["/opt/dbt/bin/dbt", "build"]
    assert env is None


@pytest.mark.parametrize("missing", ["MARMOT_URL", "MARMOT_API_KEY"])
def test_plain_dbt_without_marmot_settings(monkeypatch, missing):
    requests = answer(monkeypatch, 400)
    command, _ = run(monkeypatch, {k: v for k, v in ENV.items() if k != missing}, ["--full-refresh"])
    assert command == ["/opt/dbt/bin/dbt", "build", "--full-refresh"]
    assert requests == []


def test_plain_dbt_when_dbt_ol_cannot_start(monkeypatch):
    answer(monkeypatch, 400)

    def missing(*args):
        raise FileNotFoundError("dbt-ol")

    def execute(path, command):
        raise Executed(command)

    monkeypatch.setattr(dbt_build.os, "environ", ENV)
    monkeypatch.setattr(dbt_build.os, "execve", missing)
    monkeypatch.setattr(dbt_build.os, "execv", execute)
    with pytest.raises(Executed) as executed:
        dbt_build.main([])
    assert executed.value.args == (["/opt/dbt/bin/dbt", "build"],)
