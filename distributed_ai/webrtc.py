"""
WebRTC Signaling and P2P for Browser-to-Browser Communication

Enables direct browser-to-browser connections for distributed AI inference
without going through a central server.
"""

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable
from enum import Enum

logger = logging.getLogger(__name__)


class SignalingMessageType(Enum):
    OFFER = "offer"
    ANSWER = "answer"
    ICE_CANDIDATE = "ice_candidate"
    JOIN = "join"
    LEAVE = "leave"
    PEER_LIST = "peer_list"
    MODEL_REQUEST = "model_request"
    MODEL_RESPONSE = "model_response"


@dataclass
class WebRTCSignal:
    """WebRTC signaling message"""
    type: SignalingMessageType
    from_peer: str
    to_peer: str | None = None  # None = broadcast
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass
class WebRTCPeer:
    """Information about a connected peer"""
    peer_id: str
    role: str  # "client", "worker", "coordinator"
    capabilities: dict[str, Any] = field(default_factory=dict)
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    rtc_connection: Any | None = None  # RTCPeerConnection reference


class WebRTCSignalingServer:
    """
    WebRTC signaling server for browser-to-browser P2P connections.
    Handles offer/answer exchange and ICE candidate relay.
    """

    def __init__(self, host: str = "0.0.0.0", port: int = 8084):
        self.host = host
        self.port = port
        self.peers: dict[str, dict[str, Any]] = {}  # peer_id -> {ws, info, ...}
        self.rooms: dict[str, set[str]] = {}  # room_id -> set of peer_ids
        self.message_handlers: dict[str, Callable[..., Any]] = {}
        self.running = False

    def on(self, msg_type: str, handler: Callable[..., Any]) -> None:
        """Register a handler for a signaling message type"""
        self.message_handlers[msg_type] = handler

    async def start(self) -> None:
        """Start the signaling server"""
        import websockets
        self.running = True
        self._server = await websockets.serve(
            self._handle_connection,
            self.host,
            self.port
        )
        logger.info(f"WebRTC signaling server started on {self.host}:{self.port}")

    async def stop(self) -> None:
        """Stop the signaling server"""
        self.running = False
        for peer_id in list(self.peers.keys()):
            await self._remove_peer(peer_id)
        if hasattr(self, '_server'):
            self._server.close()
            await self._server.wait_closed()

    async def _handle_connection(self, websocket: Any) -> None:
        """Handle new WebSocket connection"""
        peer_id = str(uuid.uuid4())[:8]
        peer_info = {
            "id": peer_id,
            "ws": websocket,
            "room": None,
            "role": "client",
            "connected_at": time.time()
        }

        self.peers[peer_id] = peer_info
        logger.info(f"Peer connected: {peer_id} (total: {len(self.peers)})")

        try:
            # Send welcome message with peer ID
            await websocket.send(json.dumps({
                "type": "welcome",
                "peer_id": peer_id,
                "peers": self._get_peer_list()
            }))

            async for message in websocket:
                await self._handle_message(peer_id, json.loads(message))

        except Exception as e:
            logger.debug(f"Connection error for {peer_id}: {e}")
        finally:
            await self._remove_peer(peer_id)

    async def _handle_message(self, peer_id: str, data: dict[str, Any]) -> None:
        """Handle incoming signaling message"""
        msg_type = data.get("type")

        handler = self.message_handlers.get(msg_type) if isinstance(msg_type, str) else None
        if handler is not None:
            result = handler(data, peer_id)
            if asyncio.iscoroutine(result):
                await result
            return

        if msg_type == "join":
            await self._handle_join(peer_id, data)
        elif msg_type == "offer":
            await self._relay_signal(peer_id, data, "offer")
        elif msg_type == "answer":
            await self._relay_signal(peer_id, data, "answer")
        elif msg_type == "ice_candidate":
            await self._relay_signal(peer_id, data, "ice_candidate")
        elif msg_type == "leave":
            await self._handle_leave(peer_id, data)
        elif msg_type == "get_peers":
            await self._send_peer_list(peer_id)
        elif msg_type == "model_request":
            await self._handle_model_request(peer_id, data)
        else:
            logger.warning(f"Unknown message type: {msg_type}")

    async def _handle_join(self, peer_id: str, data: dict[str, Any]) -> None:
        """Handle peer joining a room"""
        room = data.get("room", "default")
        role = data.get("role", "client")
        capabilities = data.get("capabilities", {})

        peer_info = self.peers.get(peer_id)
        if peer_info:
            # Leave current room if any
            if peer_info["room"]:
                await self._leave_room(peer_id, peer_info["room"])

            # Join new room
            peer_info["room"] = room
            peer_info["role"] = role
            peer_info["capabilities"] = capabilities

            if room not in self.rooms:
                self.rooms[room] = set()
            self.rooms[room].add(peer_id)

            # Notify others in room
            await self._broadcast_to_room(room, {
                "type": "peer_joined",
                "peer_id": peer_id,
                "role": role,
                "capabilities": capabilities
            }, exclude=peer_id)

            # Send current peer list to new peer
            await self._send_peer_list(peer_id, room)

    async def _handle_leave(self, peer_id: str, data: dict[str, Any]) -> None:
        """Handle peer leaving a room"""
        room = data.get("room")
        if not room:
            peer_info = self.peers.get(peer_id)
            if peer_info:
                room = peer_info.get("room")

        if room:
            await self._leave_room(peer_id, room)

    async def _leave_room(self, peer_id: str, room: str) -> None:
        """Remove peer from room"""
        if room in self.rooms:
            self.rooms[room].discard(peer_id)
            if not self.rooms[room]:
                del self.rooms[room]

        peer_info = self.peers.get(peer_id)
        if peer_info:
            peer_info["room"] = None

        # Notify others in room
        await self._broadcast_to_room(room, {
            "type": "peer_left",
            "peer_id": peer_id
        }, exclude=peer_id)

    async def _relay_signal(self, from_peer: str, data: dict[str, Any], signal_type: str) -> None:
        """Relay WebRTC signaling message to target peer"""
        target_peer = data.get("target")
        if not target_peer:
            logger.warning(f"No target specified for {signal_type}")
            return

        target_info = self.peers.get(target_peer)
        if not target_info:
            logger.warning(f"Target peer {target_peer} not found")
            return

        # Forward signal
        signal_msg = {
            "type": signal_type,
            "from": from_peer,
            "payload": data.get("payload")
        }

        try:
            await target_info["ws"].send(json.dumps(signal_msg))
        except Exception as e:
            logger.error(f"Failed to relay {signal_type} to {target_peer}: {e}")

    async def _send_peer_list(self, peer_id: str, room: str | None = None) -> None:
        """Send current peer list to a peer"""
        peer_info = self.peers.get(peer_id)
        if not peer_info:
            return

        target_room = room or peer_info.get("room", "default")
        peers: list[dict[str, Any]] = []

        for pid in self.rooms.get(target_room, set()):
            if pid != peer_id:
                pinfo = self.peers.get(pid)
                if pinfo:
                    peers.append({
                        "peer_id": pid,
                        "role": pinfo.get("role", "client"),
                        "capabilities": pinfo.get("capabilities", {})
                    })

        try:
            await self.peers[peer_id]["ws"].send(json.dumps({
                "type": "peer_list",
                "peers": peers,
                "room": target_room
            }))
        except Exception as e:
            logger.error(f"Failed to send peer list to {peer_id}: {e}")

    async def _broadcast_to_room(self, room: str, message: dict[str, Any], exclude: str | None = None) -> None:
        """Broadcast message to all peers in a room"""
        if room not in self.rooms:
            return

        for peer_id in self.rooms[room]:
            if peer_id == exclude:
                continue
            peer_info = self.peers.get(peer_id)
            if peer_info:
                try:
                    await peer_info["ws"].send(json.dumps(message))
                except Exception as e:
                    logger.error(f"Failed to broadcast to {peer_id}: {e}")

    async def _handle_model_request(self, peer_id: str, data: dict[str, Any]) -> None:
        """Handle model inference request from browser"""
        # This would forward to the inference coordinator
        # For now, just log
        logger.info(f"Model request from {peer_id}: {data.get('model')}")

    async def _remove_peer(self, peer_id: str) -> None:
        """Remove peer completely"""
        peer_info = self.peers.pop(peer_id, None)
        if peer_info:
            room = peer_info.get("room")
            if room:
                await self._leave_room(peer_id, room)
            logger.info(f"Peer disconnected: {peer_id} (remaining: {len(self.peers)})")

    def _get_peer_list(self) -> list[dict[str, Any]]:
        """Get list of all connected peers"""
        peers: list[dict[str, Any]] = []
        for pid, info in self.peers.items():
            peers.append({
                "peer_id": pid,
                "room": info.get("room"),
                "role": info.get("role", "client"),
                "connected_at": info.get("connected_at")
            })
        return peers



