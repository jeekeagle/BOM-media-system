import logging
import os
from collections import Counter
from hashlib import sha256
from uuid import UUID

import httpx
from pydantic import TypeAdapter, ValidationError

from .schema import GeneratePopulation, ImportPopulation, Population, PopulationJobRequest
from .store import Fault

logger = logging.getLogger(__name__)
request_adapter = TypeAdapter(PopulationJobRequest)
PROTOCOL = "yxl.population/v1"
PAGE_SIZE = 100
MAX_SOURCE_SIZE = 5000


def invalid_source():
    return Fault(502, "INVALID_POPULATION_SOURCE", "The original system returned incompatible population data")


class PopulationSource:
    def __init__(self, url, token, transport=None):
        self.url, self.token, self.transport = url, token, transport

    @classmethod
    def from_env(cls):
        url = os.getenv("YXL_ORIGINAL_BASE_URL", "").strip()
        token = os.getenv("YXL_ORIGINAL_API_KEY", "").strip()
        return cls(url, token) if url and token else None

    def client(self):
        return httpx.Client(base_url=self.url, headers={"Authorization": f"Bearer {self.token}"},
                            timeout=httpx.Timeout(310, connect=5), transport=self.transport, trust_env=False)

    @staticmethod
    def request(client, method, path, **kwargs):
        try:
            response = client.request(method, "/api/v1/populations" + path, **kwargs)
        except httpx.RequestError as exc:
            raise Fault(502, "POPULATION_SOURCE_UNAVAILABLE", "The original system did not return a response") from exc
        if response.status_code == 404:
            raise Fault(404, "SOURCE_POPULATION_NOT_FOUND", "The source population was not found")
        if response.status_code in (401, 403):
            raise Fault(502, "POPULATION_SOURCE_AUTH_FAILED", "The original system rejected the connector credential")
        if response.status_code == 422 and method == "POST":
            raise Fault(422, "SOURCE_GENERATION_FAILED", "The original system could not generate this population")
        if not response.is_success:
            raise Fault(502, "POPULATION_SOURCE_UNAVAILABLE", "The original system is currently unavailable")
        try:
            body = response.json()
        except ValueError as exc:
            raise invalid_source() from exc
        if not isinstance(body, dict) or body.get("protocol") != PROTOCOL:
            raise invalid_source()
        return body

    def generate(self, client, request: GeneratePopulation, job_id):
        payload = request.model_dump(mode="json", exclude_none=True,
                                     exclude={"kind", "external_ref", "panel_size", "seed", "segment_by"})
        payload["platform"] = request.external_ref.namespace if request.external_ref else "yxl"
        payload["external_ref"] = job_id
        payload["defer_life_stories"] = True
        result = self.request(client, "POST", "/generate", json=payload).get("data")
        try:
            if result["status"] != "completed":
                raise ValueError
            return str(UUID(result["population_id"])), result.get("life_story_generation")
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise invalid_source() from exc

    def life_story_progress(self, source_id, summary):
        ids = summary.get("story_ids", [])
        if not ids:
            return summary
        with self.client() as client:
            rows = self.request(client, "GET", f"/{source_id}", params={"generation_stories": ",".join(ids)},
                                timeout=httpx.Timeout(15, connect=5)).get("data")
        try:
            statuses = {row["id"]: row["status"] for row in rows}
        except (TypeError, KeyError) as exc:
            raise invalid_source() from exc
        counts = Counter(statuses.get(story_id, "unavailable") for story_id in ids)
        completed = counts["completed"]
        pending = counts["pending"] + counts["generating"]
        failed = summary["requested"] - completed - pending
        return {**summary, "status": "running" if pending else "partial" if failed and completed
                else "failed" if failed else "completed", "completed": completed, "pending": pending, "failed": failed}

    def population(self, client, source_id, selection):
        source = self.metadata(client, source_id)
        total = source["total_size"]
        members = {}
        for offset in range(0, total, PAGE_SIZE):
            page = self.request(client, "GET", f"/{source_id}/individuals",
                                params={"offset": offset, "limit": PAGE_SIZE, "include_life_history": 1},
                                timeout=httpx.Timeout(15, connect=5))
            rows = page.get("items")
            if (page.get("population_id") != source_id or page.get("total") != total or
                    page.get("offset") != offset or not isinstance(rows, list) or
                    len(rows) != min(PAGE_SIZE, total - offset)):
                raise Fault(409, "SOURCE_POPULATION_CHANGED", "The source population changed or is incomplete")
            for row in rows:
                try:
                    member_id = str(UUID(row["id"]))
                    attributes = row["profile"]["attributes"]
                    if not isinstance(attributes, dict) or member_id in members:
                        raise ValueError
                    members[member_id] = (attributes, row.get("life_history", []))
                except (TypeError, ValueError, KeyError, AttributeError) as exc:
                    raise invalid_source() from exc
        if source != self.metadata(client, source_id):
            raise Fault(409, "SOURCE_POPULATION_CHANGED", "The source population metadata changed during import")
        return materialize_panel(source, members, selection)

    def metadata(self, client, source_id):
        source = self.request(client, "GET", f"/{source_id}", timeout=httpx.Timeout(15, connect=5)).get("data")
        if not isinstance(source, dict) or source.get("id") != source_id:
            raise invalid_source()
        if source.get("status") != "completed":
            raise Fault(409, "SOURCE_POPULATION_NOT_READY", "Only completed source populations can be imported")
        total = source.get("total_size")
        if type(total) is not int or not 1 <= total <= MAX_SOURCE_SIZE:
            raise Fault(422, "UNSUPPORTED_SOURCE_SIZE", "Source population size must be between 1 and 5000")
        return source


