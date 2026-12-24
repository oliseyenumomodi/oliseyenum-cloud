"""Cloudflare public-client OAuth (authorization code + PKCE; memory-only)."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

import config as c
import store as db

BASE = 'https://dash.cloudflare.com/oauth2/'
lock = threading.RLock()
_pending = {}
_grants = {}


def configuration():
    try:
        data = json.loads(Path(__file__).with_name('oauth-client.json').read_text())
        client_id, scopes = data['client_id'], data['scopes']
        if not isinstance(client_id, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{8,256}', client_id):
            return None
        if not isinstance(scopes, list) or not scopes or any(not isinstance(s, str) or not re.fullmatch(r'[a-z0-9_.-]{3,128}', s) for s in scopes):
            return None
        # No offline access or identity information is needed for one-time provisioning.
        if set(scopes) & {'offline_access', 'openid', 'profile', 'email'}:
            return None
        return client_id, ' '.join(scopes)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def redirect_uri():
    return c.origin + '/oauth/cloudflare/callback'


def purge():
    now = time.monotonic()
    for mapping in (_pending, _grants):
        for key in list(mapping):
            if mapping[key][-1] <= now:
                del mapping[key]


def start(sid):
    cfg = configuration()
    if not cfg or not c.local:
        raise HTTPException(409, 'Cloudflare OAuth client registration is not configured')
    client_id, scope = cfg
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    with lock:
        purge()
        # One pending attempt and one grant per signed-in administrator.
        _pending.clear()
        _grants.clear()
        _pending[hashlib.sha256(state.encode()).hexdigest()] = (sid, verifier, client_id, time.monotonic() + 300)
    return BASE + 'auth?' + urlencode(dict(response_type='code', client_id=client_id, redirect_uri=redirect_uri(), scope=scope, state=state, code_challenge=challenge, code_challenge_method='S256'))


def exchange(code, state, browser_sid=None):
    if not state or not re.fullmatch(r'[A-Za-z0-9_-]{40,128}', state):
        raise HTTPException(400, 'Invalid or expired Cloudflare authorisation')
    with lock:
        purge()
        attempt = _pending.pop(hashlib.sha256(state.encode()).hexdigest(), None)
    if not attempt:
        raise HTTPException(400, 'Invalid or expired Cloudflare authorisation')
    sid, verifier, client_id, _ = attempt
    if (browser_sid and not hmac.compare_digest(browser_sid, sid)) or not db.valid(sid):
        raise HTTPException(401, 'Sign in and reconnect to Cloudflare')
    if not code or not isinstance(code, str) or len(code) > 4096 or any(ord(x) < 33 for x in code):
        raise HTTPException(400, 'Cloudflare authorisation declined or invalid')
    with httpx.Client(timeout=15, trust_env=False, follow_redirects=False) as h:
        r = h.post(BASE + 'token', data=dict(grant_type='authorization_code', code=code, redirect_uri=redirect_uri(), client_id=client_id, code_verifier=verifier))
    if not r.is_success:
        raise HTTPException(403, 'Cloudflare refused authorisation; try again')
    try:
        body = r.json()
        token = body['access_token']
        lifetime = min(int(body.get('expires_in', 900)), 900)
        if body.get('token_type', '').lower() != 'bearer' or lifetime <= 0 or not re.fullmatch(r'[A-Za-z0-9._~+/-]{20,16384}={0,2}', token):
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(502, 'Unexpected Cloudflare authorisation response') from None
    if not db.valid(sid):
        raise HTTPException(401, 'Sign in and reconnect to Cloudflare')
    with lock:
        _grants[db.digest(sid)] = (token, time.monotonic() + lifetime)


def access(sid):
    with lock:
        purge()
        grant = _grants.get(db.digest(sid))
        if not grant:
            raise HTTPException(409, 'Connect Cloudflare again or use a scoped API token')
        return grant[0]


def status(sid):
    with lock:
        purge()
        return dict(configured=bool(c.local and configuration()), connected=db.digest(sid) in _grants)


def forget(sid):
    with lock:
        _grants.pop(db.digest(sid), None)
        for key, attempt in list(_pending.items()):
            if hmac.compare_digest(attempt[0], sid):
                del _pending[key]
