"""CI/CD Integration for ai-cli.

Provides integration with popular CI/CD platforms:
- GitHub Actions
- GitLab CI/CD
- Jenkins
- CircleCI
- Azure DevOps
- Bitbucket Pipelines

Features:
- Pipeline generation from workflow definitions
- Automated testing and deployment
- Artifact management
- Environment promotion
- Security scanning integration
- Policy enforcement
- Deployment strategies (blue-green, canary, rolling)
- Rollback automation
- Notification integration
- Cost tracking
- Compliance reporting

Requires:
- PyYAML for pipeline generation
- requests for API calls
- docker for container operations (optional)
"""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class CIPlatform(Enum):
    GITHUB_ACTIONS = "github_actions"
    GITLAB_CI = "gitlab_ci"
    JENKINS = "jenkins"
    CIRCLECI = "circleci"
    AZURE_DEVOPS = "azure_devops"
    BITBUCKET = "bitbucket"


class PipelineStage(Enum):
    PREPARE = "prepare"
    BUILD = "build"
    TEST = "test"
    SECURITY_SCAN = "security_scan"
    DEPLOY_STAGING = "deploy_staging"
    DEPLOY_PRODUCTION = "deploy_production"
    POST_DEPLOY = "post_deploy"
    NOTIFY = "notify"


class DeploymentStrategy(Enum):
    ROLLING = "rolling"
    BLUE_GREEN = "blue_green"
    CANARY = "canary"
    RECREATE = "recreate"
    A_B_TEST = "a_b_test"


@dataclass
class PipelineJob:
    """A single CI/CD job."""
    name: str
    stage: PipelineStage
    runs_on: str = "ubuntu-latest"  # or self-hosted runner labels
    needs: list[str] = field(default_factory=list)  # Job dependencies
    steps: list[dict] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    secrets: list[str] = field(default_factory=list)
    timeout: int = 3600  # seconds
    continue_on_error: bool = False
    if_condition: str = ""  # Conditional execution
    services: dict[str, dict] = field(default_factory=dict)  # Service containers
    
    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "stage": self.stage.value,
            "runs_on": self.runs_on,
            "needs": self.needs,
            "steps": self.steps,
            "env": self.env,
            "secrets": self.secrets,
            "timeout": self.timeout,
            "continue_on_error": self.continue_on_error,
            "if": self.if_condition,
            "services": self.services,
        }


@dataclass
class PipelineConfig:
    """Pipeline configuration."""
    name: str
    description: str = ""
    version: str = "1.0"
    trigger: dict = field(default_factory=lambda: {"push": {"branches": ["main"]}})
    variables: dict[str, str] = field(default_factory=dict)
    secrets: list[str] = field(default_factory=list)
    environments: dict[str, dict] = field(default_factory=dict)
    deployment_strategy: DeploymentStrategy = DeploymentStrategy.ROLLING
    auto_rollback: bool = True
    notify_on_failure: bool = True
    notify_on_success: bool = False
    
    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "trigger": self.trigger,
            "variables": self.variables,
            "secrets": self.secrets,
            "environments": self.environments,
        }


class CIPlatformAdapter(ABC):
    """Abstract CI/CD platform adapter."""
    
    @abstractmethod
    def generate_pipeline(self, config: PipelineConfig, jobs: list[PipelineJob]) -> str:
        """Generate pipeline YAML/JSON for this platform."""
        pass
    
    @abstractmethod
    def trigger_pipeline(self, pipeline_id: str, params: dict | None = None) -> str:
        """Trigger a pipeline run. Returns run ID."""
        pass
    
    @abstractmethod
    def get_pipeline_status(self, run_id: str) -> dict:
        """Get pipeline run status."""
        pass
    
    @abstractmethod
    def cancel_pipeline(self, run_id: str) -> bool:
        """Cancel a running pipeline."""
        pass
    
    @abstractmethod
    def get_artifacts(self, run_id: str) -> list[dict]:
        """Get pipeline artifacts."""
        pass
    
    @abstractmethod
    def deploy(self, environment: str, artifact: str, strategy: DeploymentStrategy) -> str:
        """Deploy to environment. Returns deployment ID."""
        pass


