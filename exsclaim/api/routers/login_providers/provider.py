import enum
import functools
from fastapi import HTTPException, status

__all__ = ["ProviderEnum", "check_provider_enabled"]


class ProviderEnum(enum.StrEnum):
	ORCID = "ORCID"
	EMAIL = "email/password"

	__allowed_providers: Optional[set["ProviderEnum"]] = None

	def is_allowed(self) -> bool:
		if self.__allowed_providers is None:
			from exsclaim.config import ui_settings
			self.__allowed_providers = {ProviderEnum[provider.upper()] for provider in ui_settings.LOGIN_PROVIDERS}

		return self in self.__allowed_providers


def check_provider_enabled(provider: ProviderEnum):
	def decorator(func):
		@functools.wraps(func)
		def wrapper(*args, **kwargs):
			if not provider.is_allowed():
				raise HTTPException(
					status_code=status.HTTP_403_FORBIDDEN,
					detail=f"EXSCLAIM currently does not allow users to use {provider.value} as a login provider. Please use a different provider."
				)

			return func(*args, **kwargs)
		return wrapper
	return decorator
