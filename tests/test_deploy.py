"""Checks that the deployment files point at things that exist, and that a fresh
deployment loads its demo batch. The PostgreSQL tests skip without DATABASE_URL."""

import importlib
import tomllib
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from recon.api.app import create_app
from recon.api.demo import DEMO_AS_OF, ensure_demo_batch
from recon.api.settings import Settings
from recon.db.migrate import migrate
from recon.db.store import find_batch

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "test-token-not-secret"


def load_yaml(relative: str) -> dict:
    return yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))


# ----- render.yaml and the workflows ----------------------------------------------------

def test_render_blueprint_points_at_real_things():
    blueprint = load_yaml("render.yaml")
    database = blueprint["databases"][0]
    web = blueprint["services"][0]
    env = {e["key"]: e for e in web["envVars"]}

    module, _, attribute = web["startCommand"].split()[1].partition(":")
    assert hasattr(importlib.import_module(module), attribute)

    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    wanted = web["buildCommand"].split('".[')[1].split("]")[0].split(",")
    assert set(wanted) <= set(extras)

    assert env["DATABASE_URL"]["fromDatabase"]["name"] == database["name"]
    assert web["region"] == database["region"]
    assert env["RECON_API_TOKEN"].get("generateValue") is True
    assert database["ipAllowList"] == []
    assert web["healthCheckPath"] == "/health"


def test_ci_tests_the_python_render_runs():
    render_python = next(e["value"] for e in load_yaml("render.yaml")["services"][0]["envVars"]
                         if e["key"] == "PYTHON_VERSION")
    tests = load_yaml(".github/workflows/tests.yml")
    matrix = tests["jobs"]["test"]["strategy"]["matrix"]["python"]
    assert ".".join(render_python.split(".")[:2]) in matrix
    assert tests["jobs"]["test"]["services"]["postgres"]["image"] == "postgres:18"


def test_daily_job_calls_an_endpoint_that_exists():
    workflow = load_yaml(".github/workflows/daily-match.yml")
    triggers = workflow[True] if True in workflow else workflow["on"]   # YAML reads a bare `on` as True
    assert triggers["schedule"][0]["cron"]
    steps = " ".join(step["run"] for step in workflow["jobs"]["match"]["steps"])
    assert "/api/match" in steps and "secrets.RECON_API_TOKEN" in str(workflow)
    paths = {route.path for route in create_app(Settings()).routes}
    assert "/api/match" in paths and "/health" in paths


# ----- the demo batch and matching everything --------------------------------------------

def test_demo_batch_is_loaded_once(conn):
    migrate(conn)
    assert ensure_demo_batch(conn, "A") is True
    batch_id, as_of = find_batch(conn, "A")
    assert as_of == DEMO_AS_OF
    assert conn.execute("SELECT count(*) FROM documents WHERE batch_id = %s", (batch_id,)).fetchone()[0] == 50
    assert conn.execute("SELECT count(*) FROM match_runs WHERE batch_id = %s", (batch_id,)).fetchone()[0] == 1
    assert ensure_demo_batch(conn, "A") is False


def test_a_fresh_deployment_shows_the_demo_and_can_match_everything(pg_schema):
    app = create_app(Settings(api_token=TOKEN, demo_batch="A"), connect_fn=pg_schema)
    with TestClient(app) as client:
        batches = client.get("/api/batches").json()
        assert [b["name"] for b in batches] == ["A"] and batches[0]["documents"] == 50
        assert "Problems by type" in client.get("/").text

        assert client.post("/api/match").status_code == 401
        runs = client.post("/api/match", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert [r["batch"] for r in runs] == ["A"] and runs[0]["run"] == batches[0]["run_id"] + 1
