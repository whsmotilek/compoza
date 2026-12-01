CREATE TABLE IF NOT EXISTS material_files(
 id TEXT PRIMARY KEY,document_id INTEGER NOT NULL UNIQUE REFERENCES project_documents(id),
 filename TEXT NOT NULL,mime TEXT NOT NULL,extension TEXT NOT NULL CHECK(extension IN ('pdf','jpg')),
 size INTEGER NOT NULL,sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS document_comments(
 id INTEGER PRIMARY KEY,document_id INTEGER NOT NULL REFERENCES project_documents(id),
 actor_id INTEGER NOT NULL REFERENCES users(id),body TEXT NOT NULL,
 at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
