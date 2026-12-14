"""CLIPIT workspace library: creator profiles, caption templates, campaign workspaces and the optional
Paperclip health check. Split out of clipper.dashboard, which re-exports these names for its HTTP routes."""
import json
import math
import os
import secrets
import threading
import urllib.error
import urllib.request
from urllib.parse import urlparse

from clipper import campaign_discovery
from clipper.cli import CLIPS_DIR
from clipper.jobs import now, read_json, write_json
from clipper.styles import BUILTIN_TEMPLATES, template_by_id, validate_custom_template

CREATORS_FILE = CLIPS_DIR / "creators.json"
TEMPLATES_FILE = CLIPS_DIR / "templates.json"
CAMPAIGNS_FILE = CLIPS_DIR / "campaigns.json"
# One lock for every workspace file write, shared with clipper.dashboard.
_lock = threading.Lock()


class BadRequest(Exception):
    pass


def _text(body: dict, key: str, limit: int = 300, required: bool = False) -> str:
    value = str(body.get(key) or "").strip()[:limit]
    if required and not value:
        raise BadRequest(f"{key} is required")
    return value


def load_custom_templates() -> list[dict]:
    value = read_json(TEMPLATES_FILE, [])
    return value if isinstance(value, list) else []


def list_templates() -> list[dict]:
    return BUILTIN_TEMPLATES + load_custom_templates()


def _template(template_id: str) -> dict:
    try:
        return template_by_id(template_id, load_custom_templates())
    except ValueError as error:
        raise BadRequest(str(error)) from error


def save_template(body: dict) -> dict:
    try:
        template = validate_custom_template(body)
    except ValueError as error:
        raise BadRequest(str(error)) from error
    with _lock:
        templates = [item for item in load_custom_templates() if item.get("id") != template["id"]]
        templates.append(template)
        write_json(TEMPLATES_FILE, templates)
    return template


def delete_template(body: dict) -> None:
    template_id = _text(body, "id", 40, required=True)
    if template_id in {item["id"] for item in BUILTIN_TEMPLATES}:
        raise BadRequest("Built-in styles cannot be deleted")
    with _lock:
        templates = [item for item in load_custom_templates() if item.get("id") != template_id]
        write_json(TEMPLATES_FILE, templates)


def _url(body: dict, key: str = "url") -> str:
    value = _text(body, key, 500, required=True)
    if urlparse(value).scheme not in ("http", "https") or not urlparse(value).netloc:
        raise BadRequest(f"{key} must be an http(s) link")
    return value


def _paperclip_base_url(value: str) -> str:
    if len(value) > 300:
        raise BadRequest("Paperclip URL is too long")
    try:
        parsed = urlparse(value)
    except ValueError as error:
        raise BadRequest("Paperclip URL is invalid") from error
    if (
        parsed.scheme not in ("http", "https")
        or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise BadRequest("Paperclip must use a local HTTP(S) URL without credentials or a path")
    try:
        parsed.port
    except ValueError as error:
        raise BadRequest("Paperclip URL has an invalid port") from error
    return f"{parsed.scheme}://{parsed.netloc}"


def paperclip_health_status(value: str) -> dict:
    base_url = _paperclip_base_url(value)
    request = urllib.request.Request(
        f"{base_url}/api/health",
        headers={"Accept": "application/json"},
    )

    class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, new_url):
            return None

    try:
        with urllib.request.build_opener(NoRedirectHandler()).open(request, timeout=3) as response:
            status_code = response.status
    except urllib.error.HTTPError as error:
        status_code = error.code
        error.close()
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"reachable": False, "status": "unreachable"}

    if status_code in (401, 403):
        return {"reachable": True, "status": "authentication_required", "http_status": status_code}
    if 300 <= status_code < 400:
        return {"reachable": True, "status": "redirected", "http_status": status_code}
    return {
        "reachable": True,
        "status": "responded" if 200 <= status_code < 300 else "http_error",
        "http_status": status_code,
    }

def _int(body: dict, key: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(body.get(key, default))))
    except (TypeError, ValueError):
        raise BadRequest(f"{key} must be a number")


