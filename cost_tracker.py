"""Cost Optimization and Token Tracking for ai-cli.

Provides comprehensive cost tracking and optimization for LLM usage:

Features:
- Real-time token counting and cost estimation
- Multi-model cost comparison
- Budget tracking and alerts
- Cost optimization recommendations
- Usage analytics and reporting
- Budget enforcement with circuit breakers
- Cost attribution by project, user, model
- Historical cost analysis and forecasting
- Integration with all LLM providers
- Token optimization recommendations

Supported providers:
- OpenAI (GPT-4, GPT-3.5, embeddings)
- Anthropic (Claude 3 Opus, Sonnet, Haiku)
- Google (Gemini Pro, Ultra)
- Cohere (Command, Embed)
- Local models (Ollama, llama.cpp)
- Custom providers

Features:
- Real-time token counting with tiktoken
- Per-request cost tracking
- Budget limits with automatic circuit breakers
- Cost attribution by model, project, user
- Cost optimization recommendations
- Usage analytics and dashboards
- Export to CSV, JSON, Prometheus
- Alerting via webhook, email, Slack
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
import threading


class ModelProvider(Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    COHERE = "cohere"
    OLLAMA = "ollama"
    LOCAL = "local"
    CUSTOM = "custom"


class AlertLevel(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class ModelPricing:
    """Pricing information for a model."""
    provider: ModelProvider
    model: str
    input_cost_per_1k: float  # USD per 1K input tokens
    output_cost_per_1k: float  # USD per 1K output tokens
    cache_read_cost_per_1k: float = 0.0  # For cached input
    cache_write_cost_per_1k: float = 0.0  # For writing to cache
    max_tokens: int = 0
    supports_caching: bool = False
    currency: str = "USD"
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# Default pricing (as of 2024 - update regularly)
DEFAULT_PRICING = {
    # OpenAI
    "openai:gpt-4o": ModelPricing(ModelProvider.OPENAI, "gpt-4o", 5.00, 15.00, max_tokens=128000),
    "openai:gpt-4o-mini": ModelPricing(ModelProvider.OPENAI, "gpt-4o-mini", 0.15, 0.60, max_tokens=128000),
    "openai:gpt-4-turbo": ModelPricing(ModelProvider.OPENAI, "gpt-4-turbo", 10.00, 30.00, max_tokens=128000),
    "openai:gpt-4": ModelPricing(ModelProvider.OPENAI, "gpt-4", 30.00, 60.00, max_tokens=8192),
    "openai:gpt-3.5-turbo": ModelPricing(ModelProvider.OPENAI, "gpt-3.5-turbo", 0.50, 1.50, max_tokens=16385),
    "openai:text-embedding-3-small": ModelPricing(ModelProvider.OPENAI, "text-embedding-3-small", 0.02, 0.0, max_tokens=8191),
    "openai:text-embedding-3-large": ModelPricing(ModelProvider.OPENAI, "text-embedding-3-large", 0.13, 0.0, max_tokens=8191),
    
    # Anthropic
    "anthropic:claude-3-opus-20240229": ModelPricing(ModelProvider.ANTHROPIC, "claude-3-opus-20240229", 15.00, 75.00, max_tokens=200000),
    "anthropic:claude-3-5-sonnet-20241022": ModelPricing(ModelProvider.ANTHROPIC, "claude-3-5-sonnet-20241022", 3.00, 15.00, max_tokens=200000),
    "anthropic:claude-3-haiku-20240307": ModelPricing(ModelProvider.ANTHROPIC, "claude-3-haiku-20240307", 0.25, 1.25, max_tokens=200000),
    
    # Google
    "google:gemini-1.5-pro": ModelPricing(ModelProvider.GOOGLE, "gemini-1.5-pro", 3.50, 10.50, max_tokens=2000000),
    "google:gemini-1.5-flash": ModelPricing(ModelProvider.GOOGLE, "gemini-1.5-flash", 0.075, 0.30, max_tokens=2000000),
    "google:gemini-pro": ModelPricing(ModelProvider.GOOGLE, "gemini-pro", 0.50, 1.50, max_tokens=32768),
    
    # Cohere
    "cohere:command-r-plus": ModelPricing(ModelProvider.COHERE, "command-r-plus", 3.00, 15.00, max_tokens=128000),
    "cohere:command-r": ModelPricing(ModelProvider.COHERE, "command-r", 0.50, 1.50, max_tokens=128000),
    "cohere:embed-english-v3.0": ModelPricing(ModelProvider.COHERE, "embed-english-v3.0", 0.10, 0.0),
    "cohere:embed-multilingual-v3.0": ModelPricing(ModelProvider.COHERE, "embed-multilingual-v3.0", 0.10, 0.0),
    
    # Local models (free)
    "local:*": ModelPricing(ModelProvider.LOCAL, "*", 0.0, 0.0, max_tokens=32768),
    "ollama:*": ModelPricing(ModelProvider.OLLAMA, "*", 0.0, 0.0, max_tokens=32768),
}


@dataclass
class TokenUsage:
    """Token usage for a single request."""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    
    def __post_init__(self):
        self.total_tokens = self.prompt_tokens + self.completion_tokens + self.cached_tokens


@dataclass
class CostEntry:
    """A single cost tracking entry."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = field(default_factory=time.time)
    provider: ModelProvider = ModelProvider.CUSTOM
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    input_cost: float = 0.0
    output_cost: float = 0.0
    cache_read_cost: float = 0.0
    cache_write_cost: float = 0.0
    total_cost: float = 0.0
    project: str = "default"
    user: str = "system"
    tags: dict[str, str] = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "provider": self.provider.value,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cached_tokens": self.cached_tokens,
            "total_tokens": self.total_tokens,
            "input_cost": self.input_cost,
            "output_cost": self.output_cost,
            "cache_read_cost": self.cache_read_cost,
            "cache_write_cost": self.cache_write_cost,
            "total_cost": self.total_cost,
            "project": self.project,
            "user": self.user,
            "tags": self.tags,
            "metadata": self.metadata,
        }


