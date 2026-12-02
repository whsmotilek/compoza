CREATE TABLE IF NOT EXISTS notification_preferences(
 user_id INTEGER PRIMARY KEY REFERENCES users(id),
 morning INTEGER NOT NULL DEFAULT 1 CHECK(morning IN(0,1)),
 deadlines INTEGER NOT NULL DEFAULT 1 CHECK(deadlines IN(0,1)),
 review INTEGER NOT NULL DEFAULT 1 CHECK(review IN(0,1)));
CREATE TABLE IF NOT EXISTS reminder_runs(
 key TEXT PRIMARY KEY,notification_id INTEGER NOT NULL UNIQUE REFERENCES notifications(id),
 user_id INTEGER NOT NULL REFERENCES users(id),kind TEXT NOT NULL,local_date TEXT NOT NULL,
 submission_id INTEGER REFERENCES task_submissions(id));
CREATE TABLE IF NOT EXISTS reminder_items(
 notification_id INTEGER NOT NULL REFERENCES notifications(id),task_id INTEGER NOT NULL REFERENCES tasks(id),
 PRIMARY KEY(notification_id,task_id));
