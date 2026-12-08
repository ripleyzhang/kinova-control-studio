"""Loopback-only transport for the authoritative M3 simulation."""
import asyncio
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .protocol import parse_command
from .runtime import Physics
from .spec import CONFIG, DT, SNAPSHOT_PERIOD

app = FastAPI(title="FR5 M3 Simulation")
app.state.owned = False
SCENARIOS = [*CONFIG["recipes"], "MSM"]
STEPS_PER_SNAPSHOT = round(SNAPSHOT_PERIOD / DT)


def local_origin(origin):
    if not origin:
        return False
    try:
        parsed = urlsplit(origin)
        return parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"} and (
            parsed.username is None and not parsed.path and not parsed.query and not parsed.fragment)
    except ValueError:
        return False


@app.get("/health")
async def health():
    return {"ready": True, "engine": "MuJoCo", "timestepS": DT, "scenarios": SCENARIOS}


@app.websocket("/ws")
async def control(ws: WebSocket):
    if not local_origin(ws.headers.get("origin")):
        await ws.close(code=1008, reason="Use the local HTTP workspace")
        return
    if app.state.owned:
        await ws.close(code=1008, reason="Another browser controls the active simulation")
        return
    app.state.owned = True
    try:
        await ws.accept()
        physics = Physics()
        session = uuid4().hex
        incoming_seq, outgoing_seq, cursor = 0, 0, 0

        async def publish():
            nonlocal outgoing_seq, cursor
            outgoing_seq += 1
            await ws.send_json({"type": "state", "sessionId": session, "snapshotSeq": outgoing_seq,
                                **physics.snapshot(cursor)})
            cursor = len(physics.trace)

        await publish()
        deadline = monotonic() + SNAPSHOT_PERIOD
        while True:
            remaining = max(0.0, deadline - monotonic())
            if remaining == 0 and physics.status == "running":
                for _ in range(STEPS_PER_SNAPSHOT):
                    if physics.status != "running":
                        break
                    physics.advance()
                await publish()
                deadline = monotonic() + SNAPSHOT_PERIOD
                continue
            try:
                text = await ws.receive_text() if physics.status != "running" else (
                    await asyncio.wait_for(ws.receive_text(), remaining))
            except TimeoutError:
                continue
            try:
                seq, action, scenario = parse_command(text, session, incoming_seq, SCENARIOS)
                incoming_seq = seq
                if action == "export":
                    if physics.status == "running":
                        raise ValueError("Pause or stop the run before exporting")
                    await ws.send_json({"type": "export", "sessionId": session, "data": physics.export()})
                    continue
                physics.command(action, scenario)
                if action == "reset":
                    cursor = 0
                if action == "play":
                    deadline = monotonic() + SNAPSHOT_PERIOD
                await publish()
            except ValueError as error:
                await ws.send_json({"type": "error", "message": str(error)})
    except WebSocketDisconnect:
        pass
    finally:
        app.state.owned = False
