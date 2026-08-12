import os
import re
import sqlite3
import json
from datetime import datetime

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

DB_FILE = "mcall_trades.db"
DATABASE_URL = os.getenv("DATABASE_URL", "")
USING_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
_sqlite_connect = sqlite3.connect


def _postgres_sql(query):
    """Translate the small SQLite syntax difference used by this app."""
    query = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "SERIAL PRIMARY KEY", query, flags=re.I)
    query = query.replace("INSERT OR REPLACE INTO custom_strategies", "INSERT INTO custom_strategies")
    if "INSERT INTO custom_strategies" in query and "ON CONFLICT" not in query:
        query = query.rstrip().rstrip(";") + " ON CONFLICT (name) DO UPDATE SET timestamp = EXCLUDED.timestamp, description = EXCLUDED.description, code = EXCLUDED.code, parameters = EXCLUDED.parameters, source = EXCLUDED.source, is_active = EXCLUDED.is_active"
    return query.replace("?", "%s")


class PostgresCursor:
    def __init__(self, connection):
        self.connection = connection
        self.cursor = None
        self.lastrowid = None

    def execute(self, query, params=None):
        cursor_factory = RealDictCursor if self.connection.row_factory is sqlite3.Row else None
        self.cursor = self.connection.raw.cursor(cursor_factory=cursor_factory)
        self.cursor.execute(_postgres_sql(query), params or ())
        self.lastrowid = None
        if query.lstrip().upper().startswith("INSERT"):
            try:
                sequence_cursor = self.connection.raw.cursor()
                sequence_cursor.execute("SELECT LASTVAL()")
                self.lastrowid = sequence_cursor.fetchone()[0]
                sequence_cursor.close()
            except Exception:
                pass
        return self

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()

    @property
    def rowcount(self):
        return self.cursor.rowcount


class PostgresConnection:
    def __init__(self, *args, **kwargs):
        if psycopg2 is None:
            raise RuntimeError("DATABASE_URL is set, but psycopg2-binary is not installed.")
        self.raw = psycopg2.connect(DATABASE_URL)
        self.row_factory = None

    def cursor(self):
        return PostgresCursor(self)

    def execute(self, query, params=None):
        return self.cursor().execute(query, params)

    def commit(self):
        self.raw.commit()

    def close(self):
        self.raw.close()


def db_connect(*args, **kwargs):
    return PostgresConnection() if USING_POSTGRES else _sqlite_connect(*args, **kwargs)


# The existing data helpers all call sqlite3.connect. Redirect those calls to
# PostgreSQL automatically when DATABASE_URL is configured by the host.
sqlite3.connect = db_connect

def init_db():
    """Create the database and tables if they don't exist"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            pair TEXT,
            timeframe TEXT,
            strategy TEXT,
            trade_type TEXT,
            entry REAL,
            take_profit REAL,
            stop_loss REAL,
            confidence_score INTEGER,
            confluence_reasons TEXT,
            outcome TEXT DEFAULT 'pending',
            notes TEXT DEFAULT ''
        )
    ''')
    conn.commit()
    conn.close()

def save_analysis(pair, timeframe, strategy, trade_type,
                  entry, take_profit, stop_loss,
                  confidence_score, confluence_reasons):
    """Save a new analysis to the database"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        INSERT INTO analyses (
            timestamp, pair, timeframe, strategy,
            trade_type, entry, take_profit, stop_loss,
            confidence_score, confluence_reasons, outcome
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        pair, timeframe, strategy, trade_type,
        entry, take_profit, stop_loss,
        confidence_score,
        json.dumps(confluence_reasons),
        "pending"
    ))
    trade_id = c.lastrowid
    conn.commit()
    conn.close()
    return trade_id

def update_outcome(trade_id, outcome, notes=""):
    """Update a trade outcome — TP hit, SL hit or manual close"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        UPDATE analyses
        SET outcome = ?, notes = ?
        WHERE id = ?
    ''', (outcome, notes, trade_id))
    conn.commit()
    conn.close()

def get_all_trades():
    """Get all saved trades"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('SELECT * FROM analyses ORDER BY timestamp DESC')
    rows = c.fetchall()
    conn.close()
    return rows

