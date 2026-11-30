import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-only-secret")

from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from werkzeug.security import generate_password_hash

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

    def update_many(self, query, update):
        matched = 0
        for user in self.documents:
            if all(user.get(field) == value for field, value in query.items()):
                user.update(update.get("$set", {}))
                matched += 1
        return SimpleNamespace(matched_count=matched)

    def delete_one(self, query):
        user = self.find_one(query)
        if user is not None:
            self.documents.remove(user)
        return SimpleNamespace(deleted_count=1 if user is not None else 0)


class FakeGroups:
    def __init__(self):
        self.documents = []

    def create_index(self, field, unique=False):
        return field

    def insert_one(self, document):
        if any(group["join_code"] == document["join_code"] for group in self.documents):
            raise DuplicateKeyError("duplicate join code")
        saved = dict(document, _id=ObjectId())
        self.documents.append(saved)
        return SimpleNamespace(inserted_id=saved["_id"])

    def find_one(self, query):
        for group in self.documents:
            matches = True
            for field, value in query.items():
                actual = group.get(field)
                if field == "members" and isinstance(actual, list):
                    if value not in actual:
                        matches = False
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
        for field, value in update.get("$pull", {}).items():
            group[field] = [item for item in group.get(field, []) if item != value]
        return SimpleNamespace(matched_count=1)

    def delete_one(self, query):
        group = self.find_one(query)
        if group is not None:
            self.documents.remove(group)
        return SimpleNamespace(deleted_count=1 if group is not None else 0)


class FakeActivity:
    def __init__(self):
        self.documents = []

    def delete_many(self, query):
        before = len(self.documents)
        self.documents = [
            event
            for event in self.documents
            if not all(event.get(field) == value for field, value in query.items())
        ]
        return SimpleNamespace(deleted_count=before - len(self.documents))


class FakeChores:
    def __init__(self):
        self.documents = []

    def update_many(self, query, update):
        matched = 0
        for chore in self.documents:
            if not all(chore.get(field) == value for field, value in query.items()):
                continue
            matched += 1
            for field, value in update.get("$set", {}).items():
                chore[field] = value
            for field, value in update.get("$pull", {}).items():
                chore[field] = [item for item in chore.get(field, []) if item != value]
        return SimpleNamespace(matched_count=matched)

    def delete_many(self, query):
        before = len(self.documents)
        self.documents = [
            chore
            for chore in self.documents
            if not all(chore.get(field) == value for field, value in query.items())
        ]
        return SimpleNamespace(deleted_count=before - len(self.documents))