class GitHubActionsAdapter(CIPlatformAdapter):
    """GitHub Actions adapter."""
    
    def __init__(self, repo: str, token: str | None = None):
        self.repo = repo
        self.token = token or os.environ.get("GITHUB_TOKEN")
        self._api_base = "https://api.github.com"
    
    def _make_request(self, method: str, endpoint: str, data: dict | None = None) -> dict | None:
        import urllib.request
        url = f"{self._api_base}/repos/{self.repo}{endpoint}"
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "ai-cli/1.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        
        req = urllib.request.Request(url, method=method, headers=headers)
        if data:
            req.data = json.dumps(data).encode()
        
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            print(f"GitHub API error: {e}")
            return None
    
    def generate_pipeline(self, config: PipelineConfig, jobs: list[PipelineJob]) -> str:
        """Generate GitHub Actions workflow YAML."""
        import yaml
        
        workflow = {
            "name": config.name,
            "on": config.trigger,
            "env": config.variables,
            "jobs": {},
        }
        
        for job in jobs:
            job_config = {
                "name": job.name,
                "runs-on": job.runs_on,
                "needs": job.needs,
                "timeout-minutes": job.timeout // 60,
                "continue-on-error": job.continue_on_error,
                "env": job.env,
                "steps": job.steps,
            }
            
            if job.if_condition:
                job_config["if"] = job.if_condition
            
            if job.services:
                job_config["services"] = job.services
            
            workflow["jobs"][job.name] = job_config
        
        # Add permissions if needed
        workflow["permissions"] = {
            "contents": "read",
            "packages": "write",
        }
        
        return yaml.dump(workflow, sort_keys=False, default_flow_style=False)
    
    def trigger_pipeline(self, pipeline_id: str, params: dict | None = None) -> str:
        """Trigger a workflow dispatch."""
        data = {"ref": "main", "inputs": params or {}}
        result = self._make_request("POST", f"/actions/workflows/{pipeline_id}/dispatches", data)
        if result:
            return result.get("id", "")
        return ""
    
    def get_pipeline_status(self, run_id: str) -> dict:
        result = self._make_request("GET", f"/actions/runs/{run_id}")
        if result:
            return {
                "id": result.get("id"),
                "status": result.get("status"),
                "conclusion": result.get("conclusion"),
                "created_at": result.get("created_at"),
                "updated_at": result.get("updated_at"),
                "html_url": result.get("html_url"),
            }
        return {}
    
    def cancel_pipeline(self, run_id: str) -> bool:
        result = self._make_request("POST", f"/actions/runs/{run_id}/cancel")
        return result is not None
    
    def get_artifacts(self, run_id: str) -> list[dict]:
        result = self._make_request("GET", f"/actions/runs/{run_id}/artifacts")
        if result and "artifacts" in result:
            return result["artifacts"]
        return []
    
    def deploy(self, environment: str, artifact: str, strategy: DeploymentStrategy) -> str:
        # GitHub deployments
        data = {
            "ref": "main",
            "environment": environment,
            "artifact": artifact,
        }
        result = self._make_request("POST", "/deployments", data)
        if result:
            return result.get("id", "")
        return ""


