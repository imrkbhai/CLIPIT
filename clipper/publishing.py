"""Publish approved Clip Studio videos through official platform APIs."""
import json
import os
import re
import secrets
import threading
import time
import math
import mimetypes
from pathlib import Path
from urllib.parse import urlencode, urlparse

import requests

from clipper.cli import CLIPS_DIR
from clipper.download import ROOT

YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
YOUTUBE_TOKEN = CLIPS_DIR / ".publishing" / "youtube-token.json"
INSTAGRAM_TOKEN = CLIPS_DIR / ".publishing" / "instagram-token.json"
REQUEST_TIMEOUT = (20, 180)
POLL_TIMEOUT = 300
X_CHUNK_SIZE = 4 * 1024 * 1024
TIKTOK_CHUNK_SIZE = 10 * 1024 * 1024
TRYPOST_TIMEOUT = (20, 180)
INSTAGRAM_OAUTH_SCOPES = (
    "instagram_basic,instagram_content_publish,pages_show_list,pages_read_engagement"
)
INSTAGRAM_CALLBACK_PATH = "/api/clipper/publishing/instagram/callback"
INSTAGRAM_TOKEN_REFRESH_WINDOW = 14 * 24 * 60 * 60
_youtube_connect_lock = threading.Lock()
_youtube_connect_thread: threading.Thread | None = None
_youtube_connect_state = {"state": "idle", "message": ""}
_instagram_oauth_lock = threading.Lock()
_instagram_oauth_state: dict | None = None


def _youtube_secret() -> Path:
    configured = Path(os.getenv("CLIPPER_YOUTUBE_CLIENT_SECRET", str(ROOT / "studio" / "client_secret.local.json")))
    return configured if configured.is_absolute() else ROOT / configured


def _meta_version() -> str:
    version = os.getenv("CLIPPER_META_GRAPH_VERSION", "v27.0")
    return version if re.fullmatch(r"v\d+\.\d+", version) else "v27.0"


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temporary, path)


def _youtube_connection_status() -> dict:
    secret = _youtube_secret()
    setup_ready = secret.is_file()
    if not setup_ready:
        return {
            "configured": False,
            "connected": False,
            "setup_ready": False,
            "message": "Add a Google Desktop OAuth client JSON to studio/client_secret.local.json",
        }
    if not YOUTUBE_TOKEN.is_file():
        return {
            "configured": False,
            "connected": False,
            "setup_ready": True,
            "message": "Ready to connect your YouTube account",
        }
    try:
        from google.oauth2.credentials import Credentials
        credentials = Credentials.from_authorized_user_file(str(YOUTUBE_TOKEN), YOUTUBE_SCOPES)
    except (ImportError, OSError, ValueError, json.JSONDecodeError) as error:
        return {
            "configured": False,
            "connected": False,
            "setup_ready": True,
            "message": f"Saved YouTube authorization could not be read: {error}",
        }
    connected = bool(credentials.valid or credentials.refresh_token)
    return {
        "configured": connected,
        "connected": connected,
        "setup_ready": True,
        "message": "YouTube connected; access tokens refresh automatically" if connected
        else "YouTube authorization expired; reconnect your account",
    }


def _instagram_redirect_uri() -> str:
    configured = os.getenv("CLIPPER_INSTAGRAM_REDIRECT_URI", "").strip()
    if configured:
        return configured
    return f"http://127.0.0.1:4173{INSTAGRAM_CALLBACK_PATH}"


