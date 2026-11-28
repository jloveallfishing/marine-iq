"""Browser tests with an in-process synthetic Supabase client."""
import functools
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

    def page(self, mobile=False, dark=False):
        layout = self.playwright.devices["iPhone 13"] if mobile else {"viewport":{"width":1365,"height":900}}
        context = self.browser.new_context(**layout, color_scheme="dark" if dark else "light", service_workers="block")
        self.addCleanup(context.close)
        page = context.new_page()
        page.route("https://**/*", lambda route: route.abort())
        page.route(f"{ORIGIN}/**", lambda route: route.fulfill(body='<svg xmlns="http://www.w3.org/2000/svg" width="240" height="120"/>', content_type="image/svg+xml"))
        page.route("**/vendor/supabase/supabase.js", lambda route: route.fulfill(path=MOCK, content_type="text/javascript"))
        page.route("**/beta-config.json", lambda route: route.fulfill(json={
            "url":ORIGIN,"publicKey":"sb_publishable_synthetic","recoveryEnabled":True,"invitationsEnabled":True
        }))
        page.on("dialog", lambda dialog: dialog.accept())
        return page

    def screenshot(self,page,name):
        output = os.getenv("MARINECAST_SCREENSHOTS")
        if output:
            folder = Path(output)
            folder.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=folder / name, full_page=True, animations="disabled")

    def login(self,page,email):
        signin = page.get_by_role("button",name="Sign in",exact=True)
        page.get_by_label("Email address",exact=True).first.fill(email)
        page.get_by_label("Password",exact=True).fill("synthetic-password")
        signin.click()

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
        page.goto(self.url+"beta-auth.html#type=invite&token_hash=synthetic-valid")
        expect(page.get_by_role("heading",name="Activate your invitation")).to_be_visible()
        self.assertNotIn("token_hash",page.url)
        self.screenshot(page,"mobile-invitation.png")
        page.reload()
        expect(page.get_by_role("heading",name="Activate your invitation")).to_be_visible()
        page.get_by_label("New password").fill("synthetic-password")
        page.get_by_label("Confirm password").fill("synthetic-password")
        page.get_by_role("button",name="Save password").click()
        expect(page.get_by_role("status")).to_contain_text("Password saved")
        page.goto(self.url+"beta-auth.html#type=recovery&token_hash=synthetic-valid")
        expect(page.get_by_role("heading",name="Reset your password")).to_be_visible()
        page.goto(self.url+"beta-auth.html#type=recovery&token_hash=missing")
        expect(page.get_by_role("status")).to_contain_text("invalid or expired")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))

    def test_desktop_owner_mfa_membership_and_photo_management(self):
        page = self.page()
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
        invites.get_by_role("button",name="Send invitation").click()
        expect(page.get_by_role("status")).to_contain_text("Invitation request accepted")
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
        expect(published).to_have_count(0)
        expect(page.get_by_role("dialog")).to_be_hidden()
        expect(page.get_by_role("button",name="Enlarge Blue rockfish photo",exact=True)).to_be_visible()