def _caption_settings(body: dict) -> tuple[bool, str]:
    value = body.get("captions", True)
    if isinstance(value, bool):
        enabled = value
    elif isinstance(value, str) and value.lower() in {"true", "1", "yes", "on"}:
        enabled = True
    elif isinstance(value, str) and value.lower() in {"false", "0", "no", "off"}:
        enabled = False
    else:
        raise BadRequest("captions must be a boolean")
    style = _text(body, "caption_style", 20) or "karaoke"
    if style not in {"karaoke", "clean"}:
        raise BadRequest("caption_style must be karaoke or clean")
    return enabled, style


# ── creators ────────────────────────────────────────────────────────────────

def load_creators() -> list:
    return read_json(CREATORS_FILE, [])


def save_creator(body: dict) -> dict:
    platforms = body.get("platforms", [])
    if not isinstance(platforms, list) or any(
        not isinstance(item, str) or item not in {"youtube", "instagram", "facebook", "x", "tiktok"}
        for item in platforms
    ):
        raise BadRequest("creator platforms must be supported platform names")
    creator = {
        "id": _text(body, "id", 20) or secrets.token_hex(4),
        "name": _text(body, "name", 100, required=True),
        "channel_url": _url(body, "channel_url"),
        "permission": _text(body, "permission", 300, required=True),
        "niche": _text(body, "niche", 100),
        "template_id": _text(body, "template_id", 40) or "classic",
        "platforms": list(dict.fromkeys(platforms)),
        "daily_cap": _int(body, "daily_cap", 0, 0, 100),
        "spacing_minutes": _int(body, "spacing_minutes", 0, 0, 10080),
    }
    _template(creator["template_id"])
    with _lock:
        creators = [c for c in load_creators() if c["id"] != creator["id"]] + [creator]
        CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        write_json(CREATORS_FILE, creators)
    return creator


def delete_creator(creator_id: str) -> None:
    with _lock:
        write_json(CREATORS_FILE, [c for c in load_creators() if c["id"] != creator_id])


def load_campaigns() -> list[dict]:
    value = read_json(CAMPAIGNS_FILE, [])
    return value if isinstance(value, list) else []


