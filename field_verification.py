from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import uuid

EVENTS_DB: dict[str, dict] = {}
AUTHORIZED_SUPERVISORS = {"SUP-001", "SUP-002"}


def submit_field_event(payload: dict) -> dict:
    """
    Accepts a QR code or job ID and records time, location, meal count, and photo.
    Server-side enforcement: ignores any client-supplied status/verified flags and
    always initializes events as pending and unverified.
    """
    if not isinstance(payload, dict):
        raise ValueError("Payload must be a JSON object.")

    qr_code = str(payload.get("qr_code") or "").strip()
    job_id = str(payload.get("job_id") or "").strip()
    if not qr_code and not job_id:
        raise ValueError("Either qr_code or job_id is required.")

    event_time = str(payload.get("event_time") or payload.get("time") or "").strip()
    location = str(payload.get("location") or "").strip()
    photo = str(payload.get("photo") or "").strip()
    meal_count = payload.get("meal_count")

    if not event_time:
        raise ValueError("event_time is required.")
    if not location:
        raise ValueError("location is required.")
    if not photo:
        raise ValueError("photo is required.")
    if isinstance(meal_count, bool) or not isinstance(meal_count, int) or meal_count <= 0:
        raise ValueError("meal_count must be a positive integer.")

    event_id = f"EVT-{uuid.uuid4().hex[:8].upper()}"
    record = {
        "event_id": event_id,
        "qr_code": qr_code or None,
        "job_id": job_id or None,
        "event_time": event_time,
        "location": location,
        "meal_count": meal_count,
        "photo": photo,
        "status": "pending",   # Enforced server-side default
        "verified": False,     # Only True after authorized supervisor approval
        "reviewed_by": None,
        "reviewed_at": None,
    }
    EVENTS_DB[event_id] = record
    return record


def review_field_event(event_id: str, supervisor_id: str, decision: str) -> dict:
    """
    Supervisor-only server-side gate to approve or reject a field event.
    Only 'approved' events set verified=True.
    """
    sup_id = str(supervisor_id or "").strip()
    if sup_id not in AUTHORIZED_SUPERVISORS:
        raise PermissionError(f"Unauthorized supervisor_id: '{sup_id}'.")

    if event_id not in EVENTS_DB:
        raise KeyError(f"Event '{event_id}' not found.")

    normalized = str(decision or "").strip().lower()
    if normalized not in ("approved", "rejected"):
        raise ValueError("decision must be 'approved' or 'rejected'.")

    record = EVENTS_DB[event_id]
    record["status"] = normalized
    record["verified"] = (normalized == "approved")
    record["reviewed_by"] = sup_id
    record["reviewed_at"] = datetime.now(timezone.utc).isoformat()
    return record


def get_verified_summary() -> dict:
    """Returns only supervisor-approved events and their verified meal total."""
    verified_events = [
        ev for ev in EVENTS_DB.values()
        if ev["status"] == "approved" and ev["verified"] is True
    ]
    return {
        "verified_event_count": len(verified_events),
        "verified_meal_count": sum(ev["meal_count"] for ev in verified_events),
        "verified_events": verified_events,
    }


class FieldVerificationHandler(BaseHTTPRequestHandler):
    def _send_json(self, status_code: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        return json.loads(raw)

    def do_GET(self) -> None:
        if self.path in ("/", "/field_capture.html"):
            html_path = Path(_file_).with_name("field_capture.html")
            if html_path.exists():
                content = html_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            self._send_json(404, {"error": "field_capture.html not found"})
            return

        if self.path == "/api/events":
            self._send_json(200, {
                "events": list(EVENTS_DB.values()),
                "summary": get_verified_summary(),
            })
            return

        if self.path == "/api/verified-summary":
            self._send_json(200, get_verified_summary())
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path == "/api/events":
            try:
                payload = self._read_json()
                created = submit_field_event(payload)
                self._send_json(201, created)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        match = re.fullmatch(r"/api/events/(EVT-[A-F0-9]+)/review", self.path)
        if match:
            event_id = match.group(1)
            try:
                payload = self._read_json()
                updated = review_field_event(
                    event_id=event_id,
                    supervisor_id=payload.get("supervisor_id", ""),
                    decision=payload.get("decision", ""),
                )
                self._send_json(200, updated)
            except PermissionError as exc:
                self._send_json(403, {"error": str(exc)})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        self._send_json(404, {"error": "Not found"})

    def log_message(self, format: str, *args) -> None:
        return


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), FieldVerificationHandler)
    print(f"Field Verification API running at http://{host}:{port}")
    server.serve_forever()


if _name_ == "_main_":
    run_server()