def get_report_data():
    """Get data needed for the learning report"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    # Overall stats
    c.execute("SELECT COUNT(*) FROM analyses WHERE outcome != 'pending'")
    total = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM analyses WHERE outcome = 'TP Hit'")
    wins = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM analyses WHERE outcome = 'SL Hit'")
    losses = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM analyses WHERE outcome = 'pending'")
    pending = c.fetchone()[0]

    # Best pair
    c.execute('''
        SELECT pair, COUNT(*) as wins
        FROM analyses
        WHERE outcome = 'TP Hit'
        GROUP BY pair
        ORDER BY wins DESC
        LIMIT 1
    ''')
    best_pair = c.fetchone()

    # Best timeframe
    c.execute('''
        SELECT timeframe, COUNT(*) as wins
        FROM analyses
        WHERE outcome = 'TP Hit'
        GROUP BY timeframe
        ORDER BY wins DESC
        LIMIT 1
    ''')
    best_tf = c.fetchone()

    # Best strategy
    c.execute('''
        SELECT strategy, COUNT(*) as wins
        FROM analyses
        WHERE outcome = 'TP Hit'
        GROUP BY strategy
        ORDER BY wins DESC
        LIMIT 1
    ''')
    best_strategy = c.fetchone()

    # Win rate by confidence band
    c.execute('''
        SELECT
            CASE
                WHEN confidence_score >= 80 THEN 'High (80-100%)'
                WHEN confidence_score >= 60 THEN 'Medium (60-79%)'
                ELSE 'Low (below 60%)'
            END as band,
            COUNT(*) as total,
            SUM(CASE WHEN outcome = 'TP Hit' THEN 1 ELSE 0 END) as wins
        FROM analyses
        WHERE outcome != 'pending'
        GROUP BY band
    ''')
    confidence_bands = c.fetchall()

    conn.close()

    return {
        "total": total,
        "wins": wins,
        "losses": losses,
        "pending": pending,
        "win_rate": round((wins / total * 100), 1) if total > 0 else 0,
        "best_pair": best_pair[0] if best_pair else "Not enough data",
        "best_timeframe": best_tf[0] if best_tf else "Not enough data",
        "best_strategy": best_strategy[0] if best_strategy else "Not enough data",
        "confidence_bands": confidence_bands
    }


def get_pending_trades():
    """Get all trades still pending outcome"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        SELECT id, pair, timeframe, strategy, trade_type,
               entry, take_profit, stop_loss
        FROM analyses
        WHERE outcome = 'pending'
        ORDER BY timestamp DESC
    ''')
    rows = c.fetchall()
    conn.close()
    return rows


def get_trades_for_learning():
    """Get all completed trades with full details for AI analysis"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        SELECT id, timestamp, pair, timeframe, strategy,
               trade_type, entry, take_profit, stop_loss,
               confidence_score, confluence_reasons, outcome, notes
        FROM analyses
        WHERE outcome != 'pending'
        ORDER BY timestamp DESC
    ''')
    rows = c.fetchall()
    conn.close()
    return rows


def save_improvement(strategy, improvement_text, applied=False):
    """Save AI suggested improvement for a strategy"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    # Create improvements table if not exists
    c.execute('''
        CREATE TABLE IF NOT EXISTS improvements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            strategy TEXT,
            improvement TEXT,
            applied INTEGER DEFAULT 0
        )
    ''')

    c.execute('''
        INSERT INTO improvements (timestamp, strategy, improvement, applied)
        VALUES (?, ?, ?, ?)
    ''', (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        strategy,
        improvement_text,
        1 if applied else 0
    ))
    conn.commit()
    conn.close()


def get_improvements(strategy=None):
    """Get all saved improvements"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS improvements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            strategy TEXT,
            improvement TEXT,
            applied INTEGER DEFAULT 0
        )
    ''')
    conn.commit()

    if strategy:
        c.execute('''
            SELECT * FROM improvements
            WHERE strategy = ?
            ORDER BY timestamp DESC
        ''', (strategy,))
    else:
        c.execute('SELECT * FROM improvements ORDER BY timestamp DESC')

    rows = c.fetchall()
    conn.close()
    return rows


def save_strategy_version(strategy_name, version, parameters, performance_notes, is_active=False):
    """Save a strategy version to database"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS strategy_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            strategy_name TEXT,
            version TEXT,
            parameters TEXT,
            performance_notes TEXT,
            win_rate REAL DEFAULT 0,
            is_active INTEGER DEFAULT 0
        )
    ''')
    conn.commit()

    # Deactivate all other versions if this one is active
    if is_active:
        c.execute('''
            UPDATE strategy_versions
            SET is_active = 0
            WHERE strategy_name = ?
        ''', (strategy_name,))

    c.execute('''
        INSERT INTO strategy_versions
        (timestamp, strategy_name, version, parameters,
         performance_notes, is_active)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        strategy_name,
        version,
        json.dumps(parameters),
        performance_notes,
        1 if is_active else 0
    ))
    conn.commit()
    conn.close()


def get_strategy_versions(strategy_name):
    """Get all versions of a strategy"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS strategy_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            strategy_name TEXT,
            version TEXT,
            parameters TEXT,
            performance_notes TEXT,
            win_rate REAL DEFAULT 0,
            is_active INTEGER DEFAULT 0
        )
    ''')
    conn.commit()
    c.execute('''
        SELECT * FROM strategy_versions
        WHERE strategy_name = ?
        ORDER BY timestamp DESC
    ''', (strategy_name,))
    rows = c.fetchall()
    conn.close()
    return rows


