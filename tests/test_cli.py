"""The laptop side: packaging, id lookup, the web view's server, and the demo backend."""
import json
import re
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from plumb_cli import cli, installer, view
from plumb_cli.console.demo import Demo
from plumb_cli.console.server import make_handler

ROOT = Path(__file__).resolve().parents[1]


def test_every_terraform_file_ships_in_the_package():
    listed = set(re.findall(r'"infra/([\w-]+\.tf)"', (ROOT / "pyproject.toml").read_text()))
    assert listed == {f.name for f in (ROOT / "infra").glob("*.tf")}


def test_stage_copies_terraform_and_lambda_but_keeps_state(tmp_path):
    work = tmp_path / "w"
    (work / "infra").mkdir(parents=True)
    (work / "infra" / "terraform.tfstate").write_text("{}")
    (work / "infra" / "stale.tf").write_text("# removed upstream")
    installer.stage(work)
    assert (work / "infra" / "terraform.tfstate").exists()
    assert not (work / "infra" / "stale.tf").exists()
    assert (work / "infra" / "versions.tf").exists()
    assert (work / "src" / "plumb" / "remediation_policy.json").exists()
    assert (work / "workload" / "payments-api.yaml").exists()
    assert not list((work / "src").rglob("__pycache__"))


def test_find_by_short_id():
    inc = [{"id": "20261214-010000-ab12"}, {"id": "20261214-020000-cd34"}]
    assert view.find(inc, "cd34")["id"] == "20261214-020000-cd34"
    assert view.find(inc, "20261214-010000-ab12")["id"].endswith("ab12")
    with pytest.raises(LookupError):
        view.find(inc, "zzzz")


def test_parser_knows_every_documented_command():
    for cmd in ("setup", "uninstall", "status", "history", "show x", "undo x", "keep x", "check", "autofix on",
                "watch s", "unwatch s", "try", "ui --demo --no-browser", "report"):
        a = cli.parser().parse_args(cmd.split())
        assert callable(a.fn)


@pytest.fixture()
def server():
    backend = Demo()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(backend))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", backend
    srv.shutdown()


def _req(url, body=None, headers=None):
    r = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                               headers=headers or {}, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_ui_serves_plain_english(server):
    url, _ = server
    code, inc = _req(url + "/api/incidents")
    assert code == 200 and inc and all("what" in i and "outcome" in i for i in inc)
    code, ov = _req(url + "/api/overview")
    assert ov["stacks"][0]["name"] == "payments-api" and ov["policy"]


def test_ui_refuses_other_websites(server):
    url, _ = server
    code, _ = _req(url + "/api/autofix", {"on": False}, {"Origin": "https://evil.example"})
    assert code == 403
    code, _ = _req(url + "/api/overview", headers={"Host": "evil.example"})
    assert code == 403


def test_demo_try_ends_fixed(server):
    url, backend = server
    _req(url + "/api/try", {"scenario": "open-ssh"})
    deadline = time.time() + 15
    while time.time() < deadline:
        newest = backend.incidents()[0]
        if newest["actor"] == "you" and newest["state"] == "fixed":
            break
        time.sleep(0.5)
    assert newest["what"] == "Port 22 (SSH) was opened to the whole internet"
    assert newest["state"] == "fixed"


def test_diff_shows_not_there_instead_of_null():
    from plumb_cli import view
    rows = view._diff_rows({"resource_type": "AWS::EC2::SecurityGroup", "differences": [
        {"PropertyPath": "/SecurityGroupIngress/0", "ExpectedValue": "null",
         "ActualValue": '{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "CidrIp": "0.0.0.0/0"}'}]})
    assert rows[0]["git"] == "(not there)" and "22" in rows[0]["live"]
