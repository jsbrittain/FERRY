from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.platform_setting import SettingKey
from app.services.output_policy_service import policy_summary
from app.services.platform_settings_service import get_setting_bool

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/release-policy")
def get_release_policy():
    """The current release policy, for the workspace and docs."""
    return policy_summary()


@router.get("/platform-defaults")
def get_platform_defaults(db: Session = Depends(get_db)):
    """Platform limits the workspace and approval screens display."""
    return {
        "execution_disk_limit_mb": settings.execution_disk_limit_mb,
        "max_execution_disk_mb": settings.max_execution_disk_mb,
        "max_build_image_mb": settings.max_build_image_mb,
        "custom_builds_enabled": get_setting_bool(
            db, SettingKey.CUSTOM_BUILDS_ENABLED, default=False
        ),
    }
