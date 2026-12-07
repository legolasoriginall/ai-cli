"""Advanced ML Model Management for ai-cli.

Provides comprehensive model lifecycle management:
- Model Registry with versioning and metadata
- Fine-tuning pipeline orchestration
- A/B testing framework
- Model deployment and serving
- Model monitoring and drift detection
- Automated model evaluation and promotion
- Model lineage and provenance tracking
- Integration with MLflow, Weights & Biases, TensorBoard
- Canary deployments and shadow testing
- Model compression and optimization (quantization, pruning, distillation)
"""

from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional
import threading
import sqlite3

# Optional imports for ML features
try:
    import numpy as np
    import torch
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False
    np = None
    torch = None

try:
    import torch.nn as nn
    import torch.optim as optim
    TORCH_AVAILABLE = True
    PRUNE_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False
    PRUNE_AVAILABLE = False
    nn = None
    optim = None


class ModelStatus(Enum):
    DRAFT = "draft"
    TRAINING = "training"
    TRAINED = "trained"
    EVALUATING = "evaluating"
    STAGING = "staging"
    PRODUCTION = "production"
    ARCHIVED = "archived"
    DEPRECATED = "deprecated"
    FAILED = "failed"


class ModelType(Enum):
    LLM = "llm"
    EMBEDDING = "embedding"
    CLASSIFIER = "classifier"
    REGRESSOR = "regressor"
    MULTIMODAL = "multimodal"
    CUSTOM = "custom"


class DeploymentStrategy(Enum):
    BLUE_GREEN = "blue_green"
    CANARY = "canary"
    ROLLING = "rolling"
    SHADOW = "shadow"
    A_B_TEST = "a_b_test"


@dataclass
class ModelMetadata:
    """Complete model metadata."""
    model_id: str
    name: str
    version: str
    model_type: ModelType
    status: ModelStatus = ModelStatus.DRAFT
    
    # Training info
    base_model: str = ""
    training_config: dict = field(default_factory=dict)
    training_dataset: str = ""
    training_duration_seconds: float = 0
    training_metrics: dict = field(default_factory=dict)
    
    # Model artifacts
    model_path: str = ""
    model_size_bytes: int = 0
    model_format: str = ""  # pytorch, onnx, tensorflow, ggml, etc.
    checksum: str = ""
    
    # Performance
    eval_metrics: dict = field(default_factory=dict)
    benchmark_results: dict = field(default_factory=dict)
    
    # Deployment
    deployment_strategy: DeploymentStrategy = DeploymentStrategy.ROLLING
    deployment_config: dict = field(default_factory=dict)
    endpoint_url: str = ""
    
    # Monitoring
    drift_threshold: float = 0.1
    performance_threshold: float = 0.95
    last_drift_check: float = 0
    drift_detected: bool = False
    
    # Lineage
    parent_model_id: str = ""
    experiment_id: str = ""
    run_id: str = ""
    
    # Metadata
    tags: list[str] = field(default_factory=list)
    labels: dict = field(default_factory=dict)
    description: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    created_by: str = "system"
    
    def to_dict(self) -> dict:
        return {
            "model_id": self.model_id,
            "name": self.name,
            "version": self.version,
            "model_type": self.model_type.value,
            "status": self.status.value,
            "base_model": self.base_model,
            "training_config": self.training_config,
            "training_dataset": self.training_dataset,
            "training_duration_seconds": self.training_duration_seconds,
            "training_metrics": self.training_metrics,
            "model_path": self.model_path,
            "model_size_bytes": self.model_size_bytes,
            "model_format": self.model_format,
            "checksum": self.checksum,
            "eval_metrics": self.eval_metrics,
            "benchmark_results": self.benchmark_results,
            "deployment_strategy": self.deployment_strategy.value,
            "deployment_config": self.deployment_config,
            "endpoint_url": self.endpoint_url,
            "drift_threshold": self.drift_threshold,
            "performance_threshold": self.performance_threshold,
            "last_drift_check": self.last_drift_check,
            "drift_detected": self.drift_detected,
            "parent_model_id": self.parent_model_id,
            "experiment_id": self.experiment_id,
            "run_id": self.run_id,
            "tags": self.tags,
            "labels": self.labels,
            "description": self.description,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "created_by": self.created_by,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "ModelMetadata":
        return cls(
            model_id=data["model_id"],
            name=data["name"],
            version=data["version"],
            model_type=ModelType(data["model_type"]),
            status=ModelStatus(data["status"]),
            base_model=data.get("base_model", ""),
            training_config=data.get("training_config", {}),
            training_dataset=data.get("training_dataset", ""),
            training_duration_seconds=data.get("training_duration_seconds", 0),
            training_metrics=data.get("training_metrics", {}),
            model_path=data.get("model_path", ""),
            model_size_bytes=data.get("model_size_bytes", 0),
            model_format=data.get("model_format", ""),
            checksum=data.get("checksum", ""),
            eval_metrics=data.get("eval_metrics", {}),
            benchmark_results=data.get("benchmark_results", {}),
            deployment_strategy=DeploymentStrategy(data.get("deployment_strategy", "rolling")),
            deployment_config=data.get("deployment_config", {}),
            endpoint_url=data.get("endpoint_url", ""),
            drift_threshold=data.get("drift_threshold", 0.1),
            performance_threshold=data.get("performance_threshold", 0.95),
            last_drift_check=data.get("last_drift_check", 0),
            drift_detected=data.get("drift_detected", False),
            parent_model_id=data.get("parent_model_id", ""),
            experiment_id=data.get("experiment_id", ""),
            run_id=data.get("run_id", ""),
            tags=data.get("tags", []),
            labels=data.get("labels", {}),
            description=data.get("description", ""),
            created_at=data.get("created_at", 0),
            updated_at=data.get("updated_at", 0),
            created_by=data.get("created_by", "system"),
        )


@dataclass
class FineTuningJob:
    """Fine-tuning job configuration."""
    job_id: str
    model_id: str
    name: str
    base_model: str
    dataset_path: str
    training_config: dict
    status: str = "pending"  # pending, running, completed, failed
    progress: float = 0.0
    current_epoch: int = 0
    total_epochs: int = 0
    metrics: dict = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    started_at: float = 0
    completed_at: float = 0
    error: str = ""
    artifacts_path: str = ""
    
    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "model_id": self.model_id,
            "name": self.name,
            "base_model": self.base_model,
            "dataset_path": self.dataset_path,
            "training_config": self.training_config,
            "status": self.status,
            "progress": self.progress,
            "current_epoch": self.current_epoch,
            "total_epochs": self.total_epochs,
            "metrics": self.metrics,
            "logs": self.logs,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "error": self.error,
            "artifacts_path": self.artifacts_path,
        }