def _instagram_account_data() -> tuple[dict | None, str | None]:
    if INSTAGRAM_TOKEN.is_file():
        try:
            data = json.loads(INSTAGRAM_TOKEN.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            return None, f"Saved Instagram authorization could not be read: {error}"
        if not isinstance(data, dict):
            return None, "Saved Instagram authorization has an invalid format"
        expiry = data.get("expires_at")
        if isinstance(expiry, (int, float)) and expiry <= time.time():
            return None, "Instagram authorization expired; reconnect your account"
        if not data.get("access_token") or not data.get("instagram_user_id"):
            return None, "Saved Instagram authorization is incomplete; reconnect your account"
        return data, None
    token = os.getenv("CLIPPER_META_ACCESS_TOKEN", "").strip()
    account_id = os.getenv("CLIPPER_INSTAGRAM_USER_ID", "").strip()
    if token and account_id:
        return {
            "access_token": token,
            "instagram_user_id": account_id,
            "username": "",
            "legacy_env": True,
        }, None
    return None, None


def _instagram_connection_status() -> dict:
    app_id = os.getenv("CLIPPER_META_APP_ID", "").strip()
    app_secret = os.getenv("CLIPPER_META_APP_SECRET", "").strip()
    setup_ready = bool(app_id and app_secret)
    account, error = _instagram_account_data()
    if error:
        return {
            "configured": False, "connected": False, "setup_ready": setup_ready,
            "redirect_uri": _instagram_redirect_uri(), "message": error,
        }
    if account:
        username = account.get("username")
        expiry = account.get("expires_at")
        expiring = isinstance(expiry, (int, float)) and expiry - time.time() < INSTAGRAM_TOKEN_REFRESH_WINDOW
        message = f"Connected to @{username}" if username else "Instagram connected"
        if expiring:
            message += "; token refresh is due soon"
        return {
            "configured": True, "connected": True, "setup_ready": setup_ready,
            "redirect_uri": _instagram_redirect_uri(), "message": message,
            "username": username or None,
        }
    return {
        "configured": False, "connected": False, "setup_ready": setup_ready,
        "redirect_uri": _instagram_redirect_uri(),
        "message": "Ready to connect Instagram" if setup_ready
        else "Add CLIPPER_META_APP_ID and CLIPPER_META_APP_SECRET to the local .env file",
    }


def publishing_status() -> dict:
    meta_token = bool(os.getenv("CLIPPER_META_ACCESS_TOKEN"))
    youtube = _youtube_connection_status()
    with _youtube_connect_lock:
        youtube.update({
            "oauth_state": _youtube_connect_state["state"],
            "connecting": _youtube_connect_state["state"] == "connecting",
        })
        if _youtube_connect_state["message"] and _youtube_connect_state["state"] != "idle":
            youtube["message"] = _youtube_connect_state["message"]
    return {
        "youtube": youtube,
        "instagram": _instagram_connection_status(),
        "facebook": {
            "configured": meta_token and bool(os.getenv("CLIPPER_FACEBOOK_PAGE_ID")),
            "message": "Ready" if meta_token and os.getenv("CLIPPER_FACEBOOK_PAGE_ID")
            else "Needs a Meta Page access token and Facebook Page ID",
        },
        "x": {
            "configured": bool(os.getenv("CLIPPER_X_USER_ACCESS_TOKEN")),
            "message": "Ready" if os.getenv("CLIPPER_X_USER_ACCESS_TOKEN")
            else "Needs an X user access token with media.write and tweet.write",
        },
        "tiktok": {
            "configured": bool(os.getenv("CLIPPER_TIKTOK_ACCESS_TOKEN")),
            "message": "Ready" if os.getenv("CLIPPER_TIKTOK_ACCESS_TOKEN")
            else "Set CLIPPER_TIKTOK_ACCESS_TOKEN from an approved TikTok Content Posting API app",
        },
    }


def _youtube_oauth_worker() -> None:
    global _youtube_connect_state
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(str(_youtube_secret()), YOUTUBE_SCOPES)
        credentials = flow.run_local_server(port=0, open_browser=True)
        _write_json(YOUTUBE_TOKEN, json.loads(credentials.to_json()))
        state = {"state": "connected", "message": "YouTube connected successfully"}
    except Exception as error:
        state = {"state": "failed", "message": f"YouTube connection failed: {str(error)[:300]}"}
    with _youtube_connect_lock:
        _youtube_connect_state = state


def start_youtube_oauth() -> dict:
    global _youtube_connect_thread, _youtube_connect_state
    if not _youtube_secret().is_file():
        raise RuntimeError("Add a Google Desktop OAuth client JSON to studio/client_secret.local.json first")
    with _youtube_connect_lock:
        if _youtube_connect_thread and _youtube_connect_thread.is_alive():
            return dict(_youtube_connect_state)
        _youtube_connect_state = {"state": "connecting", "message": "Complete Google sign-in in the browser window"}
        _youtube_connect_thread = threading.Thread(target=_youtube_oauth_worker, daemon=True)
        _youtube_connect_thread.start()
        return dict(_youtube_connect_state)


def _instagram_app_credentials() -> tuple[str, str]:
    app_id = os.getenv("CLIPPER_META_APP_ID", "").strip()
    app_secret = os.getenv("CLIPPER_META_APP_SECRET", "").strip()
    if not app_id or not app_secret:
        raise RuntimeError("Set CLIPPER_META_APP_ID and CLIPPER_META_APP_SECRET in the local .env file")
    return app_id, app_secret


def start_instagram_oauth() -> dict:
    global _instagram_oauth_state
    app_id, _ = _instagram_app_credentials()
    redirect_uri = _instagram_redirect_uri()
    parsed = urlparse(redirect_uri)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise RuntimeError("CLIPPER_INSTAGRAM_REDIRECT_URI must be a valid HTTP(S) URL")
    if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("Use HTTPS for a non-local Instagram OAuth redirect URI")
    state = secrets.token_urlsafe(32)
    with _instagram_oauth_lock:
        _instagram_oauth_state = {"state": state, "issued_at": time.time(), "redirect_uri": redirect_uri}
    query = {
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": INSTAGRAM_OAUTH_SCOPES,
        "state": state,
    }
    return {
        "authorization_url": f"https://www.facebook.com/{_meta_version()}/dialog/oauth?{urlencode(query)}",
        "redirect_uri": redirect_uri,
    }


def _consume_instagram_oauth_state(state: str) -> str:
    global _instagram_oauth_state
    with _instagram_oauth_lock:
        pending = _instagram_oauth_state
        _instagram_oauth_state = None
    if (not pending or not state or not secrets.compare_digest(pending["state"], state)
            or time.time() - pending["issued_at"] > 600):
        raise RuntimeError("Instagram authorization expired or failed state validation; try connecting again")
    return pending["redirect_uri"]


def finish_instagram_oauth(code: str, state: str, provider_error: str = "") -> dict:
    redirect_uri = _consume_instagram_oauth_state(state)
    if provider_error:
        raise RuntimeError("Instagram authorization was cancelled or denied")
    app_id, app_secret = _instagram_app_credentials()
    if not code:
        raise RuntimeError("Instagram authorization did not return a code")
    short_response = requests.get(_meta_url("oauth/access_token"), params={
        "client_id": app_id,
        "client_secret": app_secret,
        "redirect_uri": redirect_uri,
        "code": code,
    }, timeout=REQUEST_TIMEOUT)
    short_token = _json_response(short_response).get("access_token")
    if not short_token:
        raise RuntimeError("Meta did not return an Instagram access token")
    long_response = requests.get(_meta_url("oauth/access_token"), params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short_token,
    }, timeout=REQUEST_TIMEOUT)
    long_data = _json_response(long_response)
    user_token = long_data.get("access_token")
    if not user_token:
        raise RuntimeError("Meta could not exchange the short-lived token")
    pages = _meta_request("GET", "me/accounts", user_token, params={
        "fields": "id,name,access_token,instagram_business_account{id,username}",
    }).get("data", [])
    accounts = [
        (page, page.get("instagram_business_account"))
        for page in pages if isinstance(page, dict)
        and isinstance(page.get("instagram_business_account"), dict)
        and page.get("access_token")
    ] if isinstance(pages, list) else []
    if not accounts:
        raise RuntimeError("No Instagram Professional account linked to an authorized Facebook Page was found")
    if len(accounts) > 1:
        raise RuntimeError("More than one Instagram Professional account is linked. Connect only one account at a time.")
    page, instagram_account = accounts[0]
    expires_in = long_data.get("expires_in")
    data = {
        "access_token": page["access_token"],
        "user_access_token": user_token,
        "instagram_user_id": str(instagram_account["id"]),
        "username": str(instagram_account.get("username") or ""),
        "page_id": str(page["id"]),
        "page_name": str(page.get("name") or ""),
        "expires_at": time.time() + int(expires_in) if expires_in else None,
    }
    _write_json(INSTAGRAM_TOKEN, data)
    return {"connected": True, "username": data["username"]}


