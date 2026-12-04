from src.app import greet

def test_greet():
    result = greet("World")
    assert result == "Hello, World!"

def test_greet_name():
    result = greet("Alice")
    assert result == "Hello, Alice!"