def get_active_strategy_params(strategy_name):
    """Get the currently active parameters for a strategy"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS strategy_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            strategy_name TEXT,
            version TEXT,
            parameters TEXT,
            performance_notes TEXT,
            win_rate REAL DEFAULT 0,
            is_active INTEGER DEFAULT 0
        )
    ''')
    conn.commit()
    c.execute('''
        SELECT parameters FROM strategy_versions
        WHERE strategy_name = ? AND is_active = 1
        ORDER BY timestamp DESC
        LIMIT 1
    ''', (strategy_name,))
    row = c.fetchone()
    conn.close()
    if row:
        return json.loads(row[0])
    return None


def activate_strategy_version(version_id, strategy_name):
    """Activate a specific strategy version"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        UPDATE strategy_versions SET is_active = 0
        WHERE strategy_name = ?
    ''', (strategy_name,))
    c.execute('''
        UPDATE strategy_versions SET is_active = 1
        WHERE id = ?
    ''', (version_id,))
    conn.commit()
    conn.close()


def save_ab_test(strategy_name, version_a, version_b, pair, timeframe):
    """Save an A/B test session"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS ab_tests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            strategy_name TEXT,
            version_a TEXT,
            version_b TEXT,
            pair TEXT,
            timeframe TEXT,
            result_a TEXT,
            result_b TEXT,
            winner TEXT DEFAULT 'pending'
        )
    ''')
    conn.commit()
    c.execute('''
        INSERT INTO ab_tests
        (timestamp, strategy_name, version_a, version_b, pair, timeframe)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        strategy_name, version_a, version_b, pair, timeframe
    ))
    test_id = c.lastrowid
    conn.commit()
    conn.close()
    return test_id


def update_ab_test(test_id, result_a, result_b, winner):
    """Update A/B test results"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        UPDATE ab_tests
        SET result_a = ?, result_b = ?, winner = ?
        WHERE id = ?
    ''', (result_a, result_b, winner, test_id))
    conn.commit()
    conn.close()


def save_custom_strategy(name, description, code, parameters, source="manual"):
    """Save a custom strategy to database"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS custom_strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            name TEXT UNIQUE,
            description TEXT,
            code TEXT,
            parameters TEXT,
            source TEXT,
            is_active INTEGER DEFAULT 1,
            is_deleted INTEGER DEFAULT 0,
            deleted_at TEXT DEFAULT NULL
        )
    ''')
    conn.commit()
    c.execute('''
        INSERT OR REPLACE INTO custom_strategies
        (timestamp, name, description, code, parameters, source, is_active)
        VALUES (?, ?, ?, ?, ?, ?, 1)
    ''', (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        name, description, code,
        json.dumps(parameters), source
    ))
    conn.commit()
    conn.close()


def get_custom_strategies(include_deleted=False):
    """Get all custom strategies"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS custom_strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            name TEXT UNIQUE,
            description TEXT,
            code TEXT,
            parameters TEXT,
            source TEXT,
            is_active INTEGER DEFAULT 1,
            is_deleted INTEGER DEFAULT 0,
            deleted_at TEXT DEFAULT NULL
        )
    ''')
    conn.commit()

    if include_deleted:
        c.execute('SELECT * FROM custom_strategies ORDER BY timestamp DESC')
    else:
        c.execute('''
            SELECT * FROM custom_strategies
            WHERE is_deleted = 0
            ORDER BY timestamp DESC
        ''')
    rows = c.fetchall()
    conn.close()
    return rows


def soft_delete_strategy(strategy_name):
    """Soft delete — moves to recycle bin, not permanently deleted"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        UPDATE custom_strategies
        SET is_deleted = 1,
            is_active = 0,
            deleted_at = ?
        WHERE name = ?
    ''', (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), strategy_name))
    conn.commit()
    conn.close()


