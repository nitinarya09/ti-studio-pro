import os
import sqlite3
import threading
import queue
import datetime

class DBWriter(threading.Thread):
    def __init__(self, db_path):
        super().__init__()
        self.db_path = db_path
        self.queue = queue.Queue()
        self.daemon = True
        self.running = True

    def init_db(self):
        try:
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS run_history (
                    timestamp TEXT,
                    voucher_no TEXT,
                    major_head TEXT,
                    treasury TEXT,
                    status TEXT,
                    remarks TEXT
                )
            """)
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"Error initializing SQLite DB: {e}")

    def run(self):
        while self.running or not self.queue.empty():
            try:
                task = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue

            row_data, status, remarks = task
            self._write_to_db(row_data, status, remarks)
            self.queue.task_done()

    def _write_to_db(self, row_data, status, remarks):
        try:
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            cursor = conn.cursor()
            
            # Extract fields from row_data
            voucher_no = row_data.get('voucher', '')
            major_head = row_data.get('mh', '')
            treasury = row_data.get('treasury', '')
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            cursor.execute(
                "INSERT INTO run_history (timestamp, voucher_no, major_head, treasury, status, remarks) VALUES (?, ?, ?, ?, ?, ?)",
                (timestamp, voucher_no, major_head, treasury, status, remarks)
            )
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"Error writing to SQLite DB: {e}")

    def log_voucher_run(self, row_data, status, remarks):
        self.queue.put((row_data, status, remarks))

    def get_recent_history(self, limit=50):
        try:
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            cursor = conn.cursor()
            cursor.execute(
                "SELECT timestamp, voucher_no, major_head, treasury, status, remarks FROM run_history ORDER BY timestamp DESC LIMIT ?",
                (limit,)
            )
            rows = cursor.fetchall()
            conn.close()
            return rows
        except Exception as e:
            print(f"Error reading history: {e}")
            return []

    def stop(self):
        self.running = False
        # Do a quick join to let remaining tasks process
        self.join(timeout=2.0)
