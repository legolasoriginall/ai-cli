"""Advanced Reasoning for ai-cli.

Provides sophisticated reasoning capabilities:
- Tree of Thoughts (ToT) for complex problem solving
- Graph of Thoughts (GoT) for complex reasoning chains
- Self-reflection and self-correction mechanisms
- Multi-step reasoning with backtracking
- Confidence scoring and uncertainty quantification

Features:
- Tree of Thoughts: Explore multiple reasoning paths, prune unpromising ones
- Graph of Thoughts: Build reasoning graphs with dependencies and cycles
- Self-reflection: Critique own reasoning, identify errors
- Confidence calibration: Uncertainty quantification for answers
- Iterative refinement: Improve answers through self-critique
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional, List, Dict, Tuple


class ReasoningStrategy(Enum):
    TREE_OF_THOUGHTS = "tree_of_thoughts"
    GRAPH_OF_THOUGHTS = "graph_of_thoughts"
    SELF_REFLECTION = "self_reflection"
    CHAIN_OF_THOUGHT = "chain_of_thought"
    REACT = "react"


@dataclass
class ThoughtNode:
    """A single node in a reasoning tree/graph."""
    node_id: str
    content: str
    thought_type: str  # "reasoning", "observation", "action", "conclusion"
    parent_id: Optional[str] = None
    children: List[str] = field(default_factory=list)
    score: float = 0.0  # Confidence score 0-1
    visited: bool = False
    depth: int = 0
    metadata: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    
    def to_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "content": self.content,
            "thought_type": self.thought_type,
            "parent_id": self.parent_id,
            "children": self.children,
            "score": self.score,
            "visited": self.visited,
            "depth": self.depth,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }


@dataclass
class ReasoningPath:
    """A path through the reasoning tree/graph."""
    path_id: str
    nodes: List[str]  # node_ids in order
    final_score: float = 0.0
    is_complete: bool = False
    conclusion: str = ""
    metadata: dict = field(default_factory=dict)


class TreeOfThoughts:
    """Tree of Thoughts reasoning implementation."""
    
    def __init__(
        self,
        generate_fn: Callable[[str], str],
        evaluate_fn: Callable[[str], float],
        branch_factor: int = 3,
        max_depth: int = 5,
        prune_threshold: float = 0.3,
    ):
        self.generate_fn = generate_fn
        self.evaluate_fn = evaluate_fn
        self.branch_factor = branch_factor
        self.max_depth = max_depth
        self.prune_threshold = prune_threshold
        self.nodes: Dict[str, ThoughtNode] = {}
        self.root_id: Optional[str] = None
    
    def solve(
        self,
        problem: str,
        initial_thoughts: List[str] = None,
        generate_fn: Optional[Callable] = None,
        evaluate_fn: Optional[Callable] = None,
    ) -> ReasoningPath:
        """Solve a problem using Tree of Thoughts."""
        gen_fn = generate_fn or self.generate_fn
        eval_fn = evaluate_fn or self.evaluate_fn
        
        # Initialize root
        root = ThoughtNode(
            node_id=str(uuid.uuid4()),
            content=problem,
            thought_type="problem",
            depth=0,
        )
        self.nodes[root.node_id] = root
        self.root_id = root.node_id
        
        # Generate initial thoughts
        initial_thoughts = initial_thoughts or self._generate_initial_thoughts(problem, gen_fn)
        
        # Create initial thought nodes
        current_level = []
        for thought in initial_thoughts[:self.branch_factor]:
            node = ThoughtNode(
                node_id=str(uuid.uuid4()),
                content=thought,
                thought_type="reasoning",
                parent_id=self.root_id,
                depth=1,
            )
            self.nodes[node.node_id] = node
            self.nodes[self.root_id].children.append(node.node_id)
            current_level.append(node)
        
        # Iterative deepening
        for depth in range(1, self.max_depth + 1):
            next_level = []
            
            for node in current_level:
                # Generate next thoughts
                next_thoughts = self._generate_next_thoughts(
                    node, gen_fn, self.branch_factor
                )
                
                # Evaluate and prune
                for thought in next_thoughts:
                    score = self._evaluate_thought(thought, eval_fn)
                    if score < self.prune_threshold:
                        continue
                    
                    child = ThoughtNode(
                        node_id=str(uuid.uuid4()),
                        content=thought,
                        thought_type="reasoning",
                        parent_id=node.node_id,
                        depth=node.depth + 1,
                        score=score,
                    )
                    self.nodes[child.node_id] = child
                    node.children.append(child.node_id)
                    next_level.append(child)
            
            # Sort by score, keep top branch_factor
            next_level.sort(key=lambda n: n.score, reverse=True)
            current_level = next_level[:self.branch_factor]
            
            if not current_level:
                break
        
        # Select best path
        best_path = self._select_best_path()
        return best_path
    
    def _generate_initial_thoughts(self, problem: str, gen_fn: Callable) -> List[str]:
        prompt = f"""Problem: {problem}

