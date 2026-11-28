from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User

PW = "a-long-test-password"


class AuthTests(TestCase):
    def setUp(self):
        User.objects.create_user(username="tech", password=PW, role="technician")

    def test_login_returns_token_and_role(self):
        res = APIClient().post("/api/auth/login/", {"username": "tech", "password": PW})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user"]["role"], "technician")
        client = APIClient(HTTP_AUTHORIZATION=f"Token {res.json()['token']}")
        self.assertEqual(client.get("/api/auth/me/").json()["username"], "tech")

    def test_wrong_password_rejected(self):
        res = APIClient().post("/api/auth/login/", {"username": "tech", "password": "nope"})
        self.assertEqual(res.status_code, 400)
        self.assertNotIn("token", res.json())

    def test_logout_invalidates_token(self):
        token = APIClient().post("/api/auth/login/", {"username": "tech", "password": PW}).json()["token"]
        client = APIClient(HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(client.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(client.get("/api/auth/me/").status_code, 401)


class UserAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username="boss", password=PW, role="admin")
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def create(self, **body):
        return self.client.post("/api/users/", {"username": "newbie", "password": PW, "role": "auditor", **body})

    def test_only_admin_manages_users(self):
        for role in ["auditor", "technician"]:
            other = APIClient()
            other.force_authenticate(User.objects.create_user(username=role, password=PW, role=role))
            self.assertEqual(other.get("/api/users/").status_code, 403)
            self.assertEqual(other.post("/api/users/", {"username": "x", "password": PW, "role": "auditor"}).status_code, 403)

    def test_create_user_who_can_log_in(self):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.content)
        self.assertNotIn("password", res.json())
        login = APIClient().post("/api/auth/login/", {"username": "newbie", "password": PW})
        self.assertEqual(login.json()["user"]["role"], "auditor")

    def test_create_validation(self):
        self.assertEqual(self.create(role="admin").status_code, 400)  # admins are not created via API
        self.assertEqual(self.create(password="short").status_code, 400)
        self.assertEqual(self.create(password="has a space in it").status_code, 400)
        self.create()
        self.assertEqual(self.create().status_code, 400)  # duplicate username

    def test_change_role_reset_password_and_remove_access(self):
        uid = self.create().json()["id"]
        token = APIClient().post("/api/auth/login/", {"username": "newbie", "password": PW}).json()["token"]
        self.assertEqual(self.client.patch(f"/api/users/{uid}/", {"role": "technician"}).json()["role"], "technician")

        self.assertEqual(self.client.post(f"/api/users/{uid}/set-password/", {"password": "another-long-pass"}).status_code, 204)
        self.assertEqual(APIClient(HTTP_AUTHORIZATION=f"Token {token}").get("/api/auth/me/").status_code, 401)
        token = APIClient().post("/api/auth/login/", {"username": "newbie", "password": "another-long-pass"}).json()["token"]

        self.assertEqual(self.client.delete(f"/api/users/{uid}/").status_code, 204)
        self.assertEqual(APIClient(HTTP_AUTHORIZATION=f"Token {token}").get("/api/auth/me/").status_code, 401)
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "newbie", "password": "another-long-pass"}).status_code, 400)
        self.assertTrue(User.objects.filter(username="newbie", is_active=False).exists())  # record kept

    def test_admin_accounts_not_editable_via_api(self):
        self.assertEqual(self.client.delete(f"/api/users/{self.admin.id}/").status_code, 404)
        self.assertEqual(self.client.patch(f"/api/users/{self.admin.id}/", {"role": "auditor"}).status_code, 404)
        self.assertTrue(User.objects.get(id=self.admin.id).is_active)
