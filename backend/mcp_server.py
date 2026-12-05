"""Developer MCP Server (stdio JSON-RPC 2.0) for Email AI Talent & LinkedIn Job Publishing.

Run directly with:
    python -m backend.mcp_server
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import settings
from backend.database import RecruitmentJob, get_db, init_db
from backend.talent import (
    RecruitmentJobPayload,
    RubricWeights,
    create_job,
    draft_linkedin_job_post,
    list_jobs,
    publish_job_to_linkedin,
)

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {
    "name": "enterprise-ai-talent-mcp",
    "version": settings.APP_VERSION,
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_talent_jobs",
        "description": "List Email AI Talent recruitment jobs, candidate counts, and LinkedIn post status/URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "organization_id": {"type": "string"},
                "include_archived": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "create_talent_job",
        "description": "Create a new recruitment job with weighted rubric and optionally publish to LinkedIn.",
        "inputSchema": {
            "type": "object",
            "required": ["title", "required_skills"],
            "properties": {
                "title": {"type": "string"},
                "description": {"type": "string", "default": ""},
                "required_skills": {"type": "array", "items": {"type": "string"}},
                "optional_skills": {"type": "array", "items": {"type": "string"}},
                "experience_range": {"type": "string", "default": "1-3 years"},
                "min_experience_years": {"type": "number", "default": 1.0},
                "education_requirement": {"type": "string", "default": "B.Tech or equivalent"},
                "post_to_linkedin": {"type": "boolean", "default": False},
                "linkedin_post_text": {"type": "string"},
                "organization_id": {"type": "string"},
            },
        },
    },
    {
        "name": "draft_linkedin_job_post",
        "description": "Generate an AI-formatted LinkedIn hiring announcement from a job_id or role details.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "title": {"type": "string"},
                "description": {"type": "string", "default": ""},
                "required_skills": {"type": "array", "items": {"type": "string"}},
                "optional_skills": {"type": "array", "items": {"type": "string"}},
                "experience_range": {"type": "string", "default": "1-3 years"},
                "education_requirement": {"type": "string", "default": "B.Tech or equivalent"},
                "use_ai": {"type": "boolean", "default": True},
                "organization_id": {"type": "string"},
            },
        },
    },
    {
        "name": "publish_linkedin_post",
        "description": "Publish an Email AI Talent job opening to the connected LinkedIn profile via w_member_social.",
        "inputSchema": {
            "type": "object",
            "required": ["job_id"],
            "properties": {
                "job_id": {"type": "string"},
                "text": {"type": "string"},
                "organization_id": {"type": "string"},
                "user_id": {"type": "string"},
            },
        },
    },
]


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    org_id = str(arguments.get("organization_id") or settings.DEFAULT_ORG_ID)

    if name == "list_talent_jobs":
        include_archived = bool(arguments.get("include_archived", True))
        return {"jobs": list_jobs(org_id, include_archived=include_archived)}

    if name == "create_talent_job":
        payload = RecruitmentJobPayload(
            title=str(arguments["title"]),
            description=str(arguments.get("description") or ""),
            required_skills=[str(s) for s in (arguments.get("required_skills") or [])],
            optional_skills=[str(s) for s in (arguments.get("optional_skills") or [])],
            experience_range=str(arguments.get("experience_range") or "1-3 years"),
            min_experience_years=float(arguments.get("min_experience_years", 1.0)),
            education_requirement=str(
                arguments.get("education_requirement") or "B.Tech or equivalent"
            ),
            weights=RubricWeights(),
            post_to_linkedin=bool(arguments.get("post_to_linkedin", False)),
            linkedin_post_text=arguments.get("linkedin_post_text"),
        )
        return create_job(org_id, str(arguments.get("user_id") or "mcp_developer"), payload)

    if name == "draft_linkedin_job_post":
        job_id = str(arguments.get("job_id") or "").strip()
        if job_id:
            init_db()
            with get_db() as db:
                job = (
                    db.query(RecruitmentJob)
                    .filter(
                        RecruitmentJob.id == job_id,
                        RecruitmentJob.organization_id == org_id,
                    )
                    .one_or_none()
                )
                if not job:
                    raise LookupError(f"Job not found: {job_id}")
                payload = RecruitmentJobPayload(
                    title=job.title,
                    description=job.description,
                    required_skills=job.required_skills or [],
                    optional_skills=job.optional_skills or [],
                    experience_range=job.experience_range,
                    min_experience_years=job.min_experience_years,
                    education_requirement=job.education_requirement,
                )
        else:
            payload = RecruitmentJobPayload(
                title=str(arguments.get("title") or "Open Role"),
                description=str(arguments.get("description") or ""),
                required_skills=[str(s) for s in (arguments.get("required_skills") or ["General"])],
                optional_skills=[str(s) for s in (arguments.get("optional_skills") or [])],
                experience_range=str(arguments.get("experience_range") or "1-3 years"),
                education_requirement=str(
                    arguments.get("education_requirement") or "B.Tech or equivalent"
                ),
            )
        return draft_linkedin_job_post(payload, use_ai=bool(arguments.get("use_ai", True)))

    if name == "publish_linkedin_post":
        return publish_job_to_linkedin(
            organization_id=org_id,
            user_id=arguments.get("user_id"),
            job_id=str(arguments["job_id"]),
            custom_text=arguments.get("text"),
        )

    raise ValueError(f"Unknown MCP tool: {name}")


def handle_mcp_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP request and return the response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    try:
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": MCP_TOOLS}
        elif method == "tools/call":
            tool_name = str(params.get("name") or "")
            args = params.get("arguments") or {}
            tool_out = _call_tool(tool_name, args)
            result = {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(tool_out, indent=2, default=str),
                    }
                ],
                "isError": False,
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        if method == "tools/call":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def main() -> None:
    """Run line-delimited JSON-RPC 2.0 MCP stdio loop."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_mcp_request(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
