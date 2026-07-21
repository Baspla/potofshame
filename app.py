import json
import random
import sqlite3
import string
from contextlib import contextmanager
from datetime import datetime, timedelta
import os

from flask import Flask, render_template, request, Response

app = Flask(__name__)

DB_PATH = 'requests.db'

with sqlite3.connect(DB_PATH) as conn:
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS requests (path TEXT, timestamp TEXT, user_agent TEXT, method TEXT)")
    conn.commit()

# Set Timezone to Berlin safely (with cross-platform support)
os.environ['TZ'] = 'Europe/Berlin'
try:
    import time
    time.tzset()
except AttributeError:
    pass


@contextmanager
def sqlite_connection():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        yield c
    finally:
        conn.commit()
        conn.close()


@app.route('/')
def index():
    try:
        with sqlite_connection() as c:
            # Fetch request statistics from the database
            c.execute("SELECT path, COUNT(*) as count FROM requests GROUP BY path ORDER BY count DESC LIMIT 60")
            request_stats = c.fetchall()

            c.execute("SELECT COUNT(*) FROM requests")
            total_requests = c.fetchone()[0] or 0

            # Use COALESCE in case of existing NULL records to prevent .split() crashes in frontend
            c.execute("SELECT COALESCE(user_agent, 'Unknown'), COUNT(*) as count FROM requests GROUP BY user_agent ORDER BY count DESC LIMIT 60")
            user_agent_stats = c.fetchall()

            c.execute("SELECT method, COUNT(*) as count FROM requests GROUP BY method ORDER BY count DESC LIMIT 60")
            method_stats = c.fetchall()

            # Last 30 requests
            c.execute("SELECT method, path, timestamp, COALESCE(user_agent, 'Unknown') FROM requests ORDER BY timestamp DESC LIMIT 30")
            last_requests = c.fetchall()

            # Establish the 'first_date' for both time-based calculations
            now = datetime.now()
            first_date = now  # Fallback if DB is empty or date is malformed
            
            c.execute("SELECT MIN(timestamp) FROM requests")
            min_ts = c.fetchone()[0]
            if min_ts:
                try:
                    first_date = datetime.strptime(min_ts, '%Y-%m-%d %H:%M:%S')
                except ValueError:
                    pass

            # TODO 2: Requests per day calculation
            if total_requests > 0:
                days = (now - first_date).days
                # max(1, days) prevents DivisionByZero if requests are all on the first day
                requests_per_day = round(total_requests / max(1, days))
            else:
                requests_per_day = 0

            # TODO 1: Gaps in the graph & time up to now
            c.execute(
                "SELECT strftime('%Y-%W', timestamp) as week_order, COUNT(*) count FROM requests GROUP BY week_order"
            )
            # Create a dictionary for O(1) lookups
            week_data_db = {row[0]: row[1] for row in c.fetchall()}

            requests_by_week_labels = []
            requests_by_week_counts = []
            
            # Determine maximum iterations safely (+2 to ensure we don't off-by-one the calendar boundaries)
            max_weeks_to_check = max(1, (now - first_date).days // 7 + 2)
            
            # Step backward from today until we hit the week of the first record
            for i in range(max_weeks_to_check):
                d = now - timedelta(weeks=i)
                week_order = d.strftime('%Y-%W')
                week_label = d.strftime('KW %W %Y')
                
                requests_by_week_labels.append(week_label)
                # Pull from dictionary, insert 0 if gap in DB
                requests_by_week_counts.append(week_data_db.get(week_order, 0))
                
                # Break the loop once we've appended the week corresponding to the first record
                if week_order == first_date.strftime('%Y-%W'):
                    break

            return render_template(
                'index.jinja2', 
                last_requests=last_requests, 
                request_stats=request_stats,
                total_requests=total_requests, 
                user_agent_stats=user_agent_stats,
                method_stats=method_stats,
                requests_by_week_labels=requests_by_week_labels,
                requests_by_week_counts=requests_by_week_counts,
                requests_per_day=requests_per_day
            )
    except Exception as e:
        return f"Internal Server Error: {str(e)}", 500


# Route for GET /favicon.ico 
@app.route('/favicon.ico', methods=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD'])
def favicon():
    return '', 204


# Route to ALL other paths with any HTTP method
@app.route('/<path:path>', defaults={'method': 'ALL'},
           methods=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD', 'TRACE'])
def log_request(path, method):
    try:
        # RESILIENCE: Default to 'Unknown' and explicitly cast strings, preventing crashes on None
        user_agent = request.headers.get('User-Agent') or 'Unknown'
        
        # RESILIENCE: Truncate payloads to prevent DB bloat/memory attacks from massive paths or headers
        user_agent = str(user_agent)[:255]
        method = str(request.method)[:10]
        path_safe = str(path)[:1024]
        
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        with sqlite_connection() as c:
            c.execute("INSERT INTO requests (path, timestamp, user_agent, method) VALUES (?, ?, ?, ?)",
                      (path_safe, timestamp, user_agent, method))

        # Generate fake response safely
        file_extension = path_safe.split('.')[-1].lower() if '.' in path_safe else ''

        content_generators = {
            'env': FileGenerator.generate_env,
            'yml': FileGenerator.generate_yaml,
            'yaml': FileGenerator.generate_yaml,
            'json': FileGenerator.generate_json,
            'js': FileGenerator.generate_js,
            'sql': FileGenerator.generate_sql,
            'log': FileGenerator.generate_log,
            'php': FileGenerator.generate_php,
            'config': FileGenerator.generate_config,
            'gpg': FileGenerator.generate_gpg,
            'key': FileGenerator.generate_key,
        }

        if path_safe == 'etc/passwd':
            content = FileGenerator.generate_etc_passwd()
        elif path_safe == 'etc/shadow':
            content = FileGenerator.generate_etc_shadow()
        elif file_extension in content_generators:
            content = content_generators[file_extension]()
        else:
            content = FileGenerator.generate_random()

        return Response(content, mimetype='text/plain')
    
    except Exception:
        # RESILIENCE: Prevent worker crashing if something completely unforeseen happens (e.g. malformed unicode string)
        return Response("Error processing request", status=500, mimetype='text/plain')


class FileGenerator:
    @staticmethod
    def generate_random_string(length):
        return ''.join(random.choices(string.ascii_letters + string.digits, k=length))

    @staticmethod
    def generate_env():
        env_vars = [
            "API_KEY", "SECRET_KEY", "DATABASE_URL", "DEBUG", "ALLOWED_HOSTS",
            "EMAIL_HOST", "EMAIL_PORT", "EMAIL_USE_TLS", "AWS_ACCESS_KEY_ID"
        ]
        return "\n".join([f"{var}={FileGenerator.generate_random_string(20)}" for var in env_vars])

    @staticmethod
    def generate_yaml():
        return f"""
database:
  host: {FileGenerator.generate_random_string(8)}.database.com
  port: {random.randint(1000, 9999)}
  name: {FileGenerator.generate_random_string(10)}
  user: {FileGenerator.generate_random_string(8)}
  password: {FileGenerator.generate_random_string(16)}

api:
  key: {FileGenerator.generate_random_string(32)}
  url: https://api.{FileGenerator.generate_random_string(8)}.com

logging:
  level: {random.choice(["INFO", "DEBUG", "WARNING"])}
  file: /var/log/{FileGenerator.generate_random_string(8)}.log
        """

    @staticmethod
    def generate_json():
        return json.dumps({
            "app_name": FileGenerator.generate_random_string(10),
            "version": f"{random.randint(1, 5)}.{random.randint(0, 9)}.{random.randint(0, 9)}",
            "environment": random.choice(["production", "staging", "development"]),
            "debug": random.choice([True, False]),
            "database": {
                "host": f"{FileGenerator.generate_random_string(8)}.database.com",
                "port": random.randint(1000, 9999),
                "name": FileGenerator.generate_random_string(10),
                "user": FileGenerator.generate_random_string(8),
                "password": FileGenerator.generate_random_string(16)
            },
            "api_key": FileGenerator.generate_random_string(32),
            "allowed_ips": [
                f"{random.randint(1, 255)}.{random.randint(1, 255)}.{random.randint(1, 255)}.{random.randint(1, 255)}"
                for _ in range(3)]
        }, indent=2)

    @staticmethod
    def generate_js():
        return f"""
const config = {{
  apiKey: '{FileGenerator.generate_random_string(32)}',
  apiUrl: 'https://api.{FileGenerator.generate_random_string(8)}.com',
  debug: {str(random.choice([True, False])).lower()},
  database: {{
    host: '{FileGenerator.generate_random_string(8)}.database.com',
    port: {random.randint(1000, 9999)},
    name: '{FileGenerator.generate_random_string(10)}',
    user: '{FileGenerator.generate_random_string(8)}',
    password: '{FileGenerator.generate_random_string(16)}'
  }},
  allowedOrigins: [
    'https://{FileGenerator.generate_random_string(8)}.com',
    'https://{FileGenerator.generate_random_string(8)}.com',
    'https://{FileGenerator.generate_random_string(8)}.com'
  ]
}};

export default config;
"""

    @staticmethod
    def generate_sql():
        table_name = FileGenerator.generate_random_string(8)
        columns = [
            f"id INT PRIMARY KEY AUTO_INCREMENT",
            f"username VARCHAR(50) NOT NULL",
            f"email VARCHAR(100) NOT NULL",
            f"password_hash CHAR(60) NOT NULL",
            f"created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
            f"last_login TIMESTAMP NULL"
        ]

        create_table = f"CREATE TABLE {table_name} (\n  " + ",\n  ".join(columns) + "\n);"

        insert_statements = []
        for i in range(5):
            values = [
                FileGenerator.generate_random_string(8),
                f"{FileGenerator.generate_random_string(8)}@example.com",
                FileGenerator.generate_random_string(60),
                (datetime.now() - timedelta(days=random.randint(1, 365))).strftime('%Y-%m-%d %H:%M:%S'),
                (datetime.now() - timedelta(days=random.randint(1, 30))).strftime('%Y-%m-%d %H:%M:%S')
            ]
            insert_statements.append(
                f"INSERT INTO {table_name} (username, email, password_hash, created_at, last_login) VALUES ('{values[0]}', '{values[1]}', '{values[2]}', '{values[3]}', '{values[4]}');")

        return create_table + "\n\n" + "\n".join(insert_statements)

    @staticmethod
    def generate_log():
        log_entries = []
        for _ in range(20):
            timestamp = (datetime.now() - timedelta(minutes=random.randint(1, 1440))).strftime(
                '%Y-%m-%d %H:%M:%S')
            log_level = random.choice(['INFO', 'WARNING', 'ERROR', 'DEBUG'])
            component = random.choice(['WebServer', 'Database', 'AuthService', 'API', 'CacheLayer'])
            message = random.choice([
                "Request processed successfully",
                "Failed to connect to database",
                "User authentication failed",
                "Cache miss for key",
                "API rate limit exceeded",
                "Scheduled maintenance started",
                "Memory usage above threshold"
            ])
            log_entries.append(f"{timestamp} [{log_level}] {component}: {message}")
        return "\n".join(log_entries)

    @staticmethod
    def generate_php():
        return f"""<?php
define('DB_NAME', '{FileGenerator.generate_random_string(10)}');
define('DB_USER', '{FileGenerator.generate_random_string(8)}');
define('DB_PASSWORD', '{FileGenerator.generate_random_string(16)}');
define('DB_HOST', 'localhost');
define('DB_CHARSET', 'utf8');
define('DB_COLLATE', '');

$table_prefix = 'wp_';

define('AUTH_KEY',         '{FileGenerator.generate_random_string(64)}');
define('SECURE_AUTH_KEY',  '{FileGenerator.generate_random_string(64)}');
define('LOGGED_IN_KEY',    '{FileGenerator.generate_random_string(64)}');
define('NONCE_KEY',        '{FileGenerator.generate_random_string(64)}');
define('AUTH_SALT',        '{FileGenerator.generate_random_string(64)}');
define('SECURE_AUTH_SALT', '{FileGenerator.generate_random_string(64)}');
define('LOGGED_IN_SALT',   '{FileGenerator.generate_random_string(64)}');
define('NONCE_SALT',       '{FileGenerator.generate_random_string(64)}');

define('WP_DEBUG', false);

if ( !defined('ABSPATH') )
    define('ABSPATH', dirname(__FILE__) . '/');

require_once(ABSPATH . 'wp-settings.php');
"""

    @staticmethod
    def generate_config():
        return f"""[global]
server_name = {FileGenerator.generate_random_string(10)}
log_level = {random.choice(['DEBUG', 'INFO', 'WARNING', 'ERROR'])}
max_connections = {random.randint(100, 1000)}

[database]
host = {FileGenerator.generate_random_string(8)}.database.com
port = {random.randint(1000, 9999)}
name = {FileGenerator.generate_random_string(10)}
user = {FileGenerator.generate_random_string(8)}
password = {FileGenerator.generate_random_string(16)}

[api]
key = {FileGenerator.generate_random_string(32)}
url = https://api.{FileGenerator.generate_random_string(8)}.com

[cache]
backend = {random.choice(['redis', 'memcached'])}
location = {FileGenerator.generate_random_string(8)}.cache.com:{random.randint(1000, 9999)}
"""

    @staticmethod
    def generate_gpg():
        return f"""-----BEGIN PGP PRIVATE KEY BLOCK-----

{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
=XXXX
-----END PGP PRIVATE KEY BLOCK-----"""

    @staticmethod
    def generate_key():
        return f"""-----BEGIN PRIVATE KEY-----
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
{FileGenerator.generate_random_string(64)}
-----END PRIVATE KEY-----"""

    @staticmethod
    def generate_etc_passwd():
        users = ['root', 'daemon', 'bin', 'sys', 'sync', 'games', 'man', 'lp', 'mail', 'news', 'uucp', 'proxy',
                 'www-data', 'backup', 'list', 'irc', 'gnats', 'nobody', 'systemd-network', 'systemd-resolve',
                 'systemd-timesync', 'messagebus', 'syslog', '_apt', 'tss', 'uuidd', 'tcpdump', 'landscape',
                 'pollinate', 'sshd', 'systemd-coredump', 'user']
        return "\n".join(
            [f"{user}:x:{1000 + i}:{1000 + i}:{user}:/home/{user}:/bin/bash" for i, user in enumerate(users)])

    @staticmethod
    def generate_etc_shadow():
        users = ['root', 'daemon', 'bin', 'sys', 'sync', 'games', 'man', 'lp', 'mail', 'news', 'uucp', 'proxy',
                 'www-data', 'backup', 'list', 'irc', 'gnats', 'nobody', 'systemd-network', 'systemd-resolve',
                 'systemd-timesync', 'messagebus', 'syslog', '_apt', 'tss', 'uuidd', 'tcpdump', 'landscape',
                 'pollinate', 'sshd', 'systemd-coredump', 'user']
        return "\n".join([
            f"{user}:$6${FileGenerator.generate_random_string(16)}${FileGenerator.generate_random_string(86)}:{random.randint(18000, 19000)}:0:99999:7:::"
            for user in users])

    @staticmethod
    def generate_random():
        stringout = ""
        buzz = ["password", "secret", "key", "token", "auth", "login", "username", "database", "api", "url",
                "nuclear_launch_code", "credit_card", "mail", "mail_address", "ssn", "social_security_number", "config",
                "confidential",
                "aws", "access_key", "billing", "invoice", "payment", "paypal", "stripe", "bank", "account", "iban",
                "bic", "pin", "cvv", "otp", "one_time_password", "2fa", "two_factor_auth", "mfa", "multi_factor_auth",
                "pin", "password_hash", "password_salt", "password_pepper"]
        for (i) in range(random.randint(1, 16)):
            key = random.choice(buzz)
            buzz.remove(key)
            stringout += (key + ": " + FileGenerator.generate_random_string(random.randint(8, 64)) + "\n")
        return stringout


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=80, debug=True)