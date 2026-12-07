CREATE TABLE IF NOT EXISTS task_checklist(
 id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL REFERENCES tasks(id),
 title TEXT NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 500),
 done INTEGER NOT NULL DEFAULT 0 CHECK(done IN(0,1)),
 archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN(0,1)),
 version INTEGER NOT NULL DEFAULT 1,
 actor_id INTEGER NOT NULL REFERENCES users(id),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE INDEX IF NOT EXISTS checklist_by_task ON task_checklist(task_id,archived,id);
