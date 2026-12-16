"""Opt-in check of the live provider with synthetic teaching data and a temporary DB."""
import argparse
import tempfile
from pathlib import Path
from time import monotonic

from fastapi.testclient import TestClient

from yxl.app import create_app
from yxl.expert_engine import AnalysisResult, ProviderSettings

SCENARIO = (
    "虚构课堂实验：同一款订阅产品，两组价格都是69元。A组先看到99元参考价，再看到69元售价；"
    "B组只看到69元售价。尚未收集数据。分析价格感知变化并提出可验证假设。"
)
CASES = {"single": ["theory.10"], "multi": ["theory.10", "theory.11"], "auto": []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, action="append", help="Default: all three cases")
    args = parser.parse_args()
    provider = ProviderSettings.from_env()
    if not provider.key or not provider.url or not provider.model:
        parser.error("Set the server-side provider configuration before running the live check.")

    with tempfile.TemporaryDirectory(prefix="yxl-live-") as folder:
        with TestClient(create_app(Path(folder) / "live.sqlite", token="")) as client:
            def check(name):
                start = monotonic()
                ids = CASES[name]
                response = client.post("/v1/theory-analyses", json={"scenario": SCENARIO, "theory_ids": ids})
                body = response.json()
                print(f"{name}: HTTP {response.status_code}, {monotonic() - start:.1f}s", end="; ")
                if response.status_code != 200:
                    print(body.get("code", "UNKNOWN_ERROR"), body.get("message", ""))
                    return False
                result = AnalysisResult.model_validate({k: body[k] for k in AnalysisResult.model_fields if k in body})
                expected = ids or (body.get("routing") or {}).get("theory_ids", [])
                if not (
                    expected and result.scenario == SCENARIO and result.synthesis
                    and body.get("basis", {}).get("provider_model") == provider.model
                    and body.get("basis", {}).get("llm_used") is True
                    and set(expected) == {part.theory_id for part in result.analyses}
                    and len(expected) == len(result.analyses)
                    and result.mode == ("single_theory" if len(expected) == 1 else "multi_theory")
                    and all(part.testable_hypotheses and part.evidence_gaps and part.boundaries for part in result.analyses)
                ):
                    print("CONTRACT_CHECK_FAILED")
                    return False
                print(f"{result.mode}, {len(result.analyses)} theories")
                return True

            # Keep the live check sequential to avoid consuming the provider's concurrency quota.
            return 0 if all([check(name) for name in (args.case or CASES)]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