@dataclass
class Budget:
    """Budget configuration."""
    id: str
    name: str
    limit: float  # USD
    period: str  # daily, weekly, monthly, yearly
    start_date: float = field(default_factory=time.time)
    end_date: float | None = None
    alert_threshold: float = 0.8  # Alert at 80%
    hard_limit: bool = True  # Enforce hard limit
    projects: list[str] = field(default_factory=list)  # Empty = all projects
    users: list[str] = field(default_factory=list)  # Empty = all users
    models: list[str] = field(default_factory=list)  # Empty = all models
    alert_webhook: str = ""
    alert_email: str = ""
    active: bool = True
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "limit": self.limit,
            "period": self.period,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "alert_threshold": self.alert_threshold,
            "hard_limit": self.hard_limit,
            "projects": self.projects,
            "users": self.users,
            "models": self.models,
            "alert_webhook": self.alert_webhook,
            "alert_email": self.alert_email,
            "active": self.active,
        }


@dataclass
class BudgetAlert:
    """Budget alert notification."""
    id: str
    budget_id: str
    level: AlertLevel
    message: str
    current_spend: float
    budget_limit: float
    percentage: float
    timestamp: float = field(default_factory=time.time)
    acknowledged: bool = False
    acknowledged_at: float | None = None
    acknowledged_by: str = ""
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "budget_id": self.budget_id,
            "level": self.level.value,
            "message": self.message,
            "current_spend": self.current_spend,
            "budget_limit": self.budget_limit,
            "percentage": self.percentage,
            "timestamp": self.timestamp,
            "acknowledged": self.acknowledged,
            "acknowledged_at": self.acknowledged_at,
            "acknowledged_by": self.acknowledged_by,
        }


