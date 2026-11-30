import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

os.environ.setdefault("SECRET_KEY", "test-only-secret")

from bson import ObjectId

from app import create_app
from chores import _period_start, _refresh_period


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


class FakeGroups:
    def __init__(self):
        self.documents = []

    def create_index(self, field, unique=False):
        return field

    def find_one(self, query):
        for group in self.documents:
            if all(
                (value in group.get(field, []) if field == "members" else group.get(field) == value)
                for field, value in query.items()
            ):
                return group
        return None


class FakeChores:
    def __init__(self):
        self.documents = []

    def create_index(self, field):
        return field

    def insert_one(self, document):
        saved = dict(document, _id=ObjectId())
        self.documents.append(saved)
        return SimpleNamespace(inserted_id=saved["_id"])

    def find_one(self, query):
        return next(
            (
                chore
                for chore in self.documents
                if all(chore.get(field) == value for field, value in query.items())
            ),
            None,
        )

    def find(self, query):
        return [
            chore
            for chore in self.documents
            if all(chore.get(field) == value for field, value in query.items())
        ]

    def update_one(self, query, update):
        chore = self.find_one(query)
        if chore is None:
            return SimpleNamespace(matched_count=0, modified_count=0)
        changed = False
        for field, value in update.get("$set", {}).items():
            changed = changed or chore.get(field) != value
            chore[field] = value
        for field, value in update.get("$addToSet", {}).items():
            if value not in chore.setdefault(field, []):
                chore[field].append(value)
                changed = True
        for field, value in update.get("$pull", {}).items():
            filtered = [item for item in chore.get(field, []) if item != value]
            changed = changed or len(filtered) != len(chore.get(field, []))
            chore[field] = filtered
        return SimpleNamespace(matched_count=1, modified_count=int(changed))

    def delete_one(self, query):
        chore = self.find_one(query)
        if chore is not None:
            self.documents.remove(chore)
        return SimpleNamespace(deleted_count=1 if chore else 0)


class FakeActivityCursor:
    def __init__(self, events):
        self.events = events

    def sort(self, field, direction):
        self.events.sort(key=lambda event: event[field], reverse=direction < 0)
        return self

    def limit(self, count):
        self.events = self.events[:count]
        return self

    def __iter__(self):
        return iter(self.events)


class FakeActivity:
    def __init__(self):
        self.documents = []

    def create_index(self, fields):
        return fields

    def insert_one(self, document):
        saved = dict(document, _id=ObjectId())
        self.documents.append(saved)
        return SimpleNamespace(inserted_id=saved["_id"])

    def find(self, query):
        events = [
            event
            for event in self.documents
            if all(event.get(field) == value for field, value in query.items())
        ]
        return FakeActivityCursor(events)


