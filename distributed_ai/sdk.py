"""
SDK for Distributed AI Network

Provides easy-to-use client libraries for integrating with the distributed AI network.
Supports both synchronous and asynchronous usage patterns.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, AsyncGenerator, Callable
from pathlib import Path
from contextlib import asynccontextmanager

import aiohttp
import websockets

logger = logging.getLogger(__name__)


@dataclass
class DistributedAIConfig:
    """Configuration for Distributed AI client"""
    # Network
    bootstrap_nodes: List[str] = field(default_factory=list)
    signaling_server: str = "ws://localhost:8084"
    
    # Model
    default_model: str = "qwen2.5:1.5b"
    default_provider: str = "local"
    
    # Inference
    max_tokens: int = 300
    temperature: float = 0.7
    top_p: float = 0.95
    stream: bool = False
    
    # Security
    encryption_enabled: bool = True
    verify_ssl: bool = True
    
    # Timeouts
    connect_timeout: float = 10.0
    inference_timeout: float = 120.0
    stream_timeout: float = 30.0
    
    # Retries
    max_retries: int = 3
    retry_delay: float = 1.0
    
    # Local paths
    model_dir: str = "./models"
    cache_dir: str = "./cache"


@dataclass
class InferenceOptions:
    """Options for inference requests"""
    model: Optional[str] = None
    provider: Optional[str] = None
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    stream: Optional[bool] = None
    system_prompt: Optional[str] = None
    stop_sequences: List[str] = field(default_factory=list)
    stop_at_token_limit: bool = True


@dataclass
class InferenceResult:
    """Result from inference"""
    text: str
    tokens: int
    latency_ms: float
    model: str
    provider: str
    finish_reason: str = "stop"
    usage: Dict = field(default_factory=dict)
    metadata: Dict = field(default_factory=dict)


@dataclass
class ModelInfo:
    """Model information"""
    model_id: str
    name: str
    description: str
    parameter_count: int
    size_mb: float
    category: str
    tags: List[str]
    price_per_inference: int
    rating: float
    downloads: int
    verified: bool
    sharded: bool
    shard_count: int


class DistributedAIClient:
    """
    High-level client for interacting with the Distributed AI Network.
    
    Usage:
        client = DistributedAIClient()
        result = await client.infer("Hello, world!")
        print(result.text)
    """
    
    def __init__(self, config: DistributedAIConfig = None, **kwargs):
        self.config = config or DistributedAIConfig(**kwargs)
        self.session: Optional[aiohttp.ClientSession] = None
        self.ws: Optional[websockets.WebSocketClientProtocol] = None
        self.node_id: Optional[str] = None
        self.connected = False
        
        # Event handlers
        self._event_handlers: Dict[str, List[Callable]] = defaultdict(list)
        
        # Connection state
        self._connected = False
        self._reconnecting = False
        self._reconnect_task: Optional[asyncio.Task] = None

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.disconnect()

    async def connect(self, node_id: str = None) -> str:
        """Connect to the distributed AI network"""
        if self._connected:
            return self.node_id or ""
        
        self.node_id = node_id or f"client-{secrets.token_hex(8)}"
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=self.config.connect_timeout),
            connector=aiohttp.TCPConnector(ssl=self.config.verify_ssl)
        )
        
        # Try to connect to signaling server
        try:
            self.ws = await websockets.connect(
                self.config.signaling_server,
                ping_interval=20,
                ping_timeout=10
            )
            self._connected = True
            
            # Register with signaling server
            await self._send_ws({
                "type": "join",
                "peer_id": self.node_id,
                "role": "client",
                "capabilities": {}
            })
            
            # Start message handler
            asyncio.create_task(self._ws_message_handler())
            
        except Exception as e:
            logger.warning(f"Could not connect to signaling server: {e}")
            # Continue without WebRTC
        
        self._connected = True
        self._emit("connected", {"node_id": self.node_id})
        logger.info(f"Connected as {self.node_id}")
        return self.node_id

    async def disconnect(self):
        """Disconnect from the network"""
        if not self._connected:
            return
        
        self._connected = False
        
        if self.ws:
            await self.ws.close()
            self.ws = None
        
        if self.session:
            await self.session.close()
            self.session = None
        
        if self._reconnect_task:
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
        
        self._emit("disconnected", {})
        logger.info("Disconnected from network")

    async def _ws_message_handler(self):
        """Handle incoming WebSocket messages"""
        try:
            async for message in self.ws:
                data = json.loads(message)
                await self._handle_ws_message(data)
        except Exception as e:
            logger.warning(f"WebSocket error: {e}")
            if self._connected:
                self._schedule_reconnect()

    async def _handle_ws_message(self, data: dict):
        """Handle incoming signaling message"""
        msg_type = data.get("type")
        
        if msg_type == "welcome":
            self.node_id = data.get("peer_id", self.node_id)
            self._emit("welcome", data)
            
        elif msg_type == "peer_list":
            for peer in data.get("peers", []):
                self._emit("peer_joined", peer)
                
        elif msg_type == "peer_joined":
            self._emit("peer_joined", data)
            
        elif msg_type == "peer_left":
            self._emit("peer_left", data)
            
        elif msg_type in ["offer", "answer", "ice_candidate"]:
            self._emit(f"webrtc_{msg_type}", data)
            
        elif msg_type == "model_response":
            self._emit("model_response", data)
            
        elif msg_type == "error":
            self._emit("error", data)

    def _schedule_reconnect(self):
        """Schedule reconnection attempt"""
        if self._reconnecting or self._reconnect_task:
            return
        
        async def _reconnect():
            self._reconnecting = True
            for attempt in range(self.config.max_retries):
                await asyncio.sleep(self.config.retry_delay * (attempt + 1))
                try:
                    await self.connect()
                    self._reconnecting = False
                    return
                except Exception as e:
                    logger.warning(f"Reconnection attempt {attempt + 1} failed: {e}")
            self._reconnecting = False
            self._emit("reconnect_failed", {})
        
        self._reconnect_task = asyncio.create_task(_reconnect())

    async def _send_ws(self, data: dict):
        """Send message over WebSocket"""
        if self.ws and self.ws.open:
            await self.ws.send(json.dumps(data))

    # ========================================================================
    # Inference API
    # ========================================================================

    async def infer(
        self,
        prompt: str,
        options: InferenceOptions = None
    ) -> InferenceResult:
        """
        Run inference on the distributed network.
        
        Args:
            prompt: The prompt to send to the model
            options: Inference options (model, provider, etc.)
            
        Returns:
            InferenceResult with the generated text and metadata
        """
        if not self._connected:
            await self.connect()
        
        opts = options or InferenceOptions()
        
        # Build request
        request = {
            "prompt": prompt,
            "model": opts.model or self.config.default_model,
            "provider": opts.provider or self.config.default_provider,
            "max_tokens": opts.max_tokens or self.config.max_tokens,
            "temperature": opts.temperature if opts.temperature is not None else self.config.temperature,
            "top_p": opts.top_p if opts.top_p is not None else self.config.top_p,
            "stream": opts.stream if opts.stream is not None else self.config.stream,
            "system_prompt": opts.system_prompt,
            "stop_sequences": opts.stop_sequences,
            "stop_at_token_limit": opts.stop_at_token_limit
        }
        
        if opts.system_prompt:
            request["system"] = opts.system_prompt
        
        # Try WebRTC first if connected
        if self.ws and self.ws.open:
            try:
                return await self._infer_webrtc(request)
            except Exception as e:
                logger.warning(f"WebRTC inference failed, falling back to HTTP: {e}")
        
        # Fallback to HTTP API
        return await self._infer_http(request)

    async def _infer_webrtc(self, request: dict) -> InferenceResult:
        """Run inference via WebRTC data channel"""
        # Find available worker peer
        # This is simplified - real implementation would track worker peers
        request_id = f"req_{int(time.time() * 1000)}_{secrets.token_hex(4)}"
        
        # Send request via data channel
        # This is simplified - real impl would use data channels
        future = asyncio.Future()
        request_id_key = request_id
        
        # Store future for response
        if not hasattr(self, '_pending_requests'):
            self._pending_requests = {}
        self._pending_requests[request_id_key] = future
        
        # Send request
        await self._send_ws({
            "type": "model_request",
            "request_id": request_id,
            "payload": request
        })
        
        try:
            response = await asyncio.wait_for(future, timeout=self.config.inference_timeout)
            return InferenceResult(**response)
        except asyncio.TimeoutError:
            raise TimeoutError("Inference request timed out")
        finally:
            self._pending_requests.pop(request_id_key, None)

    async def _infer_http(self, request: dict) -> InferenceResult:
        """Run inference via HTTP API"""
        if not self.session:
            self.session = aiohttp.ClientSession()
        
        url = f"http://localhost:8080/api/inference"  # Default to local
        
        # Try to find a worker peer
        # In production, this would discover from the network
        
        try:
            async with self.session.post(
                url,
                json=request,
                timeout=aiohttp.ClientTimeout(total=self.config.inference_timeout)
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise RuntimeError(f"Inference failed: {resp.status} - {text}")
                
                data = await resp.json()
                return InferenceResult(
                    text=data.get("text", ""),
                    tokens=data.get("tokens", 0),
                    latency_ms=data.get("latency_ms", 0),
                    model=request.get("model", "unknown"),
                    provider=request.get("provider", "local"),
                    finish_reason=data.get("finish_reason", "stop"),
                    usage=data.get("usage", {}),
                    metadata=data.get("metadata", {})
                )
        except asyncio.TimeoutError:
            raise TimeoutError("Inference request timed out")
        except aiohttp.ClientError as e:
            raise RuntimeError(f"HTTP inference failed: {e}")

    async def stream_infer(
        self,
        prompt: str,
        options: InferenceOptions = None
    ) -> AsyncGenerator[str, None]:
        """
        Stream inference tokens as they are generated.
        
        Args:
            prompt: The prompt to send to the model
            options: Inference options
            
        Yields:
            Text chunks as they are generated
        """
        opts = options or InferenceOptions()
        opts.stream = True
        
        request = {
            "prompt": prompt,
            "model": opts.model or self.config.default_model,
            "provider": opts.provider or self.config.default_provider,
            "max_tokens": opts.max_tokens or self.config.max_tokens,
            "temperature": opts.temperature if opts.temperature is not None else self.config.temperature,
            "top_p": opts.top_p if opts.top_p is not None else self.config.top_p,
            "stream": True,
            "system_prompt": opts.system_prompt,
            "stop_sequences": opts.stop_sequences
        }
        
        if not self.session:
            self.session = aiohttp.ClientSession()
        
        url = f"http://localhost:8080/api/inference/stream"
        
        try:
            async with self.session.post(
                url,
                json=request,
                timeout=aiohttp.ClientTimeout(total=self.config.stream_timeout)
            ) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise RuntimeError(f"Stream inference failed: {resp.status} - {text}")
                
                async for line in resp.content:
                    if line:
                        line = line.decode('utf-8').strip()
                        if line.startswith("data: "):
                            data = json.loads(line[6:])
                            if "token" in data:
                                yield data["token"]
                            elif "done" in data:
                                break
        except asyncio.TimeoutError:
            raise TimeoutError("Stream inference timed out")

    # ========================================================================
    # Model Management
    # ========================================================================

    async def list_models(self, 
                          query: str = "",
                          category: str = None,
                          tags: List[str] = None,
                          author: str = None,
                          format: str = None,
                          min_rating: float = 0.0,
                          max_price: int = None,
                          verified_only: bool = False,
                          sort_by: str = "relevance",
                          limit: int = 20,
                          offset: int = 0) -> List[ModelInfo]:
        """List available models in the marketplace"""
        if not self.session:
            self.session = aiohttp.ClientSession()
        
        params = {
            "q": query,
            "category": category,
            "tags": ",".join(tags) if tags else None,
            "author": author,
            "format": format,
            "min_rating": min_rating,
            "max_price": max_price,
            "verified": "true" if True else "false",
            "sort": "relevance",
            "limit": limit,
            "offset": 0
        }
        
        # Remove None values
        params = {k: v for k, v in params.items() if v is not None}
        
        async with self.session.get(
            "http://localhost:8080/api/models",
            params=params
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Failed to list models: {resp.status}")
            data = await resp.json()
            return [ModelInfo(**m) for m in data.get("models", [])]

    async def get_model(self, model_id: str) -> ModelInfo:
        """Get model details by ID"""
        if not self.session:
            self.session = aiohttp.ClientSession()
        
        async with self.session.get(
            f"http://localhost:8080/api/models/{model_id}"
        ) as resp:
            if resp.status == 404:
                raise ValueError(f"Model not found: {model_id}")
            if resp.status != 200:
                raise RuntimeError(f"Failed to get model: {resp.status}")
            data = await resp.json()
            return ModelInfo(**data)

    async def download_model(self, model_id: str, destination: str = None) -> str:
        """Download a model from the marketplace"""
        # This would download the model file
        # For now, return the model info
        model = await self.get_model(model_id)
        return model.file_url

    # ========================================================================
    # Incentives & Rewards
    # ========================================================================

    async def get_balance(self) -> int:
        """Get current token balance"""
        # Would query the incentive manager
        return 0

    async def get_stake(self) -> int:
        """Get current stake"""
        return 0

    async def stake_tokens(self, amount: int) -> str:
        """Stake tokens to become validator"""
        # Would call incentive manager
        return ""

    async def unstake_tokens(self, amount: int) -> str:
        """Unstake tokens"""
        return ""

    def is_validator(self) -> bool:
        """Check if node is a validator"""
        return False

    # ========================================================================
    # Encryption
    # ========================================================================

    def encrypt_data(self, data: bytes, key_id: str) -> bytes:
        """Encrypt data for secure transmission"""
        # Would use encryption module
        return data

    def decrypt_data(self, data: bytes, key_id: str) -> bytes:
        """Decrypt received data"""
        return data

    # ========================================================================
    # Event System
    # ========================================================================

    def on(self, event: str, handler: Callable):
        """Register event handler"""
        self._event_handlers[event].append(handler)

    def off(self, event: str, handler: Callable = None):
        """Remove event handler"""
        if handler:
            self._event_handlers[event] = [
                h for h in self._event_handlers[event] if h != handler
            ]
        else:
            self._event_handlers[event] = []

    def _emit(self, event: str, data: Any):
        """Emit event to handlers"""
        for handler in self._event_handlers.get(event, []):
            try:
                if asyncio.iscoroutinefunction(handler):
                    asyncio.create_task(handler(data))
                else:
                    handler(data)
            except Exception as e:
                logger.error(f"Error in event handler for {event}: {e}")

    # ========================================================================
    # Utility Methods
    # ========================================================================

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def health_check(self) -> Dict:
        """Check health of the connection"""
        return {
            "connected": self._connected,
            "node_id": self.node_id,
            "ws_connected": self.ws is not None and self.ws.open if self.ws else False,
            "session_open": self.session is not None and not self.session.closed if self.session else False
        }

    async def get_network_stats(self) -> Dict:
        """Get network statistics"""
        return {
            "node_id": self.node_id,
            "connected": self._connected,
            "peers": 0,  # Would be tracked in real implementation
            "models_cached": 0
        }


class DistributedAISyncClient:
    """
    Synchronous wrapper around DistributedAIClient for simple use cases.
    """
    
    def __init__(self, config: DistributedAIConfig = None):
        self._async_client = DistributedAIClient(config)
        self._loop = None
    
    def _get_loop(self):
        if self._loop is None:
            try:
                self._loop = asyncio.get_event_loop()
            except RuntimeError:
                self._loop = asyncio.new_event_loop()
                asyncio.set_event_loop(self._loop)
        return self._loop
    
    def connect(self, node_id: str = None) -> str:
        return self._loop.run_until_complete(self._async_client.connect(node_id))
    
    def disconnect(self):
        self._loop.run_until_complete(self._async_client.disconnect())
    
    def infer(self, prompt: str, options: InferenceOptions = None) -> InferenceResult:
        return self._loop.run_until_complete(self._async_client.infer(prompt, options))
    
    def list_models(self, **kwargs) -> List[ModelInfo]:
        return self._loop.run_until_complete(self._async_client.list_models(**kwargs))
    
    def get_model(self, model_id: str) -> ModelInfo:
        return self._loop.run_until_complete(self._async_client.get_model(model_id))
    
    def __enter__(self):
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()


# ========================================================================
# High-level convenience functions
# ========================================================================

async def quick_infer(
    prompt: str,
    model: str = "qwen2.5:1.5b",
    **kwargs
) -> InferenceResult:
    """Quick one-off inference without managing client lifecycle"""
    async with DistributedAIClient() as client:
        return await client.infer(prompt, InferenceOptions(model=model, **kwargs))


def infer_sync(
    prompt: str,
    model: str = "qwen2.5:1.5b",
    **kwargs
) -> InferenceResult:
    """Synchronous inference for simple scripts"""
    return asyncio.run(quick_infer(prompt, model, **kwargs))


async def stream_infer(
    prompt: str,
    model: str = "qwen2.5:1.5b",
    **kwargs
) -> AsyncGenerator[str, None]:
    """Stream inference tokens"""
    async with DistributedAIClient() as client:
        async for token in client.stream_infer(prompt, InferenceOptions(model=model, **kwargs)):
            yield token


# ========================================================================
# Factory functions
# ========================================================================

def create_client(
    bootstrap_nodes: List[str] = None,
    model: str = "qwen2.5:1.5b",
    **kwargs
) -> DistributedAIClient:
    """Create a configured client"""
    config = DistributedAIConfig(
        bootstrap_nodes=bootstrap_nodes or [],
        default_model=model,
        **kwargs
    )
    return DistributedAIClient(config)


def create_sync_client(
    bootstrap_nodes: List[str] = None,
    model: str = "qwen2.5:1.5b",
    **kwargs
) -> DistributedAISyncClient:
    """Create a synchronous client"""
    config = DistributedAIConfig(
        bootstrap_nodes=bootstrap_nodes or [],
        default_model=model,
        **kwargs
    )
    return DistributedAISyncClient(config)


# Export
__all__ = [
    "DistributedAIConfig",
    "InferenceOptions",
    "InferenceResult",
    "ModelInfo",
    "DistributedAIClient",
    "DistributedAISyncClient",
    "quick_infer",
    "infer_sync",
    "stream_infer",
    "create_client",
    "create_sync_client",
]