def restore_strategy(strategy_name):
    """Restore a deleted strategy from recycle bin"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        UPDATE custom_strategies
        SET is_deleted = 0,
            is_active = 1,
            deleted_at = NULL
        WHERE name = ?
    ''', (strategy_name,))
    conn.commit()
    conn.close()


def permanently_delete_strategy(strategy_name):
    """Permanently delete a strategy — no recovery"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('DELETE FROM custom_strategies WHERE name = ?', (strategy_name,))
    conn.commit()
    conn.close()


def get_deleted_strategies():
    """Get all soft deleted strategies for recycle bin"""
    init_db()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS custom_strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            name TEXT UNIQUE,
            description TEXT,
            code TEXT,
            parameters TEXT,
            source TEXT,
            is_active INTEGER DEFAULT 1,
            is_deleted INTEGER DEFAULT 0,
            deleted_at TEXT DEFAULT NULL
        )
    ''')
    conn.commit()
    c.execute('''
        SELECT * FROM custom_strategies
        WHERE is_deleted = 1
        ORDER BY deleted_at DESC
    ''')
    rows = c.fetchall()
    conn.close()
    return rows


def init_auth_tables():
    """Initialize authentication tables"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    # Users table
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            username TEXT UNIQUE,
            access_code_hash TEXT,
            access_code TEXT DEFAULT NULL,
            is_active INTEGER DEFAULT 1,
            is_admin INTEGER DEFAULT 0,
            expiry_date TEXT DEFAULT NULL,
            last_login TEXT DEFAULT NULL,
            login_count INTEGER DEFAULT 0,
            notes TEXT DEFAULT ''
        )
    ''')
    # Older databases did not retain the original code. Add the display field
    # without affecting any existing user records.
    if USING_POSTGRES:
        c.execute('ALTER TABLE users ADD COLUMN IF NOT EXISTS access_code TEXT DEFAULT NULL')
    else:
        columns = {row[1] for row in c.execute('PRAGMA table_info(users)')}
        if 'access_code' not in columns:
            c.execute('ALTER TABLE users ADD COLUMN access_code TEXT DEFAULT NULL')

    # Login attempts table — for rate limiting
    c.execute('''
        CREATE TABLE IF NOT EXISTS login_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            ip_hash TEXT,
            success INTEGER DEFAULT 0,
            code_tried TEXT DEFAULT ''
        )
    ''')

    # Active sessions table
    c.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            user_id INTEGER,
            session_token TEXT UNIQUE,
            expires_at TEXT,
            is_active INTEGER DEFAULT 1
        )
    ''')

    c.execute('''
        CREATE TABLE IF NOT EXISTS marketplace_strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            owner_id INTEGER NOT NULL,
            owner_name TEXT NOT NULL,
            name TEXT NOT NULL,
            rules TEXT NOT NULL,
            entry_rules TEXT NOT NULL,
            exit_rules TEXT NOT NULL,
            risk_rules TEXT NOT NULL,
            examples TEXT DEFAULT '',
            price_usd INTEGER NOT NULL,
            verified_win_rate REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            rating REAL NOT NULL DEFAULT 0,
            review_count INTEGER NOT NULL DEFAULT 0,
            subscriber_count INTEGER NOT NULL DEFAULT 0
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS strategy_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            started_at TEXT NOT NULL,
            UNIQUE(strategy_id, user_id)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            reference TEXT UNIQUE NOT NULL,
            user_name TEXT NOT NULL,
            email_hash TEXT NOT NULL,
            plan TEXT NOT NULL,
            amount_usd INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            provider_transaction_id TEXT
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            actor_id INTEGER,
            action TEXT NOT NULL,
            details TEXT DEFAULT ''
        )
    ''')

    conn.commit()
    conn.close()


def hash_code(code):
    """Hash an access code securely"""
    import hashlib
    import os
    salt = "mcall_ai_trading_2024_secure_salt"
    return hashlib.sha256(f"{salt}{code}".encode()).hexdigest()


def generate_access_code(length=12):
    """Generate a unique random access code"""
    import random
    import string
    chars = string.ascii_uppercase + string.digits
    # Remove confusing chars
    chars = chars.replace('O', '').replace('0', '').replace('I', '').replace('1', '')
    code = ''.join(random.choices(chars, k=length))
    # Format as XXXX-XXXX-XXXX for readability
    return f"{code[:4]}-{code[4:8]}-{code[8:]}"


def create_user(username, access_code, is_admin=False,
                expiry_date=None, notes=""):
    """Create a new user with hashed access code"""
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    try:
        c.execute('''
            INSERT INTO users
            (timestamp, username, access_code_hash, access_code, is_active,
             is_admin, expiry_date, notes)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?)
        ''', (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            username,
            hash_code(access_code),
            access_code,
            1 if is_admin else 0,
            expiry_date,
            notes
        ))
        conn.commit()
        user_id = c.lastrowid
        conn.close()
        return True, user_id
    except Exception as e:
        conn.close()
        return False, str(e)


def validate_login(access_code, ip_identifier="unknown"):
    """
    Validate an access code
    Returns (success, user_data, message)
    """
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    # Check rate limiting — max 5 failed attempts per hour
    one_hour_ago = (datetime.now() - __import__('datetime').timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    c.execute('''
        SELECT COUNT(*) FROM login_attempts
        WHERE ip_hash = ? AND success = 0
        AND timestamp > ?
    ''', (hash_code(ip_identifier), one_hour_ago))
    failed_attempts = c.fetchone()[0]

    if failed_attempts >= 5:
        conn.close()
        return False, None, "Too many failed attempts. Try again in 1 hour."

    # Find user by hashed code
    code_hash = hash_code(access_code.strip().upper())
    c.execute('''
        SELECT id, username, is_active, is_admin, expiry_date
        FROM users
        WHERE access_code_hash = ?
    ''', (code_hash,))
    user = c.fetchone()

    if not user:
        # Log failed attempt
        c.execute('''
            INSERT INTO login_attempts (timestamp, ip_hash, success)
            VALUES (?, ?, 0)
        ''', (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
              hash_code(ip_identifier)))
        conn.commit()
        conn.close()
        return False, None, "Invalid access code. Please check and try again."

    user_id, username, is_active, is_admin, expiry_date = user

    # Check if account is active
    if not is_active:
        conn.close()
        return False, None, "Your account has been deactivated. Contact admin."

    # Check expiry
    if expiry_date:
        expiry = datetime.strptime(expiry_date, "%Y-%m-%d")
        if datetime.now() > expiry:
            conn.close()
            return False, None, "Your access code has expired. Contact admin."

    # Success — update login info
    c.execute('''
        UPDATE users
        SET last_login = ?, login_count = login_count + 1
        WHERE id = ?
    ''', (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), user_id))

    # Log successful attempt
    c.execute('''
        INSERT INTO login_attempts (timestamp, ip_hash, success)
        VALUES (?, ?, 1)
    ''', (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
          hash_code(ip_identifier)))

    conn.commit()
    conn.close()

    return True, {
        "id": user_id,
        "username": username,
        "is_admin": bool(is_admin)
    }, "Login successful"


def get_all_users():
    """Get all users for admin panel"""
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        SELECT id, timestamp, username, is_active, is_admin,
               expiry_date, last_login, login_count, notes, access_code
        FROM users
        ORDER BY timestamp DESC
    ''')
    rows = c.fetchall()
    conn.close()
    return rows


