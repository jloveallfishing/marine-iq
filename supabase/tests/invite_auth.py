"""Exercise actual Supabase Auth invitation tokens with mail confined to local Mailpit."""
import base64
from hashlib import sha256
import hmac
import json
import os
import re
import time
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

AUTH = "http://auth:9999"
MAIL = "http://mail:8025"
CALLBACK = "https://app.example.invalid/beta-auth.html?flow=invite"


def b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=")


claims = b".".join(b64(json.dumps(value).encode()) for value in (
    {"alg": "HS256", "typ": "JWT"}, {"role": "service_role", "exp": int(time.time()) + 600}
))
admin = (claims + b"." + b64(hmac.new(os.environ["MC_INVITE_TEST_SECRET"].encode(), claims, sha256).digest())).decode()


def request(url, data=None, token=None, *, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(url, json.dumps(data).encode() if data is not None else None, headers, method=method)
    try:
        with urlopen(req, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def wait_for(action):
    last_error = None
    for _ in range(60):
        try:
            result = action()
            if result:
                return result
        except (URLError, ConnectionError) as error:
            last_error = error
        time.sleep(0.25)
    raise AssertionError("Isolated Auth or Mailpit did not become ready") from last_error


def invite(address):
    status, user = request(AUTH + "/invite?" + urlencode({"redirect_to": CALLBACK}), {"email": address}, admin)
    assert status == 200, (status, user)
    return user["id"]


def message(address, previous=None):
    def find():
        _, data = request(MAIL + "/api/v1/search?" + urlencode({"query": "to:" + address}))
        return next((row["ID"] for row in data["messages"] if row["ID"] != previous), None)
    email_id = wait_for(find)
    _, email = request(MAIL + "/api/v1/message/" + email_id)
    html = unescape(email["HTML"])
    assert "MarineCast private beta" in html
    match = re.search(re.escape(CALLBACK) + r"#type=invite&token_hash=([a-zA-Z0-9_-]+)", html)
    assert match, "Invitation did not render the approved fragment callback"
    return email_id, match[1]


def verify(token):
    return request(AUTH + "/verify", {"type": "invite", "token_hash": token})


wait_for(lambda: request(AUTH + "/health")[0] == 200)
status, error = request(AUTH + "/signup", {"email": "public@example.invalid", "password": "synthetic-password"})
assert status >= 400 and error.get("error_code") == "signup_disabled", (status, error)
assert request(AUTH + "/invite", {"email": "unauthorized@example.invalid"})[0] >= 400
address = "recipient@example.invalid"
user = invite(address)
email_id, old_token = message(address)
assert invite(address) == user
_, new_token = message(address, email_id)
assert new_token != old_token
assert verify(old_token)[0] >= 400
status, session = verify(new_token)
assert status == 200 and session["user"]["id"] == user
assert verify(new_token)[0] >= 400
status, _ = request(AUTH + "/user", {"password": "12345678901"}, session["access_token"], method="PUT")
assert status >= 400
status, _ = request(AUTH + "/user", {"password": "synthetic-password"}, session["access_token"], method="PUT")
assert status == 200
assert request(AUTH + "/token?grant_type=password", {"email": address, "password": "synthetic-password"})[0] == 200

expired_address = "expiry@example.invalid"
invite(expired_address)
_, expired_token = message(expired_address)
time.sleep(13)
status, error = verify(expired_token)
assert status >= 400 and error.get("error_code") == "otp_expired", (status, error)
print("Local GoTrue/Mailpit passed: closed signup, branded email, same-account resend, old token invalidation, single use, password creation and expiry.")
