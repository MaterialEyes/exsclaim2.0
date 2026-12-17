lazy from datetime import datetime as dt
lazy from os import getenv
from pathlib import Path

lazy from pydantic_settings import BaseSettings, SettingsConfigDict, NoDecode
from starlette.datastructures import URL as StarletteURL
from typing import Annotated, Literal, Optional, Self

lazy import ipaddress
lazy import pydantic
import re

__all__ = ["ExsclaimSettings", "settings", "UISettings", "ui_settings", "get_variables", "orcid_settings", "ORCIDSettings"]


BOOL_REGEX = re.compile("^0?$")


class URL(StarletteURL):
	@property
	def domain(self) -> str:
		return self.netloc

	@property
	def domain_with_scheme(self) -> str:
		return self.components.geturl()


class EmailSettings(BaseSettings):
	SERVER: str = pydantic.Field(description="The server that is hosting the email account.")
	PORT: int = pydantic.Field(default=465)
	ACCOUNT: pydantic.EmailStr = pydantic.Field(description="The email that is used to send notifications.")
	PASSWORD: Optional[str] = pydantic.Field(default=None, description="The password for the email account.")
	PASSWORD_FILE: Optional[Path] = pydantic.Field(default=None,
										  description="The file containing the password for the email account.")

	@pydantic.model_validator(mode="after")
	def get_password(self) -> Self:
		if self.PASSWORD is None and self.PASSWORD_FILE is None:
			raise ValueError("A password must be given for the email.")

		if self.PASSWORD_FILE is not None:
			with open(self.PASSWORD_FILE, "r") as f:
				self.PASSWORD = f.read()

		self.PASSWORD = self.PASSWORD.strip()
		return self


TMP_PATH = Path("/tmp")
"""Acts as a sentinel for required paths, such that if the path is set to this, ExsclaimSettings will fill in the path with the base directory it has set."""


class ExsclaimSettings(BaseSettings):
	"""Gets access to the environment variables used throughout the project."""
	model_config = SettingsConfigDict(
		env_prefix="EXSCLAIM_",
		env_nested_delimiter="__",
		secrets_dir=("/run/secrets/", "/var/run"),
		secrets_dir_missing="ok"
	)

	PATH: Path = pydantic.Field(
		default=Path.home().resolve() / ".exsclaim",
		description="The base directory where EXSCLAIM should write information to",
		examples=["~/.exsclaim", "/exsclaim"]
	)

	ALLOW_PDF_PATHS: bool = pydantic.Field(
		default=False,
		description="",
		examples=[],
	)

	CHECKPOINTS_PATH: Path = pydantic.Field(
		default=TMP_PATH,
		description="The directory where the checkpoint files for the FigureSeparator should be stored.",
		examples=["~/.exsclaim/checkpoints", "/exsclaim/checkpoints"],
	)

	DEBUG: bool = pydantic.Field(
		default=False,
		description="If the service should run in DEBUG mode, which would allow for hot-reloading of the code and more detailed crash errors. Having the value unset or set as '0' turns off debug mode.",
		examples=["0", "1", ""],
	)

	DISPLAY_TQDM: bool = pydantic.Field(
		default=False,
		description="If tqdm progress bars should be displayed during the pipeline.",
		examples=["0", "1", ""],
	)

	EMAIL: Optional[EmailSettings] = pydantic.Field(default=None)

	ALLOW_EMAILS_WITHOUT_ACCOUNT: bool = pydantic.Field(
		default=True,
		description="If the Email's model validator should raise an error if emails are provided without the pipeline being able to send emails."
	)

	PLAYWRIGHT_HEADLESS: bool = pydantic.Field(
		default=True,
		description="If playwright should run headless (default, no visible screen) or headed (requires X server to show the pages)."
	)

	LOGS_PATH: Path = pydantic.Field(
		default=TMP_PATH,
		description="The directory where the log files should be stored.",
		examples=["~/.exsclaim/logs", "/var/logs/exsclaim", "/exsclaim/logs"],
	)

	OLLAMA_HOST: Optional[str] = pydantic.Field(
		default=None,
		description="The directory where the checkpoint files for the FigureSeparator should be stored.",
		examples=["http://localhost:11434", "http://ollama:11434"],
	)

	RESULTS_PATH: Path = pydantic.Field(
		default=TMP_PATH,
		description="The directory where the results from the pipeline should be stored.",
		examples=["~/.exsclaim/results", "/exsclaim/results"],
	)

	UNCLASSIFIED_SUBFIGURES_PATH: Optional[Path] = pydantic.Field(
		default=None,
		description="The directory where subfigures that could not have been classified should be stored (in case future models should be trained on it).",
		examples=["~/.exsclaim/training/unclassified", "/exsclaim/training/unclassified"],
	)

	UNDETECTED_SUBFIGURES_PATH: Optional[Path] = pydantic.Field(
		default=None,
		description="The directory where images that had no detected subfigures should be stored (in case future models should be trained on it).",
		examples=["~/.exsclaim/training/undetected", "/exsclaim/training/undetected"],
	)

	UNSCRAPED_HTML_PATH: Optional[Path] = pydantic.Field(
		default=None,
		description="The directory where the HTML of articles that incurred an error should be stored (in case of debugging possible bugs in the code).",
		examples=["~/.exsclaim/training/unscraped", "/exsclaim/training/unscraped"],
	)

	@pydantic.field_validator("OLLAMA_HOST")
	@classmethod
	def domain_has_no_trailing_slash(cls, url: Optional[str]) -> Optional[str]:
		if url is None:
			return url
		return url.rstrip("/")

	@pydantic.field_validator("ALLOW_PDF_PATHS", "DEBUG", "DISPLAY_TQDM", "PLAYWRIGHT_HEADLESS", mode="before")
	@classmethod
	def validate_boolean(cls, value) -> bool:
		if isinstance(value, bool):
			return value

		if value is None:
			return False

		if isinstance(value, str):
			return BOOL_REGEX.match(value) is None

		raise ValueError(f"Unknown boolean-coercion type: {type(value).__name__} with value {value}.")

	@pydantic.field_validator("UNDETECTED_SUBFIGURES_PATH", "UNCLASSIFIED_SUBFIGURES_PATH", "UNSCRAPED_HTML_PATH", mode="after")
	@classmethod
	def validate_paths(cls, path: Optional[Path]) -> Optional[Path]:
		if path is None:
			return None

		path = path.resolve()

		if not path.is_dir():
			path.mkdir(parents=True, exist_ok=True)

		return path

	@pydantic.model_validator(mode="after")
	def set_derived_paths(self) -> Self:
		self.PATH.mkdir(parents=True, exist_ok=True)

		if self.LOGS_PATH is None or self.LOGS_PATH == TMP_PATH:
			self.LOGS_PATH = self.PATH / "logs"
			self.LOGS_PATH.mkdir(exist_ok=True)

		if self.RESULTS_PATH is None or self.RESULTS_PATH == TMP_PATH:
			self.RESULTS_PATH = self.PATH / "results"
			self.RESULTS_PATH.mkdir(exist_ok=True)

		if self.CHECKPOINTS_PATH is None or self.CHECKPOINTS_PATH == TMP_PATH:
			self.CHECKPOINTS_PATH = self.PATH / "checkpoints"
			self.CHECKPOINTS_PATH.mkdir(exist_ok=True)

		return self


