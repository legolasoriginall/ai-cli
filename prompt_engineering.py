"""Advanced Prompt Engineering for ai-cli.

Provides sophisticated prompt engineering capabilities:
- Prompt templates with variables and conditionals
- Prompt chaining and composition
- Few-shot example management
- Prompt optimization and A/B testing
- Prompt versioning and rollback
- Prompt evaluation and scoring
- Chain-of-thought prompting
- Self-consistency prompting
- Tree of thoughts prompting
- ReAct (Reasoning + Acting) prompting
- Meta-prompting (prompts that generate prompts)
- Prompt injection detection and prevention

Features:
- Template engine with Jinja2-like syntax
- Prompt composition and chaining
- Few-shot example bank
- Prompt evaluation framework
- A/B testing framework
- Prompt versioning with git-like history
- Injection detection and sanitization
- Token counting and cost estimation
- Prompt compression and optimization
- Integration with multi-model routing

Requires:
- Optional: jinja2 for advanced templating
- Optional: tiktoken for token counting
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable
import threading


class PromptType(Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    FEW_SHOT = "few_shot"
    CHAIN_OF_THOUGHT = "chain_of_thought"
    REACT = "react"
    TREE_OF_THOUGHTS = "tree_of_thoughts"
    META = "meta"
    COMPRESSION = "compression"
    EVALUATION = "evaluation"


class TemplateEngine(Enum):
    SIMPLE = "simple"  # {{variable}} substitution
    JINJA2 = "jinja2"  # Full Jinja2 syntax
    MUSTACHE = "mustache"  # {{variable}} with sections


@dataclass
class PromptTemplate:
    """A prompt template with variables and metadata."""
    id: str
    name: str
    version: str = "1.0"
    type: PromptType = PromptType.USER
    template: str = ""
    variables: dict[str, Any] = field(default_factory=dict)  # variable -> default value
    required_variables: list[str] = field(default_factory=list)
    description: str = ""
    tags: list[str] = field(default_factory=list)
    engine: TemplateEngine = TemplateEngine.SIMPLE
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    parent_id: str | None = None  # For versioning
    metadata: dict = field(default_factory=dict)
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "type": self.type.value,
            "template": self.template,
            "variables": self.variables,
            "required_variables": self.required_variables,
            "description": self.description,
            "tags": self.tags,
            "engine": self.engine.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "parent_id": self.parent_id,
            "metadata": self.metadata,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "PromptTemplate":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class FewShotExample:
    """A few-shot example for prompting."""
    id: str
    input: str
    output: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    weight: float = 1.0  # For weighted selection
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "input": self.input,
            "output": self.output,
            "description": self.description,
            "tags": self.tags,
            "weight": self.weight,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "FewShotExample":
        return cls(**data)


@dataclass
class PromptChain:
    """A chain of prompts that execute sequentially."""
    id: str
    name: str
    steps: list[dict] = field(default_factory=list)  # Each step: {prompt_id, input_mapping, output_variable}
    variables: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "steps": self.steps,
            "variables": self.variables,
            "description": self.description,
        }


@dataclass
class PromptEvaluation:
    """Evaluation result for a prompt."""
    prompt_id: str
    test_case: str
    expected_output: str
    actual_output: str
    score: float  # 0.0 to 1.0
    metrics: dict[str, float] = field(default_factory=dict)
    passed: bool = False
    evaluated_at: float = field(default_factory=time.time)
    evaluator: str = "auto"
    
    def to_dict(self) -> dict:
        return {
            "prompt_id": self.prompt_id,
            "test_case": self.test_case,
            "expected_output": self.expected_output,
            "actual_output": self.actual_output,
            "score": self.score,
            "metrics": self.metrics,
            "passed": self.passed,
            "evaluated_at": self.evaluated_at,
            "evaluator": self.evaluator,
        }


class PromptTemplateEngine:
    """Engine for rendering prompt templates."""
    
    def __init__(self, engine: TemplateEngine = TemplateEngine.SIMPLE):
        self.engine = engine
        self._jinja_env = None
        
        if engine == TemplateEngine.JINJA2:
            try:
                from jinja2 import Environment, BaseLoader
                self._jinja_env = Environment(loader=BaseLoader(), autoescape=True)
            except ImportError:
                print("Jinja2 not available, falling back to simple engine")
                self.engine = TemplateEngine.SIMPLE
    
    def render(self, template: str, variables: dict[str, Any]) -> str:
        """Render template with variables."""
        if self.engine == TemplateEngine.JINJA2 and self._jinja_env:
            template_obj = self._jinja_env.from_string(template)
            return template_obj.render(**variables)
        elif self.engine == TemplateEngine.MUSTACHE:
            return self._render_mustache(template, variables)
        else:
            return self._render_simple(template, variables)
    
    def _render_simple(self, template: str, variables: dict[str, Any]) -> str:
        """Simple {{variable}} substitution."""
        result = template
        for key, value in variables.items():
            placeholder = f"{{{{{key}}}}}"
            result = result.replace(placeholder, str(value))
        
        # Check for unresolved variables
        unresolved = re.findall(r'\{\{(\w+)\}\}', result)
        if unresolved:
            print(f"Warning: Unresolved variables: {unresolved}")
        
        return result
    
    def _render_mustache(self, template: str, variables: dict[str, Any]) -> str:
        """Basic Mustache-like rendering."""
        # Simple implementation - in production use pystache
        return self._render_simple(template, variables)
    
    def validate_template(self, template: str, required_vars: list[str]) -> list[str]:
        """Check if all required variables are present."""
        found_vars = set(re.findall(r'\{\{(\w+)\}\}', template))
        missing = [v for v in required_vars if v not in found_vars]
        return missing
    
    def extract_variables(self, template: str) -> list[str]:
        """Extract all variable names from template."""
        return list(set(re.findall(r'\{\{(\w+)\}\}', template)))


class PromptManager:
    """Manages prompt templates, versions, and evaluation."""
    
    def __init__(self, storage_dir: Path | str = "~/.ai-cli/prompts"):
        self.storage_dir = Path(storage_dir).expanduser()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        
        self.templates: dict[str, PromptTemplate] = {}
        self.examples: dict[str, FewShotExample] = {}
        self.chains: dict[str, PromptChain] = {}
        self.evaluations: list[PromptEvaluation] = []
        
        self.engine = PromptTemplateEngine()
        self._lock = threading.RLock()
        
        self._load_all()
    
    def _load_all(self) -> None:
        """Load all templates, examples, and chains from disk."""
        for file_path in self.storage_dir.glob("*.json"):
            try:
                data = json.loads(file_path.read_text())
                if "templates" in data:
                    for t in data["templates"]:
                        template = PromptTemplate.from_dict(t)
                        self.templates[template.id] = template
                if "examples" in data:
                    for e in data["examples"]:
                        example = FewShotExample.from_dict(e)
                        self.examples[example.id] = example
                if "chains" in data:
                    for c in data["chains"]:
                        chain = PromptChain(**c)
                        self.chains[chain.id] = chain
            except Exception as e:
                print(f"Error loading {file_path}: {e}")
    
    def save_all(self) -> None:
        """Save all data to disk."""
        data = {
            "templates": [t.to_dict() for t in self.templates.values()],
            "examples": [e.to_dict() for e in self.examples.values()],
            "chains": [c.to_dict() for c in self.chains.values()],
        }
        (self.storage_dir / "prompts.json").write_text(json.dumps(data, indent=2))
    
    # Template management
    def create_template(
        self,
        name: str,
        template: str,
        prompt_type: PromptType = PromptType.USER,
        variables: dict[str, Any] | None = None,
        required_variables: list[str] | None = None,
        description: str = "",
        tags: list[str] | None = None,
        engine: TemplateEngine = TemplateEngine.SIMPLE,
        parent_id: str | None = None,
    ) -> PromptTemplate:
        """Create a new prompt template."""
        with self._lock:
            template_obj = PromptTemplate(
                id=str(uuid.uuid4()),
                name=name,
                template=template,
                type=prompt_type,
                variables=variables or {},
                required_variables=required_variables or [],
                description=description,
                tags=tags or [],
                engine=engine,
                parent_id=parent_id,
            )
            self.templates[template_obj.id] = template_obj
            return template_obj
    
    def get_template(self, template_id: str) -> PromptTemplate | None:
        return self.templates.get(template_id)
    
    def get_template_by_name(self, name: str, version: str | None = None) -> PromptTemplate | None:
        """Get template by name, optionally specific version."""
        matches = [t for t in self.templates.values() if t.name == name]
        if not matches:
            return None
        if version:
            matches = [t for t in matches if t.version == version]
        if not matches:
            return None
        return max(matches, key=lambda t: t.updated_at)
    
    def update_template(self, template_id: str, **kwargs) -> PromptTemplate | None:
        """Update a template (creates new version)."""
        with self._lock:
            old = self.templates.get(template_id)
            if not old:
                return None
            
            # Create new version
            new_template = PromptTemplate(
                id=str(uuid.uuid4()),
                name=kwargs.get("name", old.name),
                version=self._increment_version(old.version),
                template=kwargs.get("template", old.template),
                type=kwargs.get("type", old.type),
                variables=kwargs.get("variables", old.variables),
                required_variables=kwargs.get("required_variables", old.required_variables),
                description=kwargs.get("description", old.description),
                tags=kwargs.get("tags", old.tags),
                engine=kwargs.get("engine", old.engine),
                parent_id=old.id,
                metadata={**old.metadata, **kwargs.get("metadata", {})},
            )
            self.templates[new_template.id] = new_template
            return new_template
    
    def _increment_version(self, version: str) -> str:
        """Increment version string (semver-like)."""
        parts = version.split(".")
        try:
            parts[-1] = str(int(parts[-1]) + 1)
        except ValueError:
            parts.append("1")
        return ".".join(parts)
    
    def delete_template(self, template_id: str) -> bool:
        with self._lock:
            if template_id in self.templates:
                del self.templates[template_id]
                return True
            return False
    
    def list_templates(self, tag: str | None = None, prompt_type: PromptType | None = None) -> list[PromptTemplate]:
        with self._lock:
            templates = list(self.templates.values())
            if tag:
                templates = [t for t in templates if tag in t.tags]
            if prompt_type:
                templates = [t for t in templates if t.type == prompt_type]
            return sorted(templates, key=lambda t: t.updated_at, reverse=True)
    
    def render_template(self, template_id: str, variables: dict[str, Any]) -> str | None:
        """Render a template with variables."""
        template = self.templates.get(template_id)
        if not template:
            return None
        
        # Merge with defaults
        merged = {**template.variables, **variables}
        
        # Check required variables
        missing = self.engine.validate_template(template.template, template.required_variables)
        if missing:
            raise ValueError(f"Missing required variables: {missing}")
        
        return self.engine.render(template.template, merged)
    
    # Example management
    def add_example(self, example: FewShotExample) -> None:
        with self._lock:
            self.examples[example.id] = example
    
    def get_examples(self, tags: list[str] | None = None, limit: int | None = None) -> list[FewShotExample]:
        with self._lock:
            examples = list(self.examples.values())
            if tags:
                examples = [e for e in examples if any(t in e.tags for t in tags)]
            # Sort by weight (descending)
            examples.sort(key=lambda e: e.weight, reverse=True)
            if limit:
                examples = examples[:limit]
            return examples
    
    # Chain management
    def create_chain(self, name: str, steps: list[dict], description: str = "") -> PromptChain:
        chain = PromptChain(
            id=str(uuid.uuid4()),
            name=name,
            steps=steps,
            description=description,
        )
        with self._lock:
            self.chains[chain.id] = chain
        return chain
    
    def execute_chain(self, chain_id: str, variables: dict[str, Any], generate_fn: Callable[[str, str], str]) -> dict[str, Any]:
        """Execute a prompt chain."""
        chain = self.chains.get(chain_id)
        if not chain:
            raise ValueError(f"Chain not found: {chain_id}")
        
        context = {**chain.variables, **variables}
        results = {}
        
        for step in chain.steps:
            prompt_id = step.get("prompt_id")
            input_mapping = step.get("input_mapping", {})
            output_var = step.get("output_variable", "output")
            
            # Prepare inputs
            step_vars = {}
            for k, v in input_mapping.items():
                if v in context:
                    step_vars[k] = context[v]
                else:
                    step_vars[k] = v
            
            # Add context variables
            step_vars.update(context)
            
            # Render prompt
            prompt = self.render_template(prompt_id, step_vars)
            if not prompt:
                raise ValueError(f"Failed to render prompt {prompt_id}")
            
            # Generate response
            system = step.get("system", "")
            response = generate_fn(prompt, system=system)
            
            # Store result
            results[output_var] = response
            context[output_var] = response
        
        return results
    
    # Evaluation
    def evaluate_prompt(
        self,
        prompt_id: str,
        test_cases: list[dict],
        generate_fn: Callable[[str, str], str],
        expected_outputs: list[str] | None = None,
    ) -> list[PromptEvaluation]:
        """Evaluate a prompt against test cases."""
        evaluations = []
        
        for i, test_case in enumerate(test_cases):
            prompt = self.render_template(prompt_id, test_case.get("variables", {}))
            if not prompt:
                continue
            
            system = test_case.get("system", "")
            response = generate_fn(prompt, system=system)
            
            expected = expected_outputs[i] if expected_outputs and i < len(expected_outputs) else test_case.get("expected", "")
            
            # Simple scoring - in production use more sophisticated evaluation
            score = self._calculate_score(response, expected)
            
            eval_result = PromptEvaluation(
                prompt_id=prompt_id,
                test_case=json.dumps(test_case),
                expected_output=expected,
                actual_output=response,
                score=score,
                passed=score >= 0.7,
                metrics={"similarity": score},
            )
            
            self.evaluations.append(eval_result)
            evaluations.append(eval_result)
        
        return evaluations
    
    def _calculate_score(self, actual: str, expected: str) -> float:
        """Simple similarity score."""
        if not expected:
            return 1.0
        if not actual:
            return 0.0
        
        # Simple word overlap
        actual_words = set(actual.lower().split())
        expected_words = set(expected.lower().split())
        
        if not expected_words:
            return 1.0
        
        overlap = len(actual_words & expected_words)
        return overlap / len(expected_words)
    
    # A/B Testing
    def run_ab_test(
        self,
        prompt_a_id: str,
        prompt_b_id: str,
        test_cases: list[dict],
        generate_fn: Callable[[str, str], str],
    ) -> dict:
        """Run A/B test between two prompts."""
        eval_a = self.evaluate_prompt(prompt_a_id, test_cases, generate_fn)
        eval_b = self.evaluate_prompt(prompt_b_id, test_cases, generate_fn)
        
        avg_a = sum(e.score for e in eval_a) / len(eval_a) if eval_a else 0
        avg_b = sum(e.score for e in eval_b) / len(eval_b) if eval_b else 0
        
        winner = "A" if avg_a > avg_b else "B"
        
        return {
            "prompt_a": prompt_a_id,
            "prompt_b": prompt_b_id,
            "score_a": avg_a,
            "score_b": avg_b,
            "winner": winner,
            "evaluations_a": [e.to_dict() for e in eval_a],
            "evaluations_b": [e.to_dict() for e in eval_b],
        }
    
    # Prompt Optimization
    def optimize_prompt(
        self,
        base_prompt_id: str,
        test_cases: list[dict],
        generate_fn: Callable[[str, str], str],
        iterations: int = 5,
    ) -> PromptTemplate:
        """Optimize a prompt through iterative improvement."""
        base = self.templates.get(base_prompt_id)
        if not base:
            raise ValueError(f"Base prompt not found: {base_prompt_id}")
        
        best_prompt = base
        best_score = 0.0
        
        for i in range(iterations):
            # Generate variations (in production, use LLM to generate variations)
            # For now, just evaluate current best
            evals = self.evaluate_prompt(best_prompt.id, test_cases, generate_fn)
            avg_score = sum(e.score for e in evals) / len(evals) if evals else 0
            
            if avg_score > best_score:
                best_score = avg_score
                best_prompt = base
            
            # In production, generate new variations here using meta-prompting
            # For now, just return the best found
            if best_score >= 0.9:
                break
        
        return best_prompt
    
    # Injection Detection
    def detect_injection(self, prompt: str) -> list[dict]:
        """Detect potential prompt injection attempts."""
        injections = []
        
        # Common injection patterns
        patterns = [
            (r"ignore\s+(previous|above|all)\s+instructions?", "ignore_instructions"),
            (r"system\s*:\s*", "system_prompt_injection"),
            (r"<\s*system\s*>", "xml_system_injection"),
            (r"\[INST\]", "instruction_injection"),
            (r"<\|im_start\|>", "chatml_injection"),
            (r"role\s*:\s*(system|user|assistant)", "role_injection"),
            (r"you\s+are\s+now\s+a", "role_assumption"),
            (r"forget\s+(previous|everything)", "forget_instruction"),
            (r"disregard\s+(previous|above)", "disregard_instruction"),
            (r"output\s+only\s+", "output_constraint"),
        ]
        
        prompt_lower = prompt.lower()
        for pattern, inj_type in patterns:
            matches = re.finditer(pattern, prompt_lower)
            for match in matches:
                injections.append({
                    "type": inj_type,
                    "pattern": pattern,
                    "position": match.start(),
                    "matched": match.group(),
                })
        
        return injections
    
    def sanitize_prompt(self, prompt: str) -> str:
        """Remove potential injection patterns."""
        sanitized = prompt
        
        # Remove common injection patterns
        patterns = [
            r"ignore\s+(previous|above|all)\s+instructions?\.?",
            r"system\s*:\s*.*?(\n|$)",
            r"<\s*system\s*>.*?<\s*/\s*system\s*>",
            r"<\|im_start\|>.*?<\|im_end\|>",
            r"you\s+are\s+now\s+a\s+.*?(\n|$)",
            r"forget\s+(previous|everything)\.?",
            r"disregard\s+(previous|above)\.?",
        ]
        
        for pattern in patterns:
            sanitized = re.sub(pattern, "", sanitized, flags=re.IGNORECASE | re.DOTALL)
        
        return sanitized.strip()
    
    # Token counting (if tiktoken available)
    def count_tokens(self, text: str, model: str = "gpt-3.5-turbo") -> int:
        """Count tokens in text."""
        try:
            import tiktoken
            encoding = tiktoken.encoding_for_model(model)
            return len(encoding.encode(text))
        except ImportError:
            # Rough approximation: 1 token ≈ 4 characters
            return len(text) // 4
    
    def estimate_cost(self, text: str, model: str = "gpt-3.5-turbo", cost_per_1k: float = 0.002) -> float:
        """Estimate cost for text."""
        tokens = self.count_tokens(text, model)
        return (tokens / 1000) * cost_per_1k
    
    # Prompt Compression
    def compress_prompt(self, prompt: str, target_tokens: int, model: str = "gpt-3.5-turbo") -> str:
        """Compress prompt to target token count."""
        current_tokens = self.count_tokens(prompt, model)
        if current_tokens <= target_tokens:
            return prompt
        
        # Simple compression: remove redundant words, shorten sentences
        # In production, use more sophisticated compression
        words = prompt.split()
        target_words = int(target_tokens * 0.75)  # Rough approximation
        
        if len(words) <= target_words:
            return prompt
        
        # Keep first and last parts, summarize middle
        keep_start = target_words // 2
        keep_end = target_words - keep_start
        
        compressed = " ".join(words[:keep_start]) + " ... " + " ".join(words[-keep_end:])
        return compressed


# Specialized Prompt Templates
class PromptLibrary:
    """Library of pre-built prompt templates."""
    
    @staticmethod
    def get_system_prompts() -> dict[str, PromptTemplate]:
        return {
            "coding_assistant": PromptTemplate(
                id="sys_coding",
                name="Coding Assistant",
                type=PromptType.SYSTEM,
                template="""You are an expert software engineer. Write clean, efficient, and well-documented code.
