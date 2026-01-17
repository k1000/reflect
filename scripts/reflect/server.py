import socket
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from .config import DEFAULT_PORT
from .database import (
    get_connection, get_improvements, get_improvement,
    update_improvement_status
)
from .improver import apply_improvement, export_improvement

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Reflect - Improvements</title>
    <style>
        :root {
            --bg: #1a1a2e;
            --surface: #16213e;
            --primary: #0f3460;
            --accent: #e94560;
            --text: #eaeaea;
            --text-dim: #888;
            --success: #4ecca3;
            --warning: #ffc107;
            --info: #0dcaf0;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: var(--bg);
            color: var(--text);
            line-height: 1.6;
            padding: 20px;
        }
        .container { max-width: 1000px; margin: 0 auto; }
        h1 { margin-bottom: 20px; color: var(--accent); }
        .tabs {
            display: flex;
            gap: 10px;
            margin-bottom: 20px;
            border-bottom: 1px solid var(--primary);
            padding-bottom: 10px;
        }
        .tab {
            padding: 8px 16px;
            background: var(--surface);
            border: none;
            color: var(--text);
            cursor: pointer;
            border-radius: 4px;
            transition: background 0.2s;
        }
        .tab:hover, .tab.active { background: var(--primary); }
        .card {
            background: var(--surface);
            border-radius: 8px;
            padding: 16px;
            margin-bottom: 12px;
            border-left: 4px solid var(--accent);
        }
        .card.process { border-left-color: var(--accent); }
        .card.automation { border-left-color: var(--success); }
        .card.knowledge { border-left-color: var(--warning); }
        .card-header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            margin-bottom: 8px;
        }
        .card-title { font-size: 1.1em; font-weight: 600; }
        .badge {
            font-size: 0.75em;
            padding: 2px 8px;
            border-radius: 12px;
            background: var(--primary);
        }
        .badge.high { background: var(--accent); }
        .badge.medium { background: var(--warning); color: #000; }
        .badge.low { background: var(--text-dim); }
        .card-meta { color: var(--text-dim); font-size: 0.85em; margin-bottom: 8px; }
        .card-content {
            background: var(--bg);
            padding: 12px;
            border-radius: 4px;
            font-family: monospace;
            font-size: 0.85em;
            white-space: pre-wrap;
            max-height: 200px;
            overflow-y: auto;
            margin: 12px 0;
        }
        .card-actions {
            display: flex;
            gap: 8px;
            margin-top: 12px;
        }
        .btn {
            padding: 8px 16px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 0.9em;
            transition: opacity 0.2s;
        }
        .btn:hover { opacity: 0.8; }
        .btn-apply { background: var(--success); color: #000; }
        .btn-reject { background: var(--accent); color: #fff; }
        .btn-postpone { background: var(--text-dim); color: #fff; }
        .btn-export { background: var(--info); color: #000; }
        .empty {
            text-align: center;
            padding: 40px;
            color: var(--text-dim);
        }
        .toast {
            position: fixed;
            bottom: 20px;
            right: 20px;
            padding: 12px 24px;
            border-radius: 4px;
            background: var(--success);
            color: #000;
            display: none;
        }
        .toast.error { background: var(--accent); color: #fff; }
    </style>
</head>
<body>
    <div class="container">
        <h1>Reflect</h1>
        <div class="tabs">
            <button class="tab active" data-status="pending">Pending</button>
            <button class="tab" data-status="applied">Applied</button>
            <button class="tab" data-status="rejected">Rejected</button>
            <button class="tab" data-status="postponed">Postponed</button>
            <button class="tab" data-status="">All</button>
        </div>
        <div id="improvements"></div>
    </div>
    <div id="toast" class="toast"></div>

    <script>
        let currentStatus = 'pending';

        async function loadImprovements(status) {
            currentStatus = status;
            document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
            document.querySelector(`.tab[data-status="${status}"]`).classList.add('active');

            const url = status ? `/api/list?status=${status}` : '/api/list';
            const res = await fetch(url);
            const data = await res.json();

            const container = document.getElementById('improvements');
            if (data.length === 0) {
                container.innerHTML = '<div class="empty">No improvements found</div>';
                return;
            }

            container.innerHTML = data.map(imp => `
                <div class="card ${imp.type}">
                    <div class="card-header">
                        <span class="card-title">${escapeHtml(imp.title)}</span>
                        <span class="badge ${imp.confidence}">${imp.confidence}</span>
                    </div>
                    <div class="card-meta">
                        <span>${imp.type}</span> ·
                        <span>${imp.target_type || 'unknown'}</span> ·
                        <span>${imp.status}</span>
                    </div>
                    ${imp.description ? `<p>${escapeHtml(imp.description)}</p>` : ''}
                    <div class="card-content">${escapeHtml(imp.content)}</div>
                    ${imp.target_path ? `<div class="card-meta">Target: ${escapeHtml(imp.target_path)}</div>` : ''}
                    ${imp.status === 'pending' ? `
                        <div class="card-actions">
                            <button class="btn btn-apply" onclick="action(${imp.id}, 'apply')">Apply</button>
                            <button class="btn btn-export" onclick="action(${imp.id}, 'export')">Export</button>
                            <button class="btn btn-postpone" onclick="action(${imp.id}, 'postpone')">Postpone</button>
                            <button class="btn btn-reject" onclick="action(${imp.id}, 'reject')">Reject</button>
                        </div>
                    ` : ''}
                </div>
            `).join('');
        }

        async function action(id, act) {
            const res = await fetch(`/api/${act}/${id}`, { method: 'POST' });
            const data = await res.json();

            const toast = document.getElementById('toast');
            toast.textContent = data.message;
            toast.className = 'toast' + (data.success ? '' : ' error');
            toast.style.display = 'block';
            setTimeout(() => toast.style.display = 'none', 3000);

            loadImprovements(currentStatus);
        }

        function escapeHtml(text) {
            if (!text) return '';
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }

        document.querySelectorAll('.tab').forEach(tab => {
            tab.addEventListener('click', () => loadImprovements(tab.dataset.status));
        });

        loadImprovements('pending');
    </script>
</body>
</html>
"""


class ReflectionHandler(BaseHTTPRequestHandler):
    """HTTP request handler for web UI."""

    def log_message(self, format, *args):
        """Suppress default logging."""
        pass

    def send_json(self, data, status=200):
        """Send JSON response."""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def send_html(self, html, status=200):
        """Send HTML response."""
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())

    def do_GET(self):
        """Handle GET requests."""
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/":
            self.send_html(HTML_TEMPLATE)
        elif path == "/api/list":
            status = query.get("status", [None])[0]
            conn = get_connection()
            improvements = get_improvements(conn, status)
            conn.close()
            self.send_json(improvements)
        elif path.startswith("/api/show/"):
            try:
                imp_id = int(path.split("/")[-1])
                conn = get_connection()
                imp = get_improvement(conn, imp_id)
                conn.close()
                if imp:
                    self.send_json(imp)
                else:
                    self.send_json({"error": "Not found"}, 404)
            except ValueError:
                self.send_json({"error": "Invalid ID"}, 400)
        else:
            self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        """Handle POST requests."""
        parsed = urlparse(self.path)
        path = parsed.path

        # Parse ID from path
        parts = path.split("/")
        if len(parts) < 4:
            self.send_json({"error": "Invalid path"}, 400)
            return

        action = parts[2]
        try:
            imp_id = int(parts[3])
        except (ValueError, IndexError):
            self.send_json({"error": "Invalid ID"}, 400)
            return

        conn = get_connection()

        if action == "apply":
            success, message = apply_improvement(conn, imp_id)
            self.send_json({"success": success, "message": message})
        elif action == "reject":
            # Read body for reason
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode() if content_length else ""
            reason = None
            if body:
                try:
                    data = json.loads(body)
                    reason = data.get("reason")
                except json.JSONDecodeError:
                    reason = body

            success = update_improvement_status(conn, imp_id, "rejected", reason)
            self.send_json({"success": success, "message": "Rejected" if success else "Failed"})
        elif action == "postpone":
            success = update_improvement_status(conn, imp_id, "postponed")
            self.send_json({"success": success, "message": "Postponed" if success else "Failed"})
        elif action == "export":
            success, message, filepath = export_improvement(conn, imp_id)
            self.send_json({"success": success, "message": message + (f" ({filepath})" if filepath else "")})
        else:
            self.send_json({"error": "Unknown action"}, 400)

        conn.close()


def is_port_in_use(port: int) -> bool:
    """Check if port is already in use."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0
