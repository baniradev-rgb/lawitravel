"""Signed, expiring links for the secure traveler form (full mode), and the form schema."""
import base64, hashlib, hmac, json, time
from datetime import date
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, constr


class TokenError(Exception):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def make_token(secret: str, thread_id: str, booking_id: str, ttl_s: int = 72 * 3600, now=None) -> str:
    body = _b64(json.dumps({'t': thread_id, 'b': booking_id, 'exp': int((now or time.time()) + ttl_s)}, separators=(',', ':')).encode())
    sig = _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
    return f'{body}.{sig}'


def read_token(secret: str, token: str, now=None) -> dict:
    try:
        body, sig = token.split('.')
        want = _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(want, sig):
            raise TokenError('bad signature')
        data = json.loads(_unb64(body))
    except TokenError:
        raise
    except Exception:
        raise TokenError('malformed token')
    if data['exp'] < (now or time.time()):
        raise TokenError('expired')
    return {'thread_id': data['t'], 'booking_id': data['b'], 'exp': data['exp']}


class Traveler(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    full_name: constr(min_length=2, max_length=120)
    nationality: constr(min_length=2, max_length=56)
    passport_expiry: date
    passport_number: Optional[constr(min_length=5, max_length=20)] = None
    date_of_birth: Optional[date] = None


class TravelerForm(BaseModel):
    model_config = ConfigDict(extra='forbid')
    travelers: list[Traveler] = Field(min_length=1, max_length=40)
