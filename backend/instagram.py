"""Instagram publishing for each profile (1 Dec 2026): the profile's owner connects their Business or Creator account,
Voyce keeps a token for it, and publishes the Instagram version of an approved post.

Two ways to connect, picked by the environment:
- Unified Login (Meta's setup for new apps; new Meta apps no longer get Instagram Login): set META_APP_ID,
  META_APP_SECRET and IG_CONFIG_ID (the login configuration's ID, made in the App Dashboard under Use cases >
  Manage messaging & content on Instagram > Customize > API setup with Unified login). The person connects through
  Facebook's dialog and shares an Instagram professional account from a business portfolio; the token is a Business
  Integration System User token owned by that portfolio (no expiry when the configuration says so), and everything
  runs on graph.facebook.com with instagram_basic + instagram_content_publish.
- Instagram Login (apps made before late Oct 2026): IG_APP_ID + IG_APP_SECRET; www.instagram.com/oauth/authorize,
  graph.instagram.com, a 60-day token refreshed weekly.
Each connection remembers which way it was made, so publishing and refreshing use the right host either way.

Until App Review (Advanced Access + Business Verification), the app is in development mode and only accounts with a
role on the app (Instagram Testers) can connect.

Meta's rules that shape this: media is fetched from a public HTTPS URL (no upload), images must be JPEG, a carousel
takes 2 to 20 items, and an account may publish 50 posts through the API in 24 hours.
"""
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests

import db

IG_GRAPH = "https://graph.instagram.com/v21.0"          # Instagram Login
FB_GRAPH = "https://graph.facebook.com/v27.0"           # Unified Login
IG_APP_ID = os.getenv("IG_APP_ID", "")
IG_APP_SECRET = os.getenv("IG_APP_SECRET", "")
META_APP_ID = os.getenv("META_APP_ID", "")
META_APP_SECRET = os.getenv("META_APP_SECRET", "")
IG_CONFIG_ID = os.getenv("IG_CONFIG_ID", "")
MODE = "unified" if (META_APP_ID and META_APP_SECRET and IG_CONFIG_ID) else "instagram"
PUBLIC_BASE_URL = (os.getenv("PUBLIC_BASE_URL") or "https://voyce.co.in").rstrip("/")
REDIRECT_URI = os.getenv("IG_REDIRECT_URI") or f"{PUBLIC_BASE_URL}/auth/instagram/callback"
SCOPES = "instagram_business_basic,instagram_business_content_publish"   # Instagram Login only; Unified reads its config
_POLL_S, _POLL_TIMEOUT_S = 3, 180
_REFRESH_WINDOW_DAYS = 15


class InstagramError(RuntimeError):
    pass


def configured() -> bool:
    return MODE == "unified" or bool(IG_APP_ID and IG_APP_SECRET)


def _check(res: requests.Response) -> dict:
    if res.status_code >= 400:
        raise InstagramError(f"Instagram API {res.status_code}: {res.text[:400]}")
    return res.json()


def _graph(conn: dict | None) -> str:
    return FB_GRAPH if (conn or {}).get("login") == "unified" else IG_GRAPH


# ── Connecting an account ────────────────────────────────────────────────────────────────────────────────────────
def auth_url(state: str) -> str:
    if MODE == "unified":
        # as the App Dashboard's own Login URL builds it (1 Dec 2026); prompt=login offers both the Facebook and the
        # Instagram sign-in, so a coach with only an Instagram account can connect
        return "https://www.facebook.com/dialog/oauth?" + urlencode({
            "client_id": META_APP_ID, "config_id": IG_CONFIG_ID, "display": "popup",
            "override_default_response_type": "true", "redirect_uri": REDIRECT_URI, "response_type": "code",
            "state": state, "prompt": "login"})
    return "https://www.instagram.com/oauth/authorize?" + urlencode({
        "client_id": IG_APP_ID, "redirect_uri": REDIRECT_URI, "response_type": "code", "scope": SCOPES,
        "state": state})


