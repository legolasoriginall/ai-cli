"""Integration tests for advanced_reasoning module."""

def test_advanced_reasoning_smoke():
    """Smoke test for advanced_reasoning module."""
    import advanced_reasoning
    assert hasattr(advanced_reasoning, 'TreeOfThoughts')


def test_tree_of_thoughts_smoke():
    """Smoke test for TreeOfThoughts."""
    from advanced_reasoning import TreeOfThoughts
    tot = TreeOfThoughts(
        generate_fn=lambda p: "step 1\nstep 2",
        evaluate_fn=lambda t: 0.8,
        branch_factor=2,
        max_depth=2,
    )
    result = tot.solve("test problem")
    assert result is not None


def test_graph_of_thoughts_smoke():
    """Smoke test for GraphOfThoughts."""
    from advanced_reasoning import GraphOfThoughts
    got = GraphOfThoughts(
        generate_fn=lambda p: "step",
        evaluate_fn=lambda t: 0.8,
    )
    result = got.solve("test problem")
    assert result is not None


def test_self_reflection_smoke():
    """Smoke test for SelfReflection."""
    from advanced_reasoning import SelfReflection
    reflector = SelfReflection(
        generate_fn=lambda p: "answer",
        critique_fn=lambda c, q: "critique",
    )
    result = reflector.reflect_and_improve("answer", "question")
    assert "final_answer" in result