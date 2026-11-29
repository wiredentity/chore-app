import os

from pymongo import MongoClient

_client = None


def get_database():
    global _client
    if _client is None:
        uri = os.environ.get("MONGODB_URI", "mongodb://localhost:27017/choretracker")
        _client = MongoClient(uri, serverSelectionTimeoutMS=2000)
    return _client.get_default_database()


def get_users_collection():
    users = get_database()["users"]
    users.create_index("username", unique=True)
    return users


def get_groups_collection():
    groups = get_database()["groups"]
    groups.create_index("join_code", unique=True)
    return groups


def get_chores_collection():
    chores = get_database()["chores"]
    chores.create_index("group_id")
    return chores


def get_activity_collection():
    activity = get_database()["activity"]
    activity.create_index([("group_id", 1), ("timestamp", -1)])
    return activity


def ping_database():
    """Check that MongoDB accepts a connection and responds to a ping."""
    get_database().client.admin.command("ping")