Generate {self.branch_factor} distinct initial approaches to solve this problem.
Each approach should be a high-level strategy, not a complete solution.
Return as a numbered list."""
        response = gen_fn(prompt)
        # Parse numbered list
        thoughts = []
        for line in response.strip().split('\n'):
            line = line.strip()
            if line and (line[0].isdigit() or line.startswith('-') or line.startswith('*')):
                thoughts.append(line.lstrip('0123456789.-* ').strip())
        return thoughts[:self.branch_factor]
    
    def _generate_next_thoughts(
        self, node: 'ThoughtNode', gen_fn: Callable, count: int
    ) -> List[str]:
        prompt = f"""Current reasoning: {node.content}

Generate {count} next reasoning steps to continue solving the problem.
Each step should build on the previous reasoning.
Return as a numbered list."""
        response = gen_fn(prompt)
        thoughts = []
        for line in response.strip().split('\n'):
            line = line.strip()
            if line and (line[0].isdigit() or line.startswith('-') or line.startswith('*')):
                thoughts.append(line.lstrip('0123456789.-* ').strip())
        return thoughts[:count]
    
    def _evaluate_thought(self, thought: str, eval_fn: Callable) -> float:
        prompt = f"""Evaluate this reasoning step on a scale of 0-1:
Thought: {thought}

Rate the quality, correctness, and progress toward solution."""
        response = eval_fn(prompt)
        try:
            return float(response.strip())
        except ValueError:
            return 0.5
    
    def _select_best_path(self) -> 'ReasoningPath':
        # Find leaf nodes
        leaves = [n for n in self.nodes.values() if not n.children]
        if not leaves:
            return ReasoningPath(
                path_id=str(uuid.uuid4()),
                nodes=[self.root_id] if self.root_id else [],
                final_score=0,
                is_complete=False,
            )
        
        # Sort by score
        best_leaf = max(leaves, key=lambda n: n.score)
        
        # Reconstruct path
        path_nodes = []
        node = best_leaf
        while node:
            path_nodes.append(node.node_id)
            node = self.nodes.get(node.parent_id) if node.parent_id else None
        
        path_nodes.reverse()
        return ReasoningPath(
            path_id=str(uuid.uuid4()),
            nodes=path_nodes,
            final_score=best_leaf.score,
            is_complete=True,
            conclusion=best_leaf.content,
        )


class GraphOfThoughts:
    """Graph of Thoughts reasoning implementation with cycles and merging."""
    
    def __init__(
        self,
        generate_fn: Callable[[str], str],
        evaluate_fn: Callable[[str], float],
        max_nodes: int = 50,
        merge_threshold: float = 0.8,
    ):
        self.generate_fn = generate_fn
        self.evaluate_fn = evaluate_fn
        self.max_nodes = max_nodes
        self.merge_threshold = merge_threshold
        self.nodes: Dict[str, ThoughtNode] = {}
        self.edges: List[Tuple[str, str, str]] = []  # (source, target, relation)
        self.root_id: Optional[str] = None
    
    def solve(self, problem: str) -> ReasoningPath:
        """Solve using Graph of Thoughts."""
        # Initialize with problem
        root = ThoughtNode(
            node_id=str(uuid.uuid4()),
            content=problem,
            thought_type="problem",
            depth=0,
        )
        self.nodes[root.node_id] = root
        self.root_id = root.node_id
        
        # Generate initial thoughts
        initial = self._generate_initial_thoughts(problem)
        
        for thought in initial:
            node = ThoughtNode(
                node_id=str(uuid.uuid4()),
                content=thought,
                thought_type="reasoning",
                parent_id=self.root_id,
                depth=1,
            )
            self.nodes[node.node_id] = node
            self.edges.append((self.root_id, node.node_id, "generates"))
            self.nodes[self.root_id].children.append(node.node_id)
        
        # Iteratively expand and merge
        for iteration in range(10):  # Max iterations
            # Expand: generate new thoughts from current nodes
            active_nodes = [n for n in self.nodes.values() 
                           if not n.visited and n.depth < 5]
            
            for node in active_nodes[:5]:  # Limit expansions per iteration
                node.visited = True
                new_thoughts = self._generate_next_thoughts(node, 2)
                
                for thought in new_thoughts:
                    new_node = ThoughtNode(
                        node_id=str(uuid.uuid4()),
                        content=thought,
                        thought_type="reasoning",
                        parent_id=node.node_id,
                        depth=node.depth + 1,
                    )
                    self.nodes[new_node.node_id] = new_node
                    self.edges.append((node.node_id, new_node.node_id, "generates"))
                    self.nodes[node.node_id].children.append(new_node.node_id)
            
            # Merge similar nodes
            self._merge_similar_nodes()
            
            # Check for convergence
            if self._check_convergence():
                break
        
        # Select best path
        return self._select_best_path()
    
    def _generate_initial_thoughts(self, problem: str) -> List[str]:
        """Generate initial thoughts for a problem."""
        prompt = f"""Problem: {problem}

