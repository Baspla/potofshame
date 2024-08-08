import sqlite3
from contextlib import contextmanager
from datetime import datetime

from flask import Flask, render_template, request

app = Flask(__name__)

DB_PATH = 'db/requests.db'

with sqlite3.connect(DB_PATH) as conn:
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS requests (path TEXT, timestamp TEXT, user_agent TEXT, remote_addr TEXT, method TEXT)")
    conn.commit()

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
    with sqlite_connection() as c:
        # Fetch request statistics from the database
        c.execute("SELECT path, COUNT(*) as count FROM requests GROUP BY path ORDER BY count DESC LIMIT 30")
        request_stats = c.fetchall()

        c.execute("SELECT COUNT(*) FROM requests")
        total_requests = c.fetchone()[0]

        c.execute("SELECT user_agent, COUNT(*) as count FROM requests GROUP BY user_agent ORDER BY count DESC LIMIT 30")
        user_agent_stats = c.fetchall()

        c.execute("SELECT remote_addr, COUNT(*) as count FROM requests GROUP BY remote_addr ORDER BY count DESC LIMIT 30")
        remote_addr_stats = c.fetchall()

        c.execute("SELECT method, COUNT(*) as count FROM requests GROUP BY method ORDER BY count DESC LIMIT 30")
        method_stats = c.fetchall()

        return render_template('index.html', request_stats=request_stats, total_requests=total_requests, user_agent_stats=user_agent_stats, remote_addr_stats=remote_addr_stats, method_stats=method_stats)

# Route to ALL other paths with any HTTP method
@app.route('/<path:path>', defaults={'method': 'ALL'}, methods=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD', 'TRACE'])
def log_request(path, method):
    with sqlite_connection() as c:
        user_agent = request.headers.get('User-Agent')
        remote_addr = '.'.join(request.remote_addr.split('.')[:3]) + '.***'
        method = request.method
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        c.execute("INSERT INTO requests (path, timestamp, user_agent, remote_addr, method) VALUES (?, ?, ?, ?, ?)", (path, timestamp, user_agent, remote_addr, method))

    return '', 204

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=80, debug=True)