def exchange_code(code: str) -> dict:
    """The authorization code -> a token and the account it posts to:
    {access_token, expires_in (0 = no expiry), ig_user_id, username, account_type, login, client_business_id}."""
    code = (code or "").split("#")[0]
    if MODE == "unified":
        return _exchange_unified(code)
    res = requests.post("https://api.instagram.com/oauth/access_token", data={
        "client_id": IG_APP_ID, "client_secret": IG_APP_SECRET, "grant_type": "authorization_code",
        "redirect_uri": REDIRECT_URI, "code": code}, timeout=20)
    data = _check(res)
    data = (data.get("data") or [data])[0] if isinstance(data.get("data"), list) else data
    short = data.get("access_token")
    if not short:
        raise InstagramError("Instagram returned no token")
    res = requests.get("https://graph.instagram.com/access_token", params={
        "grant_type": "ig_exchange_token", "client_secret": IG_APP_SECRET, "access_token": short}, timeout=20)
    long_lived = _check(res)
    token = long_lived.get("access_token") or short
    info = me(token)
    return {"access_token": token, "expires_in": int(long_lived.get("expires_in") or 3600),
            "ig_user_id": str(info.get("user_id") or info.get("id") or data.get("user_id") or ""),
            "username": info.get("username", ""), "account_type": info.get("account_type", ""),
            "login": "instagram", "client_business_id": ""}


def _exchange_unified(code: str) -> dict:
    """Unified Login: the code -> a Business Integration System User token, then the Instagram account the person
    shared with the app (/me is the system user here, not the Instagram account)."""
    data = _check(requests.get(f"{FB_GRAPH}/oauth/access_token", params={
        "client_id": META_APP_ID, "client_secret": META_APP_SECRET, "redirect_uri": REDIRECT_URI, "code": code},
        timeout=20))
    token = data.get("access_token")
    if not token:
        raise InstagramError("Meta returned no token")
    accounts = _check(requests.get(f"{FB_GRAPH}/me/assigned_instagram_accounts",
                                   params={"fields": "id,username", "access_token": token}, timeout=20)).get("data") or []
    if not accounts:
        raise InstagramError("No Instagram account was shared with Voyce in that step")
    try:
        biz = _check(requests.get(f"{FB_GRAPH}/me", params={"fields": "client_business_id", "access_token": token},
                                  timeout=15)).get("client_business_id", "")
    except Exception:
        biz = ""
    acct = accounts[0]
    return {"access_token": token, "expires_in": int(data.get("expires_in") or 0), "ig_user_id": str(acct.get("id", "")),
            "username": acct.get("username", ""), "account_type": "", "login": "unified", "client_business_id": biz,
            "other_accounts": [a.get("username", "") for a in accounts[1:]]}


def me(token: str) -> dict:
    return _check(requests.get(f"{IG_GRAPH}/me", params={"fields": "user_id,username,account_type",
                                                         "access_token": token}, timeout=15))


def save_connection(company_id: str, data: dict, user_id: str = "") -> dict:
    now = datetime.now(timezone.utc)
    secs = int(data.get("expires_in") or 0)
    doc = {"company_id": company_id, "user_id": user_id, "ig_user_id": data["ig_user_id"],
           "username": data.get("username", ""), "account_type": data.get("account_type", ""),
           "login": data.get("login") or "instagram", "client_business_id": data.get("client_business_id", ""),
           "access_token": data["access_token"], "obtained_at": now,
           "expires_at": now + timedelta(seconds=secs) if secs else None}
    db.ig_connections.replace_one({"company_id": company_id}, doc, upsert=True)
    return doc


def connection(company_id: str) -> dict | None:
    try:
        return db.ig_connections.find_one({"company_id": company_id}, {"_id": 0}) if company_id else None
    except Exception:
        return None


def public_info(company_id: str) -> dict:
    """What Settings may see: the username and when the token lapses, never the token."""
    c = connection(company_id) or {}
    exp = c.get("expires_at")
    return {"connected": bool(c.get("access_token")), "username": c.get("username", ""),
            "expires_at": exp.isoformat() if isinstance(exp, datetime) else ""}


def disconnect(company_id: str) -> None:
    db.ig_connections.delete_one({"company_id": company_id})