def _trypost_settings() -> tuple[str, str, str]:
    base_url = os.getenv("CLIPPER_TRYPOST_URL", "").strip().rstrip("/")
    api_url = os.getenv("CLIPPER_TRYPOST_API_URL", "").strip().rstrip("/")
    api_key = os.getenv("CLIPPER_TRYPOST_API_KEY", "").strip()
    parsed = urlparse(base_url)
    if not base_url or not api_key:
        raise RuntimeError("Set CLIPPER_TRYPOST_URL and CLIPPER_TRYPOST_API_KEY in .env")
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
        raise RuntimeError("CLIPPER_TRYPOST_URL must be an http(s) URL without credentials")
    if not api_url:
        api_url = f"{base_url}/api"
    parsed_api = urlparse(api_url)
    if (parsed_api.scheme not in ("http", "https") or not parsed_api.netloc
            or parsed_api.username or parsed_api.password or parsed_api.query or parsed_api.fragment):
        raise RuntimeError("CLIPPER_TRYPOST_API_URL must be an http(s) API URL without credentials or query parameters")
    return base_url, api_key, api_url


def _trypost_response(response) -> dict:
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not response.ok:
        message = data.get("message") if isinstance(data, dict) else None
        errors = data.get("errors") if isinstance(data, dict) else None
        if not message and isinstance(errors, dict):
            message = next((str(value[0]) for value in errors.values()
                            if isinstance(value, list) and value), None)
        raise RuntimeError(f"TryPost HTTP {response.status_code}: {message or response.text[:400] or 'Request failed'}")
    if not isinstance(data, dict):
        raise RuntimeError("TryPost returned an unexpected response")
    return data


