"""Keys for systems that call us. A key is shown once; only its hash is stored."""

import hashlib
import ipaddress
import secrets
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import Refused
from app.models import ApiClient, Process, Scope
from app.services.audit import Actor, ActorType, AuditAction, Change, record


class ApiClientError(Refused):
    """The client was not created or changed."""


def _hash(key: str) -> str:
    # A slow password hash is not needed: the key is 32 random bytes, so it cannot be guessed.
    return hashlib.sha256(key.encode()).hexdigest()


def actor_of(client: ApiClient) -> Actor:
    return Actor(ActorType.API_CLIENT, client.name, client.id)


def create_client(
    db: Session,
    actor: Actor,
    name: str,
    scope: Scope,
    process_names: Sequence[str] = (),
    ips: Sequence[str] = (),
) -> str:
    """Returns the key. It cannot be shown again."""
    if not name or len(name) > 100 or not name.isprintable():
        raise ApiClientError("A name of at most 100 characters is required.")
    processes = {p.name: p.id for p in db.scalars(select(Process))}
    for process_name in process_names:
        if process_name not in processes:
            raise ApiClientError(f'There is no process named "{process_name}".')
    try:
        networks = [str(ipaddress.ip_network(ip)) for ip in ips]
    except ValueError:
        raise ApiClientError("An IP address is not valid.") from None

    key = f"cpv_{secrets.token_urlsafe(32)}"
    client = ApiClient(
        name=name,
        scope=scope,
        key_hash=_hash(key),
        key_prefix=key[:12],
        allowed_process_ids=[processes[process_name] for process_name in process_names],
        allowed_ips=networks,
        created_at=clock.now(),
    )
    db.add(client)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiClientError("An active key with this name already exists.") from None
    details = {
        "Name": name,
        "Scope": scope,
        "Processes": ", ".join(process_names) or "All",
        "IP addresses": ", ".join(networks) or "Any",
    }
    changes = [
        Change(field, None, str(value), contains_customer_data=False)
        for field, value in details.items()
    ]
    record(
        db,
        actor,
        AuditAction.API_CLIENT_CREATED,
        entity_type="api_client",
        entity_id=client.id,
        changes=changes,
    )
    db.commit()
    return key


def disable_client(db: Session, actor: Actor, name: str) -> None:
    client = db.scalar(select(ApiClient).where(ApiClient.name == name, ApiClient.is_active))
    if client is None:
        raise ApiClientError("There is no active key with this name.")
    client.is_active = False
    record(
        db,
        actor,
        AuditAction.API_CLIENT_DISABLED,
        entity_type="api_client",
        entity_id=client.id,
        changes=[Change("Name", name, None, contains_customer_data=False)],
    )
    db.commit()


def find_client(db: Session, key: str | None, scope: Scope) -> ApiClient | None:
    if not key:
        return None
    client = db.scalar(
        select(ApiClient).where(
            ApiClient.key_hash == _hash(key), ApiClient.scope == scope, ApiClient.is_active
        )
    )
    # Once a minute is precise enough, and parallel requests do not wait for each other.
    now = clock.now()
    if client and (not client.last_used_at or now - client.last_used_at > timedelta(minutes=1)):
        client.last_used_at = now
        db.commit()
    return client


def ip_allowed(client: ApiClient, ip: str | None) -> bool:
    if not client.allowed_ips:
        return True
    return ip is not None and any(
        ipaddress.ip_address(ip) in ipaddress.ip_network(network) for network in client.allowed_ips
    )