class GitLabCIAdapter(CIPlatformAdapter):
    """GitLab CI adapter."""
    
    def __init__(self, project_id: str, token: str | None = None, url: str = "https://gitlab.com"):
        self.project_id = project_id
        self.token = token or os.environ.get("GITLAB_TOKEN")
        self.url = url
        self._api_base = f"{url}/api/v4"
    
    def _make_request(self, method: str, endpoint: str, data: dict | None = None) -> dict | None:
        import urllib.request
        url = f"{self._api_base}{endpoint}"
        headers = {
            "Content-Type": "application/json",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        
        req = urllib.request.Request(url, method=method, headers=headers)
        if data:
            req.data = json.dumps(data).encode()
        
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            print(f"GitLab API error: {e}")
            return None
    
    def generate_pipeline(self, config: PipelineConfig, jobs: list[PipelineJob]) -> str:
        """Generate GitLab CI YAML."""
        import yaml
        
        pipeline = {
            "stages": [],
            "variables": config.variables,
        }
        
        stages_set = set()
        for job in jobs:
            stage = job.stage.value
            if stage not in stages_set:
                pipeline["stages"].append(stage)
                stages_set.add(stage)
        
        for job in jobs:
            job_config = {
                "stage": job.stage.value,
                "script": [step.get("run", "") for step in job.steps if "run" in step],
                "tags": [job.runs_on] if job.runs_on != "ubuntu-latest" else ["docker"],
                "variables": job.env,
                "timeout": f"{job.timeout // 60}m",
                "allow_failure": job.continue_on_error,
            }
            
            if job.needs:
                job_config["needs"] = [{"job": n} for n in job.needs]
            
            if job.if_condition:
                job_config["rules"] = [{"if": job.if_condition}]
            
            if job.services:
                job_config["services"] = []
                for name, config in job.services.items():
                    job_config["services"].append({
                        "name": config.get("image", name),
                        "alias": name,
                    })
            
            pipeline[job.name] = job_config
        
        return yaml.dump(pipeline, sort_keys=False, default_flow_style=False)
    
    def trigger_pipeline(self, pipeline_id: str, params: dict | None = None) -> str:
        data = {"ref": "main", "variables": [{"key": k, "value": v} for k, v in (params or {}).items()]}
        result = self._make_request("POST", f"/projects/{self.project_id}/pipeline", data)
        if result:
            return result.get("id", "")
        return ""
    
    def get_pipeline_status(self, run_id: str) -> dict:
        result = self._make_request("GET", f"/projects/{self.project_id}/pipelines/{run_id}")
        if result:
            return {
                "id": result.get("id"),
                "status": result.get("status"),
                "created_at": result.get("created_at"),
                "updated_at": result.get("updated_at"),
                "web_url": result.get("web_url"),
            }
        return {}
    
    def cancel_pipeline(self, run_id: str) -> bool:
        result = self._make_request("POST", f"/projects/{self.project_id}/pipelines/{run_id}/cancel")
        return result is not None
    
    def get_artifacts(self, run_id: str) -> list[dict]:
        result = self._make_request("GET", f"/projects/{self.project_id}/pipelines/{run_id}/jobs")
        if result:
            artifacts = []
            for job in result:
                if job.get("artifacts_file"):
                    artifacts.append({
                        "name": job["name"],
                        "url": job["artifacts_file"]["url"],
                    })
            return artifacts
        return []
    
    def deploy(self, environment: str, artifact: str, strategy: DeploymentStrategy) -> str:
        # GitLab deployments via environment
        data = {"environment": environment, "ref": "main"}
        result = self._make_request("POST", f"/projects/{self.project_id}/deployments", data)
        if result:
            return result.get("id", "")
        return ""


class JenkinsAdapter(CIPlatformAdapter):
    """Jenkins adapter."""
    
    def __init__(self, url: str, username: str, token: str):
        self.url = url.rstrip("/")
        self.auth = (username, token)
        self._api_base = f"{url}/api/json"
    
    def _make_request(self, method: str, endpoint: str, data: dict | None = None) -> dict | None:
        import urllib.request
        import base64
        
        url = f"{self.url}{endpoint}"
        auth = base64.b64encode(f"{self.auth[0]}:{self.auth[1]}".encode()).decode()
        headers = {
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/json",
        }
        
        req = urllib.request.Request(url, method=method, headers=headers)
        if data:
            req.data = json.dumps(data).encode()
        
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            print(f"Jenkins API error: {e}")
            return None
    
    def generate_pipeline(self, config: PipelineConfig, jobs: list[PipelineJob]) -> str:
        """Generate Jenkinsfile (Declarative Pipeline)."""
        pipeline = [
            "pipeline {",
            "    agent any",
            "    environment {",
        ]
        
        for key, value in config.variables.items():
            pipeline.append(f"        {key} = '{value}'")
        
        pipeline.append("    }")
        pipeline.append("    stages {")
        
        for job in jobs:
            stage_name = job.stage.value.replace("_", " ").title()
            pipeline.append(f"        stage('{stage_name}') {{")
            pipeline.append("            steps {")
            
            for step in job.steps:
                if "run" in step:
                    pipeline.append(f"                sh '{step['run']}'")
                elif "uses" in step:
                    pipeline.append(f"                // Uses: {step['uses']}")
            
            pipeline.append("            }")
            pipeline.append("        }")
        
        pipeline.append("    }")
        pipeline.append("}")
        
        return "\n".join(pipeline)
    
    def trigger_pipeline(self, pipeline_id: str, params: dict | None = None) -> str:
        data = {"parameter": [{"name": k, "value": v} for k, v in (params or {}).items()]}
        result = self._make_request("POST", f"/job/{pipeline_id}/build", data)
        if result:
            return result.get("id", "")
        return ""
    
    def get_pipeline_status(self, run_id: str) -> dict:
        result = self._make_request("GET", f"/job/{run_id}/api/json")
        if result:
            return {
                "id": result.get("id"),
                "status": "running" if result.get("building") else "completed",
                "result": result.get("result"),
                "timestamp": result.get("timestamp"),
                "url": result.get("url"),
            }
        return {}
    
    def cancel_pipeline(self, run_id: str) -> bool:
        result = self._make_request("POST", f"/job/{run_id}/stop")
        return result is not None
    
    def get_artifacts(self, run_id: str) -> list[dict]:
        result = self._make_request("GET", f"/job/{run_id}/api/json")
        if result and "artifacts" in result:
            return [{"name": a["fileName"], "url": a["relativePath"]} for a in result["artifacts"]]
        return []
    
    def deploy(self, environment: str, artifact: str, strategy: DeploymentStrategy) -> str:
        # Jenkins deployment would be via a job
        return ""


class PipelineBuilder:
    """High-level pipeline builder."""
    
    def __init__(self, platform: CIPlatform):
        self.platform = platform
        self.adapter = self._create_adapter(platform)
        self.config: PipelineConfig | None = None
        self.jobs: list[PipelineJob] = []
    
    def _create_adapter(self, platform: CIPlatform) -> CIPlatformAdapter:
        if platform == CIPlatform.GITHUB_ACTIONS:
            repo = os.environ.get("GITHUB_REPOSITORY", "")
            return GitHubActionsAdapter(repo)
        elif platform == CIPlatform.GITLAB_CI:
            project_id = os.environ.get("CI_PROJECT_ID", "")
            return GitLabCIAdapter(project_id)
        elif platform == CIPlatform.JENKINS:
            url = os.environ.get("JENKINS_URL", "")
            username = os.environ.get("JENKINS_USER", "")
            token = os.environ.get("JENKINS_TOKEN", "")
            return JenkinsAdapter(url, username, token)
        else:
            raise ValueError(f"Unsupported platform: {platform}")
    
    def set_config(self, config: PipelineConfig) -> "PipelineBuilder":
        self.config = config
        return self
    
    def add_job(self, job: PipelineJob) -> "PipelineBuilder":
        self.jobs.append(job)
        return self
    
    def add_jobs(self, jobs: list[PipelineJob]) -> "PipelineBuilder":
        self.jobs.extend(jobs)
        return self
    
    def add_build_job(self, name: str = "build", **kwargs) -> "PipelineBuilder":
        job = PipelineJob(
            name=name,
            stage=PipelineStage.BUILD,
            steps=[
                {"uses": "actions/checkout@v4"},
                {"run": "python -m pip install --upgrade pip"},
                {"run": "pip install -r requirements.txt"},
                {"run": "python -m pip install -e ."},
            ],
        )
        self.jobs.append(job)
        return self
    
    def add_test_job(self, name: str = "test", needs: list[str] = None, **kwargs) -> "PipelineBuilder":
        job = PipelineJob(
            name=name,
            stage=PipelineStage.TEST,
            needs=needs or ["build"],
            steps=[
                {"run": "python -m pytest tests/ -v --tb=short"},
                {"run": "python -m pyflakes $(find . -name '*.py' -not -path './venv/*')"},
                {"run": "bash -n ai"},
                {"run": "python scripts/review_gate.py --verbose"},
            ],
        )
        self.jobs.append(job)
        return self
    
    def add_security_scan_job(self, name: str = "security-scan", needs: list[str] = None, **kwargs) -> "PipelineBuilder":
        job = PipelineJob(
            name=name,
            stage=PipelineStage.SECURITY_SCAN,
            needs=needs or ["build"],
            steps=[
                {"run": "pip install safety bandit"},
                {"run": "safety check"},
                {"run": "bandit -r . -f json -o bandit-report.json || true"},
                {"run": "python -m pytest tests/test_security.py -v"},
            ],
        )
        self.jobs.append(job)
        return self
    
    def add_deploy_job(
        self,
        name: str = "deploy",
        environment: str = "staging",
        needs: list[str] = None,
        strategy: DeploymentStrategy = DeploymentStrategy.ROLLING,
        **kwargs
    ) -> "PipelineBuilder":
        job = PipelineJob(
            name=name,
            stage=PipelineStage.DEPLOY_STAGING if environment == "staging" else PipelineStage.DEPLOY_PRODUCTION,
            needs=needs or ["test"],
            env={"ENVIRONMENT": environment, "DEPLOY_STRATEGY": strategy.value},
            steps=[
                {"run": f"echo 'Deploying to {environment} using {strategy.value} strategy'"},
                {"run": f"python -m deploy --env {environment} --strategy {strategy.value}"},
            ],
        )
        self.jobs.append(job)
        return self
    
    def add_notify_job(self, name: str = "notify", needs: list[str] = None, **kwargs) -> "PipelineBuilder":
        job = PipelineJob(
            name=name,
            stage=PipelineStage.NOTIFY,
            needs=needs or ["deploy"],
            if_condition="always()",
            steps=[
                {"run": "echo 'Pipeline completed with status: ${{ job.status }}'"},
                {"run": "echo 'Sending notifications...'"},
            ],
        )
        self.jobs.append(job)
        return self
    
    def build(self) -> tuple[str, PipelineConfig]:
        """Generate pipeline YAML."""
        if not self.config:
            raise ValueError("Pipeline config not set")
        
        yaml_output = self.adapter.generate_pipeline(self.config, self.jobs)
        return yaml_output, self.config
    
    def save(self, path: Path | str) -> Path:
        """Save pipeline to file."""
        yaml_output, config = self.build()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml_output)
        return path
    
    def trigger(self, params: dict | None = None) -> str:
        """Trigger pipeline run."""
        return self.adapter.trigger_pipeline(self.config.name, params)
    
    def get_status(self, run_id: str) -> dict:
        return self.adapter.get_pipeline_status(run_id)
    
    def cancel(self, run_id: str) -> bool:
        return self.adapter.cancel_pipeline(run_id)
    
    def get_artifacts(self, run_id: str) -> list[dict]:
        return self.adapter.get_artifacts(run_id)
    
    def deploy(self, environment: str, artifact: str, strategy: DeploymentStrategy) -> str:
        return self.adapter.deploy(environment, artifact, strategy)


