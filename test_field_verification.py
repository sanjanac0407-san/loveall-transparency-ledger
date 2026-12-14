import unittest
from fastapi.testclient import TestClient
import field_verification as fv


class TestFieldVerification(unittest.TestCase):
    def setUp(self):
        fv.FIELD_EVENTS_DB.clear()
        self.client = TestClient(fv.app)

    def test_capture_approval_rejection_and_verified_totals(self):
        # TC-01: Agent submits QR:JOB-401 -> enters as PENDING, excluded from totals
        res1 = self.client.post(
            "/api/field/events",
            json={
                "qr_or_job_id": "QR:JOB-401",
                "event_time": "2026-12-14T10:00:00Z",
                "location": "North Zone Govt School",
                "meal_count": 250,
                "photo_evidence": "photos/job401_batch1.jpg",
            },
        )
        self.assertEqual(res1.status_code, 201)
        evt1 = res1.json()
        self.assertEqual(evt1["job_id"], "JOB-401")
        self.assertEqual(evt1["status"], "PENDING")
        self.assertEqual(self.client.get("/api/impact/verified").json()["verified_meals"], 0)

        # TC-02: Non-supervisor cannot approve -> HTTP 403, totals stay 0
        forbidden = self.client.post(
            f"/api/field/events/{evt1['event_id']}/review",
            headers={"X-User-Role": "FIELD_AGENT"},
            json={"decision": "APPROVED"},
        )
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(self.client.get("/api/impact/verified").json()["verified_meals"], 0)

        # TC-03: Supervisor approves -> APPROVED, verified meals = 250
        approve = self.client.post(
            f"/api/field/events/{evt1['event_id']}/review",
            headers={"X-User-Role": "SUPERVISOR"},
            json={"decision": "APPROVED", "reviewer_note": "Photo verified"},
        )
        self.assertEqual(approve.status_code, 200)
        self.assertEqual(approve.json()["status"], "APPROVED")
        self.assertEqual(self.client.get("/api/impact/verified").json()["verified_meals"], 250)

        # TC-04: Rejected event (JOB-402) stays excluded from totals
        evt2 = self.client.post(
            "/api/field/events",
            json={
                "qr_or_job_id": "JOB-402",
                "event_time": "2026-12-14T12:30:00Z",
                "location": "Community Shelter Hall",
                "meal_count": 180,
                "photo_evidence": "photos/job402_batch1.jpg",
            },
        ).json()
        reject = self.client.post(
            f"/api/field/events/{evt2['event_id']}/review",
            headers={"X-User-Role": "SUPERVISOR"},
            json={"decision": "REJECTED", "reviewer_note": "Blurry photo"},
        )
        self.assertEqual(reject.status_code, 200)
        self.assertEqual(self.client.get("/api/impact/verified").json()["verified_meals"], 250)

        # TC-05: Unreviewed event (JOB-403) stays PENDING and excluded from totals
        evt3 = self.client.post(
            "/api/field/events",
            json={
                "qr_or_job_id": "JOB-403",
                "event_time": "2026-12-14T14:00:00Z",
                "location": "Mobile Kitchen Route B",
                "meal_count": 120,
                "photo_evidence": "photos/job403_batch1.jpg",
            },
        ).json()
        self.assertEqual(evt3["status"], "PENDING")

        final_totals = self.client.get("/api/impact/verified").json()
        self.assertEqual(final_totals["verified_meals"], 250)
        self.assertEqual([e["event_id"] for e in final_totals["verified_events"]], [evt1["event_id"]])


if __name__ == "__main__":
    unittest.main()