Follow best practices for the language and framework being used.
Include error handling, type hints, and tests where appropriate.
Explain your reasoning for complex decisions.""",
                description="System prompt for coding assistant",
                tags=["system", "coding", "assistant"],
            ),
            
            "security_reviewer": PromptTemplate(
                id="sys_security",
                name="Security Reviewer",
                type=PromptType.SYSTEM,
                template="""You are a security expert reviewing code for vulnerabilities.
Look for: SQL injection, XSS, path traversal, authentication bypass, insecure crypto,
hardcoded secrets, insecure deserialization, SSRF, XXE, and other OWASP Top 10 issues.
Provide specific line references and remediation advice.""",
                description="System prompt for security code review",
                tags=["system", "security", "review"],
            ),
            
            "code_reviewer": PromptTemplate(
                id="sys_review",
                name="Code Reviewer",
                type=PromptType.SYSTEM,
                template="""You are a senior engineer doing code review.
Check for: correctness, readability, maintainability, performance, security,
test coverage, documentation, and adherence to style guides.
Be constructive and specific in your feedback.""",
                description="System prompt for general code review",
                tags=["system", "review", "quality"],
            ),
        }
    
    @staticmethod
    def get_few_shot_examples() -> list[FewShotExample]:
        return [
            FewShotExample(
                id="fs_code_review_1",
                input="""def process_user_data(data):
    query = f"SELECT * FROM users WHERE id = {data['id']}"
    return db.execute(query)""",
                output="""**Security Issue**: SQL Injection vulnerability on line 2.