def trypost_accounts() -> list[dict]:
    _, api_key, api_url = _trypost_settings()
    headers = {"Authorization": f"Bearer {api_key}"}
    accounts = []
    page = 1
    while page <= 50:
        response = requests.get(f"{api_url}/social-accounts", headers=headers,
                                params={"page": page}, timeout=TRYPOST_TIMEOUT)
        data = _trypost_response(response)
        page_data = data.get("data", [])
        if not isinstance(page_data, list):
            raise RuntimeError("TryPost returned an unexpected social accounts response")
        accounts.extend(account for account in page_data
                        if isinstance(account, dict) and account.get("id"))
        meta = data.get("meta")
        last_page = meta.get("last_page", page) if isinstance(meta, dict) else page
        if page >= int(last_page):
            break
        page += 1
    return accounts


def trypost_status() -> dict:
    base_url = os.getenv("CLIPPER_TRYPOST_URL", "").strip().rstrip("/")
    if not os.getenv("CLIPPER_TRYPOST_API_KEY", "").strip() or not base_url:
        return {"configured": False, "connected": False, "url": base_url,
                "message": "Set CLIPPER_TRYPOST_URL and CLIPPER_TRYPOST_API_KEY in .env", "accounts": []}
    try:
        supported = {"youtube", "instagram", "facebook", "x", "tiktok"}
        accounts = [account for account in trypost_accounts()
                    if str(account.get("platform", "")).lower() in supported]
        return {"configured": True, "connected": True, "url": base_url,
                "message": f"{len(accounts)} supported account(s) connected" if accounts
                else "TryPost is connected; connect supported social accounts in TryPost",
                "accounts": accounts}
    except Exception as error:
        return {"configured": True, "connected": False, "url": base_url,
                "message": str(error)[:400], "accounts": []}


