from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, SecretStr

from giftcard.identity.contracts import Principal, Role
from giftcard.identity.service import (
    DuplicateEmail,
    IdentityService,
    InvalidCredentials,
)
from giftcard.shared.domain.errors import InvariantViolation

router = APIRouter(prefix="/auth", tags=["identity"])
bearer = HTTPBearer(auto_error=False)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    password: SecretStr


class PrincipalResponse(BaseModel):
    user_id: UUID
    role: Role


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


def get_identity(request: Request) -> IdentityService:
    return cast(IdentityService, request.app.state.identity)


Identity = Annotated[IdentityService, Depends(get_identity)]
BearerCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def current_principal(credentials: BearerCredentials, service: Identity) -> Principal:
    if credentials is None:
        raise unauthorized()
    try:
        return service.authenticate(credentials.credentials)
    except InvalidCredentials as exc:
        raise unauthorized() from exc


AuthenticatedPrincipal = Annotated[Principal, Depends(current_principal)]


def require_admin(principal: AuthenticatedPrincipal) -> Principal:
    if principal.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="Administrator required")
    return principal


AdminPrincipal = Annotated[Principal, Depends(require_admin)]


def _response(principal: Principal) -> PrincipalResponse:
    return PrincipalResponse(user_id=principal.user_id, role=principal.role)


@router.post("/register", status_code=201)
def register(data: Credentials, service: Identity) -> PrincipalResponse:
    try:
        principal = service.register(data.email, data.password.get_secret_value())
    except DuplicateEmail as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvariantViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _response(principal)


@router.post("/login")
def login(data: Credentials, service: Identity, response: Response) -> TokenResponse:
    try:
        result = service.login(data.email, data.password.get_secret_value())
    except InvalidCredentials as exc:
        raise unauthorized() from exc
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(access_token=result.token, expires_in=result.expires_in)


@router.get("/me")
def me(principal: AuthenticatedPrincipal) -> PrincipalResponse:
    return _response(principal)


@router.post("/logout", status_code=204)
def logout(
    credentials: BearerCredentials, service: Identity, principal: AuthenticatedPrincipal
) -> Response:
    # Authentication is enforced by the principal dependency.
    assert credentials is not None
    service.logout(credentials.credentials)
    return Response(status_code=204)
