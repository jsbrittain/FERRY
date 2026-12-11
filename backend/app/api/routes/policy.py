from fastapi import APIRouter, Depends

from app.auth.dependencies import get_current_user
from app.core.config import settings
from app.services.output_policy_service import policy_summary

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/release-policy")
def get_release_policy():
    """The current release policy, for the workspace and docs."""
    return policy_summary()


@router.get("/platform-defaults")
def get_platform_defaults():
    """Platform limits the workspace and approval screens display."""
    return {
        "execution_disk_limit_mb": settings.execution_disk_limit_mb,
        "max_execution_disk_mb": settings.max_execution_disk_mb,
        "max_build_image_mb": settings.max_build_image_mb,
    }
