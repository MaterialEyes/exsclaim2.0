from exsclaim.config import ui_settings
lazy from exsclaim.db import get_db_session

lazy from ..models import User, get_guest_uuid, ExsclaimJSONResponse as JSONResponse
lazy from ..dependencies.users import LoginInfo, ACCESS_TOKEN_EXPIRE_MINUTES, REFRESH_TOKEN_EXPIRE_DAYS, ActiveUser, \
	CurrentUser, CurrentUserId, ActiveUserId, create_access_token, create_refresh_token, extract_refresh_token, \
	RefreshTokenCookie

lazy from fastapi import APIRouter, Body, Cookie, HTTPException, status
lazy from starlette.requests import Request
lazy from starlette.responses import Response, RedirectResponse
lazy from sqlmodel import select
lazy from uuid import uuid4, UUID

lazy import asyncpg
lazy import html
lazy import sqlalchemy as sa
lazy import sqlalchemy.exc as sql_exc

__all__ = ["router"]


router = APIRouter(prefix="/user")
TAG = "User Management"


def get_cookie_domain() -> str:
	return ui_settings.DOMAIN.domain


def get_api_cookie_domain() -> str:
	return ui_settings.PUBLIC_API_URL.domain


async def add_user_jti(user: User | UUID, jti: UUID):
	if isinstance(user, User):
		user_id = user.id
	else:
		user_id = user

	async with get_db_session() as session:
		await session.execute(sa.text("INSERT INTO users.jtis VALUES(:user_id, :jti)"), dict(user_id=user_id, jti=jti))
		await session.commit()


async def remove_user_jti(user: User | UUID, jti: UUID):
	if isinstance(user, User):
		user_id = user.id
	else:
		user_id = user

	async with get_db_session() as session:
		await session.execute(sa.text("DELETE FROM users.jtis WHERE id = :user_id AND jti = :jti"), dict(user_id=user_id, jti=jti))
		await session.commit()


async def user_has_jti(user: User, jti: UUID) -> bool:
	async with get_db_session() as session:
		results = await session.execute(sa.text("SELECT EXISTS (SELECT 1 FROM users.jtis WHERE id = :user_id AND jti = :jti)"), dict(user_id=user.id, jti=jti))
		return results.scalar()


async def create_tokens_for_authorization_header(user: User) -> dict[str, str]:
	new_jti = uuid4()
	await add_user_jti(user, new_jti)

	access_token = create_access_token(user)
	refresh_token = create_refresh_token(user, new_jti)

	return {"access_token": access_token, "refresh_token": refresh_token, "token_type": "bearer"}


async def create_access_token_for_cookie(user: User, response: Response) -> Response:
	access_token = create_access_token(user)

	response.set_cookie(
		key="access_token",
		value=access_token,
		httponly=False,
		secure=True,
		domain=get_cookie_domain(),
		samesite="strict",
		max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
		path="/"
	)

	response.headers["X-EXSCLAIM-Access-Minutes"] = str(ACCESS_TOKEN_EXPIRE_MINUTES)
	return response


async def create_refresh_token_for_cookie(user: User, response: Response, root_path: str = "") -> Response:
	new_jti = uuid4()
	await add_user_jti(user, new_jti)
	refresh_token = create_refresh_token(user, new_jti)

	response.set_cookie(
		key="refresh_token",
		value=refresh_token,
		httponly=True,
		secure=True,
		domain=get_api_cookie_domain(),
		samesite="strict",
		max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86_400, # 86,400 seconds in a day
		path=f"{root_path}{router.prefix}/protected"
	)

	response.headers["X-EXSCLAIM-Refresh-Days"] = str(REFRESH_TOKEN_EXPIRE_DAYS)
	return response


def is_valid_username(username: str) -> bool:
	# TODO: Check for profanity before allowing the username
	return True


@router.api_route("/cookie/{path}", methods=["GET", "POST"])
async def redirect_old_path_get(request: Request, path: str) -> Response:
	return RedirectResponse(request.scope["root_path"] + f"/protected/{path}", status_code=301)


