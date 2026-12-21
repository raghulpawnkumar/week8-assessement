import json
import sqlite3
import time
import uuid
from pathlib import Path

DB_PATH = Path(__file__).with_name("agent.db")

def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS sales(
            month TEXT PRIMARY KEY, amount REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memories(
            id TEXT PRIMARY KEY, run_id TEXT, fact TEXT, embedding TEXT, created REAL
        );
        CREATE TABLE IF NOT EXISTS pending_actions(
            id TEXT PRIMARY KEY, run_id TEXT, tool TEXT, arguments TEXT,
            status TEXT DEFAULT 'PENDING', created REAL, resolved REAL
        );
        CREATE TABLE IF NOT EXISTS agent_steps(
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, timestamp REAL,
            step INTEGER, thought TEXT, action TEXT, action_input TEXT,
            observation TEXT, tokens INTEGER, status TEXT
        );
        CREATE TABLE IF NOT EXISTS run_usage(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, run_id TEXT,
            created REAL, tokens INTEGER, status TEXT
        );
        CREATE TABLE IF NOT EXISTS blocked_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, timestamp REAL,
            category TEXT, text TEXT
        );
        """)
        con.execute("INSERT OR IGNORE INTO sales(month,amount) VALUES('March',482000)")
        con.execute("INSERT OR IGNORE INTO sales(month,amount) VALUES('April',517500)")
        con.execute("INSERT OR IGNORE INTO sales(month,amount) VALUES('May',493200)")

def log_step(run_id, step, thought, action, action_input, observation, tokens, status):
    from guardrails import mask_pii
    with connect() as con:
        con.execute("""INSERT INTO agent_steps
        (run_id,timestamp,step,thought,action,action_input,observation,tokens,status)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (run_id,time.time(),step,mask_pii(thought),mask_pii(action),
         mask_pii(json.dumps(action_input, default=str)),mask_pii(str(observation)),
         tokens,status))

def log_block(run_id, category, text):
    from guardrails import mask_pii
    with connect() as con:
        con.execute("INSERT INTO blocked_events(run_id,timestamp,category,text) VALUES(?,?,?,?)",
                    (run_id,time.time(),category,mask_pii(text)))

def add_usage(user_id, run_id, tokens, status):
    with connect() as con:
        con.execute("INSERT INTO run_usage(user_id,run_id,created,tokens,status) VALUES(?,?,?,?,?)",
                    (user_id,run_id,time.time(),tokens,status))

def count_recent_runs(user_id):
    with connect() as con:
        return con.execute("SELECT COUNT(*) FROM run_usage WHERE user_id=? AND created>?",
                           (user_id,time.time()-3600)).fetchone()[0]

def get_steps(run_id):
    with connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM agent_steps WHERE run_id=? ORDER BY step",(run_id,)).fetchall()]

def get_usage(user_id=None):
    with connect() as con:
        if user_id:
            rows=con.execute("SELECT user_id,COUNT(*) runs,SUM(tokens) tokens FROM run_usage WHERE user_id=? GROUP BY user_id",(user_id,)).fetchall()
        else:
            rows=con.execute("SELECT user_id,COUNT(*) runs,SUM(tokens) tokens FROM run_usage GROUP BY user_id").fetchall()
        return [dict(r) for r in rows]

def create_pending(run_id, tool, arguments):
    action_id=str(uuid.uuid4())
    with connect() as con:
        con.execute("INSERT INTO pending_actions(id,run_id,tool,arguments,created) VALUES(?,?,?,?,?)",
                    (action_id,run_id,tool,json.dumps(arguments),time.time()))
    return action_id

def get_pending(action_id):
    with connect() as con:
        row=con.execute("SELECT * FROM pending_actions WHERE id=?",(action_id,)).fetchone()
        return dict(row) if row else None

def list_pending():
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM pending_actions WHERE status='PENDING' ORDER BY created").fetchall()]

def resolve_pending(action_id, decision):
    with connect() as con:
        cur=con.execute("UPDATE pending_actions SET status=?,resolved=? WHERE id=? AND status='PENDING'",
                        (decision,time.time(),action_id))
        return cur.rowcount == 1

def store_memory(run_id, fact, embedding):
    with connect() as con:
        con.execute("INSERT INTO memories(id,run_id,fact,embedding,created) VALUES(?,?,?,?,?)",
                    (str(uuid.uuid4()),run_id,fact,json.dumps(embedding),time.time()))

def all_memories():
    with connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM memories ORDER BY created DESC").fetchall()]
