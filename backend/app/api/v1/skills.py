"""技能查询 API（A 方案·技能发现）。

代理 agent-service 的 GET /v1/skills，供前端设置页「技能」面板展示当前发现到的技能。
铁律#3：agent-service 不可达/报错时不让请求 500，返回空技能列表并附 degraded 标记。
权限：沿用 require_auth（单工作区 Bearer），与其他读接口一致。
"""
import httpx
from fastapi import APIRouter, Depends

from ...deps import require_auth
from ...config import settings
from ._common import ok

router = APIRouter(tags=["skills"])


@router.get("/skills")
async def list_skills(session_id: str | None = None, _=Depends(require_auth)):
    """返回发现到的技能清单。agent-service 不可达时优雅降级为空列表。"""
    params = {"session_id": session_id} if session_id else {}
    headers = {"Authorization": f"Bearer {settings.auth_bearer_token}"}
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.get(f"{settings.pi_base}/skills", headers=headers, params=params)
            resp.raise_for_status()
            data = resp.json().get("data", {})
            return ok({"skills": data.get("skills", []), "degraded": False})
    except Exception:
        # 离线/agent-service 未起：不报错，返回空列表供前端提示“暂不可用”。
        return ok({"skills": [], "degraded": True})
