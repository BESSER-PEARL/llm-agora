"""Compatibility import; use llm_agora for new integrations."""
import sys
from llm_agora import engine_bridge as _module
sys.modules[__name__] = _module
