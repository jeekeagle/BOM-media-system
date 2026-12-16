"""Stable YXL theory-report protocol and canonical Markdown serialization."""
from __future__ import annotations

import re

REPORT_SCHEMA_VERSION = "yxl.theory-report/1.0"


def _text(value):
    # Keep scenario/model content inside the template's heading hierarchy.
    value = re.sub(r'[\r\n]+', ' ', value.strip())
    return re.sub(r'([\\`*_{}\[\]()#+.!|<>~&-])', r'\\\1', value)


def _bullets(items):
    return "\n".join(f"- {_text(value)}" for value in (items or [])) or "- 暂无"


def render_report_markdown(result, names, *, created_at, routing=None, agent_versions=None):
    lines = [
        "# 营小理｜营销策略分析",
        "",
        f"> 协议：`{REPORT_SCHEMA_VERSION}` · 生成时间：{created_at}",
        "",
        "## 决策摘要",
        "",
        _text(result.synthesis) or "本次分析未生成综合判断。",
        "",
        "## 情境与分析范围",
        "",
        _text(result.scenario),
    ]
    if routing:
        lines += ["", "## 理论调度依据", "",
                  _text(routing.rationale) or "按场景相关性匹配"]
        if getattr(routing, "uncertainty", None):
            lines += ["", "### 调度不确定性", "", _bullets(routing.uncertainty)]
        if routing.candidate_evaluations:
            lines += ["", "### 候选评估", "",
                      "| 理论 | 相关性 | 机制解释力 | 可验证性 | 互补性 | 决策 |",
                      "|---|---:|---:|---:|---:|---|"]
            for item in routing.candidate_evaluations:
                s = item.scores
                label = _text(names.get(item.theory_id, item.theory_id))
                lines.append(f"| {label} | {s.relevance} | {s.mechanism_fit} | {s.testability} | {s.complementarity} | {'入选' if item.selected else '未入选'} |")
            lines += ["", "### 评估说明", "",
                      _bullets([f"{names.get(item.theory_id, item.theory_id)}：{item.rationale}"
                                for item in routing.candidate_evaluations])]
    lines += ["", "## 理论视角拆解"]
    for index, analysis in enumerate(result.analyses, 1):
        title = names.get(analysis.theory_id, analysis.theory_id)
        lines += ["", f"### {index:02d} · {_text(title)}", "",
                  f"**理论 ID：** `{analysis.theory_id}` · **适用性：** {_text(analysis.applicability)}", "",
                  "#### 作用机制",
                  "",
                  _bullets(analysis.mechanism),
                  "",
                  "#### 竞争解释",
                  "",
                  _bullets(analysis.competing_explanations),
                  "",
                  "#### 证据缺口与适用边界",
                  "",
                  "**证据缺口**",
                  "",
                  _bullets(analysis.evidence_gaps),
                  "",
                  "**适用边界**",
                  "",
                  _bullets(analysis.boundaries),
                  "",
                  "#### 可检验假设",
                  "",
                  _bullets(analysis.testable_hypotheses)]
    hypotheses = [hypothesis for analysis in result.analyses
                  for hypothesis in analysis.testable_hypotheses]
    lines += ["", "## 验证路径", "",
              "将假设转化为可观察指标，明确目标人群、操控变量、对照条件与判定标准；"
              "再通过真实研究或经确认的数字人群模拟进行检验。"]
    if hypotheses:
        lines += ["", _bullets(hypotheses)]
    lines += ["", "## 解释边界", "", _text(result.disclaimer)]
    if routing and getattr(routing, "disclaimer", None):
        lines += ["", _text(routing.disclaimer)]
    if agent_versions:
        lines += ["", "## 生成记录", ""]
        lines.extend(f"- `{key}`：v{value}" for key, value in agent_versions.items())
    lines += ["",
              "> 本报告是模型辅助的理论推理，不代表真实市场调查结果。理论资料尚待专家审核；"
              "因果判断与策略效果需由研究证据验证。",
              ""]
    return "\n".join(lines)