class ORCIDSettings(BaseSettings):
	model_config = SettingsConfigDict(env_prefix="ORCID_", secrets_dir=("/run/secrets/", "/var/run"))

	URL: Optional[str] = pydantic.Field(
		default=getenv("ORCID_URL", "https://orcid.org").rstrip('/'),
		description="The URL that points to ORCID",
		examples=["https://orcid.org", "https://sandbox.orcid.org"],
	)

	@pydantic.field_validator("URL")
	@classmethod
	def url_has_no_trailing_slash(cls, url: str) -> Optional[str]:
		if url is None:
			return url
		return url.rstrip("/")

	CLIENT_ID: Optional[str] = pydantic.Field(
		default=None,
		description="",
	)

	CLIENT_SECRET: Optional[str] = pydantic.Field(
		default=None,
		description="",
	)


class UISettings(ExsclaimSettings):
	"""Gets access to the environment variables necessary for running the UI (API and Dashboard)."""

	ALLOW_RELOAD: bool = pydantic.Field(
		default=True,
		description="Whether or not to allow reloading the UI even if it's debugging.",
	)

	ALLOW_GUEST_USERS: bool = pydantic.Field(
		default=True,
		description="If users are allowed to access EXSCLAIM without an account or not."
	)

	DASHBOARD_URL: URL = pydantic.Field(
		default=URL("http://localhost:3000"),
		description="The full URL that a user would use to access the UI.",
		examples=["http://localhost:3000", "https://exsclaim.lan", "https://exsclaim.materialeyes.org"],
	)

	DASHBOARD_PORT: int = pydantic.Field(
		default=3000,
		description="The port that a user would use to access the Dashboard.",
		examples=[3000, 80, 8080],
	)

	DOMAIN: URL = pydantic.Field(
		default=URL("localhost"),
		description="The domain that a user would use to access the API and Dashboard through a proxy such as NGINX.",
		examples=["https://exsclaim.lan", "https://exsclaim-dev.materialeyes.org", "http://localhost"],
	)

	FAST_API_URL: URL = pydantic.Field(
		default=URL("http://localhost:8000"),
		description="The URL that a user inside the docker network would use to access the API i.e. from another service within Docker Compose.",
		examples=["http://localhost:8000", "http://python:8000"],
	)

	PUBLIC_API_URL: URL = pydantic.Field(
		default=URL("http://localhost:8000"),
		description="The URL that any user outside of the Docker network would use to access the API, i.e. from the computer hosting the Docker Compose services or an external computer.",
		examples=["https://exsclaim.lan/api", "https://exsclaim-dev.materialeyes.org/api"],
	)

	PROJECT_NAME: str = "EXSCLAIM API"

	LOGIN_PROVIDERS: Annotated[set[Literal["email", "orcid"]], NoDecode] = pydantic.Field(
		default={"email", "orcid"},
		description="The list of login providers that can be used to log in to the API.",
	)

	JWT_PUBLIC_KEY_FILE: Optional[Path] = pydantic.Field(
		default=None,
		description="The file containing the JWT public key to use to authenticate with the API.",
	)

	JWT_PRIVATE_KEY_FILE: Optional[Path] = pydantic.Field(
		default=None,
		description="The file containing the JWT private key to use to authenticate with the API.",
	)

	METRICS_IP: Optional[ipaddress._BaseAddress] = pydantic.Field(
		default=None,
		description="The IP address that is allowed to view Prometheus' metrics.",
	)

	METRICS_NETWORK: Optional[ipaddress._BaseNetwork] = pydantic.Field(
		default=None,
		description="The IP network that is allowed to view Prometheus' metrics.",
	)

	@pydantic.field_validator("DOMAIN", "FAST_API_URL", "PUBLIC_API_URL", "DASHBOARD_URL", mode="before")
	@classmethod
	def domain_has_no_trailing_slash(cls, url: str) -> URL:
		if isinstance(url, URL):
			return url
		return URL(url)

	@pydantic.field_validator("JWT_PUBLIC_KEY_FILE", "JWT_PRIVATE_KEY_FILE")
	@classmethod
	def get_jwt_secrets(cls, file: Optional[Path]) -> Optional[Path]:
		if file is None:
			return file

		file = file.resolve()

		if not file.is_file():
			raise FileNotFoundError(f"File {file} does not exist.")

		return file

	@pydantic.field_validator("ALLOW_RELOAD", "ALLOW_GUEST_USERS", mode="before")
	@classmethod
	def validate_boolean(cls, value) -> bool:
		return super().validate_boolean(value)

	@pydantic.field_validator("LOGIN_PROVIDERS", mode="before")
	@classmethod
	def get_login_providers(cls, value) -> set[str]:
		if value is None or len(value) == 0:
			return set()

		if isinstance(value, set) and all((isinstance(v, str) for v in value)):
			return value

		providers = value.split(",")
		return set(providers)

	@pydantic.field_validator("METRICS_IP", mode="before")
	@classmethod
	def validate_metrics_ip(cls, ip: Optional[str]) -> Optional[ipaddress._BaseAddress]:
		if ip is None:
			return None
		return ipaddress.ip_address(ip)

	@pydantic.field_validator("METRICS_NETWORK", mode="before")
	@classmethod
	def validate_metrics_network(cls, ip: Optional[str]) -> Optional[ipaddress._BaseNetwork]:
		if ip is None:
			return None
		return ipaddress.ip_network(ip)


settings = ExsclaimSettings()
ui_settings = UISettings()
orcid_settings = ORCIDSettings()


def get_variables(port_env: str, default_port: str, log_subfolder: str) -> dict:
	from multiprocessing import cpu_count

	log_dir = settings.LOGS_PATH / log_subfolder
	log_dir.mkdir(parents=True, exist_ok=True)
	date = dt.now().strftime("%Y-%m-%d")

	access_log = log_dir / f"access-{date}.log"
	error_log = log_dir / f"error-{date}.log"

	for log in (access_log, error_log):
		log.touch(exist_ok=True)

	reload = settings.DEBUG and ui_settings.ALLOW_RELOAD
	config = dict(
		bind=f"0.0.0.0:{getenv(port_env, default_port)}",
		workers=min(20, max(cpu_count() // 2, 1)), # Has at least 1 worker, at most 20 workers, or half of the cpus as workers if possible
		reload=reload,
		settings=settings,
		include_date_header=True,
		accesslog=str(access_log),
		errorlog=str(error_log),
	)

	if settings.DEBUG:
		config["workers"] = 2

	return config


def generate_env_file():
	raise NotImplementedError # TODO: Have a function that generates a sample .env file
