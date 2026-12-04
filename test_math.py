import pytest
from utils import add, multiply, subtract, divide

def test_add():
    assert add(5, 3) == 8
    assert add(0, 0) == 0
    assert add(-1, 1) == 0

def test_multiply():
    assert multiply(2, 3) == 6
    assert multiply(0, 5) == 0
    assert multiply(-2, 3) == -6

def test_subtract():
    assert subtract(5, 3) == 2
    assert subtract(3, 5) == -2
    assert subtract(0, 0) == 0

def test_divide():
    assert divide(10, 3) == 10/3
    assert divide(6, 2) == 3
    with pytest.raises(ValueError):
        divide(10, 0)

def test_divide_by_zero():
    with pytest.raises(ValueError):
        divide(10, 0)
