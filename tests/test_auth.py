import os
import unittest
import time
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-only-secret")

from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app


class FakeUsers:
    def __init__(self):
        self.documents = []

    def create_index(self, field, unique=False):
        return field

    def insert_one(self, document):
        if any(user["username"] == document["username"] for user in self.documents):
            raise DuplicateKeyError("duplicate username")
        saved = dict(document, _id=ObjectId())
        self.documents.append(saved)
        return SimpleNamespace(inserted_id=saved["_id"])

    def find_one(self, query):
        return next(
            (
                user
                for user in self.documents
                if all(user.get(field) == value for field, value in query.items())
            ),
            None,
        )


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.users = FakeUsers()
        for collection_path in (
            "auth.get_users_collection",
            "households.get_users_collection",
        ):
            collection_patch = patch(collection_path, return_value=self.users)
            collection_patch.start()
            self.addCleanup(collection_patch.stop)
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-only-secret",
                "WTF_CSRF_ENABLED": False,
            }
        )
        self.client = self.app.test_client()

    def test_auth_pages_use_householding_brand_and_styled_form_markup(self):
        for path, heading in (("/login", b"Welcome back"), ("/register", b"Create your account")):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"<title>Householding</title>", response.data)
            self.assertIn(b"Householding", response.data)
            self.assertIn(heading, response.data)
            self.assertIn(b"brand-mark", response.data)
            self.assertIn(b'name="csrf-token"', response.data)
        self.assertIn(b"Remember me for 2 weeks", self.client.get("/login").data)

    def test_registration_hashes_password_and_logs_user_in(self):
        response = self.client.post(
            "/register",
            data={
                "username": "Alice",
                "password": "a-strong-password",
                "confirm_password": "a-strong-password",
                "submit": "Create account",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.users.documents[0]["username"], "alice")
        self.assertNotEqual(self.users.documents[0]["password_hash"], "a-strong-password")
        self.assertTrue(
            check_password_hash(self.users.documents[0]["password_hash"], "a-strong-password")
        )
        with self.client.session_transaction() as session:
            self.assertEqual(session["user_id"], str(self.users.documents[0]["_id"]))
            self.assertFalse(session.permanent)
            self.assertAlmostEqual(session["login_expires_at"] - time.time(), 2 * 60 * 60, delta=2)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/group-setup")

    def test_duplicate_username_is_rejected_case_insensitively(self):
        self.users.documents.append(
            {"_id": ObjectId(), "username": "alice", "password_hash": "unused"}
        )

        response = self.client.post(
            "/register",
            data={
                "username": "Alice",
                "password": "a-strong-password",
                "confirm_password": "a-strong-password",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"already registered", response.data)
        self.assertEqual(len(self.users.documents), 1)

    def test_registration_rejects_username_and_password_boundaries(self):
        invalid_usernames = ["  ", "ab", "a" * 31, "bad-name", "éclair"]
        for username in invalid_usernames:
            with self.subTest(username=username):
                response = self.client.post(
                    "/register",
                    data={
                        "username": username,
                        "password": "a-strong-password",
                        "confirm_password": "a-strong-password",
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.users.documents, [])

        for password in ("short7!", "p" * 129):
            with self.subTest(password_length=len(password)):
                response = self.client.post(
                    "/register",
                    data={
                        "username": "alice",
                        "password": password,
                        "confirm_password": password,
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.users.documents, [])

    def test_registration_accepts_maximum_supported_username_and_password(self):
        username = "u" * 30
        password = "p" * 128

        response = self.client.post(
            "/register",
            data={"username": username, "password": password, "confirm_password": password},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.users.documents[0]["username"], username)
        self.assertTrue(check_password_hash(self.users.documents[0]["password_hash"], password))

    def test_expired_or_malformed_session_identity_is_rejected(self):
        for user_id in ("not-an-object-id", str(ObjectId())):
            with self.subTest(user_id=user_id):
                with self.client.session_transaction() as session:
                    session["user_id"] = user_id
                    session["login_expires_at"] = time.time() + 60

                response = self.client.get("/")

                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.headers["Location"], "/login")
                with self.client.session_transaction() as session:
                    self.assertNotIn("user_id", session)

    def test_invalid_password_confirmation_is_rejected(self):
        response = self.client.post(
            "/register",
            data={
                "username": "alice",
                "password": "a-strong-password",
                "confirm_password": "different-password",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Passwords must match", response.data)
        self.assertEqual(self.users.documents, [])

    def test_login_rejects_wrong_password_and_accepts_correct_password(self):
        self.users.documents.append(
            {
                "_id": ObjectId(),
                "username": "alice",
                "password_hash": generate_password_hash("a-strong-password"),
            }
        )

        bad_response = self.client.post(
            "/login", data={"username": "Alice", "password": "wrong-password"}
        )
        self.assertEqual(bad_response.status_code, 200)
        self.assertIn(b"Invalid username or password", bad_response.data)

        good_response = self.client.post(
            "/login", data={"username": "Alice", "password": "a-strong-password"}
        )
        self.assertEqual(good_response.status_code, 302)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/group-setup")

    def test_remember_me_extends_session_to_two_weeks(self):
        self.users.documents.append(
            {
                "_id": ObjectId(),
                "username": "alice",
                "password_hash": generate_password_hash("a-strong-password"),
            }
        )

        response = self.client.post(
            "/login",
            data={
                "username": "alice",
                "password": "a-strong-password",
                "remember_me": "y",
            },
        )

        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as session:
            self.assertTrue(session.permanent)
            self.assertAlmostEqual(
                session["login_expires_at"] - time.time(), 14 * 24 * 60 * 60, delta=2
            )

    def test_expired_session_is_cleared_and_redirected_to_login(self):
        user = {"_id": ObjectId(), "username": "alice"}
        self.users.documents.append(user)
        with self.client.session_transaction() as session:
            session["user_id"] = str(user["_id"])
            session["login_expires_at"] = time.time() - 1

        response = self.client.get("/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login")
        with self.client.session_transaction() as session:
            self.assertNotIn("user_id", session)

    def test_anonymous_home_redirects_to_login(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login")

    def test_logout_requires_post_and_clears_session(self):
        self.client.post(
            "/register",
            data={
                "username": "alice",
                "password": "a-strong-password",
                "confirm_password": "a-strong-password",
            },
        )

        self.assertEqual(self.client.get("/logout").status_code, 405)
        response = self.client.post("/logout")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_missing_csrf_token_is_rejected(self):
        csrf_app = create_app({"TESTING": True, "SECRET_KEY": "test-only-secret"})
        response = csrf_app.test_client().post(
            "/login", data={"username": "alice", "password": "password"}
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