def toggle_user_status(user_id, active):
    """Enable or disable a user"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('UPDATE users SET is_active = ? WHERE id = ?',
              (1 if active else 0, user_id))
    conn.commit()
    conn.close()


def delete_user(user_id):
    """Permanently delete a user"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('DELETE FROM users WHERE id = ?', (user_id,))
    conn.commit()
    conn.close()


def get_login_stats():
    """Get login statistics for admin"""
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    c.execute('SELECT COUNT(*) FROM users WHERE is_active = 1')
    active_users = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM login_attempts WHERE success = 1')
    total_logins = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM login_attempts WHERE success = 0')
    failed_logins = c.fetchone()[0]

    today = datetime.now().strftime("%Y-%m-%d")
    c.execute('''
        SELECT COUNT(*) FROM login_attempts
        WHERE success = 1 AND timestamp LIKE ?
    ''', (f"{today}%",))
    today_logins = c.fetchone()[0]

    conn.close()
    return {
        "active_users": active_users,
        "total_logins": total_logins,
        "failed_logins": failed_logins,
        "today_logins": today_logins
    }


def clear_login_attempts():
    """Clear all failed login attempts — removes lockouts"""
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('DELETE FROM login_attempts')
    conn.commit()
    conn.close()


def audit(actor_id, action, details=""):
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    conn.execute('INSERT INTO audit_logs (created_at, actor_id, action, details) VALUES (?, ?, ?, ?)',
                 (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), actor_id, action, details))
    conn.commit()
    conn.close()


