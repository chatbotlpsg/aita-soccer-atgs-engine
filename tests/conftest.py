import pytest

from aita_atgs.config import load_config
from aita_atgs.synthetic import generate


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def synth():
    return generate(seed=5)