# ============================================================================
# Browser-side WebRTC Client (JavaScript reference implementation)
# ============================================================================

BROWSER_CLIENT_JS = r"""
// WebRTC Client for Distributed AI Network
// Include this in your web page to connect to the signaling server

class DistributedAIWebRTC {
    constructor(signalingUrl = 'ws://localhost:8084') {
        this.signalingUrl = signalingUrl;
        this.ws = null;
        this.peerId = null;
        this.peerConnections = new Map(); // peerId -> RTCPeerConnection
        this.dataChannels = new Map(); // peerId -> RTCDataChannel
        this.room = 'default';
        this.role = 'client';
        this.capabilities = {};
        this.onMessageCallback = null;
        this.onPeerJoinCallback = null;
        this.onPeerLeaveCallback = null;
        this.onErrorCallback = null;
    }

    async connect(room = 'default', role = 'client', capabilities = {}) {
        this.room = room;
        this.role = role;
        this.capabilities = capabilities;

        return new Promise((resolve, reject) => {
            this.ws = new WebSocket(this.signalingUrl);

            this.ws.onopen = () => {
                console.log('Connected to signaling server');
                this.send({
                    type: 'join',
                    room: this.room,
                    role: this.role,
                    capabilities: this.capabilities
                });
            };

            this.ws.onmessage = (event) => {
                const data = JSON.parse(event.data);
                this._handleSignalingMessage(data);
            };

            this.ws.onerror = (error) => {
                console.error('WebSocket error:', error);
                if (this.onErrorCallback) this.onErrorCallback(error);
            };

            this.ws.onclose = () => {
                console.log('Disconnected from signaling server');
            };

            // Wait for welcome message
            const checkWelcome = setInterval(() => {
                if (this.peerId) {
                    clearInterval(checkWelcome);
                    resolve(this.peerId);
                }
            }, 100);
        });
    }

    _handleSignalingMessage(data) {
        switch (data.type) {
            case 'welcome':
                this.peerId = data.peer_id;
                console.log('Connected as:', this.peerId);
                break;

            case 'peer_list':
                data.peers.forEach(peer => {
                    if (peer.peer_id !== this.peerId) {
                        this._createPeerConnection(peer.peer_id, true);
                    }
                });
                break;

            case 'peer_joined':
                console.log('Peer joined:', data.peer_id);
                this._createPeerConnection(data.peer_id, true);
                if (this.onPeerJoinCallback) this.onPeerJoinCallback(data);
                break;

            case 'peer_left':
                console.log('Peer left:', data.peer_id);
                this._closePeerConnection(data.peer_id);
                if (this.onPeerLeaveCallback) this.onPeerLeaveCallback(data);
                break;

            case 'offer':
                this._handleOffer(data.from, data.payload);
                break;

            case 'answer':
                this._handleAnswer(data.from, data.payload);
                break;

            case 'ice_candidate':
                this._handleIceCandidate(data.from, data.payload);
                break;

            case 'model_response':
                if (this.onMessageCallback) this.onMessageCallback(data);
                break;
        }
    }

    _createPeerConnection(targetPeerId, isInitiator) {
        if (this.peerConnections.has(targetPeerId)) {
            return this.peerConnections.get(targetPeerId);
        }

        const pc = new RTCPeerConnection({
            iceServers: [
                { urls: 'stun:stun.l.google.com:19302' },
                { urls: 'stun:stun1.l.google.com:19302' }
            ]
        });

        this.peerConnections.set(targetPeerId, pc);

        // Create data channel for model inference
        const channel = pc.createDataChannel('inference', {
            ordered: true,
            maxRetransmits: 3
        });

        this.dataChannels.set(targetPeerId, channel);

        channel.onopen = () => {
            console.log('Data channel opened with', targetPeerId);
        };

        channel.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                if (this.onMessageCallback) {
                    this.onMessageCallback(data, targetPeerId);
                }
            } catch (e) {
                console.error('Error parsing message:', e);
            }
        };

        channel.onclose = () => {
            console.log('Data channel closed with', targetPeerId);
        };

        // Handle ICE candidates
        pc.onicecandidate = (event) => {
            if (event.candidate) {
                this.send({
                    type: 'ice_candidate',
                    target: targetPeerId,
                    payload: event.candidate.toJSON()
                });
            }
        };

        // Handle incoming data channels
        pc.ondatachannel = (event) => {
            const channel = event.channel;
            this.dataChannels.set(targetPeerId, channel);

            channel.onmessage = (event) => {
                try {
                    const data = JSON.parse(event.data);
                    if (this.onMessageCallback) {
                        this.onMessageCallback(data, targetPeerId);
                    }
                } catch (e) {
                    console.error('Error parsing message:', e);
                }
            };
        };

        // Create offer if initiator
        if (isInitiator) {
            pc.createOffer().then(offer => {
                return pc.setLocalDescription(offer);
            }).then(() => {
                this.send({
                    type: 'offer',
                    target: targetPeerId,
                    payload: pc.localDescription
                });
            });
        }

        return pc;
    }

    async _handleOffer(fromPeer, offer) {
        const pc = this._createPeerConnection(fromPeer, false);
        await pc.setRemoteDescription(new RTCSessionDescription(offer));

        const answer = await pc.createAnswer();
        await pc.setLocalDescription(answer);

        this.send({
            type: 'answer',
            target: fromPeer,
            payload: pc.localDescription
        });
    }

    async _handleAnswer(fromPeer, answer) {
        const pc = this.peerConnections.get(fromPeer);
        if (pc) {
            await pc.setRemoteDescription(new RTCSessionDescription(answer));
        }
    }

    async _handleIceCandidate(fromPeer, candidate) {
        const pc = this.peerConnections.get(fromPeer);
        if (pc) {
            try {
                await pc.addIceCandidate(new RTCIceCandidate(candidate));
            } catch (e) {
                console.error('Error adding ICE candidate:', e);
            }
        }
    }

    send(data) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify(data));
        }
    }

    // High-level API for model inference
    async infer(modelId, prompt, targetPeerId = null) {
        return new Promise((resolve, reject) => {
            const requestId = 'req_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);

            // Set up one-time response handler
            const handler = (data, fromPeer) => {
                if (data.request_id === requestId) {
                    this.off('message', handler);
                    if (data.success) {
                        resolve(data);
                    } else {
                        reject(new Error(data.error || 'Inference failed'));
                    }
                }
            };

            this.on('message', handler);

            // Send to specific peer or broadcast to all workers
            const target = targetPeerId || this._findWorkerPeer();
            if (!target) {
                reject(new Error('No worker available'));
                return;
            }

            const channel = this.dataChannels.get(target);
            if (channel && channel.readyState === 'open') {
                channel.send(JSON.stringify({
                    request_id: requestId,
                    model: modelId,
                    prompt: prompt,
                    params: { temperature: 0.7, max_tokens: 100 }
                }));
            } else {
                reject(new Error('Data channel not ready'));
            }

            // Timeout
            setTimeout(() => {
                this.off('message', handler);
                reject(new Error('Inference timeout'));
            }, 120000);
        });
    }

    _findWorkerPeer() {
        for (const [peerId, pc] of this.peerConnections) {
            // Check if peer is a worker (has model capabilities)
            // This is simplified - in real impl, check capabilities
            return peerId;
        }
        return null;
    }

    on(event, callback) {
        if (event === 'message') this.onMessageCallback = callback;
        else if (event === 'peer_join') this.onPeerJoinCallback = callback;
        else if (event === 'peer_leave') this.onPeerLeaveCallback = callback;
        else if (event === 'error') this.onErrorCallback = callback;
    }

    off(event, callback) {
        if (event === 'message') this.onMessageCallback = null;
    }

    disconnect() {
        this.peerConnections.forEach((pc, peerId) => {
            pc.close();
        });
        this.peerConnections.clear();
        this.dataChannels.clear();

        if (this.ws) {
            this.ws.close();
        }
    }
}

// Usage example:
// const ai = new DistributedAIWebRTC('ws://localhost:8084');
// await ai.connect('default', 'client', { gpu: true });
// const result = await ai.infer('qwen2.5:1.5b', 'Hello, how are you?');
// console.log(result.text);
"""