def save_campaign(body: dict) -> dict:
    platforms = body.get("platforms", [])
    creator_ids = body.get("creator_ids", [])
    if not isinstance(platforms, list) or any(
        not isinstance(item, str) or item not in {"youtube", "instagram", "facebook", "x", "tiktok"}
        for item in platforms
    ):
        raise BadRequest("campaign platforms must be supported platform names")
    if not isinstance(creator_ids, list) or any(not isinstance(item, str) for item in creator_ids):
        raise BadRequest("creator_ids must be a list of creator IDs")
    external_url = _text(body, "campaign_url", 500)
    if external_url:
        external_url = _url({"campaign_url": external_url}, "campaign_url")
    template_id = _text(body, "template_id", 40) or "classic"
    _template(template_id)
    auto_post = body.get("auto_post", False)
    if not isinstance(auto_post, bool):
        raise BadRequest("auto_post must be a boolean")
    source_id = _text(body, "source_id", 64)
    category = _text(body, "category", 20)
    if category not in {"", "clipping", "ugc"}:
        raise BadRequest("campaign category must be clipping or ugc")
    payout_type = _text(body, "payout_type", 20)
    if payout_type not in {"", "cpm", "pool"}:
        raise BadRequest("campaign payout_type must be cpm or pool")
    provider_platforms = body.get("provider_platforms", [])
    supported_provider_platforms = {
        "youtube", "instagram", "facebook", "x", "tiktok", "snapchat", "twitch", "kick"
    }
    if not isinstance(provider_platforms, list) or any(
        not isinstance(item, str) or item not in supported_provider_platforms
        for item in provider_platforms
    ):
        raise BadRequest("provider_platforms must contain supported platform names")
    verified = body.get("verified", False)
    requires_application = body.get("requires_application", False)
    if not isinstance(verified, bool) or not isinstance(requires_application, bool):
        raise BadRequest("campaign verification and application flags must be booleans")

    def amount(key):
        raw = body.get(key, 0)
        try:
            value = float(raw or 0)
        except (TypeError, ValueError) as error:
            raise BadRequest(f"{key} must be a non-negative number") from error
        if not math.isfinite(value) or value < 0 or value > 1_000_000_000_000:
            raise BadRequest(f"{key} must be a non-negative number")
        return round(value, 2)

    campaign = {
        "id": _text(body, "id", 20) or secrets.token_hex(4),
        "source_id": source_id,
        "name": _text(body, "name", 100, required=True),
        "provider": _text(body, "provider", 100),
        "category": category,
        "campaign_url": external_url,
        "description": _text(body, "description", 2000),
        "payout_type": payout_type,
        "payout_rate": amount("payout_rate"),
        "budget_total": amount("budget_total"),
        "budget_spent": amount("budget_spent"),
        "budget_available": amount("budget_available"),
        "creator_count": _int(body, "creator_count", 0, 0, 10_000_000),
        "provider_platforms": list(dict.fromkeys(provider_platforms)),
        "verified": verified,
        "requires_application": requires_application,
        "creator_ids": list(dict.fromkeys(creator_ids)),
        "platforms": list(dict.fromkeys(platforms)),
        "template_id": template_id,
        "spacing_minutes": _int(body, "spacing_minutes", 60, 0, 10080),
        "daily_cap": _int(body, "daily_cap", 3, 1, 100),
        "auto_post": auto_post,
        "status": _text(body, "status", 20) or "active",
        "updated_at": now(),
    }
    if campaign["status"] not in {"active", "paused"}:
        raise BadRequest("campaign status must be active or paused")
    with _lock:
        stored_campaigns = load_campaigns()
        if source_id and not _text(body, "id", 20):
            existing = next(
                (
                    item
                    for item in stored_campaigns
                    if item.get("source_id") == source_id
                    and item.get("provider") == campaign["provider"]
                ),
                None,
            )
            if existing:
                return existing
        campaigns = [item for item in stored_campaigns if item.get("id") != campaign["id"]]
        campaigns.append(campaign)
        write_json(CAMPAIGNS_FILE, campaigns)
    return campaign


def delete_campaign(campaign_id: str) -> None:
    with _lock:
        write_json(CAMPAIGNS_FILE, [item for item in load_campaigns() if item.get("id") != campaign_id])


def discover_campaigns(force_refresh: bool = False) -> dict:
    try:
        discovery = campaign_discovery.discover_public_campaigns(force_refresh)
    except campaign_discovery.CampaignDiscoveryError as error:
        raise BadRequest(f"Content Rewards discovery failed: {error}") from error

    feed_url = os.getenv("CLIPPER_CAMPAIGN_FEED_URL", "").strip()
    if not feed_url:
        return discovery
    parsed = urlparse(feed_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query:
        raise BadRequest("Campaign discovery feed must be an HTTPS URL without embedded credentials or query parameters")
    headers = {"Accept": "application/json"}
    token = os.getenv("CLIPPER_CAMPAIGN_FEED_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(feed_url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status != 200:
                raise BadRequest(f"Campaign provider returned HTTP {response.status}")
            payload = response.read(1_000_001)
        if len(payload) > 1_000_000:
            raise BadRequest("Campaign discovery response exceeded 1 MB")
        data = json.loads(payload)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise BadRequest(f"Could not load campaign discovery feed: {error}") from error
    items = data.get("campaigns") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise BadRequest("Campaign feed must be a JSON list or an object with a campaigns list")
    campaigns = list(discovery["campaigns"])
    public_count = len(campaigns)
    for item in items[:100]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("campaign_url") or item.get("url") or "")
        try:
            if not url:
                continue
            _url({"url": url})
        except BadRequest:
            continue
        campaigns.append({
            "source_id": "",
            "category": "",
            "name": _text(item, "name", 100),
            "provider": _text(item, "provider", 100),
            "campaign_url": url,
            "description": _text(item, "description", 2000),
        })
    discovery["campaigns"] = campaigns
    discovery["message"] += f" Loaded {len(campaigns) - public_count} custom feed campaign(s)."
    return discovery