@router.post("/protected/refresh", tags=[TAG])
async def refresh(refresh_token: str = Cookie()):
	payload = extract_refresh_token(refresh_token)

	user_id = payload.get("sub")
	if user_id is None:
		return HTTPException(
			status_code=status.HTTP_401_UNAUTHORIZED,
			detail="Cannot refresh credentials when no credentials are given.",
			headers={"WWW-Authenticate": "Bearer"},
		)

	user_id = UUID(user_id)
	async with get_db_session() as session:
		user = await session.execute(select(User).where(User.id == user_id))
		user = user.scalar()

	if user is None:
		raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="User not found.")

	if not await user_has_jti(user, payload["jti"]):
		raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"JTI does not match: {payload['jti']}.")

	response = JSONResponse({"status": "New access token provided."}, status_code=status.HTTP_202_ACCEPTED)
	response = await create_access_token_for_cookie(user, response)
	return response


@router.api_route("/protected/logout", methods=["GET", "HEAD"], tags=[TAG])
async def logout_user(request: Request, user_id: ActiveUserId, cookie: RefreshTokenCookie) -> Response:
	payload = extract_refresh_token(cookie)
	await remove_user_jti(user_id, payload["jti"])

	headers = {"Location": referer} if (referer := request.headers.get("Referer")) else dict()
	response = Response("User logged out successfully.", status_code=status.HTTP_200_OK, media_type="text/plain",
						headers=headers)
	response.delete_cookie(key="access_token", domain=get_cookie_domain())
	response.delete_cookie(key="refresh_token", domain=get_api_cookie_domain())
	return response


@router.post("/logout_all", tags=[TAG])
async def logout_all_instances(user_id: ActiveUserId) -> Response:
	async with get_db_session() as session:
		await session.execute(sa.text("DELETE FROM users.jtis WHERE id = :user_id"), dict(user_id=user_id))
		await session.commit()

	response = JSONResponse(dict(detail=
							 f"All logged in versions of this user can no longer create new access tokens, so they will be logged out within the next {ACCESS_TOKEN_EXPIRE_MINUTES} minutes."),
						status_code=status.HTTP_200_OK)
	response.delete_cookie(key="refresh_token", domain=get_api_cookie_domain())
	return response


@router.get("/id", tags=[TAG])
async def get_user_id(user_id: CurrentUserId) -> JSONResponse:
	not_logged_in = {"id": "Not Logged In."}
	if user_id == get_guest_uuid():
		return JSONResponse(not_logged_in, status_code=status.HTTP_202_ACCEPTED)
	return JSONResponse({"id": str(user_id)}, status_code=status.HTTP_200_OK)


@router.get("/name", tags=[TAG])
async def get_username(user: CurrentUser) -> JSONResponse:
	not_logged_in = {"username": "Not Logged In."}
	if user is None or user.id == get_guest_uuid():
		return JSONResponse(not_logged_in, status_code=status.HTTP_202_ACCEPTED)

	return JSONResponse({"username": user.name}, status_code=status.HTTP_200_OK)


