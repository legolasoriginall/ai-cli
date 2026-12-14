#!/usr/bin/env python3
"""
Distributed AI Network - Main Entry Point

A decentralized AI inference network that:
- Runs without central servers
- Distributes model shards across nodes
- Coordinates inference via P2P
- Accessible via web UI
- Works on consumer hardware
"""

import asyncio
import logging
import sys

from .node import main as node_main

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

if __name__ == "__main__":
    try:
        asyncio.run(node_main())
    except KeyboardInterrupt:
        print("\nShutting down...")
    except Exception as e:
        logging.error(f"Fatal error: {e}")
        sys.exit(1)