def handoff_to_trypost(video: Path, title: str, caption: str, social_account_ids: list[str],
                       status: str = "draft", scheduled_at: str | None = None,
                       privacy: str = "public", media_format: str = "short",
                       scheduled_times: dict[str, str] | None = None,
                       content_types: dict[str, str] | None = None) -> dict:
    base_url, api_key, api_url = _trypost_settings()
    if status not in {"draft", "scheduled", "publishing"}:
        raise RuntimeError("TryPost status must be draft, scheduled, or publishing")
    if privacy not in {"private", "unlisted", "public"}:
        raise RuntimeError("YouTube privacy must be private, unlisted, or public")

    default_content_types = {
        "youtube": "youtube_short",
        "instagram": "instagram_reel",
        "facebook": "facebook_reel",
        "x": "x_post",
    }
    platform_content_types = {
        "youtube": {"youtube_short"},
        "instagram": {"instagram_reel", "instagram_feed"},
        "facebook": {"facebook_reel", "facebook_post"},
        "x": {"x_post"},
    }
    accounts = {str(item["id"]): item for item in trypost_accounts()
                if str(item.get("platform", "")).lower() in default_content_types}
    selected = list(dict.fromkeys(str(item) for item in social_account_ids if str(item) in accounts))
    if not selected:
        raise RuntimeError("Select at least one connected TryPost account")
    if len(selected) != len(set(str(item) for item in social_account_ids)):
        raise RuntimeError("One or more selected TryPost accounts are no longer connected")
    if media_format == "long" and any(accounts[item].get("platform") == "youtube" for item in selected):
        raise RuntimeError("TryPost currently supports YouTube Shorts only; remove the YouTube account or use direct YouTube publishing")
    selected_content_types = {}
    for account_id in selected:
        platform = str(accounts[account_id].get("platform", "")).lower()
        content_type = (content_types or {}).get(account_id, default_content_types[platform])
        if content_type not in platform_content_types[platform]:
            raise RuntimeError(f"Unsupported TryPost video format for {platform}")
        selected_content_types[account_id] = content_type
    account_schedules = {}
    if status == "scheduled":
        account_schedules = {
            account_id: (scheduled_times or {}).get(account_id) or scheduled_at
            for account_id in selected
        }
        if any(not value for value in account_schedules.values()):
            raise RuntimeError("Choose a publication time for every selected account")
    if not video.is_file():
        raise RuntimeError("The selected video file is missing")

    try:
        from requests_toolbelt.multipart.encoder import MultipartEncoder
    except ImportError as error:
        raise RuntimeError("Install Clip Studio requirements to upload videos to TryPost") from error

    headers = {"Authorization": f"Bearer {api_key}"}
    media_type = mimetypes.guess_type(video.name)[0] or "application/octet-stream"
    with video.open("rb") as media:
        upload = MultipartEncoder(fields={"media": (video.name, media, media_type)})
        response = requests.post(f"{api_url}/uploads", data=upload,
                                 headers={**headers, "Content-Type": upload.content_type}, timeout=TRYPOST_TIMEOUT)
        uploaded = _trypost_response(response)
    upload_data = uploaded.get("data", uploaded)
    upload_token = upload_data.get("upload_token") if isinstance(upload_data, dict) else None
    if not upload_token:
        raise RuntimeError("TryPost did not return a usable upload token")

    grouped_accounts: dict[str | None, list[str]] = {}
    for account_id in selected:
        group_key = account_schedules.get(account_id) if status == "scheduled" else None
        grouped_accounts.setdefault(group_key, []).append(account_id)

    destinations = []
    failures = []
    media_id = None
    groups = list(grouped_accounts.items())
    for group_index, (group_schedule, account_group) in enumerate(groups):
        body = {
            "status": status,
            "content": caption,
            "media": [{"id": media_id}] if media_id else [{"upload_token": upload_token}],
            "destinations": [],
        }
        for account_id in account_group:
            platform = str(accounts[account_id].get("platform", "")).lower()
            content_type = selected_content_types[account_id]
            destination = {
                "social_account_id": account_id,
                "content_type": content_type,
                "content": caption if platform == "youtube" else "\n\n".join(
                    part for part in (title, caption) if part
                ),
            }
            if platform == "youtube":
                destination["meta"] = {"title": title, "description": caption, "privacy_status": privacy}
            body["destinations"].append(destination)
        if status == "scheduled":
            body["scheduled_at"] = group_schedule
        try:
            response = requests.post(f"{api_url}/posts/batch", json=body,
                                     headers=headers, timeout=TRYPOST_TIMEOUT)
            created = _trypost_response(response)
            post_data = created.get("posts", created.get("data", []))
            if isinstance(post_data, dict):
                post_data = post_data.get("posts", [post_data])
            if not isinstance(post_data, list) or len(post_data) != len(account_group):
                raise RuntimeError("TryPost returned an unexpected batch response")
        except Exception as error:
            message = str(error)[:400]
            failures.extend({"account_id": account_id,
                             "platform": str(accounts[account_id].get("platform", "")).lower(),
                             "error": message}
                            for account_id in account_group)
            error_match = re.search(r"TryPost HTTP (\d{3})", message)
            if not error_match or int(error_match.group(1)) >= 500:
                for _, remaining in groups[group_index + 1:]:
                    failures.extend({"account_id": account_id,
                                     "platform": str(accounts[account_id].get("platform", "")).lower(),
                                     "error": "Stopped after an uncertain TryPost response; review TryPost before retrying."}
                                    for account_id in remaining)
                break
            continue

        for index, post in enumerate(post_data):
            account_id = account_group[index]
            platform = str(accounts[account_id].get("platform", "")).lower()
            destinations.append({
                "id": str(post["id"]),
                "account_id": account_id,
                "platform": platform,
                "content_type": body["destinations"][index]["content_type"],
                "scheduled_at": group_schedule,
            })
        if media_id is None and group_index < len(groups) - 1:
            first_post_media = post_data[0].get("media", [])
            if first_post_media and isinstance(first_post_media[0], dict):
                media_id = first_post_media[0].get("id")
            if not media_id:
                for _, remaining in groups[group_index + 1:]:
                    failures.extend({"account_id": account_id,
                                     "platform": str(accounts[account_id].get("platform", "")).lower(),
                                     "error": "TryPost did not return a reusable media ID; this destination was not submitted."}
                                    for account_id in remaining)
                break

    post_ids = [post["id"] for post in destinations]
    if not post_ids:
        details = "; ".join(dict.fromkeys(item["error"] for item in failures))
        raise RuntimeError(f"TryPost could not create any posts: {details or 'No post records returned'}")
    return {"url": base_url, "ids": post_ids, "destinations": destinations,
            "failures": failures, "status": status, "accounts": selected}


def _json_response(response) -> dict:
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not response.ok:
        error = data.get("error") or data
        message = error.get("message") or error.get("detail") or response.text[:500] or "Request failed"
        raise RuntimeError(f"HTTP {response.status_code}: {message}")
    return data


