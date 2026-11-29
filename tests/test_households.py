import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-only-secret")

from bson import ObjectId

from app import create_app


class FakeUsers:
    def __init__(self):
        self.documents = []

    def create_index(self, field, unique=False):
        return field

    def find_one(self, query):
        return next(
            (
                user
                for user in self.documents
                if all(user.get(field) == value for field, value in query.items())
            ),
            None,
        )

    def update_one(self, query, update):
        user = self.find_one(query)
        if user is None:
            return SimpleNamespace(matched_count=0)
        user.update(update.get("$set", {}))
        return SimpleNamespace(matched_count=1)


class FakeGroups:
    def __init__(self):
        self.documents = []

    def create_index(self, field, unique=False):
        return field

    def insert_one(self, document):
        saved = dict(document, _id=ObjectId())
        self.documents.append(saved)
        return SimpleNamespace(inserted_id=saved["_id"])

    def find_one(self, query):
        for group in self.documents:
            matches = True
            for field, value in query.items():
                actual = group.get(field)
                if field == "members" and isinstance(actual, list):
                    matches = value in actual
                elif actual != value:
                    matches = False
            if matches:
                return group
        return None

    def update_one(self, query, update):
        group = self.find_one(query)
        if group is None:
            return SimpleNamespace(matched_count=0)
        for field, value in update.get("$addToSet", {}).items():
            if value not in group.setdefault(field, []):
                group[field].append(value)
        return SimpleNamespace(matched_count=1)

    def delete_one(self, query):
        group = self.find_one(query)
        if group is not None:
            self.documents.remove(group)


class HouseholdTests(unittest.TestCase):
    def setUp(self):
        self.users = FakeUsers()
        self.groups = FakeGroups()
        self.patches = [
            patch("auth.get_users_collection", return_value=self.users),
            patch("households.get_users_collection", return_value=self.users),
            patch("households.get_groups_collection", return_value=self.groups),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-only-secret",
                "WTF_CSRF_ENABLED": False,
            }
        )
        self.client = self.app.test_client()

    def add_user(self, username, group_id=None):
        user = {"_id": ObjectId(), "username": username, "group_id": group_id}
        self.users.documents.append(user)
        return user

    def login_as(self, user):
        with self.client.session_transaction() as session:
            session["user_id"] = str(user["_id"])

    def add_group(self, name, owner, members, join_code="AB12CD34"):
        group = {
            "_id": ObjectId(),
            "name": name,
            "owner_id": owner["_id"],
            "join_code": join_code,
            "members": [member["_id"] for member in members],
            "timezone": "America/Los_Angeles",
        }
        self.groups.documents.append(group)
        return group

    def test_user_without_household_is_sent_to_setup(self):
        user = self.add_user("alice")
        self.login_as(user)

        response = self.client.get("/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/group-setup")
        self.assertEqual(self.client.get("/group-setup").status_code, 200)

    def test_project_font_is_served_for_the_dashboard_banner(self):
        response = self.client.get("/fonts/the-2k12.ttf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "font/ttf")
        self.assertTrue(response.data.startswith(b"\x00\x01\x00\x00"))
        response.close()

    def test_create_household_sets_owner_membership_and_displays_code(self):
        user = self.add_user("alice")
        self.login_as(user)

        response = self.client.post("/groups/create", data={"name": "Maple House"})

        self.assertEqual(response.status_code, 302)
        group = self.groups.documents[0]
        self.assertEqual(group["name"], "Maple House")
        self.assertEqual(group["owner_id"], user["_id"])
        self.assertEqual(group["members"], [user["_id"]])
        self.assertEqual(user["group_id"], group["_id"])

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Maple House", response.data)
        self.assertIn(group["join_code"].encode(), response.data)
        self.assertIn(b"alice", response.data)
        self.assertIn(b'id="activity-banner"', response.data)
        self.assertIn(b'href="/fonts/the-2k12.ttf"', response.data)

    def test_join_code_adds_member_and_updates_both_records(self):
        owner = self.add_user("owner")
        member = self.add_user("alice")
        group = self.add_group("Maple House", owner, [owner])
        owner["group_id"] = group["_id"]
        self.login_as(member)

        response = self.client.post("/groups/join", data={"join_code": "ab12cd34"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(member["group_id"], group["_id"])
        self.assertEqual(group["members"], [owner["_id"], member["_id"]])
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"owner", response.data)
        self.assertIn(b"alice", response.data)

    def test_invalid_join_code_does_not_change_user(self):
        user = self.add_user("alice")
        self.login_as(user)

        response = self.client.post("/groups/join", data={"join_code": "ZZ99YY88"})

        self.assertEqual(response.status_code, 302)
        self.assertIsNone(user["group_id"])
        self.assertEqual(self.groups.documents, [])

    def test_repeating_join_repairs_membership_without_adding_duplicates(self):
        owner = self.add_user("owner")
        member = self.add_user("alice")
        group = self.add_group("Maple House", owner, [owner])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        self.login_as(member)

        response = self.client.post("/groups/join", data={"join_code": "AB12CD34"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(group["members"], [owner["_id"], member["_id"]])

    def test_user_cannot_join_a_second_household(self):
        owner = self.add_user("owner")
        member = self.add_user("alice")
        current_group = self.add_group("Current", owner, [owner, member], "1111AAAA")
        member["group_id"] = current_group["_id"]
        other_owner = self.add_user("other")
        other_group = self.add_group("Other", other_owner, [other_owner], "2222BBBB")
        self.login_as(member)

        response = self.client.post("/groups/join", data={"join_code": "2222BBBB"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(member["group_id"], current_group["_id"])
        self.assertNotIn(member["_id"], other_group["members"])

    def test_only_group_members_can_see_household_details(self):
        owner = self.add_user("owner")
        outsider = self.add_user("outsider")
        group = self.add_group("Private House", owner, [owner])
        owner["group_id"] = group["_id"]
        outsider["group_id"] = group["_id"]
        self.login_as(outsider)

        response = self.client.get("/")

        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b"Private House", response.data)


if __name__ == "__main__":
    unittest.main()