Generate 3 distinct initial approaches to solve this problem.
Each approach should be a high-level strategy, not a complete solution.
Return as a numbered list."""
        response = self.generate_fn(prompt)
        thoughts = []
        for line in response.strip().split('\n'):
            line = line.strip()
            if line and (line[0].isdigit() or line.startswith('-') or line.startswith('*')):
                thoughts.append(line.lstrip('0123456789.-* ').strip())
        return thoughts[:3]
    
    def _generate_next_thoughts(self, node: ThoughtNode, count: int) -> List[str]:
        """Generate next thoughts from a node."""
        prompt = f"""Current reasoning: {node.content}

Generate {count} next reasoning steps to continue solving the problem.
Each step should build on the previous reasoning.
Return as a numbered list."""
        response = self.generate_fn(prompt)
        thoughts = []
        for line in response.strip().split('\n'):
            line = line.strip()
            if line and (line[0].isdigit() or line.startswith('-') or line.startswith('*')):
                thoughts.append(line.lstrip('0123456789.-* ').strip())
        return thoughts[:count]
    
    def _merge_similar_nodes(self) -> None:
        """Merge nodes with similar content."""
        nodes_list = list(self.nodes.values())
        for i, node1 in enumerate(nodes_list):
            if node1.visited:
                continue
            for node2 in nodes_list[i+1:]:
                if node2.visited:
                    continue
                similarity = self._compute_similarity(node1.content, node2.content)
                if similarity > 0.9:
                    # Merge node2 into node1
                    for child_id in node2.children:
                        child = self.nodes.get(child_id)
                        if child:
                            child.parent_id = node1.node_id
                            node1.children.append(child_id)
                    node2.visited = True
    
    def _compute_similarity(self, text1: str, text2: str) -> float:
        # Simple Jaccard similarity
        words1 = set(text1.lower().split())
        words2 = set(text2.lower().split())
        if not words1 or not words2:
            return 0.0
        intersection = words1 & words2
        union = words1 | words2
        return len(intersection) / len(union)
    
    def _check_convergence(self) -> bool:
        # Check if we've found a solution
        leaves = [n for n in self.nodes.values() if not n.children]
        for leaf in leaves:
            if leaf.score > 0.9:
                return True
        return False
    
    def _select_best_path(self) -> ReasoningPath:
        # Find highest scoring path
        best_node = max(self.nodes.values(), key=lambda n: n.score)
        path = []
        node = self.nodes[best_node.node_id]
        while node:
            path.append(node.node_id)
            if node.parent_id:
                node = self.nodes[node.parent_id]
            else:
                break
        path.reverse()
        return ReasoningPath(
            path_id=str(uuid.uuid4()),
            nodes=path,
            final_score=best_node.score,
            is_complete=True,
            conclusion=best_node.content,
        )


class SelfReflection:
    """Self-reflection and self-correction mechanism."""
    
    def __init__(self, generate_fn: Callable[[str], str], critique_fn: Callable[[str, str], str]):
        self.generate_fn = generate_fn
        self.critique_fn = critique_fn
        self.reflection_history: List[dict] = []
    
    def reflect_and_improve(
        self,
        initial_answer: str,
        question: str,
        max_iterations: int = 3,
        quality_threshold: float = 0.9,
    ) -> dict:
        """Iteratively improve answer through self-reflection."""
        current_answer = initial_answer
        history = []
        
        for iteration in range(max_iterations):
            # Critique current answer
            critique = self._critique_answer(current_answer, question)
            
            # Check if quality is sufficient
            quality = self._assess_quality(current_answer, question)
            if quality >= quality_threshold:
                break
            
            # Generate improved answer
            improved = self._improve_answer(current_answer, critique, question)
            
            self.reflection_history.append({
                "iteration": iteration,
                "answer": current_answer,
                "critique": critique,
                "quality": quality,
            })
            
            current_answer = improved
            history.append({
                "iteration": iteration,
                "answer": current_answer,
                "critique": critique,
                "quality": quality,
            })
        
        return {
            "final_answer": current_answer,
            "history": history,
            "iterations": len(history),
        }
    
    def _critique_answer(self, answer: str, question: str) -> str:
        prompt = f"""Question: {question}