def _tiktok_response(response) -> dict:
    data = _json_response(response)
    error = data.get("error")
    if isinstance(error, dict) and error.get("code") not in (None, "", "ok"):
        raise RuntimeError(f"TikTok API: {error.get('message') or error.get('code')}")
    return data


def _meta_url(path: str) -> str:
    return f"https://graph.facebook.com/{_meta_version()}/{path.lstrip('/')}"


def _meta_request(method: str, path: str, token: str, **kwargs) -> dict:
    headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {token}"}
    response = requests.request(method, _meta_url(path), headers=headers,
                                timeout=REQUEST_TIMEOUT, **kwargs)
    return _json_response(response)


def _refresh_instagram_account(account: dict) -> dict:
    app_id, app_secret = _instagram_app_credentials()
    user_token = account.get("user_access_token")
    if not user_token:
        raise RuntimeError("Instagram token is expiring; reconnect your account to refresh it")
    response = requests.get(_meta_url("oauth/access_token"), params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": user_token,
    }, timeout=REQUEST_TIMEOUT)
    refreshed = _json_response(response)
    new_user_token = refreshed.get("access_token")
    if not new_user_token:
        raise RuntimeError("Meta could not refresh the Instagram authorization; reconnect your account")
    pages = _meta_request("GET", "me/accounts", new_user_token, params={
        "fields": "id,name,access_token,instagram_business_account{id,username}",
    }).get("data", [])
    page = next((item for item in pages if isinstance(item, dict)
                 and str(item.get("id")) == account.get("page_id")
                 and item.get("access_token")), None) if isinstance(pages, list) else None
    instagram_account = page.get("instagram_business_account") if page else None
    if not page or not isinstance(instagram_account, dict):
        raise RuntimeError("Meta no longer returns the connected Instagram Page; reconnect your account")
    account.update({
        "access_token": page["access_token"],
        "user_access_token": new_user_token,
        "instagram_user_id": str(instagram_account["id"]),
        "username": str(instagram_account.get("username") or ""),
        "page_name": str(page.get("name") or account.get("page_name") or ""),
        "expires_at": time.time() + int(refreshed["expires_in"]) if refreshed.get("expires_in") else None,
    })
    _write_json(INSTAGRAM_TOKEN, account)
    return account


def _instagram_credentials() -> tuple[str, str]:
    account, error = _instagram_account_data()
    if error:
        raise RuntimeError(error)
    if not account:
        raise RuntimeError("Connect an Instagram Professional account before publishing")
    if account.get("legacy_env"):
        return account["access_token"], account["instagram_user_id"]
    expiry = account.get("expires_at")
    if isinstance(expiry, (int, float)) and expiry - time.time() < INSTAGRAM_TOKEN_REFRESH_WINDOW:
        account = _refresh_instagram_account(account)
    return account["access_token"], account["instagram_user_id"]


def _wait_for_instagram(container_id: str, token: str) -> None:
    deadline = time.monotonic() + POLL_TIMEOUT
    while time.monotonic() < deadline:
        data = _meta_request("GET", container_id, token, params={"fields": "status_code"})
        state = data.get("status_code")
        if state == "FINISHED":
            return
        if state in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process this Reel ({state.lower()})")
        time.sleep(5)
    raise RuntimeError("Instagram Reel processing timed out; check the account and try again")


def _publish_instagram(video: Path, title: str, caption: str) -> dict:
    token, account_id = _instagram_credentials()
    text = "\n\n".join(part for part in (title, caption) if part).strip()
    container = _meta_request("POST", f"{account_id}/media", token, data={
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": text,
    })
    container_id = container.get("id")
    if not container_id:
        raise RuntimeError("Instagram did not return a Reel upload ID")

    upload_url = f"https://rupload.facebook.com/ig-api-upload/{_meta_version()}/{container_id}"
    with video.open("rb") as media:
        response = requests.post(upload_url, headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(video.stat().st_size),
            "Content-Type": "application/octet-stream",
        }, data=media, timeout=REQUEST_TIMEOUT)
    _json_response(response)
    _wait_for_instagram(container_id, token)
    result = _meta_request("POST", f"{account_id}/media_publish", token,
                           data={"creation_id": container_id})
    media_id = result.get("id")
    if not media_id:
        raise RuntimeError("Instagram did not return a published Reel ID")
    try:
        permalink = _meta_request("GET", media_id, token, params={"fields": "permalink"}).get("permalink")
    except RuntimeError:
        permalink = None
    return {"url": permalink or f"https://www.instagram.com/reels/{media_id}/", "id": media_id}


