"""Lógica de autenticación (local y LDAP), sesiones y gestión de usuarios locales."""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from cuadro_mando.api.errors import ConflictError
from cuadro_mando.auth.errors import (
    AccountLockedError,
    InvalidCredentialsError,
    PasswordPolicyError,
)
from cuadro_mando.auth.passwords import (
    dummy_hash,
    hash_password,
    needs_rehash,
    password_problems,
    verify_password,
)
from cuadro_mando.config import AuthSettings
from cuadro_mando.db.models import AuthSource, Role, RoleLdapGroup, User, UserSession
from cuadro_mando.db.types import utcnow

if TYPE_CHECKING:
    from cuadro_mando.auth.ldap import LdapAuthenticator, LdapUser

log = structlog.get_logger(__name__)

SESSION_TOUCH_INTERVAL = dt.timedelta(seconds=60)


def normalize_username(username: str) -> str:
    return username.strip().lower()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.scalars(select(User).where(User.username == normalize_username(username))).first()


def is_locked(user: User, now: dt.datetime) -> bool:
    return user.locked_until is not None and user.locked_until > now


# --- Login -----------------------------------------------------------------------------------


def _register_failure(settings: AuthSettings, user: User, now: dt.datetime) -> None:
    user.failed_logins += 1
    if user.failed_logins >= settings.max_failed_logins:
        user.locked_until = now + dt.timedelta(minutes=settings.lockout_minutes)
        user.failed_logins = 0
        log.warning("cuenta_bloqueada", username=user.username)
        raise AccountLockedError
    raise InvalidCredentialsError


def authenticate(
    db: Session,
    settings: AuthSettings,
    username: str,
    password: str,
    now: dt.datetime | None = None,
    *,
    ldap: LdapAuthenticator | None = None,
) -> User:
    """Comprueba las credenciales: usuarios locales con su contraseña y el resto contra LDAP.

    Un usuario que existe como local se valida siempre en local, aunque también exista en el
    directorio. Actualiza el contador de intentos fallidos y el bloqueo, así que el llamante debe
    hacer commit también cuando se lanza una excepción.
    """
    now = now or utcnow()
    user = get_user_by_username(db, username)
    if user is not None and user.auth_source == AuthSource.LOCAL:
        return _authenticate_local(settings, user, password, now)
    if user is not None and user.auth_source == AuthSource.SERVICE:
        verify_password(dummy_hash(), password)  # sin sesiones: solo tokens de API
        raise InvalidCredentialsError
    if ldap is not None:
        return _authenticate_ldap(db, settings, ldap, user, username, password, now)
    verify_password(dummy_hash(), password)  # mismo tiempo de respuesta
    raise InvalidCredentialsError


def _authenticate_local(
    settings: AuthSettings, user: User, password: str, now: dt.datetime
) -> User:
    if not user.password_hash:
        verify_password(dummy_hash(), password)
        raise InvalidCredentialsError
    if is_locked(user, now):
        raise AccountLockedError
    if not verify_password(user.password_hash, password):
        _register_failure(settings, user, now)
    if not user.is_active:
        raise InvalidCredentialsError

    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


def _authenticate_ldap(  # noqa: PLR0917
    db: Session,
    settings: AuthSettings,
    ldap: LdapAuthenticator,
    user: User | None,
    username: str,
    password: str,
    now: dt.datetime,
) -> User:
    if user is not None and is_locked(user, now):
        raise AccountLockedError
    ldap_user = ldap.authenticate(username, password)  # LdapUnavailableError si no hay servidor
    if ldap_user is None:
        if user is not None:
            _register_failure(settings, user, now)
        raise InvalidCredentialsError
    required = ldap.settings.required_group
    if required and not ldap_user.in_group(required):
        log.warning("ldap_fuera_del_grupo_requerido", username=ldap_user.username)
        raise InvalidCredentialsError
    if user is None:
        if not ldap.settings.auto_create_users:
            log.warning("ldap_usuario_no_dado_de_alta", username=ldap_user.username)
            raise InvalidCredentialsError
        user = User(
            username=ldap_user.username,
            display_name=ldap_user.display_name,
            auth_source=AuthSource.LDAP,
            is_active=True,
            is_superuser=False,
            must_change_password=False,
            failed_logins=0,
        )
        db.add(user)
        log.info("usuario_ldap_creado", username=user.username)
    if not user.is_active:
        raise InvalidCredentialsError
    sync_ldap_user(db, user, ldap_user, now)
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    db.flush()
    return user


def sync_ldap_user(db: Session, user: User, ldap_user: LdapUser, now: dt.datetime) -> None:
    """Copia los datos del directorio y sincroniza los roles mapeados a grupos LDAP.

    Los roles con algún grupo LDAP se conceden o quitan según la pertenencia a esos grupos; los
    roles sin grupos no se tocan (se asignan a mano).
    """
    user.display_name = ldap_user.display_name
    user.email = ldap_user.email
    user.external_dn = ldap_user.dn
    user.attributes = ldap_user.attributes
    user.synced_at = now
    mapped = db.scalars(
        select(Role).where(Role.id.in_(select(RoleLdapGroup.role_id).distinct()))
    ).all()
    granted = {r.id for r in mapped if any(ldap_user.in_group(g) for g in r.ldap_groups)}
    managed = {r.id for r in mapped}
    before = {r.id for r in user.roles}
    user.roles = [r for r in user.roles if r.id not in managed] + [
        r for r in mapped if r.id in granted
    ]
    after = {r.id for r in user.roles}
    if before != after:
        log.info(
            "roles_ldap_sincronizados",
            username=user.username,
            roles=sorted(r.name for r in user.roles),
        )


