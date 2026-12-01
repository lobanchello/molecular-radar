import base64
import hashlib
import hmac
import json
import time

from radar_ai.core.errors import AIError


def encode_state(data, secret):
    raw = json.dumps(
        {**data, "exp": int(time.time()) + 900},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    b = base64.urlsafe_b64encode(raw).decode()
    sig = hmac.new(secret.encode(), b.encode(), hashlib.sha256).hexdigest()
    return b + "." + sig


def decode_state(state, secret):
    try:
        b, sig = state.rsplit(".", 1)
        if not hmac.compare_digest(
            sig, hmac.new(secret.encode(), b.encode(), hashlib.sha256).hexdigest()
        ):
            raise ValueError()
        d = json.loads(base64.urlsafe_b64decode(b))
        if d["exp"] < time.time():
            raise ValueError()
        return d
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise AIError("INVALID_AGENT_STATE", 409) from exc
