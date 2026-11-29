"""Browser tests with an in-process synthetic Supabase client."""
import functools
import json
import os
from pathlib import Path
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "tests" / "beta_service_mock.js"
ORIGIN = "https://supabase.example.invalid"


class QuietHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        route = self.path.split("?",1)[0]
        if route == "/mock-access" or (
            self.path == "/beta-auth.html?flow=recovery"
            and "marine-test-access=required" in self.headers.get("Cookie","")
        ):
            self.send_response(302)
            if route == "/mock-access":
                self.send_header("Set-Cookie","marine-test-access=allowed; Path=/; HttpOnly")
                self.send_header("Location","/beta-auth.html?flow=recovery")
            else:
                self.send_header("Location","/mock-access")
            self.end_headers()
            return
        if route == "/offline-check":
            self.send_error(503)
            return
        if route == "/beta-config.json":
            body = json.dumps({"url":ORIGIN,"publicKey":"sb_publishable_synthetic",
                               "recoveryEnabled":True,"invitationsEnabled":True,
                               "simplifiedAccessEnabled":"marine-test-simple=1" in self.headers.get("Cookie",""),
                               "trustedAccessEnabled":"marine-test-trust=1" in self.headers.get("Cookie","")}).encode()
            media = "application/json"
        elif route == "/vendor/supabase/supabase.js":
            body,media=MOCK.read_bytes(),"text/javascript"
        else:
            super().do_GET()
            return
        # Serve replacement bytes at the origin so a service-worker-controlled
        # page gets the same fixtures even when its subrequests bypass routing.
        self.send_response(200)
        self.send_header("Content-Type",media)
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class BetaAccountsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=ROOT))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.url = f"http://127.0.0.1:{server.server_port}/"
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        engine = getattr(cls.playwright, os.getenv("MARINECAST_BROWSER", "chromium"))
        cls.browser = engine.launch(executable_path=os.getenv("MARINECAST_BROWSER_PATH"),
                                    channel=os.getenv("MARINECAST_BROWSER_CHANNEL") or None)
        cls.addClassCleanup(cls.browser.close)

    def page(self, mobile=False, dark=False, worker=False, simplified=False):
        layout = self.playwright.devices["iPhone 13"] if mobile else {"viewport":{"width":1365,"height":900}}
        context = self.browser.new_context(**layout, color_scheme="dark" if dark else "light", service_workers="allow" if worker else "block")
        self.addCleanup(context.close)
        if simplified:
            context.add_cookies([{"name":"marine-test-simple","value":"1","url":self.url}])
        page = context.new_page()
        page.route("https://**/*", lambda route: route.abort())
        page.route(f"{ORIGIN}/**", lambda route: route.fulfill(body='<svg xmlns="http://www.w3.org/2000/svg" width="240" height="120"/>', content_type="image/svg+xml"))
        page.on("dialog", lambda dialog: dialog.accept())
        return page

    def screenshot(self,page,name):
        output = os.getenv("MARINECAST_SCREENSHOTS")
        if output:
            folder = Path(output)
            folder.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=folder / name, full_page=True, animations="disabled")

    def login(self,page,email,password="synthetic-password"):
        signin = page.get_by_role("button",name="Sign in",exact=True)
        page.get_by_label("Email address",exact=True).first.fill(email)
        page.get_by_label("Password",exact=True).fill(password)
        signin.click()

    def reset_account_password(self,page,email,password):
        page.evaluate("(email)=>sessionStorage.setItem('synthetic-recovery-account',email)",email)
        page.goto(self.url+"beta-auth.html#type=recovery&token_hash=synthetic-valid")
        expect(page.get_by_role("heading",name="Reset your password")).to_be_visible()
        page.get_by_label("New password",exact=True).fill(password)
        page.get_by_label("Confirm password",exact=True).fill(password)
        page.get_by_role("button",name="Save password").click()
        expect(page.get_by_role("status")).to_contain_text("Password saved")

    def unlock(self,page,new=True):
        phrase = "synthetic-vault-passphrase"
        if new:
            page.get_by_label("Choose a workspace passphrase").fill(phrase)
            page.get_by_label("Confirm workspace passphrase").fill(phrase)
        else:
            page.get_by_label("Workspace passphrase",exact=True).fill(phrase)
        page.get_by_role("button",name="Create private workspace" if new else "Unlock private workspace").click()
        expect(page).to_have_url(self.url+"#overview")

    def test_mobile_account_switch_and_recovery(self):
        page = self.page(mobile=True,dark=True)
        page.goto(self.url+"beta-auth.html")
        expect(page.get_by_role("button",name="Sign in",exact=True)).to_be_visible()
        self.screenshot(page,"mobile-sign-in.png")
        page.evaluate("localStorage.setItem('marinecastFishingLog','[]')")
        self.login(page,"pro@example.invalid")
        expect(page.get_by_text("Complimentary Pro · Lifetime")).to_be_visible()
        self.screenshot(page,"mobile-member.png")
        page.get_by_role("button",name="Switch account").click()
        self.login(page,"tester@example.invalid")
        expect(page.get_by_text("Active beta tester")).to_be_visible()
        expect(page.get_by_text("pro@example.invalid")).to_have_count(0)
        page.get_by_role("button",name="Sign out").click()
        self.assertEqual(page.evaluate("localStorage.getItem('marinecastFishingLog')"),"[]")
        self.assertIsNone(page.evaluate("sessionStorage.getItem('marinecast-beta-session')"))
        page.get_by_text("Forgot your password?").click()
        page.get_by_label("Email address",exact=True).last.fill("tester@example.invalid")
        page.get_by_role("button",name="Request recovery link").click()
        expect(page.get_by_role("status")).to_contain_text("receive a recovery link")
        page.context.add_cookies([{"name":"marine-test-simple","value":"1","url":self.url}])
        invite=self.url+"beta-auth.html?flow=invite#type=invite&token_hash=synthetic-valid"
        page.goto(invite)
        expect(page.get_by_role("button",name="Continue to password setup")).to_be_visible()
        self.assertNotIn("invite",page.evaluate("window.syntheticCalls"))
        self.assertNotIn("token_hash",page.url)
        page.reload()
        expect(page.get_by_role("button",name="Sign in",exact=True)).to_be_visible()
        page.goto(invite)
        page.get_by_role("button",name="Continue to password setup").click()
        expect(page.get_by_role("heading",name="Activate your invitation")).to_be_visible()
        self.screenshot(page,"mobile-invitation.png")
        page.reload()
        expect(page.get_by_role("heading",name="Activate your invitation")).to_be_visible()
        page.get_by_label("New password").fill("synthetic-password")
        page.get_by_label("Confirm password").fill("synthetic-password")
        page.get_by_role("button",name="Save password").click()
        expect(page.get_by_role("status")).to_contain_text("Password saved")
        page.goto(invite)
        page.get_by_role("button",name="Continue to password setup").click()
        expect(page.get_by_role("status")).to_contain_text("already used")
        page.goto(self.url+"beta-auth.html#type=recovery&token_hash=synthetic-valid")
        expect(page.get_by_role("heading",name="Reset your password")).to_be_visible()
        page.goto(self.url+"beta-auth.html#type=recovery&token_hash=missing")
        expect(page.get_by_role("heading",name="Recovery link unavailable")).to_be_visible()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))

    def test_recovery_callback_after_simulated_access_login(self):
        for mobile in (False, True):
            with self.subTest(mobile=mobile):
                page = self.page(mobile=mobile)
                callback = self.url+"beta-auth.html?flow=recovery"
                page.context.add_cookies([{"name":"marine-test-access","value":"required","url":self.url}])
                page.goto(callback+"#type=recovery&access_token=synthetic-access&refresh_token=synthetic-refresh")
                expect(page.get_by_role("heading",name="Reset your password")).to_be_visible()
                expect(page).to_have_url(self.url+"beta-auth.html")
                self.assertTrue(any(cookie["name"]=="marine-test-access" and cookie["value"]=="allowed"
                                    for cookie in page.context.cookies()))
                page.reload()
                expect(page.get_by_role("heading",name="Reset your password")).to_be_visible()
                page.get_by_label("New password",exact=True).fill("replacement-password")
                page.get_by_label("Confirm password",exact=True).fill("replacement-password")
                page.get_by_role("button",name="Save password").click()
                expect(page.get_by_role("status")).to_contain_text("Password saved")
                page.goto(self.url+"?error_code=otp_expired")
                expect(page.get_by_role("heading",name="Recovery link unavailable")).to_be_visible()
                page.get_by_label("Email address").fill("invited@example.invalid")
                page.get_by_role("button",name="Request recovery link").click()
                expect(page.get_by_role("status")).to_contain_text("Use the newest email")
                self.assertIn(callback,page.evaluate("window.syntheticCalls"))
                page.goto(self.url+"beta-auth.html?type=recovery&token_hash=synthetic-valid")
                expect(page.get_by_role("heading",name="Reset your password")).to_be_visible()
                expect(page).to_have_url(self.url+"beta-auth.html")

    def test_desktop_owner_mfa_membership_and_photo_management(self):
        page = self.page(simplified=True)
        page.goto(self.url+"beta-owner.html")
        self.login(page,"tester@example.invalid")
        expect(page.get_by_text("This dashboard requires owner access.")).to_be_visible()
        expect(page.get_by_role("heading",name="Manage accounts")).to_have_count(0)
        page.get_by_role("button",name="Switch account").click()
        self.login(page,"owner@example.invalid")
        expect(page.get_by_role("heading",name="Verify owner access")).to_be_visible()
        expect(page.get_by_role("heading",name="Manage accounts")).to_have_count(0)
        page.get_by_label("Authenticator code").fill("123456")
        page.get_by_role("button",name="Verify code").click()
        expect(page.get_by_role("heading",name="Manage accounts")).to_be_visible()
        expect(page.get_by_text("Synthetic feedback about forecast readability.")).to_be_visible()
        self.screenshot(page,"desktop-owner-dashboard.png")
        account = page.locator(".record").filter(has=page.get_by_role("heading",name="tester@example.invalid"))
        account.get_by_text("Grant complimentary Pro").click()
        account.get_by_role("button",name="Grant Pro").click()
        expect(account.get_by_text("Active · Complimentary Pro for life")).to_be_visible()
        account.get_by_role("button",name="Revoke Pro").click()
        expect(account.get_by_text("Active",exact=True)).to_be_visible()
        account.get_by_role("button",name="Suspend").click()
        expect(account.get_by_text("Suspended",exact=True)).to_be_visible()
        account.get_by_role("button",name="Reactivate").click()
        expect(account.get_by_text("Active",exact=True)).to_be_visible()
        invites = page.get_by_role("heading",name="Invite a friend").locator("..")
        invites.get_by_label("Email address").fill("invitee@example.invalid")
        invites.get_by_label("Invitation membership").select_option("dated")
        invites.get_by_label("Pro expiration date").fill("2030-08-07")
        invites.get_by_role("button",name="Send invitation").click()
        expect(page.get_by_role("status")).to_contain_text("Invitation submitted")
        expect(invites.get_by_text("invitee@example.invalid")).to_be_visible()
        self.assertIn({"action":"send","email":"invitee@example.invalid","membership":"dated",
                       "expiration":"2030-08-08T06:59:59.000Z"},page.evaluate("window.syntheticCalls"))
        invites.get_by_role("button",name="Resend invitation").click()
        expect(page.get_by_role("status")).to_contain_text("Invitation submitted")
        gallery = page.get_by_role("heading",name="Fish photographs").locator("..")
        gallery.get_by_label("Species",exact=True).select_option("Blue rockfish")
        image = bytes(page.evaluate("""() => Array.from(atob(document.createElement('canvas')
            .toDataURL('image/jpeg').split(',')[1]), x=>x.charCodeAt(0))"""))
        gallery.get_by_label("Fish photograph").set_input_files({
            "name":"synthetic.jpg","mimeType":"image/jpeg","buffer":image
        })
        expect(gallery.get_by_alt_text("Preview of selected photograph")).to_be_visible()
        gallery.get_by_label("Photographer credit").fill("Synthetic creator")
        gallery.get_by_label("Source URL").fill("https://example.invalid/photo")
        gallery.get_by_label("License").fill("CC0")
        gallery.get_by_label("Commercial reuse evidence").fill("Synthetic fixture")
        gallery.get_by_label("I verified",exact=False).check()
        gallery.get_by_role("button",name="Upload draft").click()
        expect(gallery.get_by_text("Draft · Synthetic creator · CC0")).to_be_visible()
        gallery.get_by_role("button",name="Publish",exact=True).click()
        expect(gallery.get_by_text("Published · Synthetic creator · CC0")).to_be_visible()
        gallery.get_by_role("button",name="Restore this version").first.click()
        expect(gallery.get_by_text("Published · Synthetic photographer · CC0")).to_be_visible()
        expect(page.get_by_text("revert-photo",exact=False)).to_be_visible()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))

    def test_mobile_owner_dashboard_layout(self):
        page = self.page(mobile=True,dark=True)
        page.goto(self.url+"beta-owner.html")
        self.login(page,"owner@example.invalid")
        page.get_by_label("Authenticator code").fill("123456")
        page.get_by_role("button",name="Verify code").click()
        expect(page.get_by_role("heading",name="Fish photographs")).to_be_visible()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
        self.screenshot(page,"mobile-owner-dashboard.png")


    def test_published_gallery_is_account_scoped_and_preserves_bundled_photos(self):
        page = self.page(mobile=True)
        page.goto(self.url+"beta-auth.html")
        self.login(page,"tester@example.invalid")
        expect(page.get_by_text("Active beta tester")).to_be_visible()
        self.unlock(page)
        page.goto(self.url+"#rules")
        page.get_by_role("searchbox").fill("rockfish")
        published = page.get_by_role("button",name="Enlarge Blue rockfish · Updated photo")
        rockfish = page.locator(".rule-card").filter(has=page.get_by_text("Rockfish and groundfish",exact=True))
        if rockfish.count():
            rockfish.locator("summary").first.click()
        else:
            page.locator("[data-species=rockfish] summary").first.click()
        expect(published).to_be_visible()
        expect(page.get_by_role("button",name="Enlarge Blue rockfish photo",exact=True)).to_be_visible()
        published.click()
        expect(page.get_by_role("dialog")).to_be_visible()
        expect(page.get_by_role("dialog").get_by_text("Synthetic photographer",exact=True)).to_be_visible()
        page.evaluate("localStorage.setItem('marinecast-beta-session-change','test'); window.dispatchEvent(new StorageEvent('storage',{key:'marinecast-beta-session-change'}));")
        expect(page).to_have_url(self.url+"beta-auth.html")
        page.goto(self.url+"#rules")
        expect(published).to_have_count(0)
        page.locator("[data-species=rockfish] summary").first.click()
        expect(page.get_by_role("button",name="Enlarge Blue rockfish photo",exact=True)).to_be_visible()

    def add_log(self,page,species):
        page.goto(self.url+"#log")
        page.locator("#logspecies").fill(species)
        page.get_by_role("button",name="Save fishing log entry").click()
        expect(page.locator("#logentries")).to_contain_text(species)

    def test_private_workspace_switch_and_explicit_guest_import(self):
        page=self.page(mobile=True)
        page.goto(self.url+"#log")
        self.add_log(page,"Guest-only fish")
        original=page.evaluate("localStorage.getItem('marinecastFishingLog')")
        page.goto(self.url+"beta-auth.html")
        self.login(page,"first@example.invalid")
        self.unlock(page)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).not_to_contain_text("Guest-only fish")
        self.add_log(page,"First account fish")
        page.goto(self.url+"#backups")
        page.get_by_role("button",name="Review anonymous records for import").click()
        expect(page.locator("#restore-summary")).to_contain_text("1 fishing log entries to add")
        page.get_by_role("button",name="Cancel restore").click()
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).not_to_contain_text("Guest-only fish")
        page.goto(self.url+"#backups")
        page.get_by_role("button",name="Review anonymous records for import").click()
        page.get_by_role("button",name="Restore backup",exact=True).click()
        expect(page.locator("#backup-status")).to_contain_text("Backup merged")
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("Guest-only fish")
        self.assertEqual(page.evaluate("localStorage.getItem('marinecastFishingLog')"),original)
        encrypted=page.evaluate("localStorage.getItem('marinecast-private:first@example.invalid:marinecastFishingLog')")
        self.assertTrue(encrypted)
        self.assertNotIn("First account fish",encrypted)
        page.goto(self.url+"beta-auth.html")
        page.get_by_role("button",name="Switch account").click()
        self.login(page,"second@example.invalid")
        self.unlock(page)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).not_to_contain_text("First account fish")
        expect(page.locator("#logentries")).not_to_contain_text("Guest-only fish")
        self.add_log(page,"Second account fish")
        page.goto(self.url+"beta-auth.html")
        page.get_by_role("button",name="Switch account").click()
        self.login(page,"first@example.invalid")
        page.get_by_label("Workspace passphrase",exact=True).fill("incorrect-synthetic-passphrase")
        page.get_by_role("button",name="Unlock private workspace").click()
        expect(page.get_by_role("status")).to_contain_text("could not unlock")
        self.unlock(page,new=False)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("First account fish")
        expect(page.locator("#logentries")).not_to_contain_text("Second account fish")

    def test_offline_workspace_and_expiration_and_suspension(self):
        page=self.page(mobile=True,worker=True)
        page.add_init_script("""Object.defineProperty(navigator,'onLine',{
            configurable:true,get:()=>sessionStorage.getItem('simulated-offline')!=='yes'
        })""")
        page.goto(self.url+"beta-auth.html")
        self.login(page,"offline@example.invalid")
        self.unlock(page)
        page.wait_for_function("Boolean(navigator.serviceWorker.controller)",timeout=20000)
        self.add_log(page,"Offline private fish")
        # Exercise an origin outage through the real service worker. WebKit's
        # Playwright offline mode rejects navigation before the worker can run.
        page.evaluate("sessionStorage.setItem('simulated-offline','yes')")
        self.assertTrue(page.goto(self.url+"offline-check#log").ok)
        expect(page.locator("#logentries")).to_contain_text("Offline private fish")
        page.locator("#logspecies").fill("Added while offline")
        page.get_by_role("button",name="Save fishing log entry").click()
        expect(page.locator("#logentries")).to_contain_text("Added while offline")
        page.evaluate("""() => {
          const key='marinecast-beta-session';
          const session=JSON.parse(sessionStorage.getItem(key));
          session.expires_at=Math.floor(Date.now()/1000)-1;
          sessionStorage.setItem(key,JSON.stringify(session));
        }""")
        expect(page.get_by_role("heading",name="Private workspace locked")).to_be_visible()
        expect(page.get_by_text("Offline private fish")).to_have_count(0)
        self.assertIsNone(page.evaluate("sessionStorage.getItem('marinecast-beta-session')"))
        page.evaluate("sessionStorage.removeItem('simulated-offline')")
        page.goto(self.url+"beta-auth.html")
        self.login(page,"offline@example.invalid")
        self.unlock(page,new=False)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("Added while offline")
        page.evaluate("sessionStorage.setItem('test-suspended','yes');window.dispatchEvent(new Event('online'))")
        expect(page.get_by_role("status")).to_contain_text("suspended",timeout=10000)
        expect(page.get_by_text("Added while offline")).to_have_count(0)
        page.evaluate("sessionStorage.removeItem('test-suspended')")
        self.login(page,"offline@example.invalid")
        self.unlock(page,new=False)
        page.goto(self.url+"#backups")
        page.evaluate("sessionStorage.setItem('simulated-offline','yes')")
        page.get_by_role("button",name="Lock private workspace").click()
        expect(page.get_by_role("heading",name="Private workspace locked")).to_be_visible()
        self.assertIsNone(page.evaluate("sessionStorage.getItem('marinecast-beta-session')"))
        self.assertIsNone(page.evaluate("sessionStorage.getItem('marinecast-private-unlock')"))

    def test_revision_conflict_and_interrupted_sync(self):
        page=self.page()
        remote={}
        state={"disconnect":False}
        def service(action,account,args):
            row=remote.get(account)
            if action=="read":
                return row
            if (row["revision"] if row else 0)!=args["expected_revision"]:
                return None
            new={"revision":args["expected_revision"]+1,"backup":args["snapshot"]}
            remote[account]=new
            if state["disconnect"]:
                state["disconnect"]=False
                raise RuntimeError("Simulated connection interruption after commit")
            return new["revision"]
        page.expose_function("syntheticBackup",service)
        page.goto(self.url+"beta-auth.html")
        self.login(page,"sync@example.invalid")
        self.unlock(page)
        self.add_log(page,"Base fish")
        page.goto(self.url+"#backups")
        page.get_by_role("button",name="Enable cloud sync").click()
        expect(page.locator("#sync-status")).to_contain_text("Synchronized",timeout=10000)
        account="sync@example.invalid"
        self.assertEqual(remote[account]["revision"],1)
        remote[account]["backup"]["entries"][0]["species"]="Other device fish"
        remote[account]["revision"]=2
        self.add_log(page,"Local-only fish")
        page.goto(self.url+"#backups")
        expect(page.locator("#sync-status")).to_contain_text("needs your review",timeout=10000)
        self.assertEqual(remote[account]["backup"]["entries"][0]["species"],"Other device fish")
        expect(page.get_by_role("button",name="Export cloud copy")).to_be_visible()
        page.get_by_role("button",name="Keep this device").click()
        expect(page.locator("#sync-status")).to_contain_text("Synchronized",timeout=10000)
        self.assertEqual(remote[account]["revision"],3)
        state["disconnect"]=True
        self.add_log(page,"Interrupted upload fish")
        page.goto(self.url+"#backups")
        expect(page.locator("#sync-status")).to_contain_text("pending or unavailable",timeout=10000)
        page.get_by_role("button",name="Sync now").click()
        expect(page.locator("#sync-status")).to_contain_text("Synchronized",timeout=10000)
        self.assertEqual(remote[account]["revision"],4)
        self.assertEqual(len(remote[account]["backup"]["entries"]),3)

    def test_cloud_restore_preserves_active_trip_and_device_removal_keeps_backup(self):
        page=self.page(mobile=True)
        active_trip={
            "version":1,"id":"trip-example","state":"active","date":"2026-11-28",
            "location":{"name":"Synthetic Cove","latitude":37.5,"longitude":-122.4},
            "region":"bay","method":"shore",
            "catches":[{"id":"lingcod","name":"Lingcod","retained":2,"released":1}]
        }
        backup={
            "format":"marinecast-backup","version":2,"release":"3.4.1",
            "locations":[{"id":"fixture-cove","name":"Synthetic Cove","latitude":37.5,"longitude":-122.4}],
            "favorites":{"locations":["fixture-cove"],"species":["lingcod"]},
            "entries":[],"activeTrip":active_trip,"lastLocation":["Synthetic Cove",37.5,-122.4],
            "recentPlaces":[],"preferences":{"marinecastAppearance":"light"}
        }
        def service(action,account,args):
            if action=="save":
                raise AssertionError("Restoring and removing the device copy should never overwrite the cloud")
            return {"revision":8,"backup":backup}
        page.expose_function("syntheticBackup",service)
        page.goto(self.url+"beta-auth.html")
        self.login(page,"restore@example.invalid")
        self.unlock(page)
        page.goto(self.url+"#backups")
        page.get_by_role("button",name="Enable cloud sync").click()
        expect(page.locator("#sync-status")).to_contain_text("Synchronized",timeout=12000)
        current=page.evaluate("""() => ({
          trip:JSON.parse(MarineData.getValue('marinecastCatchTrip')),
          places:JSON.parse(MarineData.getValue('marinecastCustomSpots')),
          favorites:JSON.parse(MarineData.getValue('marinecastFavoriteSpecies')),
          theme:MarineData.getValue('marinecastAppearance')
        })""")
        self.assertEqual(current["trip"],active_trip)
        self.assertEqual(current["places"][0][:3],["Synthetic Cove",37.5,-122.4])
        self.assertEqual(current["favorites"],["lingcod"])
        self.assertEqual(current["theme"],"light")
        page.get_by_text("Delete personal data",exact=True).click()
        page.locator("#delete-local-data").click()
        expect(page.locator("#backup-status")).to_contain_text("Personal data removed")
        self.assertIsNone(page.evaluate("MarineData.getValue('marinecastCatchTrip')"))
        expect(page.get_by_role("button",name="Enable cloud sync")).to_be_visible()
        page.get_by_role("button",name="Enable cloud sync").click()
        expect(page.locator("#sync-status")).to_contain_text("Synchronized",timeout=12000)
        self.assertEqual(page.evaluate("JSON.parse(MarineData.getValue('marinecastCatchTrip'))"),active_trip)

    def test_mfa_duplicate_unfinished_setup_can_be_replaced_and_resumed(self):
        page=self.page(mobile=True)
        page.goto(self.url+"beta-owner.html")
        page.evaluate("""sessionStorage.setItem('test-factors',JSON.stringify([
          {id:'retry-one',factor_type:'totp',status:'unverified'},
          {id:'retry-two',factor_type:'totp',status:'unverified'},
          {id:'phone',factor_type:'phone',status:'unverified'}
        ]))""")
        self.login(page,"owner@example.invalid")
        expect(page.get_by_text("Multiple unfinished setups",exact=False)).to_be_visible()
        page.get_by_role("button",name="Restart authenticator setup").click()
        expect(page.get_by_text("SYNTHETIC-SETUP-KEY")).to_be_visible()
        calls=page.evaluate("window.syntheticCalls.filter(call=>call.startsWith('unenroll:'))")
        self.assertEqual(calls,["unenroll:retry-one","unenroll:retry-two"])
        page.reload()
        expect(page.get_by_role("button",name="Verify saved authenticator")).to_be_visible()
        expect(page.get_by_text("SYNTHETIC-SETUP-KEY")).to_have_count(0)
        page.get_by_label("Authenticator code").fill("000000")
        page.get_by_role("button",name="Verify saved authenticator").click()
        expect(page.get_by_role("status")).to_contain_text("Verification failed")
        page.get_by_label("Authenticator code").fill("123456")
        page.get_by_role("button",name="Verify saved authenticator").click()
        expect(page.get_by_role("heading",name="Manage accounts")).to_be_visible()

    def test_verified_mfa_factor_takes_precedence_over_unfinished_setup(self):
        page=self.page()
        page.goto(self.url+"beta-owner.html")
        page.evaluate("""sessionStorage.setItem('test-factors',JSON.stringify([
          {id:'verified',factor_type:'totp',status:'verified'},
          {id:'unfinished',factor_type:'totp',status:'unverified'}
        ]))""")
        self.login(page,"owner@example.invalid")
        expect(page.get_by_role("button",name="Verify code",exact=True)).to_be_visible()
        expect(page.get_by_role("button",name="Restart authenticator setup")).to_have_count(0)
        page.get_by_label("Authenticator code").fill("123456")
        page.get_by_role("button",name="Verify code",exact=True).click()
        expect(page.get_by_role("heading",name="Manage accounts")).to_be_visible()
        self.assertEqual(page.evaluate("window.syntheticCalls.filter(call=>call.startsWith('unenroll:'))"),[])

    def test_verified_session_resumes_unlocked_workspace_in_same_tab(self):
        page=self.page(mobile=True)
        page.goto(self.url+"beta-auth.html")
        self.login(page,"resume@example.invalid")
        self.unlock(page)
        self.add_log(page,"Resume sample")
        page.goto(self.url+"beta-auth.html")
        expect(page.get_by_role("link",name="Resume private workspace")).to_be_visible()
        expect(page.get_by_label("Workspace passphrase",exact=True)).to_have_count(0)
        page.get_by_role("link",name="Resume private workspace").click()
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("Resume sample")

    def test_single_password_and_recovery_preserve_existing_records(self):
        page=self.page(mobile=True,simplified=True)
        page.goto(self.url+"beta-auth.html")
        page.goto(self.url+"beta-auth.html?flow=invite#type=invite&token_hash=synthetic-valid")
        page.evaluate("sessionStorage.setItem('synthetic-recovery-account','single-login@example.invalid')")
        page.get_by_role("button",name="Continue to password setup").click()
        page.get_by_label("New password",exact=True).fill("synthetic-password")
        page.get_by_label("Confirm password",exact=True).fill("synthetic-password")
        page.get_by_role("button",name="Save password").click()
        expect(page.get_by_role("status")).to_contain_text("Password saved")
        self.login(page,"single-login@example.invalid")
        expect(page).to_have_url(self.url+"#overview",timeout=45000)
        self.add_log(page,"Encrypted one-login catch")
        page.goto(self.url+"beta-auth.html")
        page.get_by_role("button",name="Generate workspace recovery code").click()
        code=page.locator("code").inner_text()
        private_prefix="marinecast-private:single-login@example.invalid:"
        row=page.evaluate("(key)=>localStorage.getItem(key)",private_prefix+"marinecastFishingLog")
        self.assertNotIn("Encrypted one-login catch",row)
        self.assertNotIn(code,page.evaluate("(key)=>localStorage.getItem(key)",private_prefix+"workspace-key-v2"))
        page.get_by_role("button",name="Sign out",exact=True).click()
        self.reset_account_password(page,"single-login@example.invalid","synthetic-new-password")
        self.login(page,"single-login@example.invalid","synthetic-new-password")
        expect(page.get_by_role("status")).to_contain_text("Existing records were kept",timeout=45000)
        page.get_by_text("Recover this workspace",exact=True).click()
        pane=page.locator("details").filter(has_text="Recover this workspace")
        pane.get_by_label("Account password",exact=True).fill("synthetic-new-password")
        pane.get_by_label("Workspace recovery code").fill("A"*43+"=")
        pane.get_by_role("button",name="Recover workspace").click()
        expect(page.get_by_role("status")).to_contain_text("That recovery code could not open")
        original=page.evaluate("(key)=>localStorage.getItem(key)",private_prefix+"workspace-key-v2")
        self.assertEqual(page.evaluate("(key)=>localStorage.getItem(key)",private_prefix+"marinecastFishingLog"),row)
        pane.get_by_label("Workspace recovery code").fill(code)
        pane.get_by_role("button",name="Recover workspace").click()
        expect(page).to_have_url(self.url+"#overview",timeout=45000)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("Encrypted one-login catch")
        wrapper=page.evaluate("(key)=>JSON.parse(localStorage.getItem(key))",private_prefix+"workspace-key-v2")
        self.assertEqual(wrapper["recovery"],json.loads(original)["recovery"])
        self.assertNotEqual(wrapper["password"],json.loads(original)["password"])
        self.assertEqual(page.evaluate("(key)=>localStorage.getItem(key)",private_prefix+"marinecastFishingLog"),row)

    def test_legacy_migration_preserves_ciphertext_and_original_passphrase(self):
        page=self.page(mobile=True)
        page.goto(self.url+"beta-auth.html")
        page.evaluate("sessionStorage.setItem('synthetic-signin-password','short-pass')")
        self.login(page,"migration@example.invalid","short-pass")
        self.unlock(page)
        self.add_log(page,"Legacy catch to preserve")
        prefix="marinecast-private:migration@example.invalid:"
        keys=[prefix+"marinecastFishingLog",prefix+"salt"]
        original=page.evaluate("(keys)=>keys.map(key=>localStorage.getItem(key))",keys)
        page.context.add_cookies([{"name":"marine-test-simple","value":"1","url":self.url}])
        page.goto(self.url+"beta-auth.html")
        migration = page.locator("form").filter(has=page.get_by_role("button",name="Enable account-password unlock"))
        migration.get_by_label("Account password",exact=True).fill("short-pass")
        migration.get_by_role("button",name="Enable account-password unlock").click()
        expect(page.get_by_role("status")).to_contain_text("Upgrade your account password")
        upgrade = page.locator("details[data-password-upgrade]")
        upgrade.get_by_label("Account password",exact=True).fill("short-pass")
        upgrade.get_by_label("New password",exact=True).fill("synthetic-password")
        upgrade.get_by_label("Confirm password",exact=True).fill("synthetic-password")
        upgrade.get_by_role("button",name="Save upgraded password").click()
        expect(page.get_by_role("status")).to_contain_text("Password saved")
        self.assertEqual(page.evaluate("(keys)=>keys.map(key=>localStorage.getItem(key))",keys),original)
        self.login(page,"migration@example.invalid")
        self.unlock(page,new=False)
        page.goto(self.url+"beta-auth.html")
        migration.get_by_label("Account password",exact=True).fill("synthetic-password")
        page.get_by_role("button",name="Enable account-password unlock").click()
        expect(page.get_by_role("status")).to_contain_text("original workspace passphrase still works",timeout=45000)
        self.assertEqual(page.evaluate("(keys)=>keys.map(key=>localStorage.getItem(key))",keys),original)
        page.get_by_role("button",name="Sign out",exact=True).click()
        self.login(page,"migration@example.invalid")
        expect(page).to_have_url(self.url+"#overview",timeout=45000)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("Legacy catch to preserve")
        self.assertEqual(page.evaluate("(keys)=>keys.map(key=>localStorage.getItem(key))",keys),original)
        page.goto(self.url+"beta-auth.html")
        page.get_by_role("button",name="Sign out",exact=True).click()
        self.reset_account_password(page,"migration@example.invalid","replacement-password")
        self.login(page,"migration@example.invalid","replacement-password")
        expect(page.get_by_role("status")).to_contain_text("Use its recovery code or original passphrase",timeout=45000)
        page.get_by_text("Recover this workspace",exact=True).click()
        page.get_by_text("Use original workspace passphrase",exact=True).click()
        page.get_by_label("Workspace passphrase",exact=True).fill("synthetic-vault-passphrase")
        page.get_by_role("button",name="Unlock with original passphrase").click()
        expect(page.get_by_role("status")).to_contain_text("Workspace unlocked")
        reconnect = page.locator("details[data-password-reconnect]")
        reconnect.get_by_label("Account password",exact=True).fill("incorrect-password")
        reconnect.get_by_role("button",name="Reconnect account password").click()
        expect(page.get_by_role("status")).to_contain_text("Account password could not be verified")
        # Supabase keeps the valid session after a failed password check.
        reconnect.get_by_label("Account password",exact=True).fill("replacement-password")
        reconnect.get_by_role("button",name="Reconnect account password").click()
        expect(page.get_by_role("status")).to_contain_text("original workspace passphrase still works",timeout=45000)
        self.assertEqual(page.evaluate("(keys)=>keys.map(key=>localStorage.getItem(key))",keys),original)
        page.get_by_role("button",name="Sign out",exact=True).click()
        self.login(page,"migration@example.invalid","replacement-password")
        expect(page).to_have_url(self.url+"#overview",timeout=45000)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("Legacy catch to preserve")

    def test_account_cloud_recovery_download_and_restore_are_read_only(self):
        locked=self.page(mobile=True,simplified=True)
        backup={"format":"marinecast-backup","version":2,"locations":[
            {"id":"cloud-cove","name":"Cloud Cove","latitude":37.5,"longitude":-122.4}],
            "favorites":{"locations":["cloud-cove"],"species":["lingcod"]},
            "entries":[],"activeTrip":None,"lastLocation":None,"recentPlaces":[],"preferences":{}}
        calls=[]
        def service(action,account,args):
            calls.append((action,account))
            self.assertEqual(action,"read")
            if account=="cloud-recovery@example.invalid":
                return {"backup":backup,"revision":4}
            return None
        locked.expose_function("syntheticBackup",service)
        locked.goto(self.url+"beta-auth.html")
        self.login(locked,"cloud-recovery@example.invalid")
        expect(locked).to_have_url(self.url+"#overview",timeout=45000)
        self.add_log(locked,"Unsynced fish stays here")
        locked.goto(self.url+"beta-auth.html")
        locked.get_by_role("button",name="Sign out",exact=True).click()
        self.reset_account_password(locked,"cloud-recovery@example.invalid","replacement-password")
        self.login(locked,"cloud-recovery@example.invalid","replacement-password")
        expect(locked.get_by_role("status")).to_contain_text("Existing records were kept",timeout=45000)
        key="marinecast-private:cloud-recovery@example.invalid:marinecastFishingLog"
        original=locked.evaluate("(key)=>localStorage.getItem(key)",key)
        locked.get_by_text("Recover from a cloud backup",exact=True).click()
        with locked.expect_download() as result:
            locked.get_by_role("button",name="Download last synced backup").click()
        self.assertEqual(json.loads(Path(result.value.path()).read_text()),backup)
        self.assertEqual(locked.evaluate("(key)=>localStorage.getItem(key)",key),original)

        fresh=self.page(mobile=True,simplified=True)
        fresh.goto(self.url+"beta-auth.html")
        fresh.evaluate("sessionStorage.setItem('synthetic-signin-password','replacement-password')")
        self.login(fresh,"cloud-recovery@example.invalid","replacement-password")
        expect(fresh).to_have_url(self.url+"#overview",timeout=45000)
        fresh.goto(self.url+"#backups")
        fresh.locator("#restore").set_input_files({
            "name":result.value.suggested_filename,"mimeType":"application/json","buffer":result.value.path().read_bytes()
        })
        expect(fresh.locator("#restore-summary")).to_contain_text("1 saved locations to add")
        fresh.get_by_role("button",name="Restore backup").click()
        expect(fresh.locator("#backup-status")).to_contain_text("Backup merged into this device")
        self.assertEqual(fresh.evaluate("JSON.parse(MarineData.getValue('marinecastFavoriteSpecies'))"),["lingcod"])
        self.assertEqual(calls,[("read","cloud-recovery@example.invalid")])

    def test_device_prf_round_trip_with_synthetic_credential(self):
        page=self.page(simplified=True)
        page.add_init_script("""(() => {
            if(!window.PublicKeyCredential)window.PublicKeyCredential=function(){};
            const rawId=new Uint8Array([12,34]).buffer;
            window.syntheticNoPRF=false;
            const credential={rawId,getClientExtensionResults:()=>window.syntheticNoPRF?{}:
                {prf:{results:{first:new Uint8Array(32).fill(7).buffer}}}};
            Object.defineProperty(navigator,'credentials',{value:{
                create:async options=>{
                    if(options.publicKey.authenticatorSelection.userVerification!=='required')throw Error('No user verification');
                    return credential;
                },
                get:async options=>{
                    if(options.publicKey.userVerification!=='required')throw Error('No user verification');
                    return credential;
                }
            }});
        })()""")
        page.goto(self.url+"beta-auth.html")
        self.login(page,"device@example.invalid")
        expect(page).to_have_url(self.url+"#overview",timeout=45000)
        self.add_log(page,"Device catch")
        page.goto(self.url+"beta-auth.html")
        page.evaluate("window.syntheticNoPRF=true")
        page.get_by_role("button",name="Enable device unlock").click()
        expect(page.get_by_role("status")).to_contain_text("compatible unlock key")
        page.evaluate("window.syntheticNoPRF=false")
        page.get_by_role("button",name="Enable device unlock").click()
        expect(page.get_by_role("status")).to_contain_text("Device unlock is ready")
        page.evaluate("sessionStorage.removeItem('marinecast-private-unlock')")
        page.reload()
        page.get_by_role("button",name="Unlock with this device").click()
        expect(page).to_have_url(self.url+"#overview",timeout=45000)
        page.goto(self.url+"#log")
        expect(page.locator("#logentries")).to_contain_text("Device catch")

    def test_trusted_cold_launch_offline_logging_expiry_and_reconnect(self):
        first=self.page(mobile=True,worker=True,simplified=True)
        context=first.context
        context.add_cookies([{"name":"marine-test-trust","value":"1","url":self.url}])
        context.add_init_script("""(() => {
          Object.defineProperty(navigator,'onLine',{
            configurable:true,get:()=>localStorage.getItem('test-network-down')!=='yes'
          });
          const call=window.fetch.bind(window);
          const bytes=new TextEncoder();
          const encode=data=>btoa(String.fromCharCode(...data)).replace(/=/g,'').replace(/\\+/g,'-').replace(/\\//g,'_');
          const url='/api/marinecast-account/';
          window.fetch=async (resource,options) => {
            if(typeof resource!=='string'||!resource.startsWith(url))return call(resource,options);
            if(!navigator.onLine)throw Error('Synthetic connection interrupted');
            const action=resource.slice(url.length);
            if(action==='login')localStorage.setItem('test-cookie-account',JSON.parse(options.body).email);
            const email=localStorage.getItem('test-cookie-account');
            if(!email||localStorage.getItem('test-browser-revoked')==='yes')return Response.json({}, {status:401});
            const device='offline-device';
            if(action==='lease'){
              const keys=await crypto.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},true,['sign','verify']);
              const now=Math.floor(Date.now()/1000);
              const payload=encode(bytes.encode(JSON.stringify({v:1,sub:email,device,aud:location.origin,iat:now,exp:now+86400})));
              const signature=await crypto.subtle.sign({name:'ECDSA',hash:'SHA-256'},keys.privateKey,bytes.encode(payload));
              return Response.json({token:payload+'.'+encode(new Uint8Array(signature)),key:await crypto.subtle.exportKey('jwk',keys.publicKey)});
            }
            if(action==='verify-password')return Response.json({verified:true});
            return Response.json({device,session:{access_token:'synthetic-access-only',user:{id:email,email},
                expires_at:Math.floor(Date.now()/1000)+3600}});
          };
        })()""")
        cloud={}
        def service(action,account,args):
            row=cloud.get(account)
            if action=="read":return row
            if (row["revision"] if row else 0)!=args["expected_revision"]:return None
            cloud[account]={"revision":args["expected_revision"]+1,"backup":args["snapshot"]}
            return cloud[account]["revision"]
        context.expose_function("syntheticBackup",service)
        first.goto(self.url+"beta-auth.html")
        first.get_by_label("Stay signed in on this browser").check()
        self.login(first,"trust-offline@example.invalid")
        expect(first).to_have_url(self.url+"#overview",timeout=45000)
        first.wait_for_function("Boolean(navigator.serviceWorker.controller)",timeout=20000)
        self.add_log(first,"Before the trip")
        first.goto(self.url+"#backups")
        first.get_by_role("button",name="Enable cloud sync").click()
        expect(first.locator("#sync-status")).to_contain_text("Synchronized",timeout=12000)
        first.close()

        restored=context.new_page()
        restored.route("https://**/*",lambda route:route.abort())
        restored.goto(self.url+"#overview")
        expect(restored.get_by_role("heading",name="trust-offline@example.invalid")).to_be_visible()
        self.assertIsNone(restored.evaluate("JSON.parse(sessionStorage.getItem('marinecast-beta-session')).refresh_token"))
        restored.evaluate("localStorage.setItem('test-network-down','yes')")
        restored.close()

        offline=context.new_page()
        offline.route("https://**/*",lambda route:route.abort())
        self.assertTrue(offline.goto(self.url+"offline-check#overview").ok)
        expect(offline.get_by_role("heading",name="Private workspace locked")).to_be_visible()
        lease=offline.evaluate("localStorage.getItem('marinecast-offline-lease')")
        offline.evaluate("""() => {
            const key='marinecast-offline-lease', record=JSON.parse(localStorage.getItem(key));
            record.token=record.token.replace(/\\..+$/, '.AAAAAAAAAAAAAAAAAAAA');
            localStorage.setItem(key,JSON.stringify(record));
        }""")
        offline.get_by_label("MarineCast account password").fill("synthetic-password")
        offline.get_by_role("button",name="Unlock offline",exact=True).click()
        expect(offline.get_by_role("status")).to_contain_text("could not be verified")
        offline.evaluate("(value)=>localStorage.setItem('marinecast-offline-lease',value)",lease)
        offline.evaluate("window.realNow=Date.now; Date.now=()=>window.realNow()+86401000")
        offline.get_by_role("button",name="Unlock offline",exact=True).click()
        expect(offline.get_by_role("status")).to_contain_text("Offline access expired")
        offline.evaluate("Date.now=window.realNow")
        offline.get_by_role("button",name="Unlock offline",exact=True).click()
        expect(offline).to_have_url(self.url+"#overview",timeout=45000)
        expect(offline.locator("#offline-forecast-notice")).to_be_visible()
        self.add_log(offline,"Logged without cell service")
        offline.goto(self.url+"#backups")
        offline.evaluate("localStorage.removeItem('test-network-down');window.dispatchEvent(new Event('online'))")
        expect(offline.locator("#sync-status")).to_contain_text("Synchronized",timeout=12000)
        self.assertEqual(cloud["trust-offline@example.invalid"]["backup"]["entries"][0]["species"],"Logged without cell service")
        offline.evaluate("localStorage.setItem('test-browser-revoked','yes');window.dispatchEvent(new Event('online'))")
        expect(offline.get_by_role("heading",name="Sign in",exact=True)).to_be_visible(timeout=12000)
        self.assertIsNone(offline.evaluate("localStorage.getItem('marinecast-offline-lease')"))
