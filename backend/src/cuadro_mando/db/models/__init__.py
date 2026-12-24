"""Modelos de la BBDD interna.

Importa aquí cada módulo de modelos para que Alembic los detecte en la autogeneración.
"""

from cuadro_mando.db.base import Base
from cuadro_mando.db.models.app_config import AppConfig
from cuadro_mando.db.models.audit import AuditEvent
from cuadro_mando.db.models.connection import (
    CredentialKind,
    DbConnection,
    DbCredential,
    DbServer,
    ServerEngine,
    TlsMode,
)
from cuadro_mando.db.models.dashboard import Dashboard
from cuadro_mando.db.models.dataset import Dataset, DatasetKind, DatasetSnapshot, SnapshotStatus
from cuadro_mando.db.models.delivery import (
    DeliveryKind,
    DeliveryRun,
    DeliveryStatus,
    DeliveryTarget,
    QueryDelivery,
)
from cuadro_mando.db.models.export import DatasetExport
from cuadro_mando.db.models.favorite import UserFavorite
from cuadro_mando.db.models.home import HomeFeatured
from cuadro_mando.db.models.query import SavedQuery, SavedQueryVersion
from cuadro_mando.db.models.role import (
    ObjectGrant,
    Role,
    RoleLdapGroup,
    RolePermission,
    user_role,
)
from cuadro_mando.db.models.schedule import QuerySchedule
from cuadro_mando.db.models.security import (
    DatasetAggRule,
    DatasetRowRule,
    RowRuleSource,
    dataset_row_exempt,
)
from cuadro_mando.db.models.table import InternalTable, InternalTableRow
from cuadro_mando.db.models.token import ApiToken
from cuadro_mando.db.models.user import AuthSource, User, UserSession

__all__ = [
    "ApiToken",
    "AppConfig",
    "AuditEvent",
    "AuthSource",
    "Base",
    "CredentialKind",
    "Dashboard",
    "Dataset",
    "DatasetAggRule",
    "DatasetExport",
    "DatasetKind",
    "DatasetRowRule",
    "DatasetSnapshot",
    "DbConnection",
    "DbCredential",
    "DbServer",
    "DeliveryKind",
    "DeliveryRun",
    "DeliveryStatus",
    "DeliveryTarget",
    "HomeFeatured",
    "InternalTable",
    "InternalTableRow",
    "ObjectGrant",
    "QueryDelivery",
    "QuerySchedule",
    "Role",
    "RoleLdapGroup",
    "RolePermission",
    "RowRuleSource",
    "SavedQuery",
    "SavedQueryVersion",
    "ServerEngine",
    "SnapshotStatus",
    "TlsMode",
    "User",
    "UserFavorite",
    "UserSession",
    "dataset_row_exempt",
    "user_role",
]