def report_schema():
    string_array = {"type": "array", "items": {"type": "string"}}
    theory_source = {
        "type": "object",
        "required": ["archive", "member", "evidence"],
        "properties": {key: {"type": "string"} for key in ("archive", "member", "evidence")},
    }
    theory = {
        "type": "object",
        "required": ["id", "name", "aliases", "category", "status", "version", "summary", "source"],
        "properties": {
            "id": {"type": "string"}, "name": {"type": "string"},
            "aliases": string_array, "category": {"type": "string"},
            "status": {"const": "catalog_only_unreviewed"}, "version": {"type": "string"},
            "summary": {"type": ["string", "null"]}, "source": theory_source,
        },
    }
    analysis = {
        "type": "object",
        "required": ["theory_id", "applicability", "mechanism", "evidence_gaps",
                     "boundaries", "competing_explanations", "testable_hypotheses", "source_status"],
        "properties": {
            "theory_id": {"type": "string"}, "applicability": {"type": "string"},
            "mechanism": string_array, "evidence_gaps": string_array, "boundaries": string_array,
            "competing_explanations": string_array, "testable_hypotheses": string_array,
            "source_status": {"const": "catalog_only_unreviewed"},
        },
    }
    candidate_evaluation = {
        "type": "object", "required": ["theory_id", "scores", "rationale", "selected"],
        "properties": {
            "theory_id": {"type": "string"},
            "scores": {"type": "object", "required": [
                "relevance", "mechanism_fit", "testability", "complementarity"],
                "properties": {key: {"type": "integer", "minimum": 0, "maximum": 5}
                               for key in ("relevance", "mechanism_fit", "testability", "complementarity")}},
            "rationale": {"type": "string"}, "selected": {"type": "boolean"},
        },
    }
    routing = {
        "type": ["object", "null"],
        "required": ["theory_ids", "rationale", "uncertainty", "candidate_evaluations",
                     "retrieval_method", "catalog_review_status", "disclaimer"],
        "properties": {
            "theory_ids": string_array, "rationale": {"type": "string"},
            "uncertainty": string_array,
            "candidate_evaluations": {"type": "array", "items": candidate_evaluation},
            "retrieval_method": {"const": "llm_catalog_routing"},
            "catalog_review_status": {"const": "unreviewed"},
            "disclaimer": {"type": "string"},
        },
    }
    recommendation = {
        "type": "object", "required": ["theory", "analysis"],
        "properties": {"theory": theory, "analysis": analysis},
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": REPORT_SCHEMA_VERSION,
        "title": "YXL Marketing Theory Report",
        "type": "object",
        "required": ["protocol_version", "report_id", "created_at", "scenario", "mode",
                     "synthesis", "analyses", "report_markdown", "provenance", "limitations",
                     "reasoning_basis", "disclaimer", "report_schema_ref", "summary",
                     "recommendations", "candidates", "selected_theory_ids", "basis", "routing"],
        "properties": {
            "protocol_version": {"const": REPORT_SCHEMA_VERSION},
            "report_id": {"type": "string"},
            "created_at": {"type": "string", "format": "date-time"},
            "scenario": {"type": "string"},
            "mode": {"enum": ["single_theory", "multi_theory"]},
            "synthesis": {"type": "string"},
            "reasoning_basis": {"const": "llm_structured_analysis"},
            "disclaimer": {"type": "string"},
            "analyses": {"type": "array", "minItems": 1, "items": analysis},
            "routing": routing,
            "report_schema_ref": {"type": "string"},
            "summary": {"type": "string"},
            "recommendations": {"type": "array", "items": recommendation},
            "candidates": {"type": "array", "items": theory},
            "selected_theory_ids": string_array,
            "basis": {
                "type": "object", "required": ["type", "llm_used", "provider_model"],
                "properties": {
                    "type": {"const": "llm_structured_analysis"},
                    "llm_used": {"const": True}, "provider_model": {"type": "string"},
                },
            },
            "report_markdown": {"type": "string", "description": "Canonical Markdown serialization of this report."},
            "provenance": {
                "type": "object", "required": ["selected_theory_ids", "agent_versions", "provider_model"],
                "properties": {
                    "selected_theory_ids": string_array,
                    "agent_versions": {"type": "object", "additionalProperties": {"type": "integer"}},
                    "provider_model": {"type": "string"},
                },
            },
            "limitations": string_array,
        },
    }
