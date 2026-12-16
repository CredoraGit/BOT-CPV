"""Users screen. Every endpoint here is for Admins only."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field, StringConstraints

from app.api.app.deps import AdminUser, ClientIp, Db, admin_user
from app.core import clock
from app.core.passwords import MAX_LENGTH, MIN_LENGTH, new_temporary_password
from app.models import Role, User
from app.services import users
from app.services.auth import actor_of

router = APIRouter(prefix="/users", dependencies=[Depends(admin_user)])


class AccessIn(BaseModel):
    process_id: int
    can_view_masked: bool = False


class AccessOut(AccessIn):
    process_name: str


class UserIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    email: Annotated[EmailStr, Field(max_length=254)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    role: Role
    access: Annotated[list[AccessIn], Field(max_length=500)] = []

    def data(self) -> users.UserData:
        return users.UserData(
            self.name,
            self.email,
            self.description,
            self.role,
            [users.Access(a.process_id, a.can_view_masked) for a in self.access],
        )


class NewUserIn(UserIn):
    temporary_password: Annotated[str, Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)]


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    description: str
    role: Role
    is_active: bool
    mfa_enabled: bool
    locked_until: datetime | None
    access: list[AccessOut]


class ProcessOut(BaseModel):
    id: int
    name: str


class UsersPage(BaseModel):
    users: list[UserOut]
    processes: list[ProcessOut]


class TemporaryPassword(BaseModel):
    """Shown once, right after it was created."""

    temporary_password: str


def _user_out(user: User) -> UserOut:
    locked = user.locked_until is not None and user.locked_until > clock.now()
    access = [
        AccessOut(
            process_id=a.process_id, process_name=a.process.name, can_view_masked=a.can_view_masked
        )
        for a in sorted(user.access, key=lambda a: a.process.name)
    ]
    return UserOut(
        id=user.id,
        name=user.full_name,
        email=user.email,
        description=user.description,
        role=Role(user.role),
        is_active=user.is_active,
        mfa_enabled=user.mfa_enabled,
        locked_until=user.locked_until if locked else None,
        access=access,
    )


@router.get("")
def list_users(db: Db) -> UsersPage:
    return UsersPage(
        users=[_user_out(user) for user in users.list_users(db)],
        processes=[ProcessOut(id=p.id, name=p.name) for p in users.list_processes(db)],
    )


@router.post("/temporary-password")
def suggest_temporary_password() -> TemporaryPassword:
    """A new random password for the "Create user" form."""
    return TemporaryPassword(temporary_password=new_temporary_password())


@router.post("", status_code=204)
def create_user(body: NewUserIn, db: Db, admin: AdminUser, ip: ClientIp) -> None:
    users.create_user(db, actor_of(admin), body.data(), body.temporary_password, ip)


@router.put("/{user_id}", status_code=204)
def update_user(user_id: int, body: UserIn, db: Db, admin: AdminUser, ip: ClientIp) -> None:
    users.update_user(db, admin, user_id, body.data(), ip)


@router.post("/{user_id}/disable", status_code=204)
def disable_user(user_id: int, db: Db, admin: AdminUser, ip: ClientIp) -> None:
    users.set_active(db, admin, user_id, False, ip)


@router.post("/{user_id}/enable", status_code=204)
def enable_user(user_id: int, db: Db, admin: AdminUser, ip: ClientIp) -> None:
    users.set_active(db, admin, user_id, True, ip)


@router.post("/{user_id}/reset-password")
def reset_password(user_id: int, db: Db, admin: AdminUser, ip: ClientIp) -> TemporaryPassword:
    return TemporaryPassword(temporary_password=users.reset_password(db, admin, user_id, ip))


@router.post("/{user_id}/reset-mfa", status_code=204)
def reset_mfa(user_id: int, db: Db, admin: AdminUser, ip: ClientIp) -> None:
    users.reset_mfa(db, admin, user_id, ip)
