"""Regression tests for the stdio<->HTTP relay's protocol negotiation.

Covers the qbbridge 'server/discover -> HTTP 400 -> dead-session 404 -> parked'
failure: the wrapper must answer server/discover locally without touching the
HTTP session, must not adopt a session id from error responses, and must send
a truly sessionless retry after a 404.
"""
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import qbb_stdio_bridge as bridge  # noqa: E402

JSON_CT = "application/json"
SSE_CT = "text/event-stream"


class FakeResponse:
    def __init__(self, status_code, headers=None, text=""):
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text


class FakeClient:
    """Records posts and replays scripted (status, headers, text) responses."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []  # list of (content, headers)

    def post(self, url, content=None, headers=None):
        self.calls.append((content, dict(headers or {})))
        status, headers_, text = self.script.pop(0)
        return FakeResponse(status, headers_, text)


class _Stdin:
    def __init__(self, messages):
        self.buffer = [json.dumps(m).encode() + b"\n" for m in messages]

    def __iter__(self):
        return iter(self.buffer)


@pytest.fixture
def fake_client(monkeypatch):
    def make(script):
        client = FakeClient(script)
        monkeypatch.setattr(bridge.httpx, "Client", lambda timeout=None: client)
        return client
    return make


@pytest.fixture
def run_main(monkeypatch, capsys):
    def run(client, messages):
        monkeypatch.setattr(bridge.sys, "stdin", _Stdin(messages))
        bridge.main()
        out = capsys.readouterr()
        return [json.loads(line) for line in out.out.splitlines() if line.strip()]
    return run


INIT = {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {}}
LIST = {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}
LIST2 = {"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}}


def sse(result_id, result):
    body = json.dumps({"jsonrpc": "2.0", "id": result_id, "result": result})
    return "event: message\r\ndata: %s\r\n\r\n" % body


INIT_SSE = sse(2, {"protocolVersion": "2025-06-18"})
LIST_SSE = sse(3, {"tools": []})
LIST2_SSE = sse(4, {"tools": []})
DISCOVER = {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {}}
DEAD_SID = "dead" * 8
NEW_SID = "new" * 8


def test_discover_answered_locally_without_http_call(fake_client, run_main):
    client = fake_client(script=[(200, {"mcp-session-id": NEW_SID,
                                        "content-type": SSE_CT}, INIT_SSE)])
    frames = run_main(client, [DISCOVER, INIT])
    # discover never reached the HTTP backend: exactly one POST, the initialize
    assert len(client.calls) == 1
    assert json.loads(client.calls[0][0])["method"] == "initialize"
    assert frames[0]["id"] == 1 and frames[0]["error"]["code"] == -32601
    assert frames[1]["id"] == 2
    assert frames[1]["result"]["protocolVersion"] == "2025-06-18"


def test_error_response_does_not_poison_session_id(fake_client, run_main):
    # an error response that carries a session id (the FastMCP behaviour on a
    # sessionless unknown method) must not make the NEXT request carry it
    client = fake_client(script=[
        (400, {"mcp-session-id": DEAD_SID, "content-type": JSON_CT},
         json.dumps({"jsonrpc": "2.0", "id": "server-error",
                     "error": {"code": -32600, "message": "Bad Request"}})),
        (200, {"mcp-session-id": NEW_SID, "content-type": SSE_CT}, LIST_SSE),
        (200, {"mcp-session-id": NEW_SID, "content-type": SSE_CT}, LIST2_SSE),
    ])
    frames = run_main(client, [DISCOVER, INIT, LIST, LIST2])
    assert frames[0]["error"]["code"] == -32601           # discover answered locally
    assert frames[1]["error"]["code"] == -32000           # the 400 surfaced as an error frame
    assert len(client.calls) == 3                         # no POST for discover
    assert "mcp-session-id" not in client.calls[0][1]     # initialize sessionless
    assert "mcp-session-id" not in client.calls[1][1]     # 400's sid not adopted
    assert client.calls[2][1]["mcp-session-id"] == NEW_SID  # good sid adopted + reused


def test_404_retry_is_sessionless(fake_client):
    # the wrapper holds a session id the backend no longer knows (restart);
    # the 404 retry must go out WITHOUT the dead sid, then adopt the new one
    client = fake_client(script=[
        (404, {"content-type": JSON_CT},
         json.dumps({"jsonrpc": "2.0", "id": "server-error",
                     "error": {"code": -32600,
                               "message": "Session not found"}})),
        (200, {"mcp-session-id": NEW_SID, "content-type": SSE_CT}, INIT_SSE),
    ])
    sid = bridge.handle_request(client, INIT, DEAD_SID)
    first, retry = client.calls
    assert first[1].get("mcp-session-id") == DEAD_SID
    assert "mcp-session-id" not in retry[1]
    assert sid == NEW_SID


def test_later_requests_reuse_established_session(fake_client):
    client = fake_client(script=[
        (200, {"mcp-session-id": NEW_SID, "content-type": SSE_CT}, INIT_SSE),
        (200, {"mcp-session-id": NEW_SID, "content-type": SSE_CT}, LIST_SSE),
    ])
    sid = bridge.handle_request(client, INIT, None)
    assert sid == NEW_SID
    bridge.handle_request(client, LIST, sid)
    assert client.calls[1][1]["mcp-session-id"] == NEW_SID


def test_http_failure_emits_error_frame(fake_client, capsys):
    class DeadClient:
        def post(self, url, content=None, headers=None):
            raise bridge.httpx.HTTPError("connection refused")

    bridge.handle_request(DeadClient(), INIT, None)
    frame = json.loads(capsys.readouterr().out.strip())
    assert frame["error"]["code"] == -32000 and frame["id"] == 2
