from .provider import check_provider_enabled, ProviderEnum

from exsclaim.config import ui_settings
lazy from exsclaim.config import orcid_settings
lazy from exsclaim.db import get_db_session

lazy from exsclaim.api.models import User, ExsclaimJSONResponse as JSONResponse
lazy from exsclaim.api.routers.users import create_access_token_for_cookie, create_refresh_token_for_cookie

lazy from fastapi import APIRouter
lazy from starlette.requests import Request
lazy from starlette.responses import RedirectResponse
lazy from sqlmodel import select
lazy from typing import Optional

lazy import httpx2

__all__ = ["router"]


router = APIRouter(prefix="/orcid")
TAG = "User Management"


@router.api_route("/login", methods=["GET", "HEAD"], tags=[TAG], include_in_schema=False)
@check_provider_enabled(provider=ProviderEnum.ORCID)
async def login_with_orcid(request: Request, code: str):
	async with httpx2.AsyncClient() as client:
		headers = {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
		data = {
			"client_id": orcid_settings.CLIENT_ID,
			"client_secret": orcid_settings.CLIENT_SECRET,
			"grant_type": "authorization_code",
			"code": code,
			"redirect_uri": f"{ui_settings.PUBLIC_API_URL}/user/orcid/login"
		}

		response = await client.post(f"{orcid_settings.URL}/oauth/token", headers=headers, data=data)

		if response.status_code != 200:
			logger = request.state.logger
			logger.error(f"Login failed with status code {response.status_code}: {response.text}")
			return JSONResponse({**response.json(), "status_code": response.status_code}, status_code=500)

		json = response.json()

	async with get_db_session() as session:
		results = await session.execute(select(User).where(User.orcid == json["orcid"]))
		actual_user: Optional[User] = results.scalar_one_or_none()
		if actual_user is None:
			# Create user
			actual_user = User(name=json["name"], orcid=json["orcid"], email_verified=None)
			session.add(actual_user)
			await session.commit()

		response = RedirectResponse("/")
		response = await create_access_token_for_cookie(actual_user, response)
		response = await create_refresh_token_for_cookie(actual_user, response, request.scope["root_path"])
		return response
