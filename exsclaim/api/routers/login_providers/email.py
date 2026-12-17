from .provider import ProviderEnum, check_provider_enabled

lazy from exsclaim.config import ui_settings
lazy from exsclaim.db import get_db_session, cryptographic_hash
lazy from exsclaim.utilities.email import _EMAIL_AVAILABLE, email_context

lazy from exsclaim.api.models import User, ExsclaimJSONResponse as JSONResponse, EmailVerification
lazy from exsclaim.api.routers.users import create_access_token_for_cookie, create_refresh_token_for_cookie
lazy from exsclaim.api.dependencies.users import LoginInfo

lazy from datetime import datetime as dt, timedelta as td, timezone as tz
lazy from email.message import EmailMessage
lazy from fastapi import APIRouter, BackgroundTasks, HTTPException, status
lazy from pathlib import Path
lazy from starlette.requests import Request
lazy from starlette.responses import Response, RedirectResponse
lazy from string import Template
lazy from sqlmodel import select
lazy from textwrap import dedent
lazy from typing import Optional
lazy from uuid import UUID

lazy import hashlib
lazy import html
import pydantic
lazy import sqlalchemy as sa
lazy import secrets


__all__ = ["router"]


router = APIRouter(prefix="/email")
TAG = "User Management"
SERVER_KEY = secrets.token_bytes(32)


class ResetRequest(pydantic.BaseModel):
	email: pydantic.EmailStr


def get_asset_file(file: str) -> Optional[Path]:
	current_path = Path(__file__).resolve()
	for parent in current_path.parents:
		if parent.name == "exsclaim":
			return parent / "dashboard" / "assets" / "email" / file
	return None


# region Email Verification
async def verify_email(code: str):
	hashed_code = hashlib.sha256(code.encode()).hexdigest()
	exception = HTTPException(status.HTTP_404_NOT_FOUND, detail="Verification code not found.")

	async with get_db_session() as session:
		results = await session.execute(sa.select(EmailVerification).where(EmailVerification.code_hash == hashed_code))
		record: Optional[EmailVerification] = results.scalar_one_or_none()

		if record is None:
			raise exception

		await session.execute(sa.delete(EmailVerification).where(EmailVerification.code_hash == hashed_code))

		if dt.now(tz.utc) > record.expires_at:
			await session.commit()
			raise exception

		await session.execute(sa.update(User).where(User.id == record.user_id).values(email_verified=True))
		await session.commit()


async def create_verification_code(user_id: UUID, valid_minutes: int):
	code = secrets.token_urlsafe(32)
	hashed_code = hashlib.sha256(code.encode()).hexdigest()

	expires_at = dt.now(tz.utc) + td(minutes=valid_minutes)

	async with get_db_session() as session:
		statement = sa.text(
			"INSERT INTO users.email_verification(user_id, code_hash, expires_at) VALUES (:user_id, :code_hash, :expires_at) " +
			"ON CONFLICT (user_id) DO UPDATE SET code_hash = :code_hash, expires_at = :expires_at")
		await session.execute(statement, dict(user_id=user_id, code_hash=hashed_code, expires_at=expires_at))
		await session.commit()

	return code  # Send code through the email, don't store the raw version


async def send_verification_email(email: pydantic.EmailStr, user_id: UUID):
	valid_minutes = 10
	verification_code = await create_verification_code(user_id, valid_minutes)

	link = f"{ui_settings.PUBLIC_API_URL.domain_with_scheme}/user/email/validate?code={verification_code}"

	text = Template(dedent("""
		Verify your email address.

		Thanks for signing up. Open the link below to confirm your email address.
		This link expires in $expires minutes.

		$link

		If you didn't create an account, ignore this email.
	"""))

	msg = EmailMessage()
	msg["Subject"] = "Verify your EXSCLAIM account"
	msg["To"] = email

	msg.set_content(text.substitute(link=link, expires=valid_minutes))
	html_template_file = get_asset_file("verification_template.html")
	if html_template_file is not None and html_template_file.exists():
		with open(html_template_file, "r") as f:
			html_template = Template(f.read())
			html_version = html_template.substitute(
				link=link,
				expires=valid_minutes,
				logo_light=f"{ui_settings.DASHBOARD_URL.domain_with_scheme}/assets/ExsclaimLogo.png",
				logo_dark=f"{ui_settings.DASHBOARD_URL.domain_with_scheme}/assets/ExsclaimLogo-Inverted.png"
			)
			msg.add_alternative(html_version, subtype="html")

	with email_context() as (server, account):
		msg["From"] = f"EXSCLAIM <{account}>"
		server.send_message(msg)
