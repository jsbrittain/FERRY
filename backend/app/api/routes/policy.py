from fastapi import APIRouter, Depends

from app.auth.dependencies import get_current_user
from app.services.output_policy_service import policy_summary

router = APIRouter(dependencies=[Depends(get_current_user)])


@router.get("/release-policy")
def get_release_policy():
    """The current release policy, for the workspace and docs."""
    return policy_summary()
