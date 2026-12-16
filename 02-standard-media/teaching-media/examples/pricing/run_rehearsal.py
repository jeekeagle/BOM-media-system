"""Run a teaching sample against a local teaching-media service."""

import argparse
from collections import Counter
import json
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(client, sample=ROOT):
    def call(method, path, body=None, status=200):
        response = client.request(method, path, json=body)
        require(response.status_code == status, f"{method} {path}: expected {status}, got {response.status_code}")
        return response.json()

    lesson = json.loads((sample / "lesson.json").read_text(encoding="utf-8"))
    cases = json.loads((sample / "answers.json").read_text(encoding="utf-8"))
    draft = call("POST", "/v1/drafts", lesson, 201)
    by_stage = {
        "prepare": {"brief"}, "practice": {"decision_sheet", "theory_card"},
        "test": {"test_prompt"}, "close": {"debrief_template"},
    }
    nodes = {node["id"]: node for node in lesson["nodes"]}
    expected_types = {key: by_stage[node["stage"]] for key, node in nodes.items()}
    count = sum(len(kinds) for kinds in expected_types.values())
    actual_types = {node: set() for node in expected_types}
    placements = []
    for media in draft["media"]:
        node, kind = media["recommended_node_id"], media["media_type"]
        actual_types[node].add(kind)
        placements.append({"media_id": media["id"], "node_id": node,
                           "display": "on_demand" if kind == "theory_card" else "inline"})
    require(actual_types == expected_types and len(placements) == count, "Missing or unexpected prep media")
    release = call("POST", "/v1/releases", {"draft_id": draft["id"], "placements": placements}, 201)
    base = f"/v1/releases/{release['id']}/nodes"
    published = {}
    for node, kinds in expected_types.items():
        items = call("GET", f"{base}/{node}/media")
        require({item["media_type"] for item in items} == kinds, f"Unexpected published media: {node}")
        for item in items:
            response = client.get(item["html_url"])
            require(response.status_code == 200 and "text/html" in response.headers.get("content-type", ""),
                    f"Missing published HTML: {item['media_id']}")
            published[item["media_id"]] = item["html_url"]

    report = [f"# {lesson['title']} · 预演记录", "", f"发布版本：`{release['id']}`", "",
              "下方是实际生成内容与供教师判断的参考。API 检查通过不代表教学质量达标。", "",
              "## 课前介质", ""]
    totals = Counter(media["generated_by"] for media in draft["media"])
    report += [f"来源统计：{dict(totals)}", ""]
    for media in draft["media"]:
        copy = media["content"]
        report += [f"### {media['recommended_node_id']} / {media['media_type']} · {media['generated_by']}", "",
                   f"HTML：{client.base_url.join(published[media['id']])}", "", copy["title"], "",
                   *copy["paragraphs"], ""]
    report += ["## 提交后复盘", ""]
    delayed = []
    feedback_totals = Counter()

    def record(case, event_url, ready):
        require(ready["status"] == "ready" and ready["media"] is not None, f"Feedback not ready: {case['id']}")
        media = ready["media"]
        require(media["basis_event_id"] == case["id"], f"Wrong feedback event: {case['id']}")
        require(media["content"]["paragraphs"][0] == f"你的原始提交：{case['answer']}",
                f"Wrong original answer: {case['id']}")
        url = f"{event_url}/media.html"
        require(client.get(url).status_code == 200, f"Feedback HTML unavailable: {case['id']}")
        feedback_totals[media["generated_by"]] += 1
        report.extend([f"### {case['id']} · {media['generated_by']}", "",
                       f"HTML：{client.base_url.join(url)}", "", *media["content"]["paragraphs"], "",
                       f"验收要点：{case['expectation']}", ""])

    for case in cases:
        node, signal = case["node_id"], case["signal"]
        attempt = call("POST", "/v1/attempts", {"release_id": release["id"], "node_id": node}, 201)
        attempt_url = f"/v1/attempts/{attempt['id']}"
        events = f"{attempt_url}/events"
        policy = nodes[node]
        independent = policy["test_mode"] == "independent"
        delayed_feedback = policy.get("feedback_release", "after_test_closed" if independent else "after_submission")
        can_hint = not independent and policy.get("allow_hints", False) and signal is not None
        help_decision = call("POST", events, {"event_id": "help", "kind": "help_requested", "signal": signal})
        require(help_decision["status"] == ("ready" if can_hint else "withheld"),
                f"Unexpected help decision: {case['id']}")
        event = {"event_id": case["id"], "kind": "submitted", "signal": signal, "answer": case["answer"]}
        event_url = f"{events}/{case['id']}"
        decision = call("POST", events, event)
        require(call("GET", attempt_url)["submitted_event_id"] == case["id"], f"Submission not locked: {case['id']}")
        require(call("POST", events, event) == decision, f"Duplicate changed feedback: {case['id']}")
        call("POST", events, {**event, "event_id": "second-submission"}, 409)
        if delayed_feedback == "after_test_closed":
            require(decision["status"] == "pending" and decision["media"] is None,
                    "Independent feedback leaked in submission response")
            require(call("GET", event_url) == decision, "Independent feedback leaked in event lookup")
            require(client.get(f"{event_url}/media.html").status_code == 404,
                    "Independent feedback leaked through HTML")
            delayed.append((case, event_url))
        else:
            record(case, event_url, decision)
    for node in dict.fromkeys(case["node_id"] for case, _ in delayed):
        require(call("POST", f"{base}/{node}/close")["closed"], f"Test did not close: {node}")
    for case, event_url in delayed:
        record(case, event_url, call("GET", event_url))

    report += ["## 接口检查", "", f"课前来源：{dict(totals)}；复盘来源：{dict(feedback_totals)}。", "",
               "已检查发布 HTML、形成性提示、答卷锁定、重试复用，以及独立测评结束前后的反馈和 HTML 访问。", ""]
    return "\n".join(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000, help="Local teaching-media server port")
    parser.add_argument("--sample", type=Path, default=ROOT, help="Directory with lesson.json and answers.json")
    parser.add_argument("--output", type=Path, required=True, help="Destination Markdown report")
    args = parser.parse_args()
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", timeout=550, trust_env=False) as client:
        report = run(client, args.sample)
    with args.output.open("x", encoding="utf-8") as target:
        target.write(report)
    print(f"Teaching media rehearsal passed: {args.output.resolve()}")


if __name__ == "__main__":
    main()
