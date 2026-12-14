"""Public campaign listings from Content Rewards."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
import re
import threading
import time
import urllib.error
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import UUID


_PAGES = {
    "clipping": "https://contentrewards.com/c/discover/clipping",
    "ugc": "https://contentrewards.com/c/discover/ugc",
}
_CAMPAIGN_PAGE = "https://contentrewards.com/c/campaigns/"
_MAX_PAGE_BYTES = 5 * 1024 * 1024
_MAX_CAMPAIGNS = 200
_CACHE_SECONDS = 10 * 60
_FLIGHT_PUSH = re.compile(r"self\.__next_f\.push\(\[\s*1\s*,")
_CAMPAIGN_ARRAY = re.compile(r'"campaigns"\s*:\s*(\[)')
_PLATFORM_NAMES = {
    "facebook": "facebook",
    "instagram": "instagram",
    "ig": "instagram",
    "kick": "kick",
    "snapchat": "snapchat",
    "tiktok": "tiktok",
    "twitter": "x",
    "x": "x",
    "youtube": "youtube",
    "youtube shorts": "youtube",
}
_cache_lock = threading.Lock()
_cache = {"campaigns": [], "checked_at": None, "expires_at": 0.0}


class CampaignDiscoveryError(Exception):
    """Raised when no public campaign listing could be loaded."""


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _flight_text(page_html):
    decoder = json.JSONDecoder()
    chunks = []
    for match in _FLIGHT_PUSH.finditer(page_html):
        try:
            value, _ = decoder.raw_decode(page_html, match.end())
        except json.JSONDecodeError:
            continue
        if isinstance(value, str):
            chunks.append(value)
    return "\n".join(chunks)


def _campaign_arrays(serialized):
    decoder = json.JSONDecoder()
    arrays = []
    for match in _CAMPAIGN_ARRAY.finditer(serialized):
        try:
            value, _ = decoder.raw_decode(serialized, match.start(1))
        except json.JSONDecodeError:
            continue
        if isinstance(value, list):
            arrays.append(value)
    return arrays


def _is_active(item):
    status = str(item.get("status") or item.get("state") or "").strip().lower()
    if status in {"closed", "completed", "ended", "expired", "paused"}:
        return False
    if item.get("isActive") is False or item.get("isLive") is False:
        return False
    now_ms = time.time() * 1000
    opens_at = _number(item.get("opensAtMs"))
    ends_at = _number(item.get("endsAtMs"))
    if opens_at is not None and opens_at > now_ms:
        return False
    if ends_at is not None and ends_at < now_ms:
        return False
    available = _number(item.get("availableBudgetRaw"))
    if available is not None and available <= 0:
        return False
    return True


def _normalize_campaign(item, category):
    if not isinstance(item, dict) or not _is_active(item):
        return None
    try:
        campaign_id = str(UUID(str(item.get("id", ""))))
    except (ValueError, AttributeError, TypeError):
        return None

    raw_type = str(item.get("type") or "").strip().lower()
    payout_type = "cpm" if raw_type == "cpm" else "pool"
    platforms = item.get("platforms")
    if not isinstance(platforms, list):
        platforms = []
    normalized_platforms = []
    for platform in platforms[:20]:
        name = _PLATFORM_NAMES.get(str(platform).strip().lower())
        if name and name not in normalized_platforms:
            normalized_platforms.append(name)

    thumbnail = _text(item.get("thumbnail"), 1000)
    thumbnail_url = urlparse(thumbnail)
    if (
        thumbnail_url.scheme != "https"
        or thumbnail_url.hostname not in {"crusercontent.com", "cdn.contentrewards.com"}
        or thumbnail_url.username
        or thumbnail_url.password
    ):
        thumbnail = ""

    def amount(key):
        value = _number(item.get(key))
        return round(value, 2) if value is not None and value >= 0 else None

    launched_at = _number(item.get("launchedAtMs"))
    return {
        "source_id": campaign_id,
        "name": _text(item.get("title") or item.get("name"), 160) or "Campaign",
        "provider": "Content Rewards",
        "category": category,
        "categories": [category],
        "campaign_url": _CAMPAIGN_PAGE + campaign_id,
        "description": _text(item.get("description"), 2000),
        "brand": _text(item.get("brand"), 120),
        "payout_type": payout_type,
        "payout_rate": amount("payoutSortRaw") if payout_type == "cpm" else None,
        "budget_total": amount("budgetTotalRaw"),
        "budget_spent": amount("budgetSpentRaw"),
        "budget_available": amount("availableBudgetRaw"),
        "creator_count": int(_number(item.get("creatorCountRaw")) or 0),
        "provider_platforms": normalized_platforms,
        "verified": item.get("isVerified") is True,
        "requires_application": item.get("requiresApplication") is True,
        "thumbnail": thumbnail,
        "launched_at_ms": int(launched_at) if launched_at is not None else None,
    }


def parse_listing_html(page_html, category):
    """Extract validated campaign records from a public listing page."""
    if category not in _PAGES:
        raise ValueError(f"Unsupported Content Rewards listing category: {category}")
    serialized = _flight_text(page_html)
    campaigns = []
    seen = set()
    for array in _campaign_arrays(serialized):
        for item in array:
            campaign = _normalize_campaign(item, category)
            if campaign and campaign["source_id"] not in seen:
                seen.add(campaign["source_id"])
                campaigns.append(campaign)
                if len(campaigns) >= _MAX_CAMPAIGNS:
                    return campaigns
    if not campaigns:
        raise CampaignDiscoveryError(
            f"The public {category} listing did not contain readable campaign data"
        )
    return campaigns


def _fetch_page(category, page_url):
    request = Request(
        page_url,
        headers={
            "Accept": "text/html",
            "User-Agent": "CLIPIT campaign directory",
        },
    )
    with urlopen(request, timeout=15) as response:
        final_url = urlparse(response.geturl())
        if (
            response.status != 200
            or final_url.scheme != "https"
            or final_url.hostname not in {"contentrewards.com", "www.contentrewards.com"}
        ):
            raise CampaignDiscoveryError(
                f"Content Rewards returned an unexpected response for {category}"
            )
        content = response.read(_MAX_PAGE_BYTES + 1)
    if len(content) > _MAX_PAGE_BYTES:
        raise CampaignDiscoveryError(
            f"Content Rewards {category} listing exceeded the 5 MB limit"
        )
    return parse_listing_html(content.decode("utf-8", "replace"), category)


def discover_public_campaigns(force_refresh=False):
    """Return cached public listings, refreshing them on expiry or request."""
    now_monotonic = time.monotonic()
    with _cache_lock:
        if not force_refresh and _cache["campaigns"] and now_monotonic < _cache["expires_at"]:
            return {
                "configured": True,
                "campaigns": deepcopy(_cache["campaigns"]),
                "checked_at": _cache["checked_at"],
                "stale": False,
                "message": f"Loaded {len(_cache['campaigns'])} public Content Rewards campaign(s).",
            }

        results = {}
        failures = []
        with ThreadPoolExecutor(max_workers=len(_PAGES)) as executor:
            futures = {
                executor.submit(_fetch_page, category, page_url): category
                for category, page_url in _PAGES.items()
            }
            for future in as_completed(futures):
                category = futures[future]
                try:
                    results[category] = future.result()
                except (CampaignDiscoveryError, urllib.error.URLError, TimeoutError, OSError) as error:
                    failures.append(f"{category}: {error}")

        if not results:
            if _cache["campaigns"]:
                return {
                    "configured": True,
                    "campaigns": deepcopy(_cache["campaigns"]),
                    "checked_at": _cache["checked_at"],
                    "stale": True,
                    "message": "Live refresh failed; showing the last successful listings. "
                    + "; ".join(failures),
                }
            raise CampaignDiscoveryError("; ".join(failures) or "No listing pages were available")

        fresh_campaigns = []
        for category in _PAGES:
            fresh_campaigns.extend(results.get(category, []))
        stale_campaigns = []
        updated_categories = set(results)
        for campaign in _cache["campaigns"]:
            memberships = campaign.get("categories") or [campaign["category"]]
            remaining_memberships = [
                category for category in memberships if category not in updated_categories
            ]
            if remaining_memberships:
                stale_campaign = deepcopy(campaign)
                stale_campaign["categories"] = remaining_memberships
                stale_campaign["category"] = remaining_memberships[0]
                stale_campaigns.append(stale_campaign)

        unique_campaigns = []
        campaigns_by_id = {}
        for campaign in fresh_campaigns + stale_campaigns:
            existing = campaigns_by_id.get(campaign["source_id"])
            if existing is None:
                normalized = deepcopy(campaign)
                normalized["categories"] = list(
                    dict.fromkeys(campaign.get("categories") or [campaign["category"]])
                )
                campaigns_by_id[campaign["source_id"]] = normalized
                unique_campaigns.append(normalized)
            else:
                memberships = campaign.get("categories") or [campaign["category"]]
                existing["categories"] = list(dict.fromkeys(existing["categories"] + memberships))

        checked_at = datetime.now(timezone.utc).isoformat()
        _cache.update(
            campaigns=unique_campaigns[:_MAX_CAMPAIGNS],
            checked_at=checked_at,
            expires_at=time.monotonic() + _CACHE_SECONDS,
        )
        message = f"Loaded {len(_cache['campaigns'])} public Content Rewards campaign(s)."
        if failures:
            message += " Some listings could not be refreshed: " + "; ".join(failures)
        return {
            "configured": True,
            "campaigns": deepcopy(_cache["campaigns"]),
            "checked_at": checked_at,
            "stale": False,
            "message": message,
        }