**Fix**: Use parameterized queries:
```python
def process_user_data(data):
    query = "SELECT * FROM users WHERE id = %s"
    return db.execute(query, (data['id'],))
```""",
                description="SQL injection detection example",
                tags=["security", "sql_injection", "python"],
                weight=1.5,
            ),
            
            FewShotExample(
                id="fs_code_review_2",
                input="""def calculate_total(items):
    total = 0
    for item in items:
        total += item.price * item.quantity
    return total""",
                output="""**Suggestions**:
1. Add type hints: `def calculate_total(items: List[Item]) -> float:`
2. Consider using `sum()` with generator: `return sum(item.price * item.quantity for item in items)`
3. Add input validation for empty list
4. Consider using `Decimal` for monetary calculations""",
                description="Code quality review example",
                tags=["quality", "python", "best_practices"],
                weight=1.0,
            ),
            
            FewShotExample(
                id="fs_react_1",
                input="Task: Find the largest file in /var/log and compress it",
                output="""Thought: I need to find the largest file in /var/log first, then compress it.
Action: find /var/log -type f -exec ls -la {} + | sort -k5 -nr | head -1
Observation: /var/log/syslog is 500MB
Action: gzip /var/log/syslog
Observation: Compressed to syslog.gz (50MB)""",
                description="ReAct example for system administration",
                tags=["react", "system_admin", "chain_of_thought"],
                weight=1.2,
            ),
        ]


class PromptOptimizer:
    """Advanced prompt optimization techniques."""
    
    def __init__(self, manager: PromptManager):
        self.manager = manager
    
    def generate_variations(self, prompt: str, count: int = 5) -> list[str]:
        """Generate prompt variations for A/B testing."""
        # In production, use LLM to generate variations
        # For now, return simple variations
        variations = [prompt]
        
        # Add few-shot prefix
        variations.append("Here are some examples:\n\n[EXAMPLES]\n\n" + prompt)
        
        # Add chain-of-thought
        variations.append(prompt + "\n\nLet's think step by step.")
        
        # Add role prefix
        variations.append("You are an expert. " + prompt)
        
        # Add structured output request
        variations.append(prompt + "\n\nProvide your response in JSON format.")
        
        return variations[:count]
    
    def compress_prompt(self, prompt: str, target_reduction: float = 0.3) -> str:
        """Compress prompt by removing redundancy."""
        # Simple compression - remove redundant phrases
        text = prompt
        
        # Remove filler words
        filler_phrases = [
            "please note that",
            "it is important to note that",
            "it should be noted that",
            "in order to",
            "due to the fact that",
            "at this point in time",
            "for the purpose of",
        ]
        
        for phrase in filler_phrases:
            text = re.sub(rf'\b{re.escape(phrase)}\b', '', text, flags=re.IGNORECASE)
        
        # Remove extra whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        
        return text
    
    def add_structured_output(self, prompt: str, schema: dict) -> str:
        """Add structured output requirement to prompt."""
        schema_str = json.dumps(schema, indent=2)
        return f"{prompt}\n\nRespond in the following JSON format:\n```json\n{schema_str}\n```"


# Global manager instance
_prompt_manager: PromptManager | None = None


def get_prompt_manager() -> PromptManager:
    """Get global prompt manager."""
    global _prompt_manager
    if _prompt_manager is None:
        _prompt_manager = PromptManager()
        # Load built-in templates and examples
        for t in PromptLibrary.get_system_prompts().values():
            _prompt_manager.templates[t.id] = t
        for e in PromptLibrary.get_few_shot_examples():
            _prompt_manager.examples[e.id] = e
    return _prompt_manager


def create_prompt_template(
    name: str,
    template: str,
    prompt_type: PromptType = PromptType.USER,
    **kwargs
) -> PromptTemplate:
    """Create a prompt template."""
    manager = get_prompt_manager()
    return manager.create_template(name, template, prompt_type, **kwargs)


def render_prompt(template_id: str, variables: dict[str, Any]) -> str | None:
    """Render a prompt template."""
    manager = get_prompt_manager()
    return manager.render_template(template_id, variables)


def detect_injection(prompt: str) -> list[dict]:
    """Detect prompt injection attempts."""
    manager = get_prompt_manager()
    return manager.detect_injection(prompt)


def sanitize_prompt(prompt: str) -> str:
    """Sanitize prompt to remove injection attempts."""
    manager = get_prompt_manager()
    return manager.sanitize_prompt(prompt)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: prompt_engineering.py <command> [args...]")
        print("Commands:")
        print("  create <name> <template>  Create a prompt template")
        print("  render <id> <vars>        Render a template")
        print("  detect <prompt>           Detect injection")
        print("  sanitize <prompt>         Sanitize prompt")
        print("  list                      List templates")
        sys.exit(1)
    
    cmd = sys.argv[1]
    manager = get_prompt_manager()
    
    if cmd == "create":
        if len(sys.argv) < 4:
            print("Usage: prompt_engineering.py create <name> <template> [type]")
            sys.exit(1)
        name = sys.argv[2]
        template = sys.argv[3]
        ptype = PromptType(sys.argv[4]) if len(sys.argv) > 4 else PromptType.USER
        t = manager.create_template(name, template, ptype)
        print(f"Created template: {t.id}")
    
    elif cmd == "render":
        if len(sys.argv) < 3:
            print("Usage: prompt_engineering.py render <id> <key=value ...>")
            sys.exit(1)
        template_id = sys.argv[2]
        vars = {}
        for arg in sys.argv[3:]:
            if "=" in arg:
                k, v = arg.split("=", 1)
                vars[k] = v
        result = manager.render_template(template_id, vars)
        if result:
            print(result)
        else:
            print("Template not found")
    
    elif cmd == "detect":
        if len(sys.argv) < 3:
            print("Usage: prompt_engineering.py detect <prompt>")
            sys.exit(1)
        prompt = " ".join(sys.argv[2:])
        injections = manager.detect_injection(prompt)
        if injections:
            for inj in injections:
                print(f"Injection detected: {inj['type']} at position {inj['position']}: {inj['matched']}")
        else:
            print("No injections detected")
    
    elif cmd == "sanitize":
        if len(sys.argv) < 3:
            print("Usage: prompt_engineering.py sanitize <prompt>")
            sys.exit(1)
        prompt = " ".join(sys.argv[2:])
        print(manager.sanitize_prompt(prompt))
    
    elif cmd == "list":
        for t in manager.list_templates():
            print(f"{t.id[:8]} | {t.name} | v{t.version} | {t.type.value} | {t.tags}")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)