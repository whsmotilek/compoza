CREATE TABLE IF NOT EXISTS contractors(id INTEGER PRIMARY KEY,name TEXT NOT NULL,specialty TEXT NOT NULL DEFAULT '',phone TEXT NOT NULL DEFAULT '',note TEXT NOT NULL DEFAULT '',active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS task_contractors(task_id INTEGER NOT NULL REFERENCES tasks(id),contractor_id INTEGER NOT NULL REFERENCES contractors(id),PRIMARY KEY(task_id,contractor_id));
CREATE TABLE IF NOT EXISTS task_events(id INTEGER PRIMARY KEY,task_id INTEGER NOT NULL REFERENCES tasks(id),actor_id INTEGER NOT NULL REFERENCES users(id),kind TEXT NOT NULL,from_status TEXT,to_status TEXT,body TEXT NOT NULL DEFAULT '',submission_id INTEGER REFERENCES task_submissions(id),at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE INDEX IF NOT EXISTS task_events_task ON task_events(task_id,id);
CREATE TRIGGER IF NOT EXISTS task_events_no_update BEFORE UPDATE ON task_events BEGIN SELECT RAISE(ABORT,'immutable task event'); END;
CREATE TRIGGER IF NOT EXISTS task_events_no_delete BEFORE DELETE ON task_events BEGIN SELECT RAISE(ABORT,'immutable task event'); END;