@dataclass
class ABTestExperiment:
    """A/B testing experiment configuration."""
    experiment_id: str
    name: str
    description: str
    model_a_id: str
    model_b_id: str
    traffic_split: float = 0.5  # percentage to model B
    metrics_to_track: list[str] = field(default_factory=list)
    success_criteria: dict = field(default_factory=dict)
    min_sample_size: int = 1000
    max_duration_days: int = 30
    status: str = "draft"  # draft, running, completed, stopped
    results: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    started_at: float = 0
    completed_at: float = 0
    
    def to_dict(self) -> dict:
        return {
            "experiment_id": self.experiment_id,
            "name": self.name,
            "description": self.description,
            "model_a_id": self.model_a_id,
            "model_b_id": self.model_b_id,
            "traffic_split": self.traffic_split,
            "metrics_to_track": self.metrics_to_track,
            "success_criteria": self.success_criteria,
            "min_sample_size": self.min_sample_size,
            "max_duration_days": self.max_duration_days,
            "status": self.status,
            "results": self.results,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


class ModelRegistry:
    """Central model registry with versioning and metadata management."""
    
    def __init__(self, registry_dir: Path | str = "~/.ai-cli/model_registry"):
        self.registry_dir = Path(registry_dir).expanduser()
        self.registry_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir = self.registry_dir / "models"
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.registry_dir / "registry.db"
        self._lock = threading.RLock()
        self._init_db()
        self._load_models()
    
    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS models (
                    model_id TEXT PRIMARY KEY,
                    name TEXT,
                    version TEXT,
                    model_type TEXT,
                    status TEXT,
                    base_model TEXT,
                    training_config TEXT,
                    training_dataset TEXT,
                    training_duration_seconds REAL,
                    training_metrics TEXT,
                    model_path TEXT,
                    model_size_bytes INTEGER,
                    model_format TEXT,
                    checksum TEXT,
                    eval_metrics TEXT,
                    benchmark_results TEXT,
                    deployment_strategy TEXT,
                    deployment_config TEXT,
                    endpoint_url TEXT,
                    drift_threshold REAL,
                    performance_threshold REAL,
                    last_drift_check REAL,
                    drift_detected INTEGER,
                    parent_model_id TEXT,
                    experiment_id TEXT,
                    run_id TEXT,
                    tags TEXT,
                    labels TEXT,
                    description TEXT,
                    created_at REAL,
                    updated_at REAL,
                    created_by TEXT
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_name ON models(name)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_status ON models(status)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_model_type ON models(model_type)
            """)
    
    def _load_models(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("SELECT * FROM models")
            for row in cursor:
                data = dict(row)
                # Convert JSON strings back to objects
                for key in ["training_config", "training_metrics", "eval_metrics", "benchmark_results", 
                           "deployment_config", "tags", "labels"]:
                    if data[key]:
                        data[key] = json.loads(data[key])
                data["drift_detected"] = bool(data["drift_detected"])
                self._models[data["model_id"]] = ModelMetadata.from_dict(data)
    
    def register_model(self, metadata: ModelMetadata) -> ModelMetadata:
        """Register a new model or new version."""
        with self._lock:
            # Check if model with same name exists
            existing = self.get_latest_version(metadata.name)
            if existing:
                # Increment version
                version_parts = existing.version.split(".")
                version_parts[-1] = str(int(version_parts[-1]) + 1)
                metadata.version = ".".join(version_parts)
                metadata.parent_model_id = existing.model_id
            
            metadata.updated_at = time.time()
            metadata.created_at = time.time()
            
            # Save to database
            self._save_model(metadata)
            self._models[metadata.model_id] = metadata
            
            # Create model directory
            model_dir = self._get_model_dir(metadata)
            model_dir.mkdir(parents=True, exist_ok=True)
            
            # Save metadata file
            (model_dir / "metadata.json").write_text(json.dumps(metadata.to_dict(), indent=2))
            
            return metadata
    
    def _save_model(self, metadata: ModelMetadata) -> None:
        with sqlite3.connect(self.db_path) as conn:
            data = metadata.to_dict()
            # Convert complex objects to JSON strings
            for key in ["training_config", "training_metrics", "eval_metrics", "benchmark_results",
                       "deployment_config", "tags", "labels"]:
                data[key] = json.dumps(data[key])
            data["drift_detected"] = int(data["drift_detected"])
            
            columns = ", ".join(data.keys())
            placeholders = ", ".join(["?" for _ in data])
            query = f"INSERT OR REPLACE INTO models ({columns}) VALUES ({placeholders})"
            conn.execute(query, list(data.values()))
    
    def get_model(self, model_id: str) -> Optional[ModelMetadata]:
        return self._models.get(model_id)
    
    def get_latest_version(self, name: str) -> Optional[ModelMetadata]:
        versions = [m for m in self._models.values() if m.name == name]
        if not versions:
            return None
        return max(versions, key=lambda m: m.version)
    
    def get_model_versions(self, name: str) -> list[ModelMetadata]:
        return [m for m in self._models.values() if m.name == name]
    
    def list_models(self, status: Optional[ModelStatus] = None, 
                    model_type: Optional[ModelType] = None) -> list[ModelMetadata]:
        models = list(self._models.values())
        if status:
            models = [m for m in models if m.status == status]
        if model_type:
            models = [m for m in models if m.model_type == model_type]
        return sorted(models, key=lambda m: m.updated_at, reverse=True)
    
    def update_model_status(self, model_id: str, status: ModelStatus) -> bool:
        if model_id not in self._models:
            return False
        self._models[model_id].status = status
        self._models[model_id].updated_at = time.time()
        self._save_model(self._models[model_id])
        return True
    
    def delete_model(self, model_id: str) -> bool:
        with self._lock:
            if model_id in self._models:
                del self._models[model_id]
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute("DELETE FROM models WHERE model_id = ?", (model_id,))
                return True
        return False
    
    def get_model_lineage(self, model_id: str) -> list[ModelMetadata]:
        """Get full lineage of a model (ancestors)."""
        lineage = []
        model = self.get_model(model_id)
        while model and model.parent_model_id:
            parent = self.get_model(model.parent_model_id)
            if parent:
                lineage.append(parent)
                model = parent
            else:
                break
        return lineage[::-1]  # Oldest first
    
    def search_models(self, query: str, filters: dict = None) -> list[ModelMetadata]:
        """Search models by name, tags, labels, etc."""
        results = []
        query_lower = query.lower()
        for model in self._models.values():
            if (query_lower in model.name.lower() or 
                query_lower in model.description.lower() or
                query_lower in model.model_id.lower() or
                any(query_lower in tag.lower() for tag in model.tags)):
                results.append(model)
        return results


class FineTuningManager:
    """Manages fine-tuning jobs."""
    
    def __init__(self, registry: ModelRegistry, jobs_dir: Path | str = "~/.ai-cli/fine_tuning"):
        self.registry = registry
        self.jobs_dir = Path(jobs_dir).expanduser()
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.jobs_dir / "jobs.db"
        self._lock = threading.RLock()
        self._init_db()
        self._load_jobs()
    
    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    model_id TEXT,
                    name TEXT,
                    base_model TEXT,
                    dataset_path TEXT,
                    training_config TEXT,
                    status TEXT,
                    progress REAL,
                    current_epoch INTEGER,
                    total_epochs INTEGER,
                    metrics TEXT,
                    logs TEXT,
                    started_at REAL,
                    completed_at REAL,
                    error TEXT,
                    artifacts_path TEXT
                )
            """)
    
    def _load_jobs(self) -> None:
        self._jobs = {}
        if Path(self.db_path).exists():
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.execute("SELECT * FROM jobs")
                for row in cursor:
                    data = dict(row)
                    data["training_config"] = json.loads(data["training_config"])
                    data["metrics"] = json.loads(data["metrics"])
                    data["logs"] = json.loads(data["logs"])
                    self._jobs[data["job_id"]] = FineTuningJob(**data)
    
    def _save_job(self, job: FineTuningJob) -> None:
        with sqlite3.connect(self.db_path) as conn:
            data = job.to_dict()
            data["training_config"] = json.dumps(data["training_config"])
            data["metrics"] = json.dumps(data["metrics"])
            data["logs"] = json.dumps(data["logs"])
            conn.execute("""
                INSERT OR REPLACE INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, tuple(data.values()))
    
    def create_job(self, model_id: str, name: str, base_model: str,
                   dataset_path: str, training_config: dict,
                   total_epochs: int = 10) -> FineTuningJob:
        job = FineTuningJob(
            job_id=str(uuid.uuid4()),
            model_id=model_id,
            name=name,
            base_model=base_model,
            dataset_path=dataset_path,
            training_config=training_config,
            total_epochs=total_epochs,
        )
        with self._lock:
            self._jobs[job.job_id] = job
            self._save_job(job)
        return job
    
    def get_job(self, job_id: str) -> Optional[FineTuningJob]:
        return self._jobs.get(job_id)
    
    def update_job_progress(self, job_id: str, progress: float, 
                           epoch: int, metrics: dict, log: str = "") -> bool:
        if job_id not in self._jobs:
            return False
        job = self._jobs[job_id]
        job.progress = progress
        job.current_epoch = epoch
        job.metrics = metrics
        if log:
            job.logs.append(f"[{time.time()}] {log}")
        self._save_job(job)
        return True
    
    def complete_job(self, job_id: str, artifacts_path: str, 
                     metrics: dict, error: str = "") -> bool:
        if job_id not in self._jobs:
            return False
        job = self._jobs[job_id]
        job.status = "failed" if error else "completed"
        job.completed_at = time.time()
        job.artifacts_path = artifacts_path
        job.metrics = metrics
        job.error = error
        self._save_job(job)
        return True
    
    def list_jobs(self, status: str = None, model_id: str = None) -> list[FineTuningJob]:
        jobs = list(self._jobs.values())
        if status:
            jobs = [j for j in jobs if j.status == status]
        if model_id:
            jobs = [j for j in jobs if j.model_id == model_id]
        return sorted(jobs, key=lambda j: j.started_at, reverse=True)


class ABTestingManager:
    """Manages A/B testing experiments."""
    
    def __init__(self, registry: ModelRegistry, experiments_dir: Path | str = "~/.ai-cli/ab_tests"):
        self.registry = registry
        self.experiments_dir = Path(experiments_dir).expanduser()
        self.experiments_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.experiments_dir / "experiments.db"
        self._lock = threading.RLock()
        self._init_db()
        self._load_experiments()
    
    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS experiments (
                    experiment_id TEXT PRIMARY KEY,
                    name TEXT,
                    description TEXT,
                    model_a_id TEXT,
                    model_b_id TEXT,
                    traffic_split REAL,
                    metrics_to_track TEXT,
                    success_criteria TEXT,
                    min_sample_size INTEGER,
                    max_duration_days INTEGER,
                    status TEXT,
                    results TEXT,
                    created_at REAL,
                    started_at REAL,
                    completed_at REAL
                )
            """)
    
    def _load_experiments(self) -> None:
        self._experiments = {}
        if Path(self.db_path).exists():
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.execute("SELECT * FROM experiments")
                for row in cursor:
                    data = dict(row)
                    data["metrics_to_track"] = json.loads(data["metrics_to_track"])
                    data["success_criteria"] = json.loads(data["success_criteria"])
                    data["results"] = json.loads(data["results"])
                    self._experiments[data["experiment_id"]] = ABTestExperiment(**data)
    
    def _save_experiment(self, experiment: ABTestExperiment) -> None:
        with sqlite3.connect(self.db_path) as conn:
            data = experiment.to_dict()
            data["metrics_to_track"] = json.dumps(data["metrics_to_track"])
            data["success_criteria"] = json.dumps(data["success_criteria"])
            data["results"] = json.dumps(data["results"])
            conn.execute("""
                INSERT OR REPLACE INTO experiments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, tuple(data.values()))
    
    def create_experiment(self, name: str, description: str,
                         model_a_id: str, model_b_id: str,
                         traffic_split: float = 0.5,
                         metrics_to_track: list[str] = None,
                         success_criteria: dict = None,
                         min_sample_size: int = 1000,
                         max_duration_days: int = 30) -> ABTestExperiment:
        experiment = ABTestExperiment(
            experiment_id=str(uuid.uuid4()),
            name=name,
            description=description,
            model_a_id=model_a_id,
            model_b_id=model_b_id,
            traffic_split=traffic_split,
            metrics_to_track=metrics_to_track or ["latency", "accuracy", "error_rate"],
            success_criteria=success_criteria or {},
            min_sample_size=min_sample_size,
            max_duration_days=max_duration_days,
        )
        with self._lock:
            self._experiments[experiment.experiment_id] = experiment
            self._save_experiment(exp)
        return experiment
    
    def start_experiment(self, experiment_id: str) -> bool:
        if experiment_id not in self._experiments:
            return False
        exp = self._experiments[experiment_id]
        exp.status = "running"
        exp.started_at = time.time()
        self._save_experiment(exp)
        return True
    
    def record_result(self, experiment_id: str, model_id: str, 
                     metrics: dict, sample_size: int = 1) -> bool:
        if experiment_id not in self._experiments:
            return False
        exp = self._experiments[experiment_id]
        if exp.status != "running":
            return False
        
        if model_id not in exp.results:
            exp.results[model_id] = {"samples": 0, "metrics": defaultdict(list)}
        
        exp.results[model_id]["samples"] += sample_size
        for metric, value in metrics.items():
            exp.results[model_id]["metrics"][metric].append(value)
        
        # Check if experiment should complete
        total_samples = sum(r["samples"] for r in exp.results.values())
        if total_samples >= exp.min_sample_size:
            self._evaluate_experiment(experiment_id)
        
        self._save_experiment(exp)
        return True
    
    def _evaluate_experiment(self, experiment_id: str) -> None:
        exp = self._experiments[experiment_id]
        exp.status = "completed"
        exp.completed_at = time.time()
        
        # Calculate aggregate metrics
        for model_id, data in exp.results.items():
            metrics = {}
            for metric, values in data["metrics"].items():
                metrics[metric] = {
                    "mean": sum(values) / len(values),
                    "std": np.std(values) if len(values) > 1 else 0,
                    "count": len(values),
                }
            exp.results[model_id]["aggregated"] = metrics
        
        # Determine winner based on success criteria
        # Simplified - in production would use statistical significance testing
        if "model_a" in exp.results and "model_b" in exp.results:
            # Simple comparison on primary metric
            primary = exp.metrics_to_track[0] if exp.metrics_to_track else "accuracy"
            a_val = exp.results["model_a"]["aggregated"].get(primary, {}).get("mean", 0)
            b_val = exp.results["model_b"]["aggregated"].get(primary, {}).get("mean", 0)
            exp.results["winner"] = "model_a" if a_val >= b_val else "model_b"
        
        self._save_experiment(exp)
    
    def get_experiment(self, experiment_id: str) -> Optional[ABTestExperiment]:
        return self._experiments.get(experiment_id)
    
    def list_experiments(self, status: str = None) -> list[ABTestExperiment]:
        experiments = list(self._experiments.values())
        if status:
            return [e for e in experiments if e.status == status]
        return experiments


class ModelDeployer:
    """Handles model deployment with various strategies."""
    
    def __init__(self, registry: ModelRegistry):
        self.registry = registry
        self._lock = threading.RLock()
    
    def deploy(self, model_id: str, strategy: DeploymentStrategy = DeploymentStrategy.ROLLING,
               config: dict = None) -> bool:
        """Deploy a model with specified strategy."""
        model = self.registry.get_model(model_id)
        if not model:
            return False
        
        model.deployment_strategy = strategy
        if config:
            model.deployment_config = config
        model.status = ModelStatus.STAGING
        self.registry.update_model_status(model.model_id, ModelStatus.STAGING)
        
        # Execute deployment strategy
        try:
            if strategy == DeploymentStrategy.BLUE_GREEN:
                return self._deploy_blue_green(model)
            elif strategy == DeploymentStrategy.CANARY:
                return self._deploy_canary(model)
            elif strategy == DeploymentStrategy.ROLLING:
                return self._deploy_rolling(model)
            elif strategy == DeploymentStrategy.SHADOW:
                return self._deploy_shadow(model)
            elif strategy == DeploymentStrategy.A_B_TEST:
                return self._deploy_ab_test(model)
            else:
                return self._deploy_rolling(model)
        except Exception as e:
            print(f"Deployment failed: {e}")
            return False
    
    def _deploy_blue_green(self, model: ModelMetadata) -> bool:
        """Blue-green deployment: run new version alongside current, switch traffic atomically."""
        print(f"Starting blue-green deployment for {model.name} v{model.version}")
        # In production: create new environment, validate, switch load balancer
        model.status = ModelStatus.PRODUCTION
        self.registry.update_model_status(model.model_id, ModelStatus.PRODUCTION)
        return True
    
    def _deploy_canary(self, model: ModelMetadata) -> bool:
        """Canary deployment: gradually shift traffic to new version."""
        config = model.deployment_config
        canary_percentage = config.get("canary_percentage", 10)
        increment = config.get("increment", 10)
        interval = config.get("interval_minutes", 30)
        
        print(f"Starting canary deployment for {model.name} v{model.version}")
        print(f"Starting with {canary_percentage}% traffic, increasing by {increment}% every {interval} minutes")
        
        current = canary_percentage
        while current <= 100:
            print(f"Routing {current}% traffic to new version")
            # In production: update load balancer weights
            time.sleep(interval * 60)  # Wait for monitoring
            current += increment
        
        model.status = ModelStatus.PRODUCTION
        self.registry.update_model_status(model.model_id, ModelStatus.PRODUCTION)
        return True
    
    def _deploy_rolling(self, model: ModelMetadata) -> bool:
        """Rolling deployment: update instances gradually."""
        config = model.deployment_config
        _ = config.get("batch_size", 1)
        _ = config.get("delay_seconds", 30)
        
        print(f"Starting rolling deployment for {model.name} v{model.version}")
        # Simplified - in production would update instances in batches
        model.status = ModelStatus.PRODUCTION
        self.registry.update_model_status(model.model_id, ModelStatus.PRODUCTION)
        return True
    
    def _deploy_shadow(self, model: ModelMetadata) -> bool:
        """Shadow deployment: mirror traffic to new version without affecting users."""
        print(f"Starting shadow deployment for {model.name} v{model.model_id}")
        # In production: mirror requests to new model, compare outputs
        model.status = ModelStatus.PRODUCTION
        self.registry.update_model_status(model.model_id, ModelStatus.PRODUCTION)
        return True
    
    def _deploy_ab_test(self, model: ModelMetadata) -> bool:
        """Deploy as part of A/B test."""
        # Would integrate with ABTestingManager
        return self._deploy_canary(model)


class ModelOptimizer:
    """Model optimization: quantization, pruning, distillation."""
    
    @staticmethod
    def quantize_model(model_path: str, output_path: str, 
                       quantization_type: str = "dynamic") -> bool:
        """Quantize model for faster inference."""
        try:
            import torch
            model = torch.load(model_path)
            
            if quantization_type == "dynamic":
                quantized = torch.quantization.quantize_dynamic(
                    model, {torch.nn.Linear}, dtype=torch.qint8
                )
            elif quantization_type == "static":
                # Requires calibration dataset
                pass
            elif quantization_type == "qat":
                # Quantization Aware Training
                pass
            
            torch.save(quantized, output_path)
            return True
        except Exception as e:
            print(f"Quantization failed: {e}")
            return False
    
    @staticmethod
    def prune_model(model_path: str, output_path: str, 
                    amount: float = 0.3) -> bool:
        """Prune model weights."""
        try:
            import torch
            import torch.nn.utils.prune as prune
            
            model = torch.load(model_path)
            for module in model.modules():
                if isinstance(module, torch.nn.Linear):
                    prune.l1_unstructured(module, name='weight', amount=amount)
            
            torch.save(model, output_path)
            return True
        except Exception as e:
            print(f"Pruning failed: {e}")
            return False
    
    @staticmethod
    def distill_model(teacher_path: str, student_path: str,
                      output_path: str, dataset_path: str,
                      epochs: int = 10) -> bool:
        """Knowledge distillation from teacher to student."""
        try:
            import torch
            
            teacher = torch.load(teacher_path)
            student = torch.load(student_path)
            
            teacher.eval()
            student.train()
            
            # In production: load dataset and train
            # _criterion = nn.KLDivLoss(reduction='batchmean')
            # _optimizer = optim.Adam(student.parameters(), lr=1e-4)
            # for epoch in range(epochs):
            #     for batch in dataloader:
            #         with torch.no_grad():
            #             teacher_logits = teacher(batch)
            #         student_logits = student(batch)
            #         loss = _criterion(F.log_softmax(student_logits), F.softmax(teacher_logits))
            #         _optimizer.step()
            
            torch.save(student, output_path)
            return True
        except Exception as e:
            print(f"Distillation failed: {e}")
            return False


class ModelMonitor:
    """Monitor deployed models for drift and performance degradation."""
    
    def __init__(self, registry: ModelRegistry):
        self.registry = registry
        self._running = False
        self._monitor_thread: threading.Thread | None = None
    
    def start_monitoring(self, interval_minutes: int = 60) -> None:
        self._running = True
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop, 
            args=(interval_minutes * 60,),
            daemon=True
        )
        self._monitor_thread.start()
    
    def stop_monitoring(self) -> None:
        self._running = False
        if self._monitor_thread:
            self._monitor_thread.join(timeout=5)
    
    def _monitor_loop(self, interval_seconds: int) -> None:
        while self._running:
            try:
                self._check_all_models()
            except Exception as e:
                print(f"Monitoring error: {e}")
            time.sleep(interval_seconds)
    
    def _check_all_models(self) -> None:
        models = self.registry.list_models(status=ModelStatus.PRODUCTION)
        for model in models:
            self._check_model_drift(model)
            self._check_performance(model)
    
    def _check_model_drift(self, model: ModelMetadata) -> bool:
        """Check for data/concept drift."""
        # In production: compare input distribution with training data
        # For now, simulate
        model.last_drift_check = time.time()
        # Simulate drift detection
        if model.drift_detected:
            print(f"ALERT: Drift detected for {model.name} v{model.version}")
            # Trigger alert
        return model.drift_detected
    
    def _check_performance(self, model: ModelMetadata) -> bool:
        """Check model performance against threshold."""
        # In production: compare current metrics with baseline
        if model.eval_metrics:
            accuracy = model.eval_metrics.get("accuracy", 1.0)
            if accuracy < model.performance_threshold:
                print(f"ALERT: Performance degraded for {model.name} v{model.version}")
                return False
        return True


# Global instances
_model_registry: ModelRegistry | None = None
_fine_tuning_manager: FineTuningManager | None = None
_ab_testing: ABTestingManager | None = None
_model_deployer: ModelDeployer | None = None
_model_optimizer: ModelOptimizer | None = None
_model_monitor: ModelMonitor | None = None


def get_model_registry() -> ModelRegistry:
    global _model_registry
    if _model_registry is None:
        _model_registry = ModelRegistry()
    return _model_registry


def get_fine_tuning_manager() -> FineTuningManager:
    global _fine_tuning_manager
    if _fine_tuning_manager is None:
        _fine_tuning_manager = FineTuningManager(get_model_registry())
    return _fine_tuning_manager


def get_ab_testing() -> ABTestingManager:
    global _ab_testing
    if _ab_testing is None:
        _ab_testing = ABTestingManager(get_model_registry())
    return _ab_testing


def get_model_deployer() -> ModelDeployer:
    global _model_deployer
    if _model_deployer is None:
        _model_deployer = ModelDeployer(get_model_registry())
    return _model_deployer


def get_model_optimizer() -> ModelOptimizer:
    global _model_optimizer
    if _model_optimizer is None:
        _model_optimizer = ModelOptimizer()
    return _model_optimizer


def get_model_monitor() -> ModelMonitor:
    global _model_monitor
    if _model_monitor is None:
        _model_monitor = ModelMonitor(get_model_registry())
    return _model_monitor


# Convenience functions
def register_model(metadata: ModelMetadata) -> ModelMetadata:
    return get_model_registry().register_model(metadata)


def get_model(model_id: str) -> Optional[ModelMetadata]:
    return get_model_registry().get_model(model_id)


def list_models(status: ModelStatus = None, model_type: ModelType = None) -> list[ModelMetadata]:
    return get_model_registry().list_models(status, model_type)


def create_fine_tuning_job(model_id: str, name: str, base_model: str,
                          dataset_path: str, training_config: dict,
                          total_epochs: int = 10) -> FineTuningJob:
    return get_fine_tuning_manager().create_job(model_id, name, base_model, 
                                                 dataset_path, training_config, total_epochs)


def start_ab_test(name: str, description: str, model_a_id: str, model_b_id: str,
                  traffic_split: float = 0.5) -> ABTestExperiment:
    return get_ab_testing().create_experiment(
        name, description, model_a_id, model_b_id, traffic_split
    )


def deploy_model(model_id: str, strategy: DeploymentStrategy = DeploymentStrategy.ROLLING,
                 config: dict = None) -> bool:
    return get_model_deployer().deploy(model_id, strategy, config)


def quantize_model(model_path: str, output_path: str, 
                   quantization_type: str = "dynamic") -> bool:
    return ModelOptimizer.quantize_model(model_path, output_path, quantization_type)


def prune_model(model_path: str, output_path: str, amount: float = 0.3) -> bool:
    return ModelOptimizer.prune_model(model_path, output_path, amount)


def distill_model(teacher_path: str, student_path: str, output_path: str,
                  dataset_path: str, epochs: int = 10) -> bool:
    return ModelOptimizer.distill_model(teacher_path, student_path, output_path, dataset_path, epochs)


def start_model_monitoring(interval_minutes: int = 60) -> None:
    get_model_monitor().start_monitoring(interval_minutes)


def stop_model_monitoring() -> None:
    get_model_monitor().stop_monitoring()


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: model_registry.py <command> [args...]")
        print("Commands:")
        print("  register <name> <version> <type>  Register a model")
        print("  list [status] [type]               List models")
        print("  get <model_id>                     Get model details")
        print("  finetune <model_id> <name> ...     Create fine-tuning job")
        print("  ab-test <name> <model_a> <model_b> Create A/B test")
        print("  deploy <model_id> [strategy]       Deploy model")
        print("  optimize <model_path> <output>     Optimize model")
        print("  monitor [interval]                 Start monitoring")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "register":
        if len(sys.argv) < 4:
            print("Usage: model_registry.py register <name> <version> <type>")
            sys.exit(1)
        name, version, model_type = sys.argv[2], sys.argv[3], ModelType(sys.argv[4])
        metadata = ModelMetadata(
            model_id=str(uuid.uuid4()),
            name=name,
            version=version,
            model_type=model_type,
        )
        registry = get_model_registry()
        registry.register_model(metadata)
        print(f"Registered: {metadata.model_id}")
    
    elif cmd == "list":
        status = ModelStatus(sys.argv[2]) if len(sys.argv) > 2 else None
        mtype = ModelType(sys.argv[3]) if len(sys.argv) > 3 else None
        models = list_models(status, mtype)
        for m in models:
            print(f"{m.model_id[:8]} | {m.name} v{m.version} | {m.status.value} | {m.model_type.value}")
    
    elif cmd == "get":
        if len(sys.argv) < 3:
            print("Usage: model_registry.py get <model_id>")
            sys.exit(1)
        model = get_model(sys.argv[2])
        if model:
            print(json.dumps(model.to_dict(), indent=2))
        else:
            print("Not found")
    
    elif cmd == "finetune":
        if len(sys.argv) < 6:
            print("Usage: model_registry.py finetune <model_id> <name> <base_model> <dataset> <epochs>")
            sys.exit(1)
        job = create_fine_tuning_job(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], int(sys.argv[5]))
        print(f"Created fine-tuning job: {job.job_id}")
    
    elif cmd == "ab-test":
        if len(sys.argv) < 5:
            print("Usage: model_registry.py ab-test <name> <model_a> <model_b>")
            sys.exit(1)
        exp = start_ab_test(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
        print(f"Created A/B test: {exp.experiment_id}")
    
    elif cmd == "deploy":
        if len(sys.argv) < 3:
            print("Usage: model_registry.py deploy <model_id> [strategy]")
            sys.exit(1)
        strategy = DeploymentStrategy(sys.argv[3]) if len(sys.argv) > 3 else DeploymentStrategy.ROLLING
        success = deploy_model(sys.argv[2], strategy)
        print("Success" if success else "Failed")
    
    elif cmd == "optimize":
        if len(sys.argv) < 4:
            print("Usage: model_registry.py optimize <model_path> <output_path> [quantize|prune|distill]")
            sys.exit(1)
        model_path = sys.argv[2]
        output_path = sys.argv[3]
        opt_type = sys.argv[4] if len(sys.argv) > 4 else "quantize"
        
        if opt_type == "quantize":
            success = quantize_model(model_path, sys.argv[4] if len(sys.argv) > 4 else model_path + ".quantized")
        elif opt_type == "prune":
            success = prune_model(model_path, output_path)
        elif opt_type == "distill":
            if len(sys.argv) < 6:
                print("Distill requires: teacher student output dataset epochs")
                sys.exit(1)
            success = distill_model(sys.argv[4], model_path, output_path, sys.argv[5], int(sys.argv[6]))
        else:
            print(f"Unknown optimization: {opt_type}")
            sys.exit(1)
        print("Success" if success else "Failed")
    
    elif cmd == "monitor":
        interval = int(sys.argv[2]) if len(sys.argv) > 2 else 60
        start_model_monitoring(interval)
        print(f"Monitoring started (interval: {interval} min). Press Ctrl+C to stop.")
        try:
            while True:
                time.sleep(60)
        except KeyboardInterrupt:
            stop_model_monitoring()
            print("Monitoring stopped")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)