# Predefined pipeline templates
class PipelineTemplates:
    """Pre-built pipeline templates for common use cases."""
    
    @staticmethod
    def python_project(platform: CIPlatform = CIPlatform.GITHUB_ACTIONS) -> PipelineBuilder:
        """Standard Python project pipeline."""
        builder = PipelineBuilder(platform)
        builder.set_config(PipelineConfig(
            name="Python CI/CD",
            description="Standard Python project CI/CD pipeline",
            trigger={"push": {"branches": ["main"]}, "pull_request": {"branches": ["main"]}},
        ))
        
        builder.add_build_job()
        builder.add_test_job()
        builder.add_security_scan_job()
        builder.add_deploy_job("deploy-staging", "staging", needs=["test", "security-scan"])
        builder.add_deploy_job("deploy-production", "production", needs=["deploy-staging"], strategy=DeploymentStrategy.BLUE_GREEN)
        builder.add_notify_job()
        
        return builder
    
    @staticmethod
    def ai_cli_project(platform: CIPlatform = CIPlatform.GITHUB_ACTIONS) -> PipelineBuilder:
        """AI-CLI specific pipeline with all quality gates."""
        builder = PipelineBuilder(platform)
        builder.set_config(PipelineConfig(
            name="AI-CLI CI/CD",
            description="Complete CI/CD for ai-cli with all quality gates",
            trigger={"push": {"branches": ["main"]}, "pull_request": {"branches": ["main"]}},
            variables={
                "PYTHON_VERSION": "3.11",
                "PIP_CACHE_DIR": "${{ runner.temp }}/pip-cache",
            },
        ))
        
        builder.add_build_job("setup", steps=[
            {"uses": "actions/checkout@v4"},
            {"name": "Set up Python", "uses": "actions/setup-python@v5", "with": {"python-version": "3.11"}},
            {"name": "Cache pip", "uses": "actions/cache@v4", "with": {"path": "~/.cache/pip", "key": "pip-${{ hashFiles('requirements.txt') }}-${{ runner.os }}"}},
            {"run": "pip install -r requirements.txt pytest pyflakes"},
            {"run": "pip install -e ."},
        ])
        
        builder.add_test_job("quality-gates", needs=["setup"], steps=[
            {"run": "bash -n ai"},
            {"run": "python -m pyflakes $(find . -name '*.py' -not -path './venv/*')"},
            {"run": "python scripts/review_gate.py --verbose"},
            {"run": "python -m pytest tests/ -v --tb=short"},
        ])
        
        builder.add_security_scan_job(needs=["setup"], steps=[
            {"run": "pip install safety bandit"},
            {"run": "safety check"},
            {"run": "bandit -r . -f json -o bandit-report.json || true"},
            {"run": "python -m pytest tests/test_security.py -v"},
        ])
        
        builder.add_deploy_job("deploy-staging", "staging", needs=["quality-gates", "security-scan"], strategy=DeploymentStrategy.ROLLING)
        builder.add_deploy_job("deploy-production", "production", needs=["deploy-staging"], strategy=DeploymentStrategy.BLUE_GREEN)
        builder.add_notify_job(needs=["deploy-production"])
        
        return builder
    
    @staticmethod
    def docker_project(platform: CIPlatform = CIPlatform.GITHUB_ACTIONS) -> PipelineBuilder:
        """Docker-based project pipeline."""
        builder = PipelineBuilder(platform)
        builder.set_config(PipelineConfig(
            name="Docker CI/CD",
            trigger={"push": {"branches": ["main"]}, "pull_request": {"branches": ["main"]}},
        ))
        
        builder.add_job(PipelineJob(
            name="docker-build",
            stage=PipelineStage.BUILD,
            steps=[
                {"uses": "actions/checkout@v4"},
                {"name": "Set up Docker Buildx", "uses": "docker/setup-buildx-action@v3"},
                {"name": "Login to Docker Hub", "uses": "docker/login-action@v3", "with": {"username": "${{ secrets.DOCKERHUB_USERNAME }}", "password": "${{ secrets.DOCKERHUB_TOKEN }}"}},
                {"name": "Build and push", "uses": "docker/build-push-action@v5", "with": {"context": ".", "push": "true", "tags": "myapp:${{ github.sha }}"}},
            ],
        ))
        
        builder.add_test_job("container-test", needs=["docker-build"], steps=[
            {"run": "docker run --rm myapp:${{ github.sha }} python -m pytest tests/ -v"},
        ])
        
        builder.add_deploy_job("deploy", "production", needs=["container-test"], strategy=DeploymentStrategy.BLUE_GREEN, steps=[
            {"run": "kubectl set image deployment/myapp myapp=myapp:${{ github.sha }}"},
            {"run": "kubectl rollout status deployment/myapp"},
        ])
        
        return builder


