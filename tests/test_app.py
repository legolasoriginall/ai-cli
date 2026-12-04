from src.app import hello

def test_hello():
    assert hello("World") == "Hello, World!"

def test_hello_custom():
    assert hello("Alice") == "Hello, Alice!"