class ChoreApiTests(unittest.TestCase):
    def setUp(self):
        self.users = FakeUsers()
        self.groups = FakeGroups()
        self.chores = FakeChores()
        self.activity = FakeActivity()
        self.patches = [
            patch("auth.get_users_collection", return_value=self.users),
            patch("chores.get_users_collection", return_value=self.users),
            patch("chores.get_groups_collection", return_value=self.groups),
            patch("chores.get_chores_collection", return_value=self.chores),
            patch("chores.get_activity_collection", return_value=self.activity),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

        self.owner = self.add_user("owner")
        self.member = self.add_user("member")
        self.outsider = self.add_user("outsider")
        self.group = {
            "_id": ObjectId(),
            "name": "Maple House",
            "owner_id": self.owner["_id"],
            "members": [self.owner["_id"], self.member["_id"]],
            "timezone": "America/Los_Angeles",
        }
        self.groups.documents.append(self.group)
        self.owner["group_id"] = self.group["_id"]
        self.member["group_id"] = self.group["_id"]

        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-only-secret",
                "WTF_CSRF_ENABLED": False,
            }
        )
        self.client = self.app.test_client()

    def add_user(self, username):
        user = {"_id": ObjectId(), "username": username, "group_id": None}
        self.users.documents.append(user)
        return user

    def login_as(self, user):
        with self.client.session_transaction() as session:
            session["user_id"] = str(user["_id"])
            session["login_expires_at"] = time.time() + 2 * 60 * 60

    def post_chore(self, name="Sweep kitchen", frequency="weekly", assigned_to=None):
        body = {"name": name, "frequency": frequency}
        if assigned_to is not None:
            body["assigned_to"] = str(assigned_to)
        return self.client.post("/api/chores", json=body)

    def test_owner_can_create_weekly_chore_assigned_to_member(self):
        self.login_as(self.owner)

        response = self.post_chore(assigned_to=self.member["_id"])

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["chore"]["assignee_name"], "member")
        saved = self.chores.documents[0]
        self.assertEqual(saved["group_id"], self.group["_id"])
        self.assertEqual(saved["assigned_to"], self.member["_id"])
        self.assertFalse(saved["completed"])

    def test_owner_can_create_monthly_shared_chore(self):
        self.login_as(self.owner)

        response = self.post_chore(name="Clean oven", frequency="monthly")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["chore"]["frequency"], "monthly")
        self.assertIsNone(self.chores.documents[0]["assigned_to"])
        self.assertEqual(self.chores.documents[0]["completed_by"], [])

    def test_api_rejects_missing_household_and_unauthenticated_users(self):
        unauthenticated = self.client.get("/api/chores")
        self.assertEqual(unauthenticated.status_code, 401)

        self.login_as(self.outsider)
        no_household = self.client.get("/api/chores")
        self.assertEqual(no_household.status_code, 403)

    def test_create_rejects_blank_long_and_non_object_payloads(self):
        self.login_as(self.owner)

        invalid_bodies = [
            {},
            {"name": "   ", "frequency": "monthly"},
            {"name": "C" * 101, "frequency": "monthly"},
        ]
        for body in invalid_bodies:
            with self.subTest(body=body):
                response = self.client.post("/api/chores", json=body)
                self.assertEqual(response.status_code, 400)

        non_object = self.client.post(
            "/api/chores", data="[]", content_type="application/json"
        )
        malformed_json = self.client.post(
            "/api/chores", data="{", content_type="application/json"
        )
        self.assertEqual(non_object.status_code, 400)
        self.assertEqual(malformed_json.status_code, 400)
        self.assertEqual(self.chores.documents, [])

        longest_valid = self.post_chore(name="C" * 100, frequency="monthly")
        self.assertEqual(longest_valid.status_code, 201)
        self.assertEqual(self.chores.documents[0]["name"], "C" * 100)

    def test_invalid_assignee_and_frequency_are_rejected(self):
        self.login_as(self.owner)

        bad_assignee = self.post_chore(assigned_to=self.outsider["_id"])
        malformed_assignee = self.client.post(
            "/api/chores",
            json={"name": "Sweep", "frequency": "weekly", "assigned_to": "invalid"},
        )
        bad_frequency = self.client.post(
            "/api/chores", json={"name": "Sweep", "frequency": "daily"}
        )

        self.assertEqual(bad_assignee.status_code, 400)
        self.assertEqual(malformed_assignee.status_code, 400)
        self.assertEqual(bad_frequency.status_code, 400)
        self.assertEqual(self.chores.documents, [])

        chore_id = self.insert_weekly_chore()
        bad_edit = self.client.patch(
            f"/api/chores/{chore_id}",
            json={"assigned_to": str(self.outsider["_id"])},
        )
        self.assertEqual(bad_edit.status_code, 400)

    def test_non_owner_cannot_create_edit_or_delete_chores(self):
        self.login_as(self.member)
        created = self.post_chore(assigned_to=self.member["_id"])
        self.assertEqual(created.status_code, 403)

        chore_id = self.insert_weekly_chore()
        edited = self.client.patch(f"/api/chores/{chore_id}", json={"name": "Changed"})
        deleted = self.client.delete(f"/api/chores/{chore_id}")

        self.assertEqual(edited.status_code, 403)
        self.assertEqual(deleted.status_code, 403)
        self.assertEqual(self.chores.documents[0]["name"], "Sweep kitchen")

    def test_owner_can_edit_and_delete_chore(self):
        self.login_as(self.owner)
        chore_id = self.insert_weekly_chore()

        edited = self.client.patch(
            f"/api/chores/{chore_id}",
            json={"name": "Sweep hallway", "assigned_to": str(self.owner["_id"])},
        )
        deleted = self.client.delete(f"/api/chores/{chore_id}")

        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.json["chore"]["name"], "Sweep hallway")
        self.assertEqual(edited.json["chore"]["assignee_name"], "owner")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.chores.documents, [])

    def test_changing_frequency_resets_previous_completion_state(self):
        self.login_as(self.owner)
        chore_id = self.insert_monthly_chore()
        chore = self.chores.documents[0]
        chore["completed"] = True
        chore["completed_by"] = [self.owner["_id"]]
        chore["completed_at"] = datetime.now(timezone.utc)

        response = self.client.patch(
            f"/api/chores/{chore_id}",
            json={"frequency": "weekly", "assigned_to": str(self.member["_id"])},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(chore["frequency"], "weekly")
        self.assertFalse(chore["completed"])
        self.assertEqual(chore["completed_by"], [])
        self.assertIsNone(chore["completed_at"])

    def test_weekly_completion_only_allowed_for_assignee(self):
        chore_id = self.insert_weekly_chore()
        self.login_as(self.owner)

        denied = self.client.patch(
            f"/api/chores/{chore_id}/complete",
            json={"completed": True, "period_start": self.period_for(chore_id)},
        )
        self.assertEqual(denied.status_code, 403)

        self.login_as(self.member)
        completed = self.client.patch(
            f"/api/chores/{chore_id}/complete",
            json={"completed": True, "period_start": self.period_for(chore_id)},
        )
        self.assertEqual(completed.status_code, 200)
        self.assertTrue(completed.json["chore"]["completed"])
        self.assertEqual(len(self.activity.documents), 1)
        self.assertIn("timestamp", self.activity.documents[0])

    def test_monthly_completion_is_tracked_per_member(self):
        chore_id = self.insert_monthly_chore()
        self.login_as(self.owner)
        owner_done = self.client.patch(
            f"/api/chores/{chore_id}/complete",
            json={"completed": True, "period_start": self.period_for(chore_id)},
        )
        self.assertFalse(owner_done.json["chore"]["is_complete"])
        self.assertEqual(owner_done.json["chore"]["completed_by_usernames"], ["owner"])
        self.client.patch(
            f"/api/chores/{chore_id}/complete",
            json={"completed": True, "period_start": self.period_for(chore_id)},
        )
        self.assertEqual(len(self.activity.documents), 1)

        self.login_as(self.member)
        all_done = self.client.patch(
            f"/api/chores/{chore_id}/complete",
            json={"completed": True, "period_start": self.period_for(chore_id)},
        )
        self.assertTrue(all_done.json["chore"]["is_complete"])
        undone = self.client.patch(
            f"/api/chores/{chore_id}/complete",
            json={"completed": False, "period_start": self.period_for(chore_id)},
        )
        self.assertFalse(undone.json["chore"]["is_complete"])
        self.assertEqual(len(self.activity.documents), 2)

    def test_activity_feed_is_recent_and_household_scoped(self):
        self.insert_weekly_chore()
        now = datetime.now(timezone.utc)
        self.activity.documents.extend(
            [
                {
                    "group_id": self.group["_id"],
                    "username": "owner",
                    "chore_name": "Clean oven",
                    "timestamp": now - timedelta(minutes=1),
                },
                {
                    "group_id": self.group["_id"],
                    "username": "member",
                    "chore_name": "Sweep kitchen",
                    "timestamp": now,
                },
                {
                    "group_id": ObjectId(),
                    "username": "outsider",
                    "chore_name": "Private chore",
                    "timestamp": now,
                },
            ]
        )
        self.login_as(self.owner)

        response = self.client.get("/api/activity")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["activity"]), 1)
        self.assertEqual(response.json["activity"][0]["username"], "member")
        self.assertEqual(response.json["activity"][0]["chore_name"], "Sweep kitchen")
        self.assertIn("timestamp", response.json["activity"][0])
        self.assertNotIn("Private chore", str(response.json))

    def test_api_only_returns_chores_for_current_household(self):
        other_group = {"_id": ObjectId(), "members": [self.outsider["_id"]], "owner_id": self.outsider["_id"]}
        self.groups.documents.append(other_group)
        self.outsider["group_id"] = other_group["_id"]
        self.login_as(self.owner)
        self.insert_weekly_chore()
        other = {
            "_id": ObjectId(),
            "group_id": other_group["_id"],
            "name": "Private chore",
            "frequency": "monthly",
            "assigned_to": None,
            "period_start": self.chores.documents[0]["period_start"],
            "completed": False,
            "completed_by": [],
        }
        self.chores.documents.append(other)

        response = self.client.get("/api/chores")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["chores"]), 1)
        self.assertNotIn("Private chore", str(response.json))

    def test_invalid_chore_id_returns_not_found(self):
        self.login_as(self.owner)

        response = self.client.patch("/api/chores/not-an-object-id", json={"name": "x"})

        self.assertEqual(response.status_code, 404)

    def test_state_changing_api_requires_csrf_token(self):
        csrf_app = create_app({"TESTING": True, "SECRET_KEY": "test-only-secret"})
        client = csrf_app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = str(self.owner["_id"])

        response = client.post(
            "/api/chores",
            json={
                "name": "Sweep kitchen",
                "frequency": "weekly",
                "assigned_to": str(self.member["_id"]),
            },
        )

        self.assertEqual(response.status_code, 400)

    def test_outsider_cannot_read_or_change_another_households_chores(self):
        other_group = {
            "_id": ObjectId(),
            "owner_id": self.outsider["_id"],
            "members": [self.outsider["_id"]],
        }
        self.groups.documents.append(other_group)
        self.outsider["group_id"] = other_group["_id"]
        self.login_as(self.owner)
        chore_id = self.insert_weekly_chore()
        period_start = self.period_for(chore_id)
        self.login_as(self.outsider)

        response = self.client.get("/api/chores")
        changed = self.client.patch(
            f"/api/chores/{chore_id}/complete",
            json={"completed": True, "period_start": period_start},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["chores"], [])
        self.assertEqual(changed.status_code, 404)

    def test_weekly_rotation_advances_after_one_week_and_only_once(self):
        chore_id = self.insert_weekly_chore()
        chore = self.chores.documents[0]
        old_period = datetime(2026, 1, 5, tzinfo=timezone.utc)
        current_period = datetime(2026, 1, 12, tzinfo=timezone.utc)
        chore["period_start"] = old_period
        chore["completed"] = True
        chore["completed_at"] = old_period

        with patch("chores._period_start", return_value=current_period):
            first_refresh = _refresh_period(chore, self.group)
            second_refresh = _refresh_period(first_refresh, self.group)

        self.assertEqual(chore_id, str(first_refresh["_id"]))
        self.assertEqual(first_refresh["assigned_to"], self.owner["_id"])
        self.assertEqual(first_refresh["period_start"], current_period)
        self.assertFalse(first_refresh["completed"])
        self.assertIsNone(first_refresh["completed_at"])
        self.assertEqual(second_refresh["assigned_to"], self.owner["_id"])

    def test_weekly_assignment_does_not_rotate_within_the_same_week(self):
        self.insert_weekly_chore()
        chore = self.chores.documents[0]
        current_period = datetime(2026, 1, 12, tzinfo=timezone.utc)
        chore["period_start"] = current_period
        chore["completed"] = True

        with patch("chores._period_start", return_value=current_period):
            refreshed = _refresh_period(chore, self.group)

        self.assertEqual(refreshed["assigned_to"], self.member["_id"])
        self.assertTrue(refreshed["completed"])

    def test_weekly_rotation_conditional_update_handles_competing_request(self):
        self.insert_weekly_chore()
        chore = self.chores.documents[0]
        chore["period_start"] = datetime(2026, 1, 5, tzinfo=timezone.utc)
        current_period = datetime(2026, 1, 12, tzinfo=timezone.utc)
        real_update_one = self.chores.update_one

        def competing_update(query, update):
            if "period_start" in query:
                # Simulate another request winning the compare-and-set first.
                chore.update(update["$set"])
                return SimpleNamespace(matched_count=0)
            return real_update_one(query, update)

        with patch("chores._period_start", return_value=current_period):
            with patch.object(self.chores, "update_one", side_effect=competing_update):
                refreshed = _refresh_period(chore, self.group)

        self.assertEqual(refreshed["assigned_to"], self.owner["_id"])
        self.assertEqual(refreshed["period_start"], current_period)

    def test_weekly_rotation_handles_daylight_saving_week_lengths(self):
        transitions = (
            (datetime(2026, 3, 2, 8, tzinfo=timezone.utc), datetime(2026, 3, 9, 7, tzinfo=timezone.utc)),
            (datetime(2026, 10, 26, 7, tzinfo=timezone.utc), datetime(2026, 11, 2, 8, tzinfo=timezone.utc)),
        )
        for old_period, current_period in transitions:
            with self.subTest(current_period=current_period):
                self.insert_weekly_chore()
                chore = self.chores.documents[-1]
                chore["period_start"] = old_period
                with patch("chores._period_start", return_value=current_period):
                    refreshed = _refresh_period(chore, self.group)
                self.assertEqual(refreshed["assigned_to"], self.owner["_id"])
                self.assertEqual(refreshed["period_start"], current_period)

    def test_skipped_weeks_rotate_by_elapsed_week_count(self):
        self.insert_weekly_chore()
        chore = self.chores.documents[0]
        chore["period_start"] = datetime(2026, 1, 5, tzinfo=timezone.utc)

        with patch("chores._period_start", return_value=datetime(2026, 1, 26, tzinfo=timezone.utc)):
            refreshed = _refresh_period(chore, self.group)

        # Three elapsed weeks with two ordered members returns to the owner.
        self.assertEqual(refreshed["assigned_to"], self.owner["_id"])
        self.assertEqual(refreshed["period_start"], datetime(2026, 1, 26, tzinfo=timezone.utc))

    def test_monthly_rollover_clears_shared_completion(self):
        self.insert_monthly_chore()
        chore = self.chores.documents[0]
        chore["period_start"] = datetime(2025, 12, 1, 8, tzinfo=timezone.utc)
        chore["completed_by"] = [self.owner["_id"], self.member["_id"]]
        chore["completed_at"] = datetime(2025, 12, 15, tzinfo=timezone.utc)

        current_period = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)
        with patch("chores._period_start", return_value=current_period):
            refreshed = _refresh_period(chore, self.group)
            repeated_refresh = _refresh_period(refreshed, self.group)

        self.assertEqual(refreshed["period_start"], current_period)
        self.assertEqual(refreshed["completed_by"], [])
        self.assertFalse(refreshed["completed"])
        self.assertIsNone(refreshed["completed_at"])
        self.assertEqual(repeated_refresh["completed_by"], [])

    def test_monthly_rollover_handles_leap_february(self):
        self.insert_monthly_chore()
        chore = self.chores.documents[-1]
        chore["period_start"] = datetime(2024, 1, 1, 8, tzinfo=timezone.utc)
        chore["completed_by"] = [self.owner["_id"]]
        current_period = datetime(2024, 2, 1, 8, tzinfo=timezone.utc)

        with patch("chores._period_start", return_value=current_period):
            refreshed = _refresh_period(chore, self.group)

        self.assertEqual(refreshed["period_start"], current_period)
        self.assertEqual(refreshed["completed_by"], [])

    def test_dashboard_initializes_missing_period_start(self):
        self.login_as(self.owner)
        self.insert_weekly_chore()
        chore = self.chores.documents[-1]
        chore.pop("period_start")

        response = self.client.get("/api/chores")

        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(chore.get("period_start"))

    def test_dashboard_recovers_from_malformed_stored_period_start(self):
        self.login_as(self.owner)
        self.insert_weekly_chore()
        chore = self.chores.documents[-1]
        chore["period_start"] = "not-a-date"

        response = self.client.get("/api/chores")

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(chore["period_start"], datetime)

    def test_empty_member_list_does_not_crash_or_rotate(self):
        self.insert_weekly_chore()
        chore = self.chores.documents[0]
        chore["period_start"] = datetime(2026, 1, 5, tzinfo=timezone.utc)
        empty_group = {**self.group, "members": []}
        current_period = datetime(2026, 1, 12, tzinfo=timezone.utc)

        with patch("chores._period_start", return_value=current_period):
            refreshed = _refresh_period(chore, empty_group)

        self.assertEqual(refreshed["assigned_to"], self.member["_id"])
        self.assertEqual(refreshed["period_start"], current_period)

    def test_stale_completion_is_rejected_after_period_rollover(self):
        chore_id = self.insert_weekly_chore()
        chore = self.chores.documents[0]
        old_period = datetime(2026, 1, 5, tzinfo=timezone.utc)
        chore["period_start"] = old_period
        self.login_as(self.member)

        with patch("chores._period_start", return_value=datetime(2026, 1, 12, tzinfo=timezone.utc)):
            response = self.client.patch(
                f"/api/chores/{chore_id}/complete",
                json={"completed": True, "period_start": old_period.isoformat()},
            )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(chore["completed"])

    def test_stale_monthly_completion_is_rejected_after_month_change(self):
        chore_id = self.insert_monthly_chore()
        chore = self.chores.documents[0]
        old_period = datetime(2025, 12, 1, 8, tzinfo=timezone.utc)
        chore["period_start"] = old_period
        chore["completed_by"] = [self.owner["_id"]]
        self.login_as(self.member)

        with patch(
            "chores._period_start",
            return_value=datetime(2026, 1, 1, 8, tzinfo=timezone.utc),
        ):
            response = self.client.patch(
                f"/api/chores/{chore_id}/complete",
                json={"completed": True, "period_start": old_period.isoformat()},
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(chore["completed_by"], [])

    def test_period_start_uses_household_local_monday_and_month_start(self):
        weekly = _period_start("weekly", self.group)
        monthly = _period_start("monthly", self.group)
        local_week = weekly.astimezone(ZoneInfo(self.group["timezone"]))
        local_month = monthly.astimezone(ZoneInfo(self.group["timezone"]))

        self.assertEqual(local_week.weekday(), 0)
        self.assertEqual((local_week.hour, local_week.minute), (0, 0))
        self.assertEqual(local_month.day, 1)
        self.assertEqual((local_month.hour, local_month.minute), (0, 0))

    def insert_weekly_chore(self):
        self.chores.documents.append(
            {
                "_id": ObjectId(),
                "group_id": self.group["_id"],
                "name": "Sweep kitchen",
                "frequency": "weekly",
                "assigned_to": self.member["_id"],
                "period_start": datetime.now(timezone.utc),
                "completed": False,
                "completed_at": None,
                "completed_by": [],
            }
        )
        return str(self.chores.documents[-1]["_id"])

    def insert_monthly_chore(self):
        self.chores.documents.append(
            {
                "_id": ObjectId(),
                "group_id": self.group["_id"],
                "name": "Clean oven",
                "frequency": "monthly",
                "assigned_to": None,
                "period_start": datetime.now(timezone.utc),
                "completed": False,
                "completed_at": None,
                "completed_by": [],
            }
        )
        return str(self.chores.documents[-1]["_id"])

    def period_for(self, chore_id):
        chore = next(chore for chore in self.chores.documents if str(chore["_id"]) == chore_id)
        return chore["period_start"].isoformat()


if __name__ == "__main__":
    unittest.main()
