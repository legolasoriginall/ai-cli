# Distributed AI Network

A **Tor-like P2P AI Inference Network** - run AI models without central servers, distribute computation across nodes, and access via web UI.

## 🌟 Features

- **🌐 Fully Decentralized** - No central server required, nodes form a P2P mesh
- **🔀 Model Sharding** - Large models split across multiple nodes automatically
- **🤝 P2P Inference** - Requests route through multiple nodes for distributed execution
- **🌍 Web UI** - Chat interface accessible from any browser
- **📦 Model Agnostic** - Works with any Hugging Face compatible model
- **🏠 Runs Locally** - Runs on consumer hardware (CPU/GPU)
- **🐳 Docker Ready** - Deploy with docker-compose in minutes

## 🏗 Architecture

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Bootstrap │◄───►│   Worker 1  │◄───►│   Worker 2  │
│   (Seed)    │     │  (Shard 0)  │     │  (Shard 1)  │
└──────┬──────┘     └──────┬──────┘     └──────┬──────┘
       │                   │                   │
       ▼                   ▼                   ▼
┌─────────────────────────────────────────────────────┐
│                    Web UI (Port 8080)               │
│  • Chat Interface    • Node Status    • Model List  │
└─────────────────────────────────────────────────────┘
```

## 🚀 Quick Start

### Option 1: Docker Compose (Recommended)

```bash
# Clone and enter directory
cd distributed_ai

# Start the network (bootstrap + 2 workers + coordinator)
docker-compose up -d

# Access Web UI
open http://localhost:8080
```

### Option 2: Native Python

```bash
# Install dependencies
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Start bootstrap node (first node)
python3 -m distributed_ai --role bootstrap --web-port 8080

# In another terminal, start worker
python3 -m distributed_ai --role worker --bootstrap /ip4/127.0.0.1/tcp/9000/ws --web-port 8081

# Access Web UI at http://localhost:8080
```

### Option 3: Startup Script

```bash
# Make executable
chmod +x start.sh

# Start bootstrap node
./start.sh --role bootstrap --web-port 8080

# Start worker (in another terminal)
./start.sh --role worker --bootstrap /ip4/192.168.1.100/tcp/9000/ws
```

## 🌐 Network Topology

| Role | Description | Ports |
|------|-------------|-------|
| **Bootstrap** | Seed node for discovery | 8080 (UI), 9000 (P2P) |
| **Worker** | Runs model shards | 8081+ (UI), 9000+ (P2P) |
| **Coordinator** | Manages shard assignments | 8083 (UI) |
| **Client** | Requests inference only | 8084+ (UI) |

## 🤖 Model Sharding

Models are automatically split into shards:

```
Model (32 layers) → 4 Shards
┌─────────────────────────────────────┐
│ Shard 0: Layers 0-7   → Worker 1    │
│ Shard 1: Layers 8-15  → Worker 2    │
│ Shard 2: Layers 16-23 → Worker 3    │
│ Shard 3: Layers 24-31 → Worker 4    │
└─────────────────────────────────────┘
```

Each shard runs on a different node, enabling:
- **Horizontal scaling** - Add workers for larger models
- **Memory efficiency** - Each node only loads its shard
- **Fault tolerance** - Redundant shards for availability

## 🌐 Web UI

Access the web interface at `http://localhost:8080`:

- **💬 Chat Interface** - Chat with distributed models
- **🤖 Model List** - See available models and shard distribution
- **🌐 Network View** - Real-time node status and shard assignments
- **⚡ Real-time Updates** - WebSocket for live updates

## 🔧 Configuration

### Environment Variables

```bash
# P2P Network
AI_P2P_PORT=9000           # P2P port
AI_BOOTSTRAP_NODES=""      # Comma-separated bootstrap addresses

# Model
AI_MODEL_DIR=./models      # Model directory
AI_SHARD_COUNT=4           # Default shard count

# Web UI
AI_WEB_HOST=0.0.0.0        # Bind address
AI_WEB_PORT=8080           # Web UI port

# Model Inference
AI_OLLAMA_URL=http://localhost:11434
AI_LMSTUDIO_URL=http://localhost:1234/v1
```

### Command Line Options

```bash
python3 -m distributed_ai --help

Options:
  --node-id ID          Unique node identifier
  --role ROLE           worker|coordinator|bootstrap|client
  --bootstrap ADDR      Bootstrap node address (multiaddr)
  --web-port PORT       Web UI port (default: 8080)
  --model-dir DIR       Model directory (default: ./models)
```

## 🔧 Adding Models

Place models in the `models/` directory:

```
models/
├── qwen2.5-1.5b/
│   ├── config.json
│   ├── pytorch_model.bin
│   └── tokenizer.json
├── llama-2-7b/
│   └── ...
└── mistral-7b/
    └── ...
```

Models are automatically discovered and sharded on startup.

## 🐳 Docker Deployment

### Single Node (All-in-One)
```bash
docker run -d \
  -p 8080:8080 \
  -v ./models:/models \
  distributed-ai:latest \
  --role bootstrap
```

### Multi-Node Cluster
```bash
# Terminal 1: Bootstrap
docker run -d --name bootstrap \
  -p 8080:8080 -p 9000:9000 \
  -v ./models:/models \
  distributed-ai:latest --role bootstrap

# Terminal 2: Worker
docker run -d --name worker1 \
  -p 8081:8081 \
  -v ./models:/models \
  distributed-ai:latest \
  --role worker --bootstrap /ip4/host.docker.internal/tcp/9000/ws
```

### Docker Compose (Production)
```bash
docker-compose up -d

# Scale workers
docker-compose up -d --scale worker-1=3
```

## 🔒 Security

- **No Central Authority** - No single point of failure
- **Encrypted Transport** - WebSocket with TLS support (planned)
- **Node Reputation** - Nodes earn reputation for reliable inference
- **Local First** - Models never leave your network

## 📊 Monitoring

```bash
# Check node status
curl http://localhost:8080/api/status

# List nodes
curl http://localhost:8080/api/nodes

# List models
curl http://localhost:8080/api/models
```

## 🛠 Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest tests/

# Format code
black distributed_ai/
isort distributed_ai/

# Type check
mypy distributed_ai/
```

## 🗺 Roadmap

- [ ] **libp2p Integration** - Full DHT-based discovery
- [ ] **Model Encryption** - Encrypted model weights in transit
- [ ] **Incentive Layer** - Token rewards for compute providers
- [ ] **Mobile Support** - Lightweight client for mobile
- [ ] **GPU Pooling** - Dynamic GPU resource sharing
- [ ] **Federated Learning** - Collaborative model training

## 📄 License

MIT License - See LICENSE file for details.

## 🤝 Contributing

1. Fork the repository
2. Create feature branch (`git checkout -b feature/amazing-feature`)
3. Commit changes (`git commit -m 'Add amazing feature'`)
4. Push to branch (`git push origin feature/amazing-feature`)
5. Open Pull Request

## 📞 Support

- **Issues**: GitHub Issues
- **Discussions**: GitHub Discussions
- **Discord**: [Join our community](https://discord.gg/distributed-ai)

---

**Built with ❤️ for the decentralized AI community**