def _publish_facebook(video: Path, title: str, caption: str) -> dict:
    token = os.environ["CLIPPER_META_ACCESS_TOKEN"]
    page_id = os.environ["CLIPPER_FACEBOOK_PAGE_ID"]
    session = _meta_request("POST", f"{page_id}/video_reels", token,
                            data={"upload_phase": "start"})
    video_id, upload_url = session.get("video_id"), session.get("upload_url")
    if not video_id or not upload_url:
        raise RuntimeError("Facebook did not return a Reel upload session")
    upload_target = urlparse(upload_url)
    if upload_target.scheme != "https" or upload_target.hostname != "rupload.facebook.com":
        raise RuntimeError("Facebook returned an unexpected upload host")

    with video.open("rb") as media:
        response = requests.post(upload_url, headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(video.stat().st_size),
            "Content-Type": "application/octet-stream",
        }, data=media, timeout=REQUEST_TIMEOUT)
    _json_response(response)

    fields = {"video_id": video_id, "upload_phase": "finish", "video_state": "PUBLISHED"}
    if title:
        fields["title"] = title
    if caption:
        fields["description"] = caption
    _meta_request("POST", f"{page_id}/video_reels", token, data=fields)
    return {"url": f"https://www.facebook.com/reel/{video_id}", "id": video_id}


def _publish_x(video: Path, title: str, caption: str) -> dict:
    token = os.environ["CLIPPER_X_USER_ACCESS_TOKEN"]
    headers = {"Authorization": f"Bearer {token}"}
    size = video.stat().st_size
    initialized = _json_response(requests.post(
        "https://api.x.com/2/media/upload/initialize", headers=headers, json={
            "media_type": "video/mp4", "total_bytes": size, "media_category": "tweet_video",
        }, timeout=REQUEST_TIMEOUT,
    ))
    media_id = str((initialized.get("data") or {}).get("id") or "")
    if not media_id:
        raise RuntimeError("X did not return a video upload ID")

    with video.open("rb") as media:
        segment_index = 0
        while chunk := media.read(X_CHUNK_SIZE):
            _json_response(requests.post(
                f"https://api.x.com/2/media/upload/{media_id}/append",
                headers=headers, data={"segment_index": str(segment_index)},
                files={"media": (video.name, chunk, "application/octet-stream")},
                timeout=REQUEST_TIMEOUT,
            ))
            segment_index += 1

    finalized = _json_response(requests.post(
        f"https://api.x.com/2/media/upload/{media_id}/finalize",
        headers=headers, timeout=REQUEST_TIMEOUT,
    ))
    info = (finalized.get("data") or {}).get("processing_info") or {}
    deadline = time.monotonic() + POLL_TIMEOUT
    while info and info.get("state") not in ("succeeded", "failed"):
        if time.monotonic() >= deadline:
            raise RuntimeError("X video processing timed out; try again")
        time.sleep(max(1, min(int(info.get("check_after_secs", 2)), 10)))
        status = _json_response(requests.get(
            "https://api.x.com/2/media/upload", headers=headers,
            params={"command": "STATUS", "media_id": media_id}, timeout=REQUEST_TIMEOUT,
        ))
        info = (status.get("data") or {}).get("processing_info") or {}
    if info.get("state") == "failed":
        raise RuntimeError("X could not process this video")

    text = "\n\n".join(part for part in (title, caption) if part).strip()
    posted = _json_response(requests.post(
        "https://api.x.com/2/tweets", headers={**headers, "Content-Type": "application/json"},
        json={"text": text, "media": {"media_ids": [media_id]}}, timeout=REQUEST_TIMEOUT,
    ))
    post_id = str((posted.get("data") or {}).get("id") or "")
    if not post_id:
        raise RuntimeError("X did not return a published post ID")
    return {"url": f"https://x.com/i/status/{post_id}", "id": post_id}