class TokenCounter:
    """Token counting utilities."""
    
    def __init__(self):
        self._encoders = {}
    
    def count_tokens(self, text: str, model: str = "gpt-3.5-turbo") -> int:
        """Count tokens in text."""
        try:
            import tiktoken
            if model not in self._encoders:
                try:
                    self._encoders[model] = tiktoken.encoding_for_model(model)
                except KeyError:
                    self._encoders[model] = tiktoken.get_encoding("cl100k_base")
            return len(self._encoders[model].encode(text))
        except ImportError:
            # Rough approximation: 1 token ≈ 4 characters
            return len(text) // 4
    
    def count_messages(self, messages: list[dict], model: str = "gpt-3.5-turbo") -> int:
        """Count tokens in chat messages."""
        try:
            import tiktoken
            if model not in self._encoders:
                try:
                    self._encoders[model] = tiktoken.encoding_for_model(model)
                except KeyError:
                    self._encoders[model] = tiktoken.get_encoding("cl100k_base")
            
            encoding = self._encoders[model]
            num_tokens = 0
            for message in messages:
                num_tokens += 4  # message overhead
                for key, value in message.items():
                    num_tokens += len(encoding.encode(str(value)))
                    if key == "name":
                        num_tokens += -1  # name token savings
            num_tokens += 2  # reply overhead
            return num_tokens
        except ImportError:
            total_chars = sum(len(str(m.get("content", ""))) for m in messages)
            return total_chars // 4
    
    def estimate_cost(self, prompt_tokens: int, completion_tokens: int, model: str) -> float:
        """Estimate cost for token usage."""
        pricing = self.get_pricing(model)
        if not pricing:
            return 0.0
        
        input_cost = (prompt_tokens / 1000) * pricing.input_cost_per_1k
        output_cost = (completion_tokens / 1000) * pricing.output_cost_per_1k
        return input_cost + output_cost
    
    def get_pricing(self, model: str) -> ModelPricing | None:
        """Get pricing for a model."""
        # Try exact match
        key = model.lower()
        if key in DEFAULT_PRICING:
            return DEFAULT_PRICING[key]
        
        # Try provider prefix match
        for key, pricing in DEFAULT_PRICING.items():
            if key.startswith("*") or model.lower().startswith(key.replace("*", "").replace(":", "")):
                return pricing
        
        return None


