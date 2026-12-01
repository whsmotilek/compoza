CREATE TABLE IF NOT EXISTS project_plans(
 project_id INTEGER PRIMARY KEY REFERENCES projects(id),
 template_code TEXT NOT NULL, template_version INTEGER NOT NULL,
 applied_by INTEGER NOT NULL REFERENCES users(id),
 applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE UNIQUE INDEX IF NOT EXISTS task_template_identity ON tasks(project_id,template_code,template_item_key)
 WHERE template_item_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS tasks_by_track ON tasks(track_id);
