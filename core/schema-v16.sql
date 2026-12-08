CREATE TABLE IF NOT EXISTS user_permissions(
 user_id INTEGER PRIMARY KEY REFERENCES users(id),
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 permissions TEXT NOT NULL CHECK(json_valid(permissions)));
