"""qbb_stdio_bridge: MCP stdio <-> streamable-HTTP relay for qbbridge.

Runs on wa-tools, spawned over SSH by the wa-agent Hermes bookkeeper profile
(via a forced command on the SSH key). Reads newline-delimited MCP JSON-RPC
messages from stdin, POSTs each to the local qbbridge HTTP server
(http://127.0.0.1:8765/mcp -- which lives inside the qbsvc desktop session),
and writes replies to stdout, one JSON message per line.

Deliberately holds no COM and no QuickBooks state: all COM work happens in
the qbbridge server process. Holds only the MCP session id. Exits when its
stdin closes (i.e. with the SSH session); the HTTP session expires on the
server side. If the server restarts and the session is lost (404), the next
message is re-sent sessionless; requests get a JSON-RPC error frame back so
the MCP client can re-initialize cleanly.

Protocol negotiation (protocol=auto clients): Hermes sends a ``server/discover``
probe before the legacy ``initialize``. The FastMCP HTTP backend answers a
sessionless unknown method with HTTP 400 *plus* a fresh (then immediately
terminated) session id, which used to poison the fallback initialize with a
dead session id (404 -> server parked with 0 tools). This wrapper therefore:
  * answers ``server/discover`` itself with a JSON-RPC error frame, without
    any HTTP call, so the backend session state is never touched;
  * only adopts a ``mcp-session-id`` from non-error responses;
  * rebuilds the request headers per retry attempt, so a 404 retry is sent
    truly sessionless.
"""
import json
import sys

import httpx

URL = "http://127.0.0.1:8765/mcp"
BASE_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
TIMEOUT = httpx.Timeout(600.0, connect=10.0)


def sse_data(text):
    """Yield the payload of each SSE data: line in a response body."""
    for line in text.splitlines():
        if line.startswith("data:"):
            data = line[5:].strip()
            if data:
                yield data


def emit(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def emit_error(req_id, code, message):
    """Keep the stdio protocol clean: requests get a JSON-RPC error frame."""
    emit(json.dumps({
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }))


def handle_request(client, msg, session_id):
    """POST one JSON-RPC message to the backend; return the session id to keep."""
    line = json.dumps(msg)
    for attempt in (0, 1):
        headers = dict(BASE_HEADERS)  # rebuilt per attempt: a 404 retry is sessionless
        if attempt == 0 and session_id:
            headers["mcp-session-id"] = session_id
        try:
            resp = client.post(URL, content=line, headers=headers)
        except httpx.HTTPError as exc:
            if "id" in msg:
                emit_error(msg["id"], -32000, "qbbridge HTTP error 0")
            sys.stderr.write("qbb_stdio_bridge: HTTP failure: %r\n" % exc)
            return session_id
        if resp.status_code == 404 and session_id and attempt == 0:
            session_id = None  # server restarted; retry sessionless
            continue
        if resp.status_code < 400:
            sid = resp.headers.get("mcp-session-id")
            if sid:
                session_id = sid
        ctype = resp.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            for data in sse_data(resp.text):
                emit(data)
        elif resp.status_code == 200 and ctype.startswith("application/json"):
            emit(resp.text)
        elif resp.status_code >= 400 and "id" in msg:
            emit_error(msg["id"], -32000,
                       "qbbridge HTTP error %d" % resp.status_code)
        # 202 (notification accepted) -> nothing to emit
        break
    return session_id


def main():
    session_id = None
    client = httpx.Client(timeout=TIMEOUT)
    for raw in sys.stdin.buffer:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue  # not JSON-RPC; drop rather than corrupt the stream
        method = msg.get("method")
        if method == "server/discover":
            # Answer locally: the backend would 400 an unknown method and kill
            # the (not-yet-established) HTTP session, breaking the client's
            # legacy initialize fallback. An error frame tells the client to
            # fall back without any backend involvement.
            if "id" in msg:
                emit_error(msg["id"], -32601,
                           "server/discover not supported; use legacy initialize")
            continue
        session_id = handle_request(client, msg, session_id)


if __name__ == "__main__":
    main()