def refresh(conn: dict) -> dict:
    """Instagram Login only: extend a long-lived token by about 60 days (it must be a day old and not expired).
    A Unified Login token's lifetime is set by the login configuration, so there's nothing to refresh."""
    if conn.get("login") == "unified":
        return {}
    res = requests.get("https://graph.instagram.com/refresh_access_token",
                       params={"grant_type": "ig_refresh_token", "access_token": conn["access_token"]}, timeout=15)
    data = _check(res)
    now = datetime.now(timezone.utc)
    upd = {"access_token": data.get("access_token") or conn["access_token"], "obtained_at": now,
           "expires_at": now + timedelta(seconds=int(data.get("expires_in") or 0))}
    db.ig_connections.update_one({"company_id": conn["company_id"]}, {"$set": upd})
    return upd


def refresh_all_stale() -> int:
    """The weekly job: refresh every Instagram Login token inside its last _REFRESH_WINDOW_DAYS. How many."""
    now = datetime.now(timezone.utc)
    soon = now + timedelta(days=_REFRESH_WINDOW_DAYS)
    n = 0
    for conn in db.ig_connections.find({"login": {"$ne": "unified"}, "expires_at": {"$lt": soon}}, {"_id": 0}):
        exp = conn.get("expires_at")
        if isinstance(exp, datetime) and exp.replace(tzinfo=exp.tzinfo or timezone.utc) < now:
            continue   # already lapsed: the owner has to connect again
        try:
            refresh(conn)
            n += 1
        except Exception as e:
            logging.warning(f"[Instagram] refresh failed for {conn.get('company_id')}: {e}")
    return n


# ── Publishing ───────────────────────────────────────────────────────────────────────────────────────────────────
def _container(conn: dict, params: dict) -> str:
    return _check(requests.post(f"{_graph(conn)}/{conn['ig_user_id']}/media",
                                data={**params, "access_token": conn["access_token"]}, timeout=30))["id"]


def _wait(conn: dict, container_id: str, timeout_s: int = _POLL_TIMEOUT_S) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        status = _check(requests.get(f"{_graph(conn)}/{container_id}",
                                     params={"fields": "status_code", "access_token": conn["access_token"]},
                                     timeout=15)).get("status_code", "")
        if status in ("FINISHED", "PUBLISHED"):
            return
        if status in ("ERROR", "EXPIRED"):
            raise InstagramError(f"Instagram couldn't read the picture ({container_id}: {status})")
        time.sleep(_POLL_S)
    raise InstagramError(f"Instagram took too long to read the picture ({container_id})")


def _publish(conn: dict, container_id: str) -> str:
    return _check(requests.post(f"{_graph(conn)}/{conn['ig_user_id']}/media_publish",
                                data={"creation_id": container_id, "access_token": conn["access_token"]},
                                timeout=30))["id"]


def publish(conn: dict, image_urls: list, caption: str, alt_texts: list | None = None) -> str:
    """One picture or a carousel of 2-20, from public HTTPS JPEG URLs, on the connected account. The media id.
    Alt text goes on a single picture only: Meta documents it for image posts, not for carousel items."""
    alts = list(alt_texts or [])
    if not image_urls:
        raise InstagramError("nothing to post")
    if len(image_urls) == 1:
        params = {"image_url": image_urls[0], "caption": caption}
        if alts and alts[0]:
            params["alt_text"] = alts[0][:1000]
        cid = _container(conn, params)
        _wait(conn, cid)
        return _publish(conn, cid)
    children = []
    for url in image_urls[:20]:
        cid = _container(conn, {"image_url": url, "is_carousel_item": "true"})
        _wait(conn, cid)
        children.append(cid)
    parent = _container(conn, {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption})
    _wait(conn, parent)
    return _publish(conn, parent)


def permalink(conn: dict, media_id: str) -> str:
    try:
        return _check(requests.get(f"{_graph(conn)}/{media_id}",
                                   params={"fields": "permalink", "access_token": conn["access_token"]},
                                   timeout=15)).get("permalink", "")
    except Exception:
        return ""