def _publish_tiktok(video: Path, title: str, caption: str, privacy: str) -> dict:
    token = os.getenv("CLIPPER_TIKTOK_ACCESS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Set CLIPPER_TIKTOK_ACCESS_TOKEN from an approved TikTok Content Posting API app")
    size = video.stat().st_size
    if size <= 0:
        raise RuntimeError("The TikTok video file is empty")
    chunk_size = min(TIKTOK_CHUNK_SIZE, size)
    total_chunks = math.ceil(size / chunk_size)
    text = " ".join(part.strip() for part in (title, caption) if part and part.strip())[:2200]
    privacy_level = "SELF_ONLY" if privacy == "private" else "PUBLIC_TO_EVERYONE"
    response = requests.post(
        "https://open.tiktokapis.com/v2/post/publish/video/init/",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "post_info": {
                "title": text,
                "privacy_level": privacy_level,
                "disable_comment": False,
                "disable_duet": False,
                "disable_stitch": False,
                "video_cover_timestamp_ms": 0,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": size,
                "chunk_size": chunk_size,
                "total_chunk_count": total_chunks,
            },
        },
        timeout=REQUEST_TIMEOUT,
    )
    result = _tiktok_response(response)
    data = result.get("data") or {}
    upload_url, publish_id = data.get("upload_url"), data.get("publish_id")
    if not isinstance(upload_url, str) or not publish_id:
        raise RuntimeError("TikTok did not return an upload URL and publish ID")
    target = urlparse(upload_url)
    if target.scheme != "https" or not target.hostname or not (
        target.hostname == "tiktokapis.com" or target.hostname.endswith(".tiktokapis.com")
        or target.hostname.endswith(".tiktokcdn.com")
    ):
        raise RuntimeError("TikTok returned an unexpected upload host")
    offset = 0
    with video.open("rb") as media:
        while offset < size:
            chunk = media.read(min(chunk_size, size - offset))
            if not chunk:
                raise RuntimeError("TikTok upload ended before the complete video was sent")
            end = offset + len(chunk) - 1
            uploaded = requests.put(
                upload_url,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{size}",
                },
                data=chunk,
                timeout=REQUEST_TIMEOUT,
            )
            _tiktok_response(uploaded)
            offset = end + 1
    status = _tiktok_response(requests.post(
        "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"publish_id": publish_id},
        timeout=REQUEST_TIMEOUT,
    ))
    status_data = status.get("data") or {}
    state = status_data.get("status", "PROCESSING_UPLOAD")
    if state == "FAILED":
        raise RuntimeError(f"TikTok rejected the post: {status_data.get('fail_reason', 'unknown reason')}")
    post_ids = status_data.get("publicaly_available_post_id") or []
    post_id = str(post_ids[0]) if post_ids else str(publish_id)
    public_url = f"https://www.tiktok.com/video/{post_ids[0]}" if post_ids else ""
    return {"id": post_id, "publish_id": str(publish_id), "url": public_url, "status": state}


def _youtube_upload_status(privacy: str, scheduled_at: str | None = None) -> dict:
    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    if scheduled_at:
        status["privacyStatus"] = "private"
        status["publishAt"] = scheduled_at
    return status


def _publish_youtube(video: Path, title: str, caption: str, privacy: str,
                     scheduled_at: str | None = None) -> dict:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
    except ImportError as error:
        raise RuntimeError("Install Clip Studio requirements to enable YouTube publishing") from error

    YOUTUBE_TOKEN.parent.mkdir(parents=True, exist_ok=True)
    credentials = None
    if YOUTUBE_TOKEN.is_file():
        credentials = Credentials.from_authorized_user_file(str(YOUTUBE_TOKEN), YOUTUBE_SCOPES)
    if credentials and not credentials.valid and credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except Exception:
            credentials = None
    if not credentials or not credentials.valid:
        youtube_secret = _youtube_secret()
        if not youtube_secret.is_file():
            raise RuntimeError("Set CLIPPER_YOUTUBE_CLIENT_SECRET to a Google Desktop OAuth JSON file")
        flow = InstalledAppFlow.from_client_secrets_file(str(youtube_secret), YOUTUBE_SCOPES)
        credentials = flow.run_local_server(port=0, open_browser=True)
    YOUTUBE_TOKEN.write_text(credentials.to_json(), encoding="utf-8")

    youtube = build("youtube", "v3", credentials=credentials)
    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {"title": title, "description": caption, "categoryId": "22"},
            "status": _youtube_upload_status(privacy, scheduled_at),
        },
        media_body=MediaFileUpload(str(video), mimetype="video/mp4", resumable=True,
                                   chunksize=5 * 1024 * 1024),
    )
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response.get("id")
    if not video_id:
        raise RuntimeError("YouTube did not return an uploaded video ID")
    return {"url": f"https://www.youtube.com/watch?v={video_id}", "id": video_id}


def publish_video(platform: str, video: Path, title: str, caption: str,
                  privacy: str = "private", scheduled_at: str | None = None) -> dict:
    if platform == "youtube":
        return _publish_youtube(video, title, caption, privacy, scheduled_at)
    if platform == "instagram":
        return _publish_instagram(video, title, caption)
    if platform == "facebook":
        return _publish_facebook(video, title, caption)
    if platform == "x":
        return _publish_x(video, title, caption)
    if platform == "tiktok":
        return _publish_tiktok(video, title, caption, privacy)
    raise ValueError("unsupported publishing platform")