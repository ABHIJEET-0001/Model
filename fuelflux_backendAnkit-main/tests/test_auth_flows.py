import pytest
from httpx import AsyncClient, ASGITransport

from main import app
from src.core.security import hash_password
from src.db.models.user import User, OTPCode


@pytest.mark.asyncio
async def test_forgot_password_no_leak_and_otp_reset_flow(monkeypatch):
    from src.api.v1 import auth as auth_module

    captured_otps = []
    monkeypatch.setattr(
        auth_module,
        "send_2fa_email",
        lambda to_email, otp_code, account_email=None: captured_otps.append(otp_code) or True,
    )

    user = User(
        email="reset.user@fuelflux.com",
        phone="+919988776655",
        full_name="Reset Tester",
        hashed_password=hash_password("OldPass@123"),
        roles=["pump_owner"],
        is_active=True,
    )
    await user.insert()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Anti-enumeration & no token leak on /forgot-password
        r_unknown = await client.post("/api/v1/auth/forgot-password", json={"email": "nobody@fuelflux.com"})
        assert r_unknown.status_code == 200
        assert "reset_token" not in r_unknown.json()

        r_known = await client.post("/api/v1/auth/forgot-password", json={"email": "RESET.USER@FUELFLUX.COM"})
        assert r_known.status_code == 200
        assert "reset_token" not in r_known.json()

        # 2. Send OTP case-insensitively without leaking OTP in response or DB
        r_otp = await client.post(
            "/api/v1/auth/send-otp",
            json={"identifier": "RESET.USER@FUELFLUX.COM", "purpose": "reset"},
        )
        assert r_otp.status_code == 200
        otp_body = r_otp.json()
        assert otp_body["success"] is True
        assert "otp" not in otp_body
        assert len(captured_otps) == 1
        dispatched_code = captured_otps[0]

        # Fetch stored OTP from DB — must be hashed, never plaintext
        otp_doc = await OTPCode.find_one(OTPCode.identifier == "reset.user@fuelflux.com", OTPCode.purpose == "reset")
        assert otp_doc is not None
        assert otp_doc.code == ""
        assert otp_doc.code_hash

        # 3. Verify OTP with purpose='reset' issues reset_token
        r_verify = await client.post(
            "/api/v1/auth/verify-otp",
            json={"identifier": "RESET.USER@FUELFLUX.COM", "code": dispatched_code, "purpose": "reset"},
        )
        assert r_verify.status_code == 200
        reset_token = r_verify.json().get("reset_token")
        assert reset_token

        # 4. Reset password succeeds once, then rejects token reuse
        r_reset = await client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "new_password": "NewPassword@123"},
        )
        assert r_reset.status_code == 200

        r_reuse = await client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "new_password": "AnotherPassword@123"},
        )
        assert r_reuse.status_code == 400

        # 5. New password works for login & /auth/me works
        r_login = await client.post(
            "/api/v1/auth/login",
            json={"emailOrPhone": "reset.user@fuelflux.com", "password": "NewPassword@123"},
        )
        assert r_login.status_code == 200
        token = r_login.json()["accessToken"]

        r_me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert r_me.status_code == 200
        assert r_me.json()["user"]["email"] == "reset.user@fuelflux.com"


