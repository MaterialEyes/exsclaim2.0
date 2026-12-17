from .orcid import router as orcid_router
from .email import router as email_router
from .provider import ProviderEnum

__all__ = ["orcid_router", "email_router", "login_providers", "ProviderEnum"]

login_providers = [
	orcid_router,
	email_router,
]
