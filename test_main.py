from main import greet

def test_greet():
    assert greet() == "Hello, World!"

def test_greet_name():
    assert greet("Alice") == "Hello, Alice!"
