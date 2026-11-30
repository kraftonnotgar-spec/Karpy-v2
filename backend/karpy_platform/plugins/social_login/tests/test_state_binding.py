import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

from app.database import get_db
from karpy_platform.plugins.social_login import routes

URL = "https://accounts.google.com/o/oauth2/v2/auth?client_id=c&state=STATE-VALUE-0123456789-abcdefghij&nonce=n"


def build():
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/plugins/social_login")
    async def db():
        yield None
    app.dependency_overrides[get_db] = db
    return app


class StateBindingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=build()), base_url="https://cms.example.com")
        config = SimpleNamespace(configured=True)
        self.patches = [patch.object(routes, "google_configuration", AsyncMock(return_value=config)),
                        patch.object(routes, "create_google_flow", AsyncMock(return_value=URL))]
        for item in self.patches:
            item.start()
        self.consume = patch.object(routes, "consume_flow", AsyncMock(side_effect=AssertionError("must not consume")))
        self.consume.start()

    async def asyncTearDown(self):
        for item in [*self.patches, self.consume]:
            item.stop()
        await self.http.aclose()

    async def test_redirect_stores_the_state_in_a_protected_cookie(self):
        response = await self.http.get("/api/plugins/social_login/google/redirect")
        self.assertEqual(response.status_code, 302)
        cookie = response.headers["set-cookie"]
        self.assertIn("karpy_oauth_state=STATE-VALUE-0123456789-abcdefghij", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("samesite=lax", cookie.lower())

    async def test_callback_from_another_browser_is_dropped_before_the_flow_is_used(self):
        response = await self.http.get("/api/plugins/social_login/google/callback",
                                       params={"state": "STATE-VALUE-0123456789-abcdefghij", "code": "attacker-code"})
        self.assertEqual(response.status_code, 403)

    async def test_callback_with_a_different_state_cookie_is_dropped(self):
        self.http.cookies.set("karpy_oauth_state", "OTHER-STATE", domain="cms.example.com",
                              path="/api/plugins/social_login/google")
        response = await self.http.get("/api/plugins/social_login/google/callback",
                                       params={"state": "STATE-VALUE-0123456789-abcdefghij", "code": "attacker-code"})
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