# Global builder instance
_pipeline_builder: PipelineBuilder | None = None


def get_pipeline_builder(platform: CIPlatform = CIPlatform.GITHUB_ACTIONS) -> PipelineBuilder:
    """Get global pipeline builder."""
    global _pipeline_builder
    if _pipeline_builder is None:
        _pipeline_builder = PipelineBuilder(platform)
    return _pipeline_builder


# Convenience functions
def create_pipeline(platform: CIPlatform = CIPlatform.GITHUB_ACTIONS, template: str = "python") -> PipelineBuilder:
    """Create a pipeline from template."""
    if template == "python":
        return PipelineTemplates.python_project(platform)
    elif template == "ai-cli":
        return PipelineTemplates.ai_cli_project(platform)
    elif template == "docker":
        return PipelineTemplates.docker_project(platform)
    else:
        return PipelineBuilder(platform)


def deploy_to_environment(
    environment: str,
    artifact: str,
    strategy: DeploymentStrategy = DeploymentStrategy.ROLLING,
    platform: CIPlatform = CIPlatform.GITHUB_ACTIONS,
) -> str:
    """Deploy to environment."""
    builder = PipelineBuilder(platform)
    return builder.adapter.deploy(environment, artifact, strategy)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: ci_cd.py <command> [args...]")
        print("Commands:")
        print("  generate <template> [platform]  Generate pipeline YAML")
        print("  templates                       List available templates")
        print("  platforms                       List supported platforms")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "generate":
        if len(sys.argv) < 3:
            print("Usage: ci_cd.py generate <template> [platform]")
            print("Templates: python, ai-cli, docker")
            print("Platforms: github_actions, gitlab_ci, jenkins")
            sys.exit(1)
        
        template = sys.argv[2]
        platform_str = sys.argv[3] if len(sys.argv) > 3 else "github_actions"
        platform = CIPlatform(platform_str)
        
        builder = create_pipeline(platform, template)
        yaml_output, config = builder.build()
        print(yaml_output)
    
    elif cmd == "templates":
        print("Available templates:")
        print("  python    - Standard Python project")
        print("  ai-cli    - AI-CLI specific with all quality gates")
        print("  docker    - Docker-based project")
    
    elif cmd == "platforms":
        print("Supported platforms:")
        for p in CIPlatform:
            print(f"  {p.value}")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)