def materialize_panel(source, members, selection):
    total = len(members)
    sample = sorted(members, key=lambda member_id: sha256(
        f"{selection.seed}:{member_id}".encode()).digest())[:selection.panel_size]
    counts, sampled_counts, segments, panel = {}, {}, {}, []
    for member_id, (attributes, _) in members.items():
        for key, value in attributes.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise invalid_source()
            counts.setdefault(key, Counter())[value] += 1
    dimension = selection.segment_by
    if dimension and (dimension not in counts or any(dimension not in a for a, _ in members.values())):
        raise Fault(422, "UNKNOWN_SEGMENT_DIMENSION", "The segment dimension must be present for every source member")
    for member_id in sample:
        attributes, life_history = members[member_id]
        for key, value in attributes.items():
            sampled_counts.setdefault(key, Counter())[value] += 1
        category = attributes[dimension] if dimension else "all"
        if category not in segments:
            segment_id = "seg_" + sha256(category.encode()).hexdigest()[:20] if dimension else "all"
            segments[category] = {"id": segment_id, "label": category if dimension else "All panel members",
                                  "description": f"{dimension}: {category}" if dimension else "Imported synthetic panel"}
        panel.append({"id": member_id, "segment_id": segments[category]["id"],
                      "attributes": attributes, "life_history": life_history})
    if len(segments) > 12:
        raise Fault(422, "TOO_MANY_SEGMENTS", "Select a dimension with no more than 12 sampled categories")
    size = len(sample)
    report = []
    for key, full in sorted(counts.items()):
        observed = sampled_counts.get(key, Counter())
        drift = sum(abs(count / total - observed[value] / size) for value, count in full.items())
        drift += abs(sum(full.values()) / total - sum(observed.values()) / size)
        report.append({"dimension": key, "total_variation_distance": round(drift / 2, 6),
                       "source_counts": dict(full), "panel_counts": dict(observed)})
    try:
        return Population.model_validate({
            "title": source["name"],
            "sources": [{"kind": "assumption", "note": "Synthetic members from the original population system"}],
            "segments": list(segments.values()), "panel": panel,
            "original_population": {
                "population_id": source["id"], "total_size": total,
                **{key: source.get(key) for key in ("sampling_report", "constraint_report", "quality_report")},
                "panel_sampling": {
                    "method": "census" if size == total else "seeded_hash_without_replacement",
                    "seed": selection.seed, "source_size": total, "panel_size": size, "segment_by": dimension,
                    "dimensions": report, "max_tvd": max((r["total_variation_distance"] for r in report), default=None),
                    "members_with_life_history": sum(bool(member["life_history"]) for member in panel),
                },
            },
        }).model_dump(mode="json")
    except (ValidationError, KeyError) as exc:
        raise invalid_source() from exc


def execute_population_job(store, source, job_id):
    body = store.claim_population_job(job_id)
    if body is None:
        return
    try:
        if source is None:
            raise Fault(503, "POPULATION_SOURCE_NOT_CONFIGURED", "Configure the original population connector")
        request = request_adapter.validate_python(body)
        with source.client() as client:
            if isinstance(request, ImportPopulation):
                source_id = str(request.source_population_id)
            else:
                source_id, life_stories = source.generate(client, request, job_id)
                store.record_population_source(job_id, source_id, life_stories)
            population = source.population(client, source_id, request)
        store.finish_population_job(job_id, population=population)
    except Fault as exc:
        store.finish_population_job(job_id, error=exc)
    except Exception as exc:
        logger.error("Population job %s encountered %s", job_id, type(exc).__name__)
        store.finish_population_job(job_id, error=Fault(500, "POPULATION_JOB_ERROR", "Population job failed"))
