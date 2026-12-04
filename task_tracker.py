import sqlite3

class TaskTracker:
    def __init__(self, db_path="tasks.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
        conn.close()

    def add_task(self, description):
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("INSERT INTO tasks (description, status) VALUES (?, 'pending')", (description,))
        conn.commit()
        task_id = c.lastrowid
        conn.close()
        return task_id

    def get_tasks(self):
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("SELECT id, description, status FROM tasks ORDER BY created_at DESC")
        tasks = c.fetchall()
        conn.close()
        return tasks

    def complete_task(self, task_id):
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("UPDATE tasks SET status = 'completed' WHERE id = ?", (task_id,))
        conn.commit()
        rows = c.rowcount
        conn.close()
        return rows > 0

    def delete_task(self, task_id):
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        conn.commit()
        rows = c.rowcount
        conn.close()
        return rows > 0