# --- Sesiones --------------------------------------------------------------------------------


@dataclass(frozen=True)
class NewSession:
    token: str
    """Valor de la cookie de sesión (no se guarda en la BBDD)."""
    session: UserSession


def _expiry(settings: AuthSettings, created_at: dt.datetime, now: dt.datetime) -> dt.datetime:
    return min(
        now + dt.timedelta(minutes=settings.session_idle_minutes),
        created_at + dt.timedelta(hours=settings.session_max_hours),
    )


def create_session(
    db: Session,
    settings: AuthSettings,
    user: User,
    *,
    client_ip: str | None = None,
    user_agent: str | None = None,
    now: dt.datetime | None = None,
) -> NewSession:
    now = now or utcnow()
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    token = secrets.token_urlsafe(32)
    session = UserSession(
        token_hash=hash_token(token),
        user_id=user.id,
        csrf_token=secrets.token_urlsafe(32),
        created_at=now,
        last_seen_at=now,
        expires_at=_expiry(settings, now, now),
        client_ip=client_ip,
        user_agent=(user_agent or "")[:500] or None,
    )
    db.add(session)
    return NewSession(token, session)


def resolve_session(
    db: Session, settings: AuthSettings, token: str, now: dt.datetime | None = None
) -> UserSession | None:
    """Sesión válida para ``token`` (renovando su caducidad por inactividad) o ``None``."""
    now = now or utcnow()
    session = db.get(UserSession, hash_token(token))
    if session is None or session.expires_at <= now or not session.user.is_active:
        return None
    if now - session.last_seen_at >= SESSION_TOUCH_INTERVAL:
        session.last_seen_at = now
        session.expires_at = _expiry(settings, session.created_at, now)
    return session


def delete_session(db: Session, token: str) -> None:
    db.execute(delete(UserSession).where(UserSession.token_hash == hash_token(token)))


def delete_user_sessions(db: Session, user_id: int, *, keep_token_hash: str | None = None) -> None:
    stmt = delete(UserSession).where(UserSession.user_id == user_id)
    if keep_token_hash:
        stmt = stmt.where(UserSession.token_hash != keep_token_hash)
    db.execute(stmt)


# --- Contraseñas -----------------------------------------------------------------------------


def _check_policy(settings: AuthSettings, password: str, username: str) -> None:
    if problems := password_problems(password, settings, username):
        raise PasswordPolicyError(problems)


def change_password(
    db: Session,
    settings: AuthSettings,
    user: User,
    current_password: str,
    new_password: str,
    *,
    keep_token_hash: str | None = None,
    now: dt.datetime | None = None,
) -> None:
    """Cambio por el propio usuario: cierra el resto de sus sesiones."""
    if not user.password_hash or not verify_password(user.password_hash, current_password):
        raise InvalidCredentialsError
    if current_password == new_password:
        raise PasswordPolicyError(["La nueva contraseña debe ser distinta de la actual."])
    _check_policy(settings, new_password, user.username)
    user.password_hash = hash_password(new_password)
    user.password_changed_at = now or utcnow()
    user.must_change_password = False
    delete_user_sessions(db, user.id, keep_token_hash=keep_token_hash)


def reset_password(
    db: Session,
    settings: AuthSettings,
    user: User,
    new_password: str,
    *,
    must_change: bool = True,
    now: dt.datetime | None = None,
) -> None:
    """Establecimiento por un administrador: desbloquea y cierra todas las sesiones del usuario."""
    _check_policy(settings, new_password, user.username)
    user.password_hash = hash_password(new_password)
    user.password_changed_at = now or utcnow()
    user.must_change_password = must_change
    unlock(user)
    delete_user_sessions(db, user.id)


def unlock(user: User) -> None:
    user.failed_logins = 0
    user.locked_until = None


# --- Usuarios --------------------------------------------------------------------------------


def create_local_user(
    db: Session,
    settings: AuthSettings,
    *,
    username: str,
    display_name: str,
    password: str,
    email: str | None = None,
    is_superuser: bool = False,
    must_change_password: bool = True,
) -> User:
    username = normalize_username(username)
    if get_user_by_username(db, username) is not None:
        raise ConflictError("Ya existe un usuario con ese nombre", code="username_taken")
    _check_policy(settings, password, username)
    user = User(
        username=username,
        display_name=display_name.strip() or username,
        email=email,
        auth_source=AuthSource.LOCAL,
        password_hash=hash_password(password),
        is_active=True,
        is_superuser=is_superuser,
        must_change_password=must_change_password,
        failed_logins=0,
        password_changed_at=utcnow(),
    )
    db.add(user)
    db.flush()
    return user


def ensure_initial_admin(factory: sessionmaker[Session], settings: AuthSettings) -> bool:
    """Crea el superusuario inicial si está configurado y no hay usuarios. Devuelve si lo creó."""
    if settings.initial_admin_password is None:
        return False
    with factory() as db:
        if db.scalar(select(func.count()).select_from(User)):
            return False
        try:
            create_local_user(
                db,
                settings,
                username=settings.initial_admin_username,
                display_name="Administrador",
                password=settings.initial_admin_password.get_secret_value(),
                is_superuser=True,
                must_change_password=True,
            )
            db.commit()
        except PasswordPolicyError as exc:
            log.exception(
                "administrador_inicial_password_no_valida",
                variable="CM_AUTH__INITIAL_ADMIN_PASSWORD",
                problemas=exc.detail,
            )
            raise
        except IntegrityError:  # otra réplica lo creó a la vez
            db.rollback()
            return False
    log.info("administrador_inicial_creado", username=settings.initial_admin_username)
    return True
