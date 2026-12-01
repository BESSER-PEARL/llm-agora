import pytest
from services.orchestrator import server
from services.orchestrator.security import Settings


@pytest.fixture(autouse=True)
def fresh_security_state():
    state = server.app.state.security
    state.settings = Settings()
    state.sessions.clear()
    state.rates.clear()
    state.active.clear()
    state.continuations.clear()
    yield
    state.sessions.clear()
    state.rates.clear()
    state.active.clear()
    state.continuations.clear()
    state.settings = Settings()