class HouseholdTests(unittest.TestCase):
    def setUp(self):
        self.users = FakeUsers()
        self.groups = FakeGroups()
        self.chores = FakeChores()
        self.activity = FakeActivity()
        self.patches = [
            patch("auth.get_users_collection", return_value=self.users),
            patch("auth.get_groups_collection", return_value=self.groups),
            patch("auth.get_activity_collection", return_value=self.activity),
            patch("households.get_users_collection", return_value=self.users),
            patch("households.get_groups_collection", return_value=self.groups),
            patch("households.get_chores_collection", return_value=self.chores),
            patch("households.get_activity_collection", return_value=self.activity),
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
            session["login_expires_at"] = time.time() + 2 * 60 * 60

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

    def add_member_assigned_chores(self, group, member, owner):
        weekly = {
            "group_id": group["_id"],
            "frequency": "weekly",
            "assigned_to": member["_id"],
            "completed": True,
            "completed_at": "yesterday",
        }
        monthly = {
            "group_id": group["_id"],
            "frequency": "monthly",
            "assigned_to": None,
            "completed_by": [member["_id"], owner["_id"]],
        }
        self.chores.documents.extend([weekly, monthly])
        return weekly, monthly

    def test_user_without_household_is_sent_to_setup(self):
        user = self.add_user("alice")
        self.login_as(user)

        response = self.client.get("/")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/group-setup")
        self.assertEqual(self.client.get("/group-setup").status_code, 200)

    def test_household_name_rejects_blank_and_overlong_values(self):
        user = self.add_user("alice")
        self.login_as(user)

        for name in ("", "   ", "H" * 61):
            with self.subTest(name_length=len(name)):
                response = self.client.post("/groups/create", data={"name": name})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.groups.documents, [])

        response = self.client.post("/groups/create", data={"name": "H" * 60})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.groups.documents[0]["name"], "H" * 60)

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
        self.assertIn(b'class="activity-banner"', response.data)
        self.assertIn(b'id="activity-message-copy"', response.data)
        self.assertIn(b'id="weekly-progress-bar"', response.data)
        self.assertIn(b'id="monthly-chores"', response.data)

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
        self.assertIn(b"Leave household", response.data)
        self.assertNotIn(b"/remove", response.data)

    def test_invalid_join_code_does_not_change_user(self):
        user = self.add_user("alice")
        self.login_as(user)

        response = self.client.post("/groups/join", data={"join_code": "ZZ99YY88"})

        self.assertEqual(response.status_code, 302)
        self.assertIsNone(user["group_id"])
        self.assertEqual(self.groups.documents, [])

    def test_malformed_join_codes_are_rejected(self):
        user = self.add_user("alice")
        self.login_as(user)

        for code in ("", "ABC1234", "ABC12345!", "A" * 9):
            with self.subTest(code=code):
                response = self.client.post("/groups/join", data={"join_code": code})
                self.assertEqual(response.status_code, 302)
                self.assertIsNone(user["group_id"])
        self.assertEqual(self.groups.documents, [])

    def test_join_code_collision_retries_with_another_code(self):
        existing_owner = self.add_user("other")
        self.add_group("Existing home", existing_owner, [existing_owner], "AB12CD34")
        new_owner = self.add_user("alice")
        self.login_as(new_owner)

        with patch("households.generate_join_code", side_effect=["AB12CD34", "ZX98CV76"]):
            response = self.client.post("/groups/create", data={"name": "New home"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(self.groups.documents), 2)
        created = next(group for group in self.groups.documents if group["name"] == "New home")
        self.assertEqual(created["join_code"], "ZX98CV76")
        self.assertEqual(new_owner["group_id"], created["_id"])

    def test_household_creation_rolls_back_group_if_user_claim_fails(self):
        user = self.add_user("alice")
        self.login_as(user)

        with patch.object(self.users, "update_one", return_value=SimpleNamespace(matched_count=0)):
            response = self.client.post("/groups/create", data={"name": "Orphan test"})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.groups.documents, [])
        self.assertIsNone(user["group_id"])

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

    def test_member_can_leave_and_assigned_chores_are_reassigned(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        group = self.add_group("Maple House", owner, [owner, member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        weekly, monthly = self.add_member_assigned_chores(group, member, owner)
        self.login_as(member)

        response = self.client.post("/groups/leave")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/group-setup")
        self.assertIsNone(member["group_id"])
        self.assertEqual(group["members"], [owner["_id"]])
        self.assertEqual(weekly["assigned_to"], owner["_id"])
        self.assertFalse(weekly["completed"])
        self.assertIsNone(weekly["completed_at"])
        self.assertEqual(monthly["completed_by"], [owner["_id"]])

    def test_moderator_can_remove_member_and_cleans_up_membership(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        outsider = self.add_user("outsider")
        group = self.add_group("Maple House", owner, [owner, member])
        other_group = self.add_group("Other house", outsider, [outsider], "XY98WV76")
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        outsider["group_id"] = other_group["_id"]
        weekly, monthly = self.add_member_assigned_chores(group, member, owner)
        self.login_as(owner)

        page = self.client.get("/")
        self.assertIn(f"/groups/members/{member['_id']}/remove".encode(), page.data)
        self.assertIn(b"Moderator", page.data)

        foreign_remove = self.client.post(f"/groups/members/{outsider['_id']}/remove")
        self.assertEqual(foreign_remove.status_code, 400)
        self.assertEqual(outsider["group_id"], other_group["_id"])
        self.assertIn(outsider["_id"], other_group["members"])

        response = self.client.post(f"/groups/members/{member['_id']}/remove")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(group["members"], [owner["_id"]])
        self.assertIsNone(member["group_id"])
        self.assertEqual(weekly["assigned_to"], owner["_id"])
        self.assertEqual(monthly["completed_by"], [owner["_id"]])

    def test_regular_member_cannot_remove_members_or_owner(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        other_member = self.add_user("sam")
        group = self.add_group("Maple House", owner, [owner, member, other_member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        other_member["group_id"] = group["_id"]
        self.login_as(member)

        response = self.client.post(f"/groups/members/{other_member['_id']}/remove")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(group["members"], [owner["_id"], member["_id"], other_member["_id"]])

    def test_owner_cannot_leave_or_be_removed(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        group = self.add_group("Maple House", owner, [owner, member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]

        self.login_as(owner)
        leave_response = self.client.post("/groups/leave")
        remove_response = self.client.post(f"/groups/members/{owner['_id']}/remove")

        self.assertEqual(leave_response.status_code, 302)
        self.assertEqual(remove_response.status_code, 400)
        self.assertEqual(owner["group_id"], group["_id"])
        self.assertIn(owner["_id"], group["members"])

    def test_owner_can_delete_household_and_all_household_data(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        group = self.add_group("Maple House", owner, [owner, member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        self.chores.documents.extend(
            [
                {"_id": ObjectId(), "group_id": group["_id"], "name": "Sweep"},
                {"_id": ObjectId(), "group_id": ObjectId(), "name": "Keep this"},
            ]
        )
        self.activity.documents.extend(
            [
                {"group_id": group["_id"], "chore_name": "Sweep"},
                {"group_id": ObjectId(), "chore_name": "Other house"},
            ]
        )
        self.login_as(owner)
        page = self.client.get("/")
        self.assertIn(b"Delete household", page.data)

        response = self.client.post("/groups/delete")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/group-setup")
        self.assertEqual(self.groups.documents, [])
        self.assertIsNone(owner["group_id"])
        self.assertIsNone(member["group_id"])
        self.assertEqual([chore["name"] for chore in self.chores.documents], ["Keep this"])
        self.assertEqual([event["chore_name"] for event in self.activity.documents], ["Other house"])

    def test_regular_member_cannot_delete_household(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        group = self.add_group("Maple House", owner, [owner, member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        self.login_as(member)
        page = self.client.get("/")
        self.assertNotIn(b"Delete household", page.data)

        response = self.client.post("/groups/delete")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(len(self.groups.documents), 1)
        self.assertEqual(owner["group_id"], group["_id"])

    def test_member_account_deletion_leaves_household_and_cleans_personal_data(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        member["password_hash"] = generate_password_hash("member-password")
        group = self.add_group("Maple House", owner, [owner, member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        weekly, monthly = self.add_member_assigned_chores(group, member, owner)
        self.activity.documents.extend(
            [
                {"group_id": group["_id"], "user_id": member["_id"], "username": "alice"},
                {"group_id": group["_id"], "user_id": owner["_id"], "username": "moderator"},
            ]
        )
        self.login_as(member)

        response = self.client.post(
            "/account/delete", data={"password": "member-password"}
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login")
        self.assertNotIn(member, self.users.documents)
        self.assertEqual(group["members"], [owner["_id"]])
        self.assertEqual(weekly["assigned_to"], owner["_id"])
        self.assertEqual(monthly["completed_by"], [owner["_id"]])
        self.assertEqual(len(self.activity.documents), 1)
        self.assertEqual(self.activity.documents[0]["user_id"], owner["_id"])

    def test_wrong_password_does_not_delete_account_or_leave_household(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        member["password_hash"] = generate_password_hash("member-password")
        group = self.add_group("Maple House", owner, [owner, member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        self.login_as(member)

        response = self.client.post("/account/delete", data={"password": "wrong-password"})

        self.assertEqual(response.status_code, 302)
        self.assertIn(member, self.users.documents)
        self.assertEqual(member["group_id"], group["_id"])
        self.assertIn(member["_id"], group["members"])

    def test_owner_must_delete_household_before_deleting_account(self):
        owner = self.add_user("moderator")
        member = self.add_user("alice")
        owner["password_hash"] = generate_password_hash("owner-password")
        group = self.add_group("Maple House", owner, [owner, member])
        owner["group_id"] = group["_id"]
        member["group_id"] = group["_id"]
        self.login_as(owner)

        blocked = self.client.post("/account/delete", data={"password": "owner-password"})
        self.assertEqual(blocked.status_code, 302)
        self.assertIn(owner, self.users.documents)
        self.assertEqual(len(self.groups.documents), 1)

        deleted_household = self.client.post("/groups/delete")
        self.assertEqual(deleted_household.status_code, 302)
        deleted_account = self.client.post("/account/delete", data={"password": "owner-password"})

        self.assertEqual(deleted_account.status_code, 302)
        self.assertEqual(deleted_account.headers["Location"], "/login")
        self.assertNotIn(owner, self.users.documents)
        self.assertIsNone(member["group_id"])
        self.assertEqual(self.groups.documents, [])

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
