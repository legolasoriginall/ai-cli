"""Tests for distributed_ai.webrtc (signaling server logic + real websocket round-trip)."""

import asyncio
import importlib.util
import json
from collections.abc import Coroutine
from typing import Any, TypeVar

import pytest

from distributed_ai.webrtc import (
    SignalingMessageType,
    WebRTCPeer,
    WebRTCSignal,
    WebRTCSignalingServer,
)

HAS_WEBSOCKETS = importlib.util.find_spec("websockets") is not None

_T = TypeVar("_T")


def _run(coro: Coroutine[Any, Any, _T]) -> _T:
    return asyncio.run(coro)


class FakeWebSocket:
    """Minimal websocket double recording sent JSON messages."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


def _add_peer(server: WebRTCSignalingServer, peer_id: str, ws: FakeWebSocket) -> dict[str, Any]:
    info: dict[str, Any] = {
        "id": peer_id,
        "ws": ws,
        "room": None,
        "role": "client",
        "capabilities": {},
        "connected_at": 0.0,
    }
    server.peers[peer_id] = info
    return info


class TestDataclasses:
    def test_signal_defaults(self) -> None:
        signal = WebRTCSignal(type=SignalingMessageType.OFFER, from_peer="a")
        assert signal.to_peer is None
        assert signal.payload == {}
        assert signal.timestamp > 0

    def test_peer_defaults(self) -> None:
        peer = WebRTCPeer(peer_id="p1", role="worker")
        assert peer.capabilities == {}
        assert peer.rtc_connection is None
        assert peer.connected_at <= peer.last_seen


class TestSignalingLogic:
    def test_join_broadcasts_and_sends_peer_list(self) -> None:
        server = WebRTCSignalingServer()
        ws_a, ws_b = FakeWebSocket(), FakeWebSocket()
        _add_peer(server, "a", ws_a)
        _add_peer(server, "b", ws_b)

        async def scenario() -> None:
            await server._handle_join("a", {"room": "r1", "role": "worker", "capabilities": {"gpu": True}})
            await server._handle_join("b", {"room": "r1", "role": "client"})

        _run(scenario())
        assert server.rooms["r1"] == {"a", "b"}
        # b got a peer_list containing a; a got a peer_joined for b.
        assert any(m["type"] == "peer_list" and any(p["peer_id"] == "a" for p in m["peers"]) for m in ws_b.sent)
        assert any(m["type"] == "peer_joined" and m["peer_id"] == "b" for m in ws_a.sent)

    def test_relay_signal_to_target(self) -> None:
        server = WebRTCSignalingServer()
        ws_a, ws_b = FakeWebSocket(), FakeWebSocket()
        _add_peer(server, "a", ws_a)
        _add_peer(server, "b", ws_b)

        async def scenario() -> None:
            await server._handle_message("a", {"type": "offer", "target": "b", "payload": {"sdp": "x"}})
            await server._handle_message("a", {"type": "offer", "payload": {}})  # no target: dropped

        _run(scenario())
        assert ws_b.sent == [{"type": "offer", "from": "a", "payload": {"sdp": "x"}}]
        assert ws_a.sent == []

    def test_leave_and_remove_peer(self) -> None:
        server = WebRTCSignalingServer()
        ws_a, ws_b = FakeWebSocket(), FakeWebSocket()
        _add_peer(server, "a", ws_a)
        _add_peer(server, "b", ws_b)

        async def scenario() -> None:
            await server._handle_join("a", {"room": "r1"})
            await server._handle_join("b", {"room": "r1"})
            await server._handle_message("a", {"type": "leave", "room": "r1"})
            await server._remove_peer("b")

        _run(scenario())
        assert "b" not in server.peers
        assert "r1" not in server.rooms  # empty room is deleted
        assert any(m["type"] == "peer_left" and m["peer_id"] == "a" for m in ws_b.sent)

    def test_custom_handler_takes_precedence(self) -> None:
        server = WebRTCSignalingServer()
        seen: list[tuple[dict[str, Any], str]] = []
        server.on("offer", lambda data, peer_id: seen.append((data, peer_id)))
        _add_peer(server, "a", FakeWebSocket())

        async def scenario() -> None:
            await server._handle_message("a", {"type": "offer", "target": "b"})

        _run(scenario())
        assert seen and seen[0][1] == "a"

    def test_peer_list_includes_all_peers(self) -> None:
        server = WebRTCSignalingServer()
        _add_peer(server, "a", FakeWebSocket())
        _add_peer(server, "b", FakeWebSocket())
        peers = server._get_peer_list()
        assert {p["peer_id"] for p in peers} == {"a", "b"}


@pytest.mark.skipif(not HAS_WEBSOCKETS, reason="requires websockets (pip install -e .[distributed])")
class TestSignalingServerReal:
    def test_two_clients_join_and_relay(self) -> None:
        import websockets

        async def scenario() -> None:
            server = WebRTCSignalingServer(host="127.0.0.1", port=0)
            # port 0 is not supported by websockets.serve binding semantics for
            # discovery here, so pick a fixed high port unlikely to collide.
            server.port = 18099
            await server.start()
            try:
                async with websockets.connect("ws://127.0.0.1:18099") as ws_a:
                    welcome_a = json.loads(await asyncio.wait_for(ws_a.recv(), timeout=5))
                    peer_a = welcome_a["peer_id"]
                    await ws_a.send(json.dumps({"type": "join", "room": "room1", "role": "worker"}))

                    async with websockets.connect("ws://127.0.0.1:18099") as ws_b:
                        welcome_b = json.loads(await asyncio.wait_for(ws_b.recv(), timeout=5))
                        peer_b = welcome_b["peer_id"]
                        await ws_b.send(json.dumps({"type": "join", "room": "room1", "role": "client"}))

                        # a should be notified that b joined (drain any
                        # peer_list queued for a from its own join first)
                        joined: dict[str, Any] = {}
                        for _ in range(5):
                            msg = json.loads(await asyncio.wait_for(ws_a.recv(), timeout=5))
                            if msg["type"] == "peer_joined":
                                joined = msg
                                break
                        assert joined.get("type") == "peer_joined"
                        assert joined.get("peer_id") == peer_b

                        # b receives the peer list containing a
                        peer_list = json.loads(await asyncio.wait_for(ws_b.recv(), timeout=5))
                        assert peer_list["type"] == "peer_list"
                        assert any(p["peer_id"] == peer_a for p in peer_list["peers"])

                        # relay an offer from a to b
                        await ws_a.send(json.dumps({"type": "offer", "target": peer_b, "payload": {"sdp": "v=0"}}))
                        offer = json.loads(await asyncio.wait_for(ws_b.recv(), timeout=5))
                        assert offer["type"] == "offer"
                        assert offer["from"] == peer_a
                        assert offer["payload"] == {"sdp": "v=0"}
            finally:
                await server.stop()

        _run(scenario())
