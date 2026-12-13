from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.config import Settings


API_BASE = "https://api.cron-job.org"
JOB_TITLE = "Professor Marketer Bot · Vercel Worker"


def _worker_url(config: Settings) -> str:
    configured = config.telegram_webapp_url.strip()
    parsed = urlsplit(configured)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Set TELEGRAM_WEBAPP_URL to the public HTTPS Vercel app before configuring cron-job.org.")
    base_url = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    return f"{base_url}/api/cron/run"


def _job_payload(config: Settings) -> dict[str, Any]:
    worker_secret = config.cron_secret.get_secret_value().strip()
    if not worker_secret:
        raise ValueError("Set CRON_SECRET in Vercel first. The external schedule uses it to authenticate every worker request.")
    return {
        "enabled": True,
        "title": JOB_TITLE,
        "url": _worker_url(config),
        "saveResponses": False,
        "requestTimeout": 60,
        "redirectSuccess": False,
        "extendedData": {
            "headers": {
                "Authorization": f"Bearer {worker_secret}",
                "Accept": "application/json",
            },
            "body": "",
        },
        "schedule": {
            "timezone": "UTC",
            "expiresAt": 0,
            "hours": [-1],
            "mdays": [-1],
            "minutes": [-1],
            "months": [-1],
            "wdays": [-1],
        },
        "requestMethod": 0,
    }


def _api_headers(config: Settings) -> dict[str, str]:
    key = config.cron_job_org_api_key.get_secret_value().strip()
    if not key:
        raise ValueError("Set CRON_JOB_ORG_API_KEY in Vercel to connect the external scheduler.")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}


async def _request(client: httpx.AsyncClient, method: str, path: str, *, headers: dict[str, str], json: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        response = await client.request(method, f"{API_BASE}{path}", headers=headers, json=json)
    except httpx.TimeoutException as exc:
        raise RuntimeError("cron-job.org did not respond in time. Try the scheduler setup again.") from exc
    except httpx.RequestError as exc:
        raise RuntimeError("Could not reach cron-job.org. Check its service status and try again.") from exc

    if response.status_code == 401:
        raise ValueError("cron-job.org rejected CRON_JOB_ORG_API_KEY. Check the key in Vercel.")
    if response.status_code == 403:
        raise ValueError("cron-job.org denied the API request. Check whether the API key has an IP allowlist.")
    if response.status_code == 429:
        raise ValueError("cron-job.org API limit reached. Wait a minute before trying again.")
    if response.status_code >= 400:
        raise RuntimeError(f"cron-job.org could not configure the scheduler (HTTP {response.status_code}).")
    if not response.content:
        return {}
    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError("cron-job.org returned an invalid response.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("cron-job.org returned an unexpected response.")
    return result


async def ensure_cron_job(config: Settings) -> dict[str, Any]:
    """Create or update the single every-minute job that invokes the guarded Vercel worker."""
    headers = _api_headers(config)
    desired = _job_payload(config)
    target_url = str(desired["url"]).rstrip("/")
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        listing = await _request(client, "GET", "/jobs", headers=headers)
        if listing.get("someFailed"):
            raise RuntimeError("cron-job.org returned an incomplete job list, so the bot avoided creating a duplicate.")
        jobs = listing.get("jobs")
        if not isinstance(jobs, list):
            raise RuntimeError("cron-job.org returned an invalid job list.")
        existing = next((
            job for job in jobs
            if isinstance(job, dict)
            and job.get("title") == JOB_TITLE
            and str(job.get("url", "")).rstrip("/") == target_url
            and isinstance(job.get("jobId"), int)
        ), None)
        if existing:
            job_id = int(existing["jobId"])
            await _request(client, "PATCH", f"/jobs/{job_id}", headers=headers, json={"job": desired})
            action = "updated"
        else:
            created = await _request(client, "PUT", "/jobs", headers=headers, json={"job": desired})
            try:
                job_id = int(created["jobId"])
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError("cron-job.org accepted the job but did not return its job ID.") from exc
            action = "created"
    return {"job_id": job_id, "action": action, "title": JOB_TITLE, "url": target_url, "interval": "every minute"}