# endregion


# region Password Reset
async def create_reset_code(user_id: UUID, valid_minutes: int):
	code = secrets.token_urlsafe(40)
	hashed_code = hashlib.sha256(code.encode()).hexdigest()

	expires_at = dt.now(tz.utc) + td(minutes=valid_minutes)

	async with get_db_session() as session:
		statement = sa.text(
			"INSERT INTO users.password_reset(user_id, code_hash, expires_at) VALUES (:user_id, :code_hash, :expires_at) " +
			"ON CONFLICT (user_id) DO UPDATE SET code_hash = :code_hash, expires_at = :expires_at")
		await session.execute(statement, dict(user_id=user_id, code_hash=hashed_code, expires_at=expires_at))
		await session.commit()

	return code  # Send code through the email, don't store the raw version


async def send_password_reset_email(request: Request, email: pydantic.EmailStr, user_id: UUID, now: dt):
	valid_minutes = 45
	verification_code = await create_reset_code(user_id, valid_minutes)

	link = f"{ui_settings.PUBLIC_API_URL.domain_with_scheme}/user/email/reset_password?code={verification_code}"
	details_text = html.escape(f"Request details: {now}, {request.headers['User-Agent']}")

	text = Template(dedent("""
		Reset your password

		We received a request to reset the password for your account.
		Open the link below to choose a new one. It expires in $expires
		and can only be used once.

		$link
		$details_text
		If you didn't request this, you can safely ignore this email. Your password
		won't change unless you use the link above.
	"""))

	msg = EmailMessage()
	msg["Subject"] = "Reset your EXSCLAIM password"
	msg["To"] = email

	msg.set_content(text.substitute(link=link, expires=valid_minutes, details_text=details_text))
	html_template_file = get_asset_file("password_reset.html")
	if html_template_file is not None and html_template_file.exists():
		details_html = html.escape(f"Request details: <time datetime=\"{now.isoformat()}\">{now}<time>, {request.headers['User-Agent']}")
		with open(html_template_file, "r") as f:
			html_template = Template(f.read())
			html_version = html_template.substitute(
				link=link,
				expires=valid_minutes,
				logo_light=f"{ui_settings.DASHBOARD_URL.domain_with_scheme}/assets/ExsclaimLogo.png",
				logo_dark=f"{ui_settings.DASHBOARD_URL.domain_with_scheme}/assets/ExsclaimLogo-Inverted.png",
				details_text=details_html
			)
			msg.add_alternative(html_version, subtype="html")

	with email_context() as (server, account):
		msg["From"] = f"EXSCLAIM <{account}>"
		server.send_message(msg)
# endregion


@router.post("/create_user", tags=[TAG])
@check_provider_enabled(provider=ProviderEnum.EMAIL)
async def old_signup_path(request: Request):
	return RedirectResponse(request.scope["root_path"] + "/user" + router.prefix + "/signup", status.HTTP_308_PERMANENT_REDIRECT)


