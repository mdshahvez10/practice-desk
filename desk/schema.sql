CREATE TABLE IF NOT EXISTS firms (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, last_job REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, firm TEXT NOT NULL REFERENCES firms,
 email TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
 password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('owner','admin','accountant','client')),
 UNIQUE(firm,id)
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user TEXT NOT NULL REFERENCES users, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS clients (
 id TEXT PRIMARY KEY, firm TEXT NOT NULL REFERENCES firms,
 name TEXT NOT NULL COLLATE NOCASE, revision INTEGER NOT NULL DEFAULT 0,
 UNIQUE(firm,name), UNIQUE(firm,id)
);
CREATE TABLE IF NOT EXISTS assignments (
 firm TEXT NOT NULL, user TEXT NOT NULL, client TEXT NOT NULL,
 FOREIGN KEY(firm,user) REFERENCES users(firm,id),
 FOREIGN KEY(firm,client) REFERENCES clients(firm,id),
 PRIMARY KEY(user, client)
);
CREATE TABLE IF NOT EXISTS invitations (
 token_hash TEXT PRIMARY KEY, firm TEXT NOT NULL REFERENCES firms,
 email TEXT NOT NULL, role TEXT NOT NULL, clients TEXT NOT NULL, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
 id TEXT PRIMARY KEY, client TEXT NOT NULL REFERENCES clients, name TEXT NOT NULL,
 mime TEXT NOT NULL, size INTEGER NOT NULL, sha TEXT NOT NULL, created REAL NOT NULL,
 status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','processing','ready','failed')),
 stage TEXT NOT NULL DEFAULT 'extraction', attempts INTEGER NOT NULL DEFAULT 0,
 error TEXT, kind TEXT, pages INTEGER, warnings INTEGER, extraction TEXT, facts TEXT,
 UNIQUE(client,sha)
);
CREATE INDEX IF NOT EXISTS queue ON documents(status,created);
CREATE TABLE IF NOT EXISTS originals (
 doc TEXT PRIMARY KEY REFERENCES documents ON DELETE CASCADE, data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS previews (
 doc TEXT REFERENCES documents ON DELETE CASCADE, page INTEGER, data BLOB NOT NULL,
 PRIMARY KEY(doc,page)
);
CREATE TABLE IF NOT EXISTS passages (
 doc TEXT REFERENCES documents ON DELETE CASCADE, seq INTEGER, page INTEGER,
 section TEXT, text TEXT, context TEXT, box TEXT, terms TEXT, PRIMARY KEY(doc,seq)
);
CREATE TABLE IF NOT EXISTS messages (
 id INTEGER PRIMARY KEY, payload TEXT NOT NULL, firm TEXT NOT NULL, user TEXT NOT NULL, client TEXT NOT NULL,
 FOREIGN KEY(firm,user) REFERENCES users(firm,id),
 FOREIGN KEY(firm,client) REFERENCES clients(firm,id)
);
CREATE INDEX IF NOT EXISTS history ON messages(user,client,id);