@pytest.mark.asyncio
async def test_google_login_verification_and_first_login_creation(monkeypatch):
    from src.api.v1 import auth as auth_module
    from src.core.config import settings

    class FakeResp:
        def __init__(self, status_code, data):
            self.status_code = status_code
            self._data = data
            self.text = str(data)

        def json(self):
            return self._data

    def make_client(status_code, payload):
        class FakeClient:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, url, params=None):
                return FakeResp(status_code, payload)

        return FakeClient

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "real-client-id.apps.googleusercontent.com")

    # 1. Wrong audience rejected with 401
    monkeypatch.setattr(
        auth_module.httpx,
        "AsyncClient",
        make_client(200, {"email": "guser@fuelflux.com", "aud": "wrong-aud", "email_verified": "true"}),
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r_aud = await client.post("/api/v1/auth/google", json={"id_token": "tok1"})
        assert r_aud.status_code == 401

        # 2. Unverified Google email rejected with 400
        monkeypatch.setattr(
            auth_module.httpx,
            "AsyncClient",
            make_client(200, {"email": "guser@fuelflux.com", "aud": "real-client-id.apps.googleusercontent.com", "email_verified": "false"}),
        )
        r_unv = await client.post("/api/v1/auth/google", json={"id_token": "tok2"})
        assert r_unv.status_code == 400

        # 3. Valid first-time Google user auto-creates account & returns tokens
        monkeypatch.setattr(
            auth_module.httpx,
            "AsyncClient",
            make_client(
                200,
                {
                    "email": "FirstTime.Google@FuelFlux.com",
                    "name": "First Time Google",
                    "aud": "real-client-id.apps.googleusercontent.com",
                    "email_verified": "true",
                },
            ),
        )
        r_ok = await client.post("/api/v1/auth/google", json={"id_token": "tok3"})
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["isNewUser"] is True
        assert body["user"]["email"] == "firsttime.google@fuelflux.com"
        assert body["accessToken"]

        # 4. Subsequent login matches existing user case-insensitively
        r_again = await client.post("/api/v1/auth/google", json={"id_token": "tok3"})
        assert r_again.status_code == 200
        assert r_again.json()["isNewUser"] is False


@pytest.mark.asyncio
async def test_role_isolation_remember_me_and_security_guards():
    from jose import jwt
    from src.core.security import hash_password, verify_password
    from src.core.config import settings

    # Long multi-byte password should hash & verify without >72-byte crash
    long_pw = "अ" * 30 + "Test@123"
    h = hash_password(long_pw)
    assert verify_password(long_pw, h) is True
    assert verify_password("wrong", "not-a-valid-bcrypt-hash") is False

    owner = User(
        email="strict.owner@fuelflux.com",
        phone="+14155550199",
        full_name="Strict Owner",
        hashed_password=hash_password("Pass@1234"),
        roles=["pump_owner"],
        is_active=True,
    )
    await owner.insert()

    investor = User(
        email="strict.inv@fuelflux.com",
        full_name="Strict Investor",
        hashed_password=hash_password("Pass@1234"),
        roles=["investor"],
        is_active=True,
    )
    await investor.insert()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Remember-me false vs true changes refresh token lifetime
        r_short = await client.post("/api/v1/auth/login", json={"emailOrPhone": "+14155550199", "password": "Pass@1234", "rememberMe": False})
        r_long = await client.post("/api/v1/auth/login", json={"emailOrPhone": "strict.owner@fuelflux.com", "password": "Pass@1234", "rememberMe": True})
        assert r_short.status_code == 200 and r_long.status_code == 200

        ref_short = jwt.decode(r_short.json()["refreshToken"], settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        ref_long = jwt.decode(r_long.json()["refreshToken"], settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        assert (ref_long["exp"] - ref_long["iat"]) > (ref_short["exp"] - ref_short["iat"])

        owner_tok = r_short.json()["accessToken"]
        r_inv_login = await client.post("/api/v1/auth/login", json={"emailOrPhone": "strict.inv@fuelflux.com", "password": "Pass@1234"})
        inv_tok = r_inv_login.json()["accessToken"]

        # Privilege escalation via /select-role is forbidden
        r_esc = await client.post("/api/v1/auth/select-role", json={"role": "admin"}, headers={"Authorization": f"Bearer {owner_tok}"})
        assert r_esc.status_code == 403

        # Pump owner cannot access investor or logistic endpoints
        assert (await client.get("/api/v1/investor/dashboard", headers={"Authorization": f"Bearer {owner_tok}"})).status_code == 403
        assert (await client.get("/api/v1/logistic/dashboard", headers={"Authorization": f"Bearer {owner_tok}"})).status_code == 403

        # Investor cannot access owner dashboard
        assert (await client.get("/api/v1/dashboard/overview", headers={"Authorization": f"Bearer {inv_tok}"})).status_code == 403
        assert (await client.get("/api/v1/dashboard/pumps", headers={"Authorization": f"Bearer {inv_tok}"})).status_code == 403

        # Forged fallback secret token rejected with 401
        forged = jwt.encode({"sub": "strict.owner@fuelflux.com", "roles": ["pump_owner"]}, "supersecretkeychangethisinproduction2026", algorithm=settings.ALGORITHM)
        assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"})).status_code == 401
