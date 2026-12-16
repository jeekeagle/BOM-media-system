import argparse
import json
import os
import time
from uuid import uuid4

import httpx


def marketing():
    population = {
        "title": "试用订阅人群",
        "sources": [{"kind": "assumption", "note": "演示用假设，无真实用户数据"}],
        "segments": [
            {"id": "first_purchase", "label": "初次使用", "description": "担心首次配置困难。",
             "traits": {"signal_labels": {"support": "人工指导", "price_sensitivity": "每月费用"}},
             "preferences": {"support": 2.5, "price_sensitivity": 0.7}},
            {"id": "price_sensitive", "label": "预算有限", "description": "重视月费，倾向自行配置。",
             "traits": {"signal_labels": {"support": "支持服务", "price_sensitivity": "每月费用"}},
             "preferences": {"support": 0.3, "price_sensitivity": 2.7}},
        ],
    }
    instrument = {
        "title": "套餐选择",
        "items": [
            {"id": "choice", "kind": "variant_choice", "prompt": "考虑月费和权益，你会选择订阅哪一档？"},
            {"id": "reason", "kind": "open_text", "prompt": "你考虑这个选择的主要原因是什么？"},
            {"id": "no_choice_reason", "kind": "open_text", "prompt": "还缺少什么条件或信息？",
             "show_if": {"item_id": "choice", "op": "eq", "value": "no_choice"}},
        ],
    }
    study = {
        "title": "订阅套餐比价", "mode": "comparison", "objective": "探索人群对不同价格和人工支持组合的反应",
        "external_ref": {"namespace": "yingxiaoli", "id": "demo_bundle"},
        "scenario": "第一次了解这款订阅服务时，看到一个并排比较套餐价格和权益的页面。",
        "variants": [
            {"id": "basic", "label": "基础版", "content": "69 元/月，自助配置。",
             "price": {"amount_minor": 6900, "currency": "CNY", "billing_period": "month"},
             "attributes": {"human_support": False}},
            {"id": "supported", "label": "支持版", "content": "89 元/月，含一对一初次配置指导。",
             "price": {"amount_minor": 8900, "currency": "CNY", "billing_period": "month"},
             "attributes": {"human_support": True}, "signals": {"support": 1.5}},
        ],
        "design": {"exposure": "choice_set", "allow_no_choice": True, "primary_item_id": "choice",
                   "allocations": [{"segment_id": "first_purchase", "target_n": 12},
                                   {"segment_id": "price_sensitive", "target_n": 12}]},
    }
    return population, instrument, study


def survey():
    population = {
        "title": "公共服务使用情境",
        "sources": [{"kind": "assumption", "note": "演示用假设，不计入正式调查回收"}],
        "segments": [
            {"id": "online_users", "label": "线上办理", "description": "经常在手机上办理事项。",
             "traits": {"signal_labels": {"online": "手机办理是否方便"}},
             "preferences": {"online": 2}},
            {"id": "in_person", "label": "现场办理", "description": "习惯前往窗口。",
             "traits": {"signal_labels": {"in_person": "窗口是否容易找到"}},
             "preferences": {"in_person": 2}},
        ],
    }
    instrument = {
        "title": "服务渠道问卷预试",
        "items": [
            {"id": "channel", "kind": "single_choice", "prompt": "最近一次使用该公共服务时，你通过哪个渠道办理？",
             "options": [{"id": "online", "label": "线上", "signals": {"online": 2}},
                         {"id": "office", "label": "现场", "signals": {"in_person": 2}}]},
            {"id": "online_ease", "kind": "scale", "prompt": "线上办理是否方便？1 为非常不方便，5 为非常方便。",
             "show_if": {"item_id": "channel", "op": "eq", "value": "online"},
             "minimum": 1, "maximum": 5, "signal": "online"},
            {"id": "feedback", "kind": "open_text", "prompt": "办理过程中有哪些不确定或不清楚的地方？"},
        ],
    }
    study = {
        "title": "公共服务问卷模拟预试", "mode": "survey", "objective": "验证题目跳转和分组汇总口径。",
        "external_ref": {"namespace": "social_survey", "id": "demo_services"},
        "design": {"primary_item_id": "channel", "allocations": [{"segment_id": "online_users", "target_n": 12},
                                                                {"segment_id": "in_person", "target_n": 12}]},
    }
    return population, instrument, study


def checked(response):
    response.raise_for_status()
    return response.json()


def create(client, fixture, engine="rules"):
    population, instrument, study = fixture()
    study["design"]["engine"] = engine
    study["population_ref"] = checked(client.post("/v1/populations", json=population))
    study["instrument_ref"] = checked(client.post("/v1/instruments", json=instrument))
    return checked(client.post("/v1/studies", json=study))


def perform(client, fixture, engine="rules"):
    study = create(client, fixture, engine)
    base = f"/v1/studies/{study['id']}"
    preflight = checked(client.post(f"{base}/validate"))
    if not preflight["valid"]:
        raise RuntimeError(preflight["errors"])
    run = checked(client.post(f"{base}/runs", headers={"Idempotency-Key": uuid4().hex}, json={
        "preflight_id": preflight["preflight_id"], "max_simulation_credits": preflight["estimated_credits"],
    }))
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        run = checked(client.get(f"/v1/runs/{run['id']}"))
        if run["report_url"]:
            return checked(client.get(run["report_url"]))
        if run["status"] in ("failed", "cancelled"):
            raise RuntimeError(run)
        time.sleep(0.1)
    raise TimeoutError(f"Still running: {run['id']}")


def main():
    parser = argparse.ArgumentParser(description="Run the two YXL host integration examples.")
    parser.add_argument("host", choices=["marketing", "survey", "both"], default="both", nargs="?")
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--engine", choices=["rules", "llm"], default="rules")
    args = parser.parse_args()
    headers = {"Authorization": f"Bearer {token}"} if (token := os.getenv("YXL_API_TOKEN")) else {}
    with httpx.Client(base_url=args.url, headers=headers, timeout=15) as client:
        for fixture in {"marketing": [marketing], "survey": [survey], "both": [marketing, survey]}[args.host]:
            report = perform(client, fixture, args.engine)
            print(json.dumps({
                "demo": fixture.__name__, "run_id": report["run_id"], "status": report["status"],
                "basis": report["basis"], "metrics": len(report["metrics"]), "themes": len(report["themes"]),
                "report_url": f"{args.url.rstrip('/')}/v1/runs/{report['run_id']}/report",
            }, ensure_ascii=False))


if __name__ == "__main__":
    main()