@router.patch("/name", tags=[TAG])
async def update_username(request: Request, user: ActiveUser, username: str = Body(...)) -> JSONResponse:
	if not is_valid_username(username):
		return JSONResponse(
			{"detail": "Username not valid.", "requested_username": username},
			status_code=status.HTTP_400_BAD_REQUEST
		)

	old_username = user.name
	username = html.escape(username)

	try:
		async with get_db_session() as session:
			await session.execute(sa.update(User).where(User.id == user.id).values(name=username))
			await session.commit()
	except sql_exc.SQLAlchemyError as e:
		await session.rollback()
		request.state.logger.error(
			f"An error stopped user {user.id} from updating their username to: \"{username}\"",
			exc_info=e
		)
		return JSONResponse({
			"detail": "Could not successfully update username.",
			"old_username": old_username,
			"new_username": username,
		}, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

	return JSONResponse({
		"detail": "Successfully updated username.",
		"old_username": old_username,
		"new_username": username,
	}, status_code=status.HTTP_200_OK)


@router.delete("/protected/remove_user", tags=[TAG])
async def delete_user(request: Request, user: ActiveUser, refresh_token: RefreshTokenCookie) -> JSONResponse:
	extract_refresh_token(refresh_token)
	async with get_db_session() as session:
		try:
			await session.execute(sa.delete(User).where(User.id == user.id))
			await session.commit()
		except sql_exc.SQLAlchemyError as e:
			await session.rollback()
			request.state.logger.exception(f"Could not successfully delete user {user.id}.", exc_info=e)
			return JSONResponse(
				{"detail": "An error occurred while trying to delete user."},
				status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
			)

	return JSONResponse(dict(detail="Successfully deleted user from database.", user=user.name, id=str(user.id)),
						status_code=status.HTTP_200_OK)


# @router.api_route("/get_jwt_public_key", methods=["GET", "HEAD"], tags=[TAG])
# async def get_public_key(request: Request):
# 	return PlainTextResponse(PUBLIC_KEY, status_code=status.HTTP_200_OK)


@router.post("/merge_accounts", tags=[TAG],
			 description="Merges an ORCID account with an account created using email and password")
async def merge_accounts(request: Request, info: LoginInfo, orcid_user: ActiveUser) -> Response:
	if orcid_user.orcid is None:
		return JSONResponse({"detail": "You must be logged in as your ORCID account, not your account with your email and password."}, status_code=status.HTTP_409_CONFLICT)

	email_user = await get_user_from_login(info)
	if email_user.id == orcid_user.id:
		return JSONResponse(dict(detail=f"User with email {email_user.email} and ORCID {orcid_user.orcid} are the same account, so they can't be merged."), status_code=status.HTTP_400_BAD_REQUEST)

	older_created_at = orcid_user.created if orcid_user.created < email_user.created else email_user.created
	email_params = dict(email_user=email_user.id)
	try:
		async with get_db_session() as session:
			# Move the owner ID for all runs from the orcid account where it was originally the email account
			await session.execute(sa.text("UPDATE results.runs SET user_id = :orcid_user WHERE user_id = :email_user"),
								  dict(orcid_user=orcid_user.id, email_user=email_user.id))

			# Delete any JTIs for the email account
			await session.execute(sa.text("DELETE FROM users.jtis WHERE id = :email_user"), email_params)

			# Move all of the information from the email user to the orcid user, keeping the creation timestamp as whichever account was created first
			await session.execute(sa.text("""UPDATE users.users
										  SET
											  salt=:salt,
											  password_hash=:password_hash,
											  created=:created
										  WHERE id = :orcid_user"""),
								  dict(
									  salt=email_user.salt,
									  password_hash=email_user.password_hash,
									  created=older_created_at,
									  orcid_user=orcid_user.id,
								  ))

			# Delete the email account
			await session.execute(sa.text("DELETE FROM users.users WHERE id = :email_user"), email_params)

			# Add the email to the ORCID account (Couldn't do this before because emails have to be unique)
			await session.execute(sa.text("""UPDATE users.users SET email=:email WHERE id = :orcid_user"""),
								  dict(
									  email=email_user.email,
									  orcid_user=orcid_user.id,
								  ))

			await session.commit()
	except (sql_exc.SQLAlchemyError, asyncpg.exceptions.PostgresError) as e:
		await session.rollback()
		request.state.logger.exception(f"Could not merge users ({email_user.email}) [{email_user.id}] with ORCID ({orcid_user.orcid}) [{orcid_user.id}]", exc_info=e)
		return JSONResponse(dict(detail="A database error occurred that stopped the accounts from merging. Please try again later."),
							status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

	return JSONResponse(dict(
		detail=f"Merged account with email {email_user.email} and ORCID {orcid_user.orcid}.",
		orcid_user_id=str(orcid_user.id),
		email_user_id=str(email_user.id),
		new_id=str(orcid_user.id)
	), status_code=status.HTTP_200_OK)


@router.get("/articles", tags=[TAG],
			description="Returns a list of articles authored by the current user (if they have an ORCID id attached).")
async def get_articles(user: CurrentUser) -> JSONResponse:
	if user.id == get_guest_uuid():
		return JSONResponse({"detail": "Not logged in."}, status_code=status.HTTP_401_UNAUTHORIZED)

	if user.orcid is None:
		return JSONResponse(
			{"detail": "You must have an ORCID id attached to this account to see which articles attached to this user have been viewed."},
			status_code=status.HTTP_412_PRECONDITION_FAILED
		)

	async with get_db_session() as session:
		results = await session.execute(
			sa.text("SELECT title, url FROM results.article WHERE id IN (SELECT article_id FROM results.article_authors WHERE author_id = (SELECT id FROM results.authors WHERE orcid = :orcid));"),
			dict(orcid=user.orcid)
		)
		articles = dict(results.scalars().all())
		return JSONResponse(articles, status_code=status.HTTP_200_OK)
