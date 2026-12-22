# -*- coding: utf-8 -*-
"""
TI Studio Pro — Web Server Edition: Authentication & User Management
Provides secure user credential storage, session token tracking, and role-based access control.
Uses SQLite with PBKDF2-HMAC-SHA256 password hashing.
"""
import os
import sys
import re
import json
import sqlite3
import hashlib
import secrets
import time
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List

AUTH_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "USER_DATA", "auth")
AUTH_DB_PATH = os.path.join(AUTH_DIR, "users.db")
REGISTRY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users_registry.json")


class AuthManager:
    """Manages users, passwords, roles, and session tokens."""

    def __init__(self, db_path: str = AUTH_DB_PATH):
        self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _sync_registry_file(self):
        """
        Exports sanitized non-secret user roster metadata (no password hashes or salts)
        to infrastructure/users_registry.json so secrets stay solely in users.db.
        """
        try:
            with self._get_connection() as conn:
                cur = conn.execute("""
                    SELECT username, display_name, role, is_active, created_at
                    FROM users
                    ORDER BY id ASC
                """)
                users_data = [dict(r) for r in cur.fetchall()]
            with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
                json.dump({
                    "version": 2,
                    "exported_at": datetime.now(timezone.utc).isoformat(),
                    "total_users": len(users_data),
                    "users": users_data
                }, f, indent=2)
        except Exception as e:
            print(f"[AuthManager] Warning: Failed to sync users_registry.json: {e}")

    def _sync_from_registry_file(self, conn):
        """
        Optionally restores credentialed user exports when TI_IMPORT_REGISTRY_SECRETS=1
        is explicitly provided on a clean bootstrap host; otherwise skips entries without secrets.
        """
        if not os.path.isfile(REGISTRY_PATH) or os.environ.get("TI_IMPORT_REGISTRY_SECRETS", "").strip() != "1":
            return
        try:
            with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            users_list = data.get("users", [])
            for u in users_list:
                username = u.get("username", "").strip().lower()
                if not username or "password_hash" not in u or "salt" not in u:
                    continue
                cur = conn.execute("SELECT id FROM users WHERE username = ?", (username,))
                row = cur.fetchone()
                if not row:
                    conn.execute("""
                        INSERT INTO users (username, display_name, password_hash, salt, role, is_active, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        username,
                        u.get("display_name", username),
                        u["password_hash"],
                        u["salt"],
                        u.get("role", "auditor"),
                        1 if u.get("is_active", True) else 0,
                        u.get("created_at")
                    ))
                else:
                    conn.execute("""
                        UPDATE users SET display_name = ?, password_hash = ?, salt = ?, role = ?, is_active = ?
                        WHERE username = ?
                    """, (
                        u.get("display_name", username),
                        u["password_hash"],
                        u["salt"],
                        u.get("role", "auditor"),
                        1 if u.get("is_active", True) else 0,
                        username
                    ))
            conn.commit()
        except Exception as e:
            print(f"[AuthManager] Warning: Failed to import from users_registry.json: {e}")

    def _hash_password(self, password: str, salt: bytes) -> str:
        """Hash password using PBKDF2 with 100,000 SHA-256 iterations."""
        key = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            100000
        )
        return key.hex()

    def _init_db(self):
        """Initializes tables and creates default admin account if not present."""
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                    display_name TEXT,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'auditor', -- 'admin' or 'auditor'
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_login TIMESTAMP
                );
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    ip_address TEXT DEFAULT '',
                    user_agent TEXT DEFAULT '',
                    last_active_at REAL DEFAULT 0,
                    FOREIGN KEY(username) REFERENCES users(username) ON DELETE CASCADE
                );
            """)

            # Run column migrations for existing databases
            cur = conn.execute("PRAGMA table_info(sessions)")
            existing_cols = {row["name"] for row in cur.fetchall()}
            if "ip_address" not in existing_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN ip_address TEXT DEFAULT ''")
            if "user_agent" not in existing_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN user_agent TEXT DEFAULT ''")
            if "last_active_at" not in existing_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN last_active_at REAL DEFAULT 0")

            # 1. Restore from portable registry if available (e.g. fresh installation or new PC)
            self._sync_from_registry_file(conn)

            # 2. Check if any admin exists
            cur = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'")
            admin_count = cur.fetchone()[0]
            if admin_count == 0:
                init_pwd = os.environ.get("TI_INIT_ADMIN_PASSWORD", "").strip()
                if not init_pwd:
                    init_pwd = secrets.token_urlsafe(12)
                    print("[AuthManager] Generated initial admin password via bootstrap; set TI_INIT_ADMIN_PASSWORD or change via /admin immediately.")
                salt = secrets.token_bytes(16)
                pwd_hash = self._hash_password(init_pwd, salt)
                conn.execute("""
                    INSERT OR IGNORE INTO users (username, display_name, password_hash, salt, role, is_active)
                    VALUES (?, ?, ?, ?, ?, 1)
                """, ("admin", "System Administrator", pwd_hash, salt.hex(), "admin"))
                conn.commit()

        # 3. Keep registry file updated with all users
        self._sync_registry_file()

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        """Verifies username and password. Returns user dict on success, None on failure."""
        username = (username or "").strip().lower()
        if not username or not password:
            return None

        with self._get_connection() as conn:
            cur = conn.execute(
                "SELECT id, username, display_name, password_hash, salt, role, is_active FROM users WHERE username = ?",
                (username,)
            )
            row = cur.fetchone()
            if not row:
                return None

            if not row["is_active"]:
                return None

            salt = bytes.fromhex(row["salt"])
            computed_hash = self._hash_password(password, salt)
            if secrets.compare_digest(computed_hash, row["password_hash"]):
                # Update last login
                now_str = datetime.now(timezone.utc).isoformat()
                conn.execute("UPDATE users SET last_login = ? WHERE username = ?", (now_str, username))
                conn.commit()
                return {
                    "id": row["id"],
                    "username": row["username"],
                    "display_name": row["display_name"] or row["username"],
                    "role": row["role"],
                    "is_active": bool(row["is_active"])
                }
            return None

    def create_session(self, username: str, duration_seconds: int = 86400 * 7, ip_address: str = "", user_agent: str = "") -> str:
        """Creates a secure session token valid for duration_seconds (default 7 days)."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        expires_at = now + duration_seconds

        with self._get_connection() as conn:
            conn.execute(
                "INSERT INTO sessions (token, username, created_at, expires_at, ip_address, user_agent, last_active_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (token, username.strip().lower(), now, expires_at, ip_address or "", user_agent or "", now)
            )
            conn.commit()
        return token

    def validate_session(self, token: str, touch_activity: bool = True) -> Optional[Dict[str, Any]]:
        """Validates session token. Returns user profile dict if valid, else None."""
        if not token:
            return None

        now = time.time()
        with self._get_connection() as conn:
            cur = conn.execute("""
                SELECT u.id, u.username, u.display_name, u.role, u.is_active, s.expires_at, s.last_active_at
                FROM sessions s
                JOIN users u ON s.username = u.username
                WHERE s.token = ?
            """, (token,))
            row = cur.fetchone()
            if not row:
                return None

            if row["expires_at"] < now:
                # Expired session
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                conn.commit()
                return None

            if not row["is_active"]:
                return None

            # Touch last_active_at throttled to once every 20s
            last_act = row["last_active_at"] or 0
            if touch_activity and (now - last_act > 20):
                conn.execute("UPDATE sessions SET last_active_at = ? WHERE token = ?", (now, token))
                conn.commit()

            return {
                "id": row["id"],
                "username": row["username"],
                "display_name": row["display_name"] or row["username"],
                "role": row["role"],
                "is_active": bool(row["is_active"]),
                "last_active_at": last_act or now
            }

    def destroy_session(self, token: str) -> bool:
        """Deletes session token on logout."""
        if not token:
            return False
        with self._get_connection() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            return True

    # ── User CRUD Operations (Admin Protected) ────────────────────────────

    def list_users(self) -> List[Dict[str, Any]]:
        """Returns all registered users with metadata (passwords excluded)."""
        with self._get_connection() as conn:
            cur = conn.execute("""
                SELECT id, username, display_name, role, is_active, created_at, last_login
                FROM users
                ORDER BY created_at ASC
            """)
            return [dict(r) for r in cur.fetchall()]

    def create_user(self, username: str, password: str, display_name: str = "", role: str = "auditor") -> Dict[str, Any]:
        """Creates a new user account."""
        username = (username or "").strip().lower()
        if not username or len(username) < 3:
            return {"error": "Username must be at least 3 characters."}
        if len(username) > 64:
            return {"error": "Username cannot exceed 64 characters."}
        if not re.match(r"^[a-zA-Z0-9._@+-]{3,64}$", username):
            return {"error": "Username can only contain letters, numbers, dots (.), hyphens (-), underscores (_), and @."}
        if not password or len(password) < 6:
            return {"error": "Password must be at least 6 characters long."}

        role = role.strip().lower()
        if role not in ("admin", "auditor"):
            role = "auditor"

        display_name = (display_name or "").strip() or username

        salt = secrets.token_bytes(16)
        pwd_hash = self._hash_password(password, salt)

        try:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT INTO users (username, display_name, password_hash, salt, role, is_active)
                    VALUES (?, ?, ?, ?, ?, 1)
                """, (username, display_name, pwd_hash, salt.hex(), role))
                conn.commit()
                self._sync_registry_file()
                return {"success": True, "username": username, "role": role}
        except sqlite3.IntegrityError:
            return {"error": f"User '{username}' already exists."}
        except Exception as e:
            return {"error": str(e)}

    def update_password(self, username: str, new_password: str) -> Dict[str, Any]:
        """Updates user's password."""
        username = (username or "").strip().lower()
        if not new_password or len(new_password) < 6:
            return {"error": "Password must be at least 6 characters long."}

        salt = secrets.token_bytes(16)
        pwd_hash = self._hash_password(new_password, salt)

        with self._get_connection() as conn:
            cur = conn.execute(
                "UPDATE users SET password_hash = ?, salt = ? WHERE username = ?",
                (pwd_hash, salt.hex(), username)
            )
            conn.commit()
            if cur.rowcount > 0:
                # Invalidate existing active sessions to require re-login
                conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
                conn.commit()
                self._sync_registry_file()
                return {"success": True, "message": f"Password updated for {username}."}
            return {"error": f"User '{username}' not found."}

    def change_password(self, username: str, current_password: str, new_password: str) -> Dict[str, Any]:
        """Allows an authenticated user to change their own password by verifying current credentials."""
        clean_user = (username or "").strip().lower()
        if not clean_user:
            return {"error": "Invalid username."}
        if not current_password:
            return {"error": "Current password is required."}
        if not new_password or len(new_password) < 6:
            return {"error": "New password must be at least 6 characters long."}
        if current_password == new_password:
            return {"error": "New password must be different from current password."}

        # Verify current password
        user = self.authenticate(clean_user, current_password)
        if not user:
            return {"error": "Current password is incorrect."}

        salt = secrets.token_bytes(16)
        pwd_hash = self._hash_password(new_password, salt)

        with self._get_connection() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ?, salt = ? WHERE username = ?",
                (pwd_hash, salt.hex(), clean_user)
            )
            conn.commit()
            self._sync_registry_file()
            return {"success": True, "message": "Password changed successfully."}

    def set_user_active(self, username: str, is_active: bool) -> Dict[str, Any]:
        """Enables or disables a user account."""
        username = (username or "").strip().lower()
        active_val = 1 if is_active else 0

        with self._get_connection() as conn:
            cur = conn.execute(
                "UPDATE users SET is_active = ? WHERE username = ?",
                (active_val, username)
            )
            conn.commit()
            if cur.rowcount > 0:
                if not is_active:
                    conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
                    conn.commit()
                self._sync_registry_file()
                return {"success": True, "is_active": is_active}
            return {"error": f"User '{username}' not found."}

    def delete_user(self, username: str, requesting_admin: str) -> Dict[str, Any]:
        """Deletes a user account. Cannot delete self or last admin."""
        username = (username or "").strip().lower()
        requesting_admin = (requesting_admin or "").strip().lower()

        if username == requesting_admin:
            return {"error": "Cannot delete your own administrator account."}

        with self._get_connection() as conn:
            cur = conn.execute("SELECT role FROM users WHERE username = ?", (username,))
            target = cur.fetchone()
            if not target:
                return {"error": f"User '{username}' not found."}

            if target["role"] == "admin":
                admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
                if admin_count <= 1:
                    return {"error": "Cannot delete the last remaining administrator."}

            conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
            conn.execute("DELETE FROM users WHERE username = ?", (username,))
            conn.commit()
            self._sync_registry_file()
            return {"success": True, "message": f"User '{username}' deleted successfully."}

    def get_active_session_count(self) -> int:
        """Returns the number of active logged-in user sessions."""
        now = time.time()
        with self._get_connection() as conn:
            cur = conn.execute("SELECT COUNT(DISTINCT username) FROM sessions WHERE expires_at >= ?", (now,))
            row = cur.fetchone()
            return int(row[0]) if row else 0

    def list_active_sessions(self) -> List[Dict[str, Any]]:
        """Returns all currently active (unexpired) sessions with user details."""
        now = time.time()
        with self._get_connection() as conn:
            cur = conn.execute("""
                SELECT s.token, s.username, u.display_name, u.role, s.created_at, s.expires_at,
                       s.ip_address, s.user_agent, s.last_active_at
                FROM sessions s
                JOIN users u ON s.username = u.username
                WHERE s.expires_at >= ? AND u.is_active = 1
                ORDER BY s.last_active_at DESC
            """, (now,))
            rows = []
            for r in cur.fetchall():
                d = dict(r)
                tok = d.get("token", "")
                d["token_preview"] = f"{tok[:8]}...{tok[-4:]}" if len(tok) > 12 else tok
                rows.append(d)
            return rows

    def terminate_session(self, token: str) -> bool:
        """Revokes a specific session token."""
        return self.destroy_session(token)

    def terminate_all_sessions_for_user(self, username: str) -> int:
        """Revokes all sessions for a specific username."""
        clean_user = (username or "").strip().lower()
        with self._get_connection() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE username = ?", (clean_user,))
            conn.commit()
            return cur.rowcount

