from __future__ import annotations

from .expert_engine import ProviderSettings
from .media_adapter import create_media_connector
from typing import Any
from uuid import uuid4


def platform_registry() -> list[dict[str, Any]]:
    """Describe service readiness; configured credentials are not proof of connectivity."""
    expert = ProviderSettings.from_env()
    expert_ready = bool(expert.url and expert.model and expert.key)
    media = create_media_connector().status().as_dict()
    return [
        {
            "id": "theory-experts",
            "name": "市场营销理论智能体",
            "role": "基于规范化理论资产分析场景、比较解释并形成可验证假设",
            "status": "available" if expert_ready else "not_configured",
            "integration": "native",
            "capabilities": ["theory_search", "deterministic_recommendation"] + (["scenario_analysis", "multi_theory_synthesis"] if expert_ready else []),
            "provider_configured": expert_ready,
            "api_base": "/v1/theories",
        },
        {
            "id": "digital-population",
            "name": "数字人群模拟系统",
            "role": "用于问卷预试、方案比较和模拟人群研究；结果仅代表模拟样本",
            "status": "available",
            "integration": "native",
            "capabilities": ["survey", "interview", "comparison", "decision", "simulation_report"],
            "api_base": "/v1/studies",
        },
        {
            "id": "teaching-media",
            "name": "教育教学介质生成平台",
            "role": "将理论分析和实验结果转化为教学资源",
            "status": media["status"],
            "integration": "http_adapter_draft",
            "capabilities": media["capabilities"],
            "connection": media,
        },
    ]


def create_scenario_workflow(scenario: str, recommendations: list[dict[str, Any]]) -> dict[str, Any]:
    """Create a reviewable plan; external services are never run implicitly."""
    return {
        "id": "wf_" + uuid4().hex,
        "status": "draft",
        "scenario": scenario,
        "basis": {"type": "expert_theory_analysis", "simulation_performed": False},
        "recommendations": recommendations,
        "next_steps": [
            {"platform": "theory-experts", "action": "review_theory_fit", "requires_user_confirmation": True},
            {"platform": "digital-population", "action": "design_or_run_simulation", "requires_user_confirmation": True},
            {"platform": "teaching-media", "action": "generate_teaching_material", "requires_configuration": True},
        ],
        "limitations": [
            "理论推荐是分析辅助，不构成已验证的因果结论。",
            "数字人群输出属于模拟数据，不等同于真实受访者调查。",
            "教学介质服务未配置前不执行生成。",
        ],
    }