@router.post("/signup", tags=[TAG])
@check_provider_enabled(provider=ProviderEnum.EMAIL)
async def create_user(request: Request, info: LoginInfo, background_tasks: BackgroundTasks):
	from ..users import is_valid_username
	email = info.email.strip().lower()
	username = info.username.strip()
	password = info.password.strip()

	async with get_db_session() as session:
		results = await session.execute(select(User).where(User.email == email))
		existing_user: Optional[User] = results.scalar_one_or_none()

	if existing_user:
		raise HTTPException(status.HTTP_409_CONFLICT, "Account with email already exists.")

	if not is_valid_username(username):
		return JSONResponse(
			{"detail": "Username not valid.", "requested_username": username},
			status_code=status.HTTP_400_BAD_REQUEST
		)

	salt = User.generate_salt()
	password_hash = cryptographic_hash(password, salt=salt)

	username = html.escape(username)
	user = User(name=username, email=email, salt=salt, password_hash=password_hash, email_verified=False)

	async with get_db_session(expire_on_commit=False) as session:
		session.add(user)
		await session.commit()

	if _EMAIL_AVAILABLE:
		background_tasks.add_task(send_verification_email, email, user.id)

	response = JSONResponse({"detail": f"Account created for {email}."}, status_code=status.HTTP_201_CREATED)
	response = await create_access_token_for_cookie(user, response)
	response = await create_refresh_token_for_cookie(user, response, request.scope["root_path"])
	return response


@router.get("/validate")
@check_provider_enabled(provider=ProviderEnum.EMAIL)
async def validate_email(code: str):
	await verify_email(code)
	return JSONResponse({"detail": "Email verified."}, status_code=status.HTTP_200_OK)


async def get_user_from_login(info: LoginInfo) -> User:
	email = info.email.strip().lower()
	password = info.password.strip()

	async with get_db_session() as session:
		results = await session.execute(select(User).where(User.email == email))
		user: Optional[User] = results.scalar_one_or_none()

	if user is None or not user.verify_password(password):
		raise HTTPException(
			status_code=status.HTTP_401_UNAUTHORIZED,
			detail="Invalid email/password.",
			headers={"WWW-Authenticate": "Bearer"},
		)

	return user


@router.post("/login", tags=[TAG])
@check_provider_enabled(provider=ProviderEnum.EMAIL)
async def login_user(request: Request, info: LoginInfo) -> Response:
	actual_user = await get_user_from_login(info)
	response = JSONResponse(
		{"status": "Logged in successfully!", "user": actual_user.name},
		status_code=status.HTTP_200_OK
	)

	referer = request.headers.get("Referer")
	if referer is not None:
		response.headers["Location"] = referer

	response = await create_access_token_for_cookie(actual_user, response)
	response = await create_refresh_token_for_cookie(actual_user, response, request.scope["root_path"])
	return response


@router.post("/send_reset", tags=[TAG])
@check_provider_enabled(provider=ProviderEnum.EMAIL)
async def send_reset_request_email(request: Request, body: ResetRequest, background_tasks: BackgroundTasks) -> Response:
	now = dt.now(tz.utc)
	email = body.email
	async with get_db_session() as session:
		results = await session.execute(
			sa.text("SELECT id FROM users.users WHERE email = :email"),
			dict(email=email)
		)
		user_id = results.scalar_one_or_none()
		if user_id is not None:
			background_tasks.add_task(send_password_reset_email, request, email, user_id, now)

	return JSONResponse(
		{"detail": "If an account with this email exists, it will receive the password reset email."},
		status_code=status.HTTP_200_OK
	)


@router.get("/reset_password", tags=[TAG], include_in_schema=False)
@check_provider_enabled(provider=ProviderEnum.EMAIL)
async def reset_password(request: Request, code: str) -> Response:
	# async with get_db_session() as db:
	# 	if token is None:
	# 		# Email the user a URL to get to the reset page.
	# 		return await send_reset_request_email(request, db, email)
	#
	# 	results = await db.execute(select(PasswordReset).where(PasswordReset.token == token))
	# 	reset_obj: PasswordReset = results.scalar_one_or_none()
	#
	# if (reset_obj is None) or (reset_obj.email != email) or (dt.now(tz.utc) - reset_obj.created > td(hours=1)):
	# 	return Response("The email/token pair was invalid.", status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, media_type="text/plain")
	#
	# response = HTMLResponse(
	# 	"",
	# 	status_code=status.HTTP_202_ACCEPTED,
	# 	headers={"Referrer-Policy": "no-referrer"},
	# )
	#
	# # other_response = await logout_all_instances(...)
	# # other_response
	#
	# # await send_email() # TODO: Send an email to the email on file that the password was reset
	#
	# return response
	raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, detail="The password reset logic is not fully set up.")