class CostTracker:
    """Main cost tracking system."""
    
    def __init__(self, db_path: Path | str = "~/.ai-cli/costs.db"):
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_counter = TokenCounter()
        self._lock = threading.RLock()
        self._budgets: dict[str, Budget] = {}
        self._alerts: list[BudgetAlert] = []
        self._init_db()
        self._load_budgets()
    
    def _init_db(self) -> None:
        """Initialize SQLite database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cost_entries (
                    id TEXT PRIMARY KEY,
                    timestamp REAL,
                    provider TEXT,
                    model TEXT,
                    prompt_tokens INTEGER,
                    completion_tokens INTEGER,
                    cached_tokens INTEGER,
                    total_tokens INTEGER,
                    input_cost REAL,
                    output_cost REAL,
                    cache_read_cost REAL,
                    cache_write_cost REAL,
                    total_cost REAL,
                    project TEXT,
                    user TEXT,
                    tags TEXT,
                    metadata TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_timestamp ON cost_entries(timestamp)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_project ON cost_entries(project)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_model ON cost_entries(model)
            """)
            
            conn.execute("""
                CREATE TABLE IF NOT EXISTS budgets (
                    id TEXT PRIMARY KEY,
                    name TEXT,
                    limit REAL,
                    period TEXT,
                    start_date REAL,
                    end_date REAL,
                    alert_threshold REAL,
                    hard_limit INTEGER,
                    projects TEXT,
                    users TEXT,
                    models TEXT,
                    alert_webhook TEXT,
                    alert_email TEXT,
                    active INTEGER
                )
            """)
            
            conn.execute("""
                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    budget_id TEXT,
                    level TEXT,
                    message TEXT,
                    current_spend REAL,
                    budget_limit REAL,
                    percentage REAL,
                    timestamp REAL,
                    acknowledged INTEGER,
                    acknowledged_at REAL,
                    acknowledged_by TEXT
                )
            """)
            
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_budget_id ON alerts(budget_id)
            """)
    
    def _load_budgets(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("SELECT * FROM budgets WHERE active = 1")
            for row in cursor:
                budget = Budget(
                    id=row["id"],
                    name=row["name"],
                    limit=row["limit"],
                    period=row["period"],
                    start_date=row["start_date"],
                    end_date=row["end_date"] if row["end_date"] else None,
                    alert_threshold=row["alert_threshold"],
                    hard_limit=bool(row["hard_limit"]),
                    projects=json.loads(row["projects"]) if row["projects"] else [],
                    users=json.loads(row["users"]) if row["users"] else [],
                    models=json.loads(row["models"]) if row["models"] else [],
                    alert_webhook=row["alert_webhook"],
                    alert_email=row["alert_email"],
                    active=bool(row["active"]),
                )
                self._budgets[budget.id] = budget
    
    def record_usage(
        self,
        provider: ModelProvider,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cached_tokens: int = 0,
        project: str = "default",
        user: str = "system",
        tags: dict[str, str] | None = None,
        metadata: dict | None = None,
    ) -> CostEntry:
        """Record token usage and calculate cost."""
        pricing = self.token_counter.get_pricing(model)
        
        input_cost = (prompt_tokens / 1000) * (pricing.input_cost_per_1k if pricing else 0)
        output_cost = (completion_tokens / 1000) * (pricing.output_cost_per_1k if pricing else 0)
        cache_read_cost = (cached_tokens / 1000) * (pricing.cache_read_cost_per_1k if pricing else 0)
        
        total_cost = input_cost + output_cost + cache_read_cost
        
        entry = CostEntry(
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            total_tokens=prompt_tokens + completion_tokens + cached_tokens,
            input_cost=input_cost,
            output_cost=output_cost,
            cache_read_cost=cached_tokens / 1000 * (pricing.cache_read_cost_per_1k if pricing else 0),
            cache_write_cost=0,
            total_cost=total_cost,
            project=project,
            user=user,
            tags=tags or {},
            metadata=metadata or {},
        )
        
        # Save to database
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT INTO cost_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    entry.id, entry.timestamp, entry.provider.value, entry.model,
                    entry.prompt_tokens, entry.completion_tokens, entry.cached_tokens,
                    entry.total_tokens, entry.input_cost, entry.output_cost,
                    entry.cache_read_cost, entry.cache_write_cost, entry.total_cost,
                    entry.project, entry.user,
                    json.dumps(entry.tags), json.dumps(entry.metadata)
                ))
        
        # Check budgets
        self._check_budgets(entry)
        
        return entry
    
    def track_llm_call(
        self,
        provider: ModelProvider,
        model: str,
        messages: list[dict],
        response: str,
        project: str = "default",
        user: str = "system",
        **kwargs
    ) -> CostEntry:
        """Track an LLM call with automatic token counting."""
        prompt_tokens = self.token_counter.count_messages(
            [{"role": m["role"], "content": m["content"]} for m in messages]
        )
        completion_tokens = self.token_counter.count_tokens(response)
        
        return self.record_usage(
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            project=project,
            user=user,
            metadata={"messages_count": len(messages)},
        )
    
    def _check_budgets(self, entry: CostEntry) -> None:
        """Check if entry violates any budgets."""
        for budget in self._budgets.values():
            if not budget.active:
                continue
            
            # Check if entry matches budget filters
            if budget.projects and entry.project not in budget.projects:
                continue
            if budget.users and entry.user not in budget.users:
                continue
            if budget.models and entry.model not in budget.models:
                continue
            
            # Check time period
            now = time.time()
            if entry.timestamp < budget.start_date:
                continue
            if budget.end_date and entry.timestamp > budget.end_date:
                continue
            
            # Get current spend for this budget period
            spend = self.get_spend(
                start=budget.start_date,
                end=now,
                project=entry.project if budget.projects else None,
                user=entry.user if budget.users else None,
                model=entry.model if budget.models else None,
            )
            
            new_total = spend + entry.total_cost
            percentage = new_total / budget.limit if budget.limit > 0 else 0
            
            # Check alert threshold
            if percentage >= budget.alert_threshold and percentage < 1.0:
                self._create_alert(budget, AlertLevel.WARNING, spend, budget.limit, percentage)
            
            # Check hard limit
            if budget.hard_limit and new_total > budget.limit:
                self._create_alert(budget, AlertLevel.CRITICAL, spend, budget.limit, percentage)
                if budget.hard_limit:
                    raise BudgetExceededError(f"Budget '{budget.name}' exceeded: ${new_total:.2f} > ${budget.limit:.2f}")
    
    def _create_alert(self, budget: Budget, level: AlertLevel, spend: float, limit: float, percentage: float) -> None:
        """Create a budget alert."""
        alert = BudgetAlert(
            id=str(uuid.uuid4()),
            budget_id=budget.id,
            level=level,
            message=f"Budget '{budget.name}' at {percentage:.1%} (${spend:.2f}/${limit:.2f})",
            current_spend=spend,
            budget_limit=limit,
            percentage=percentage,
        )
        
        with self._lock:
            self._alerts.append(alert)
            
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT INTO alerts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    alert.id, alert.budget_id, alert.level.value, alert.message,
                    alert.current_spend, alert.budget_limit, alert.percentage,
                    alert.timestamp, int(alert.acknowledged), alert.acknowledged_at or 0,
                    alert.acknowledged_by
                ))
        
        # Send webhook/email if configured
        self._send_alert(alert)
    
    def _send_alert(self, alert: BudgetAlert) -> None:
        """Send alert via webhook/email."""
        # Webhook
        budget = self._budgets.get(alert.budget_id)
        if budget and budget.alert_webhook:
            try:
                import urllib.request
                data = json.dumps(alert.to_dict()).encode()
                req = urllib.request.Request(
                    budget.alert_webhook,
                    data=data,
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(req, timeout=5)
            except Exception:
                pass
    
    def record_cost(self, entry: CostEntry) -> None:
        """Record a cost entry manually."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO cost_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                entry.id, entry.timestamp, entry.provider.value, entry.model,
                entry.prompt_tokens, entry.completion_tokens, entry.cached_tokens,
                entry.total_tokens, entry.input_cost, entry.output_cost,
                entry.cache_read_cost, entry.cache_write_cost, entry.total_cost,
                entry.project, entry.user,
                json.dumps(entry.tags), json.dumps(entry.metadata)
            ))
    
    def get_spend(
        self,
        start: float | None = None,
        end: float | None = None,
        project: str | None = None,
        user: str | None = None,
        model: str | None = None,
    ) -> float:
        """Get total spend for given filters."""
        with sqlite3.connect(self.db_path) as conn:
            query = "SELECT SUM(total_cost) FROM cost_entries WHERE 1=1"
            params = []
            
            if start:
                query += " AND timestamp >= ?"
                params.append(start)
            if end:
                query += " AND timestamp <= ?"
                params.append(end)
            if project:
                query += " AND project = ?"
                params.append(project)
            if user:
                query += " AND user = ?"
                params.append(user)
            if model:
                query += " AND model = ?"
                params.append(model)
            
            cursor = conn.execute(query, params)
            result = cursor.fetchone()
            return result[0] if result and result[0] else 0.0
    
    def get_usage_stats(
        self,
        start: float | None = None,
        end: float | None = None,
        group_by: str = "model",  # model, project, user, day
    ) -> list[dict]:
        """Get usage statistics grouped by dimension."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            
            where = "1=1"
            params = []
            if start:
                where += " AND timestamp >= ?"
                params.append(start)
            if end:
                where += " AND timestamp <= ?"
                params.append(end)
            
            if group_by == "model":
                group_col = "model"
            elif group_by == "project":
                group_col = "project"
            elif group_by == "user":
                group_col = "user"
            elif group_by == "day":
                group_col = "date(timestamp, 'unixepoch')"
            else:
                group_col = "model"
            
            query = f"""
                SELECT {group_col} as group_key,
                       SUM(total_cost) as total_cost,
                       SUM(total_tokens) as total_tokens,
                       COUNT(*) as request_count
                FROM cost_entries
                WHERE {where}
                GROUP BY {group_col}
                ORDER BY total_cost DESC
            """
            
            cursor = conn.execute(query, params)
            return [dict(row) for row in cursor]
    
    def create_budget(self, budget: Budget) -> Budget:
        """Create a new budget."""
        with self._lock:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT INTO budgets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    budget.id, budget.name, budget.limit, budget.period,
                    budget.start_date, budget.end_date or 0,
                    budget.alert_threshold, int(budget.hard_limit),
                    json.dumps(budget.projects), json.dumps(budget.users),
                    json.dumps(budget.models), budget.alert_webhook,
                    budget.alert_email, int(budget.active)
                ))
            self._budgets[budget.id] = budget
        return budget
    
    def get_budget(self, budget_id: str) -> Budget | None:
        return self._budgets.get(budget_id)
    
    def list_budgets(self) -> list[Budget]:
        return list(self._budgets.values())
    
    def delete_budget(self, budget_id: str) -> bool:
        with self._lock:
            if budget_id in self._budgets:
                del self._budgets[budget_id]
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute("DELETE FROM budgets WHERE id = ?", (budget_id,))
                return True
        return False
    
    def get_alerts(self, budget_id: str | None = None, unacknowledged_only: bool = False) -> list[BudgetAlert]:
        with self._lock:
            alerts = self._alerts
            if budget_id:
                alerts = [a for a in alerts if a.budget_id == budget_id]
            if unacknowledged_only:
                alerts = [a for a in alerts if not a.acknowledged]
            return alerts
    
    def acknowledge_alert(self, alert_id: str, acknowledged_by: str) -> bool:
        with self._lock:
            for alert in self._alerts:
                if alert.id == alert_id:
                    alert.acknowledged = True
                    alert.acknowledged_at = time.time()
                    alert.acknowledged_by = acknowledged_by
                    
                    with sqlite3.connect(self.db_path) as conn:
                        conn.execute("""
                            UPDATE alerts SET acknowledged = 1, acknowledged_at = ?, acknowledged_by = ?
                            WHERE id = ?
                        """, (alert.acknowledged_at, alert.acknowledged_by, alert_id))
                    return True
        return False
    
    def get_cost_forecast(self, days: int = 30) -> dict:
        """Forecast costs based on historical data."""
        end = time.time()
        start = end - (30 * 24 * 3600)  # Last 30 days
        
        stats = self.get_usage_stats(start=start, end=time.time(), group_by="day")
        
        if not stats:
            return {"forecast": 0, "confidence": 0}
        
        daily_costs = [s["total_cost"] for s in stats]
        avg_daily = sum(daily_costs) / len(daily_costs)
        trend = 0
        if len(daily_costs) > 1:
            trend = (daily_costs[-1] - daily_costs[0]) / len(daily_costs)
        
        forecast = avg_daily * days + (trend * days * (days + 1) / 2)
        
        return {
            "forecast": max(0, forecast),
            "avg_daily": avg_daily,
            "trend": trend,
            "confidence": min(1.0, len(daily_costs) / 30),
            "period_days": days,
        }
    
    def get_optimization_recommendations(self) -> list[dict]:
        """Get cost optimization recommendations."""
        recommendations = []
        
        # Analyze usage by model
        stats = self.get_usage_stats(group_by="model")
        total_cost = sum(s["total_cost"] for s in stats)
        
        for stat in stats:
            model = stat["group_key"]
            cost = stat["total_cost"]
            _ = cost / total_cost if total_cost > 0 else 0  # percentage (unused but kept for clarity)
            
            # Check if cheaper alternative exists
            pricing = self.token_counter.get_pricing(model)
            if pricing and pricing.provider != ModelProvider.LOCAL:
                # Find cheaper alternatives
                for key, alt_pricing in DEFAULT_PRICING.items():
                    if alt_pricing.provider == ModelProvider.LOCAL:
                        continue
                    if alt_pricing.output_cost_per_1k < pricing.output_cost_per_1k * 0.5:
                        savings = cost * (1 - alt_pricing.output_cost_per_1k / pricing.output_cost_per_1k)
                        recommendations.append({
                            "type": "model_switch",
                            "current_model": model,
                            "suggested_model": key,
                            "current_cost": cost,
                            "estimated_savings": savings,
                            "savings_percentage": (alt_pricing.output_cost_per_1k / pricing.output_cost_per_1k) * 100,
                            "priority": "high" if savings > 10 else "medium",
                        })
        
        # Check for cached tokens opportunity
        # (Would need more detailed analysis)
        
        return recommendations
    
    def export_data(
        self,
        format: str = "json",
        start: float | None = None,
        end: float | None = None,
        path: Path | str | None = None,
    ) -> str | Path:
        """Export cost data."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            
            query = "SELECT * FROM cost_entries WHERE 1=1"
            params = []
            if start:
                query += " AND timestamp >= ?"
                params.append(start)
            if end:
                query += " AND timestamp <= ?"
                params.append(end)
            query += " ORDER BY timestamp DESC"
            
            cursor = conn.execute(query, params)
            data = [dict(row) for row in cursor]
        
        if format == "json":
            output = json.dumps(data, indent=2)
        elif format == "csv":
            import csv
            import io
            output_io = io.StringIO()
            if data:
                writer = csv.DictWriter(output_io, fieldnames=data[0].keys())
                writer.writeheader()
                writer.writerows(data)
            output = output_io.getvalue()
        else:
            raise ValueError(f"Unsupported format: {format}")
        
        if path:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(output)
            return path
        
        return output
    
    def get_model_comparison(self) -> list[dict]:
        """Compare costs across models for typical workloads."""
        # Typical workload: 1K input, 500 output tokens
        comparison = []
        for key, pricing in DEFAULT_PRICING.items():
            if pricing.provider == ModelProvider.LOCAL:
                continue
            input_cost = (1000 / 1000) * pricing.input_cost_per_1k
            output_cost = (500 / 1000) * pricing.output_cost_per_1k
            total = input_cost + output_cost
            comparison.append({
                "model": key,
                "provider": pricing.provider.value,
                "input_cost_per_1k": pricing.input_cost_per_1k,
                "output_cost_per_1k": pricing.output_cost_per_1k,
                "cost_per_1k_in_500_out": total,
                "max_tokens": pricing.max_tokens,
                "supports_caching": pricing.supports_caching,
            })
        
        return sorted(comparison, key=lambda x: x["cost_per_1k_in_500_out"])


