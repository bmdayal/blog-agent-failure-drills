"""A task token: who is asking, and what this one job needs, signed with AWS KMS.

The application mints it with kms:GenerateMac. The tools only verify it with
kms:VerifyMac. The agent carries the token and cannot make or change one.
"""
import base64
import json
import time

MAC = "HMAC_SHA_256"


class Denied(Exception):
    pass


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _limit(values):
    """A limit must be a list of text values. A bare string would be split into letters."""
    if not isinstance(values, (list, tuple, set)) or not all(isinstance(v, str) for v in values):
        raise ValueError("limits must be a list of text values")
    return sorted(values)


class TaskTokens:
    def __init__(self, kms, key_id, clock=time.time):
        self.kms, self.key_id, self.clock = kms, key_id, clock

    def issue(self, sub, role, orders=None, tools=None, act="support-agent", ttl=900):
        """Mint a token. `orders` and `tools` are optional limits for this task."""
        claims = {"sub": sub, "role": role, "act": act, "exp": int(self.clock()) + ttl}
        if orders is not None:
            claims["orders"] = _limit(orders)
        if tools is not None:
            claims["tools"] = _limit(tools)
        body = _b64(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode())
        mac = self.kms.generate_mac(KeyId=self.key_id, Message=body.encode(),
                                    MacAlgorithm=MAC)["Mac"]
        return f"{body}.{_b64(mac)}"

    def verify(self, token):
        """Return the claims, or raise Denied. KMS errors other than a bad MAC propagate."""
        try:
            body, signature = token.rsplit(".", 1)
            mac = _unb64(signature)
            claims = json.loads(_unb64(body))
        except (ValueError, AttributeError):
            raise Denied("unreadable token")
        try:
            self.kms.verify_mac(KeyId=self.key_id, Message=body.encode(),
                                MacAlgorithm=MAC, Mac=mac)
        except self.kms.exceptions.KMSInvalidMacException:
            raise Denied("bad signature")
        if not isinstance(claims, dict) or claims.get("exp", 0) < self.clock():
            raise Denied("expired")
        if claims.get("role") not in ("customer", "staff") or not claims.get("sub"):
            raise Denied("missing claims")
        return claims