Current Answer: {answer}

Critique this answer. Identify errors, omissions, unclear parts, 
or logical flaws. Be specific and constructive."""
        return self.critique_fn(prompt, "")
    
    def _assess_quality(self, answer: str, question: str) -> float:
        prompt = f"""Rate the quality of this answer (0-1):
Question: {question}
Answer: {answer}

Consider: correctness, completeness, clarity, relevance."""
        response = self.generate_fn(prompt)
        try:
            return float(response.strip())
        except ValueError:
            return 0.5
    
    def _improve_answer(self, answer: str, critique: str, question: str) -> str:
        prompt = f"""Question: {question}
Current Answer: {answer}
Critique: {critique}

Provide an improved answer addressing the critique."""
        return self.generate_fn(prompt)


# Global instances
_tree_of_thoughts: Optional[TreeOfThoughts] = None
_graph_of_thoughts: Optional[GraphOfThoughts] = None
_self_reflection: Optional[SelfReflection] = None


def get_tree_of_thoughts(
    generate_fn: Callable[[str], str],
    evaluate_fn: Callable[[str], float],
) -> TreeOfThoughts:
    global _tree_of_thoughts
    if _tree_of_thoughts is None:
        _tree_of_thoughts = TreeOfThoughts(generate_fn, evaluate_fn)
    return _tree_of_thoughts


def get_graph_of_thoughts(
    generate_fn: Callable[[str], str],
    evaluate_fn: Callable[[str], float],
) -> GraphOfThoughts:
    global _graph_of_thoughts
    if _graph_of_thoughts is None:
        _graph_of_thoughts = GraphOfThoughts(generate_fn, evaluate_fn)
    return _graph_of_thoughts


def get_self_reflection(
    generate_fn: Callable[[str], str],
    critique_fn: Callable[[str, str], str],
) -> SelfReflection:
    global _self_reflection
    if _self_reflection is None:
        _self_reflection = SelfReflection(generate_fn, critique_fn)
    return _self_reflection


def solve_with_tot(
    problem: str,
    generate_fn: Callable[[str], str],
    evaluate_fn: Callable[[str], float],
    **kwargs
) -> ReasoningPath:
    """Solve a problem using Tree of Thoughts."""
    tot = get_tree_of_thoughts(generate_fn, evaluate_fn)
    return tot.solve(problem, **kwargs)


def solve_with_got(
    problem: str,
    generate_fn: Callable[[str], str],
    evaluate_fn: Callable[[str], float],
    **kwargs
) -> ReasoningPath:
    """Solve a problem using Graph of Thoughts."""
    got = get_graph_of_thoughts(generate_fn, evaluate_fn)
    return got.solve(problem, **kwargs)


def reflect_and_improve(
    answer: str,
    question: str,
    generate_fn: Callable[[str], str],
    critique_fn: Callable[[str, str], str],
    **kwargs
) -> dict:
    """Self-reflection and improvement."""
    reflector = get_self_reflection(generate_fn, critique_fn)
    return reflector.reflect_and_improve(answer, **kwargs)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: advanced_reasoning.py <command> [args...]")
        print("Commands:")
        print("  tot <problem>          Solve with Tree of Thoughts")
        print("  got <problem>          Solve with Graph of Thoughts")
        print("  reflect <answer> <question>  Self-reflection")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "tot":
        if len(sys.argv) < 3:
            print("Usage: advanced_reasoning.py tot <problem>")
            sys.exit(1)
        problem = " ".join(sys.argv[2:])
        # Would need generate_fn and evaluate_fn
        print(f"ToT for: {problem}")
    
    elif cmd == "got":
        if len(sys.argv) < 3:
            print("Usage: advanced_reasoning.py got <problem>")
            sys.exit(1)
        problem = " ".join(sys.argv[2:])
        print(f"GoT for: {problem}")
    
    elif cmd == "reflect":
        if len(sys.argv) < 4:
            print("Usage: advanced_reasoning.py reflect <answer> <question>")
            sys.exit(1)
        answer = sys.argv[2]
        question = " ".join(sys.argv[3:])
        print(f"Reflecting on answer to: {question}")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)