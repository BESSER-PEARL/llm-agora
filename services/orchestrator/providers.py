"""Compatibility import; use confident_answers for new integrations."""
import sys
from confident_answers import providers as _module
sys.modules[__name__] = _module
