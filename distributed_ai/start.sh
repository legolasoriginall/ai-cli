#!/bin/bash
"""
Startup script for Distributed AI Network Node

Usage:
    ./start.sh [options]

Options:
    --node-id ID        Unique node identifier (auto-generated if not provided)
    --role ROLE         Node role: worker|coordinator|bootstrap|client (default: worker)
    --bootstrap ADDR    Bootstrap node address (can be specified multiple times)
    --web-port PORT     Web UI port (default: 8080)
    --model-dir DIR     Model directory (default: ./models)
    --help              Show this help message

Examples:
    # Start a worker node
    ./start.sh --role worker

    # Start a bootstrap node (first node in network)
    ./start.sh --role bootstrap --web-port 8080

    # Start a worker connecting to bootstrap
    ./start.sh --role worker --bootstrap /ip4/192.168.1.100/tcp/8080/ws
"""

set -e

# Default values
NODE_ID=""
ROLE="worker"
BOOTSTRAP_NODES=()
WEB_PORT=8080
MODEL_DIR="./models"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --node-id)
            NODE_ID="$2"
            shift 2
            ;;
        --role)
            ROLE="$2"
            shift 2
            ;;
        --bootstrap)
            BOOTSTRAP_NODES+=("$2")
            shift 2
            ;;
        --web-port)
            WEB_PORT="$2"
            shift 2
            ;;
        --model-dir)
            MODEL_DIR="$2"
            shift 2
            ;;
        --help)
            echo "$0 - Distributed AI Network Node"
            echo ""
            echo "Usage: $0 [options]"
            echo ""
            echo "Options:"
            echo "  --node-id ID        Unique node identifier (auto-generated if not provided)"
            echo "  --role ROLE         Node role: worker|coordinator|bootstrap|client (default: worker)"
            echo "  --bootstrap ADDR    Bootstrap node address (can be specified multiple times)"
            echo "  --web-port PORT     Web UI port (default: 8080)"
            echo "  --model-dir DIR     Model directory (default: ./models)"
            echo "  --help              Show this help message"
            exit 0
            ;;
        *)
            echo -e "${RED}Unknown option: $1${NC}"
            exit 1
            ;;
    esac
done

# Validate role
if [[ ! "$ROLE" =~ ^(worker|coordinator|bootstrap|client)$ ]]; then
    echo -e "${RED}Invalid role: $ROLE${NC}"
    echo "Valid roles: worker, coordinator, bootstrap, client"
    exit 1
fi

# Create model directory if it doesn't exist
mkdir -p "$MODEL_DIR"

# Build bootstrap args
BOOTSTRAP_ARGS=()
for addr in "${BOOTSTRAP_NODES[@]}"; do
    BOOTSTRAP_ARGS+=("--bootstrap" "$addr")
done

# Build node id arg
NODE_ID_ARG=()
if [[ -n "$NODE_ID" ]]; then
    NODE_ID_ARG=("--node-id" "$NODE_ID")
fi

echo -e "${BLUE}╔══════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║         Distributed AI Network Node v0.1.0               ║${NC}"
echo -e "${BLUE}╚══════════════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "${GREEN}Configuration:${NC}"
echo -e "  Node ID:     ${YELLOW}${NODE_ID:-auto-generated}${NC}"
echo -e "  Role:        ${YELLOW}$ROLE${NC}"
echo -e "  Web Port:    ${YELLOW}$WEB_PORT${NC}"
echo -e "  Model Dir:   ${YELLOW}$MODEL_DIR${NC}"
if [[ ${#BOOTSTRAP_NODES[@]} -gt 0 ]]; then
    echo -e "  Bootstrap:   ${YELLOW}${BOOTSTRAP_NODES[*]}${NC}"
else
    echo -e "  Bootstrap:   ${YELLOW}none (this node is bootstrap)${NC}"
fi
echo ""

# Check Python and dependencies
echo -e "${BLUE}Checking dependencies...${NC}"
if ! command -v python3 &> /dev/null; then
    echo -e "${RED}Python 3 not found. Please install Python 3.10+${NC}"
    exit 1
fi

PYTHON_VERSION=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo -e "  Python: ${GREEN}$PYTHON_VERSION${NC}"

# Check if we're in a virtual environment
if [[ -z "$VIRTUAL_ENV" ]]; then
    echo -e "${YELLOW}Warning: Not in a virtual environment. Consider using one.${NC}"
fi

# Install dependencies if needed
if [[ ! -d "venv" ]] && [[ -z "$VIRTUAL_ENV" ]]; then
    echo -e "${YELLOW}Creating virtual environment...${NC}"
    python3 -m venv venv
    source venv/bin/activate
    pip install -q --upgrade pip
    pip install -q -r requirements.txt
else
    source venv/bin/activate 2>/dev/null || true
fi

echo -e "${GREEN}Starting node...${NC}"
echo ""

# Run the node
cd "$(dirname "$0")"
python3 -m distributed_ai \
    "${NODE_ID_ARG[@]}" \
    --role "$ROLE" \
    "${BOOTSTRAP_ARGS[@]}" \
    --web-port "$WEB_PORT" \
    --model-dir "$MODEL_DIR"