def create_marketplace_strategy(owner_id, owner_name, data):
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''INSERT INTO marketplace_strategies
        (created_at, owner_id, owner_name, name, rules, entry_rules, exit_rules, risk_rules, examples, price_usd, verified_win_rate)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), owner_id, owner_name, data['name'], data['rules'],
         data['entry_rules'], data['exit_rules'], data['risk_rules'], data.get('examples', ''),
         data['price_usd'], data['verified_win_rate']))
    strategy_id = cursor.lastrowid
    conn.commit()
    conn.close()
    audit(owner_id, 'strategy_submitted', str(strategy_id))
    return strategy_id


def list_marketplace_strategies(include_pending=False, owner_id=None):
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    query = 'SELECT * FROM marketplace_strategies'
    values = []
    filters = []
    if not include_pending:
        filters.append("status = 'approved'")
    if owner_id is not None:
        filters.append('owner_id = ?')
        values.append(owner_id)
    if filters:
        query += ' WHERE ' + ' AND '.join(filters)
    query += ' ORDER BY created_at DESC'
    rows = [dict(row) for row in conn.execute(query, values).fetchall()]
    conn.close()
    return rows


def set_strategy_status(strategy_id, status, admin_id):
    conn = sqlite3.connect(DB_FILE)
    conn.execute('UPDATE marketplace_strategies SET status = ? WHERE id = ?', (status, strategy_id))
    conn.commit()
    conn.close()
    audit(admin_id, f'strategy_{status}', str(strategy_id))


def trader_dashboard(owner_id):
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM marketplace_strategies WHERE owner_id = ?", (owner_id,))
    strategy_count = cursor.fetchone()[0]
    cursor.execute("SELECT COALESCE(SUM(subscriber_count), 0) FROM marketplace_strategies WHERE owner_id = ?", (owner_id,))
    active_users = cursor.fetchone()[0]
    cursor.execute("SELECT COALESCE(SUM(price_usd * subscriber_count * .8), 0) FROM marketplace_strategies WHERE owner_id = ?", (owner_id,))
    earnings = cursor.fetchone()[0]
    conn.close()
    return {'my_strategies': strategy_count, 'active_users': active_users, 'monthly_income_usd': earnings,
            'total_earnings_usd': earnings, 'reviews': 0, 'withdrawable_usd': earnings}


def create_payment(reference, user_name, email, plan, amount_usd):
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    conn.execute('''INSERT INTO payments (created_at, reference, user_name, email_hash, plan, amount_usd)
                    VALUES (?, ?, ?, ?, ?, ?)''',
                 (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), reference, user_name,
                  hash_code(email.strip().lower()), plan, amount_usd))
    conn.commit()
    conn.close()


def get_payment(reference):
    init_auth_tables()
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    row = conn.execute('SELECT * FROM payments WHERE reference = ?', (reference,)).fetchone()
    conn.close()
    return dict(row) if row else None


def complete_payment(reference, transaction_id):
    conn = sqlite3.connect(DB_FILE)
    conn.execute("UPDATE payments SET status = 'successful', provider_transaction_id = ? WHERE reference = ?",
                 (str(transaction_id), reference))
    conn.commit()
    conn.close()