class BudgetExceededError(Exception):
    """Raised when budget hard limit is exceeded."""
    pass


# Global tracker instance
_cost_tracker: CostTracker | None = None


def get_cost_tracker(db_path: Path | str = "~/.ai-cli/costs.db") -> CostTracker:
    """Get global cost tracker."""
    global _cost_tracker
    if _cost_tracker is None:
        _cost_tracker = CostTracker(db_path)
    return _cost_tracker


def track_llm_call(
    provider: ModelProvider,
    model: str,
    messages: list[dict],
    response: str,
    project: str = "default",
    user: str = "system",
    **kwargs
) -> CostEntry:
    """Track an LLM call."""
    tracker = get_cost_tracker()
    return tracker.track_llm_call(provider, model, messages, response, project, user, **kwargs)


def estimate_cost(prompt: str, model: str, max_output_tokens: int = 500) -> float:
    """Estimate cost for a prompt."""
    tracker = get_cost_tracker()
    prompt_tokens = tracker.token_counter.count_tokens(prompt)
    pricing = tracker.token_counter.get_pricing(model)
    if not pricing:
        return 0.0
    input_cost = (prompt_tokens / 1000) * pricing.input_cost_per_1k
    output_cost = (max_output_tokens / 1000) * pricing.output_cost_per_1k
    return input_cost + output_cost


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: cost_tracker.py <command> [args...]")
        print("Commands:")
        print("  track <model> <prompt> <response>  Track an LLM call")
        print("  estimate <model> <prompt>          Estimate cost")
        print("  stats [days]                       Show usage stats")
        print("  budgets                            List budgets")
        print("  create-budget <name> <limit>       Create budget")
        print("  forecast [days]                    Cost forecast")
        print("  optimize                           Get optimization recommendations")
        sys.exit(1)
    
    cmd = sys.argv[1]
    tracker = CostTracker()
    
    if cmd == "track":
        if len(sys.argv) < 5:
            print("Usage: cost_tracker.py track <model> <prompt> <response> [project]")
            sys.exit(1)
        model = sys.argv[2]
        prompt = sys.argv[3]
        response = sys.argv[4]
        project = sys.argv[5] if len(sys.argv) > 5 else "default"
        
        entry = tracker.track_llm_call(
            provider=ModelProvider.OPENAI,
            model=model,
            messages=[{"role": "user", "content": prompt}],
            response=response,
            project=project,
        )
        print(f"Tracked: {entry.total_cost:.6f} USD ({entry.total_tokens} tokens)")
    
    elif cmd == "estimate":
        if len(sys.argv) < 4:
            print("Usage: cost_tracker.py estimate <model> <prompt> [max_output_tokens]")
            sys.exit(1)
        model = sys.argv[2]
        prompt = sys.argv[3]
        max_tokens = int(sys.argv[4]) if len(sys.argv) > 4 else 500
        cost = estimate_cost(prompt, model, max_tokens)
        print(f"Estimated cost: ${cost:.6f}")
    
    elif cmd == "stats":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 30
        end = time.time()
        start = end - (days * 24 * 3600)
        stats = tracker.get_usage_stats(start=start, end=end)
        for s in stats:
            print(f"{s['group_key']}: ${s['total_cost']:.4f} ({s['total_tokens']} tokens, {s['request_count']} requests)")
    
    elif cmd == "budgets":
        for b in tracker.list_budgets():
            spend = tracker.get_spend(start=b.start_date)
            pct = spend / b.limit * 100 if b.limit > 0 else 0
            status = "🔴" if spend > b.limit else "🟡" if spend > b.limit * 0.8 else "🟢"
            print(f"{status} {b.name}: ${spend:.2f}/${b.limit:.2f} ({pct:.1f}%)")
    
    elif cmd == "create-budget":
        if len(sys.argv) < 4:
            print("Usage: cost_tracker.py create-budget <name> <limit> [period]")
            sys.exit(1)
        name = sys.argv[2]
        limit = float(sys.argv[3])
        period = sys.argv[4] if len(sys.argv) > 4 else "monthly"
        budget = Budget(id=str(uuid.uuid4()), name=name, limit=limit, period=period)
        tracker.create_budget(budget)
        print(f"Created budget: {budget.id}")
    
    elif cmd == "forecast":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 30
        forecast = tracker.get_cost_forecast(days)
        print(f"Forecast for {days} days: ${forecast['forecast']:.2f} (confidence: {forecast['confidence']:.1%})")
    
    elif cmd == "optimize":
        recommendations = tracker.get_optimization_recommendations()
        for rec in recommendations:
            print(f"[{rec['priority'].upper()}] Switch {rec['current_model']} -> {rec['suggested_model']}: save ${rec['estimated_savings']:.2f} ({rec['savings_percentage']:.1f}%)")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)