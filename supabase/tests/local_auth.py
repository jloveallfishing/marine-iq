"""Opt-in integration against a disposable loopback Supabase and Mailpit only."""
import base64
import hashlib
import hmac
from html.parser import HTMLParser
import json
import os
import struct
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4

SUPABASE = "http://127.0.0.1:54321"
MAILPIT = "http://127.0.0.1:54324"
APP = "http://127.0.0.1:8788"
PASSWORD = "Synthetic-marinecast-" + uuid4().hex


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPEN = build_opener(NoRedirect()).open


def request(base, path, method="GET", data=None, key=None, token=None, content="application/json", allowed=(200,)):
    headers = {"Content-Type": content}
    if key:
        headers["apikey"] = key
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = data if isinstance(data, bytes) else json.dumps(data).encode() if data is not None else None
    try:
        response = OPEN(Request(base + path, data=body, headers=headers, method=method), timeout=10)
    except HTTPError as error:
        response = error
    payload = response.read()
    if response.status not in allowed:
        raise AssertionError(f"{method} {path.split('?')[0]} returned HTTP {response.status} (expected {allowed})")
    return json.loads(payload) if payload and "json" in response.headers.get("Content-Type", "") else payload


class AnchorLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links += [value for key, value in attrs if key == "href"]


def message_token(email, flow, since=None):
    for _ in range(30):
        messages = request(MAILPIT, "/api/v1/messages").get("messages", [])
        for message in messages:
            if message["ID"] == since or not any(address["Address"] == email for address in message["To"]):
                continue
            details = request(MAILPIT, "/api/v1/message/" + message["ID"])
            parser = AnchorLinks()
            parser.feed(details.get("HTML", ""))
            for link in parser.links:
                url = urlsplit(link)
                fields = parse_qs(url.fragment)
                if url.scheme + "://" + url.netloc == APP and url.path == "/beta-auth.html" and fields.get("type") == [flow]:
                    return fields["token_hash"][0], message["ID"]
        time.sleep(1)
    raise AssertionError("Expected local Mailpit callback not found")


def code(secret):
    raw = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(raw, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return f"{(int.from_bytes(digest[offset:offset+4], 'big') & 0x7fffffff) % 1000000:06d}"


def main():
    if os.getenv("MARINECAST_LOCAL_MAIL_TEST") != "1":
        raise SystemExit("Opt in only after verifying disposable local Supabase and Mailpit.")
    public = os.environ["MARINECAST_LOCAL_PUBLIC_KEY"]
    service = os.environ["MARINECAST_LOCAL_SERVICE_ROLE_KEY"]
    email = "marinecast-" + uuid4().hex + "@example.invalid"
    key = public

    def auth(path, data=None, token=None, allowed=(200,)):
        return request(SUPABASE, "/auth/v1" + path, "POST" if data is not None else "GET",
                       data, key, token, allowed=allowed)

    auth("/signup", {"email":email,"password":PASSWORD}, allowed=(400,403,422))
    request(SUPABASE,"/auth/v1/invite","POST",{"email":email},service,service)
    token, invite_id = message_token(email,"invite")
    invited = auth("/verify", {"type":"invite","token_hash":token})
    auth("/verify", {"type":"invite","token_hash":token}, allowed=(400,403,422))
    request(SUPABASE,"/auth/v1/user","PUT",{"password":PASSWORD},key,invited["access_token"])
    signed = auth("/token?grant_type=password",{"email":email,"password":PASSWORD})
    session = signed["access_token"]
    auth("/recover",{"email":email})
    recovery, _ = message_token(email,"recovery",invite_id)
    recovered = auth("/verify",{"type":"recovery","token_hash":recovery})
    request(SUPABASE,"/auth/v1/user","PUT",{"password":PASSWORD+"-new"},key,recovered["access_token"])
    signed = auth("/token?grant_type=password",{"email":email,"password":PASSWORD+"-new"})
    session = signed["access_token"]
    factor = auth("/factors",{"factor_type":"totp","issuer":"MarineCast"},session)
    challenge = auth("/factors/"+factor["id"]+"/challenge",{},session)
    verified = auth("/factors/"+factor["id"]+"/verify",
                    {"challenge_id":challenge["id"],"code":code(factor["totp"]["secret"])},session)
    assert verified.get("access_token")
    request(SUPABASE,"/rest/v1/rpc/beta_owner_summary","POST",{},key,verified["access_token"],allowed=(401,403))
    request(SUPABASE,"/storage/v1/object/fish-photos/"+uuid4().hex+".jpg","POST",
            b"\xff\xd8\xff\xd9",key,verified["access_token"],"image/jpeg",allowed=(400,401,403))
    user_id = str(UUID(signed["user"]["id"]))
    subprocess.run(["docker","exec","supabase_db_marinecast-local","psql","-U","postgres","-v","ON_ERROR_STOP=1","-c",
                    "update marinecast_private.accounts set is_owner=true where user_id='"+user_id+"'"], check=True)
    request(SUPABASE,"/rest/v1/rpc/beta_owner_summary","POST",{},key,session,allowed=(401,403))
    owner_token = verified["access_token"]
    request(SUPABASE,"/rest/v1/rpc/beta_owner_summary","POST",{},key,owner_token)
    file = uuid4().hex+".jpg"
    request(SUPABASE,"/storage/v1/object/fish-photos/"+file,"POST",b"\xff\xd8\xff\xd9",key,owner_token,"image/jpeg",
            allowed=(200,201))
    request(SUPABASE,"/storage/v1/object/sign/fish-photos/"+file,"POST",{"expiresIn":60},key,owner_token)
    request(SUPABASE,"/storage/v1/object/sign/fish-photos/"+file,"POST",{"expiresIn":60},key,session,allowed=(400,401,403,404))
    print("Local signup denial, invitation, recovery, owner MFA and private draft checks passed.")


if __name__ == "__main__":
    main()
