"""Rule-based warning + attendance manager (NOT machine learning).

The ML model says whether an activity looks like a violation. These rules decide what
happens next, following company policy:
  1st confirmed violation  -> Warning 1
  2nd confirmed violation  -> Warning 2
  further violations       -> ABSENT (policy "auto") or manager review (policy "manager_review")
Safeguards: weak GPS / low confidence never counts, authorised breaks are exempt,
one continuous incident can only give ONE warning, employees can explain, managers can
approve exceptions (which cancels the warning / reverses the absence).
All history is stored with timestamps and incident IDs in a JSON file.
"""
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


@dataclass
class Policy:
    absent_policy: str = "auto"          # "auto" or "manager_review"
    warnings_before_absent: int = 2
    max_gps_accuracy_m: float = 50.0     # worse than this = unreliable reading
    min_confidence: float = 0.6          # lower model confidence = needs human check
    min_outside_minutes: float = 5.0     # shorter exits are ignored


class WarningManager:
    def __init__(self, policy=None, store_path="data/warning_store.json"):
        self.policy = policy or Policy()
        self.path = Path(store_path) if store_path else None
        self.s = {"warnings": [], "attendance": [], "incidents": {}, "breaks": {}, "open": {}, "counter": 0}
        if self.path and self.path.exists():
            self.s = json.loads(self.path.read_text())

    # ---------- helpers ----------
    def _save(self):
        if self.path:
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(json.dumps(self.s, indent=2))

    def _new_id(self, prefix):
        self.s["counter"] += 1
        return f"{prefix}-{self.s['counter']:05d}"

    def _active_warnings(self, emp):
        return [w for w in self.s["warnings"]
                if w["employee_id"] == emp and w["status"] == "active" and w["level"] in (1, 2)]

    # ---------- main entry ----------
    def process_event(self, employee_id, prediction, confidence, gps_accuracy,
                      outside_minutes=0.0, now=None):
        now = now or datetime.now()
        p = self.policy
        open_id = self.s["open"].get(employee_id)

        if prediction == "NORMAL":                       # back inside -> incident ends
            if open_id:
                self.s["incidents"][open_id]["ended"] = now.isoformat(timespec="seconds")
                del self.s["open"][employee_id]
                self._save()
            return {"action": "none", "message": "Normal activity", "incident_id": open_id}

        if not open_id:                                  # start tracking a new incident
            open_id = self._new_id("INC")
            self.s["open"][employee_id] = open_id
            self.s["incidents"][open_id] = {"incident_id": open_id, "employee_id": employee_id,
                                            "started": now.isoformat(timespec="seconds"),
                                            "outcome": None, "explanation": None, "review": None}
        inc = self.s["incidents"][open_id]

        def done(action, msg, level=None):
            # a weak outcome (watching, ignored, ...) must be upgraded when a real warning/absence happens
            if inc["outcome"] in (None, "watching", "too_short", "unreliable_ignored", "authorised_break"):
                inc["outcome"] = action
            self._save()
            return {"action": action, "message": msg, "incident_id": open_id, "warning_level": level}

        if inc["outcome"] in ("warning", "absent", "flagged_for_review"):
            return {"action": "duplicate_ignored", "incident_id": open_id,
                    "message": "Same continuous incident - no new warning"}
        if prediction != "VIOLATION":
            return done("watching", "Minor activity - monitoring only")
        if gps_accuracy > p.max_gps_accuracy_m or confidence < p.min_confidence:
            return done("unreliable_ignored", "GPS weak or model unsure - not counted; verify manually")
        if outside_minutes < p.min_outside_minutes:
            return done("too_short", "Outside for too short a time - not counted")
        br = self.s["breaks"].get(employee_id)
        if br and datetime.fromisoformat(br["until"]) >= now:
            return done("authorised_break", f"Authorised break approved by {br['approved_by']}")

        # confirmed violation -> apply policy
        n = len(self._active_warnings(employee_id))
        ts = now.isoformat(timespec="seconds")
        if n < p.warnings_before_absent:
            level = n + 1
            self.s["warnings"].append({"warning_id": self._new_id("WRN"), "employee_id": employee_id,
                                       "incident_id": open_id, "level": level, "timestamp": ts,
                                       "status": "active"})
            return done("warning", f"Warning {level} issued", level)
        if p.absent_policy == "auto":
            today = now.date().isoformat()
            for a in self.s["attendance"]:
                if a["employee_id"] == employee_id and a["date"] == today and not a.get("superseded"):
                    a["superseded"] = True
            self.s["attendance"].append({"employee_id": employee_id, "date": today,
                                         "status": "ABSENT", "incident_id": open_id, "source": "auto-policy",
                                         "timestamp": ts})
            return done("absent", "Marked ABSENT per policy (manager can reverse)")
        self.s["warnings"].append({"warning_id": self._new_id("WRN"), "employee_id": employee_id,
                                   "incident_id": open_id, "level": "REVIEW", "timestamp": ts, "status": "active"})
        return done("flagged_for_review", "Flagged for manager review")

    # ---------- exceptions, explanations, reviews ----------
    def grant_break(self, employee_id, minutes, approved_by, now=None):
        now = now or datetime.now()
        self.s["breaks"][employee_id] = {"until": (now + timedelta(minutes=minutes)).isoformat(),
                                         "approved_by": approved_by}
        self._save()

    def submit_explanation(self, incident_id, text):
        self.s["incidents"][incident_id]["explanation"] = text
        self._save()

    def manager_review(self, incident_id, manager_id, decision, note="", now=None):
        """decision: 'approve_exception' (cancels warning/absence) or 'uphold'."""
        if decision not in ("approve_exception", "uphold"):
            raise ValueError("decision must be 'approve_exception' or 'uphold'")
        inc = self.s["incidents"].get(incident_id)
        if inc is None:
            raise KeyError("Unknown incident")
        inc["review"] = {"manager_id": manager_id, "decision": decision, "note": note,
                         "timestamp": (now or datetime.now()).isoformat(timespec="seconds")}
        if decision == "approve_exception":
            for w in self.s["warnings"]:
                if w["incident_id"] == incident_id:
                    w["status"] = "reversed"
            for a in self.s["attendance"]:
                if a["incident_id"] == incident_id and a["status"] == "ABSENT":
                    a["status"] = "REVERSED_BY_MANAGER"
        self._save()

    # ---------- reading ----------
    def get_warnings(self, employee_id):
        return [w for w in self.s["warnings"] if w["employee_id"] == employee_id]

    def get_attendance(self, employee_id):
        return [a for a in self.s["attendance"] if a["employee_id"] == employee_id]

    def pending_reviews(self):
        """Incidents flagged or auto-marked absent that no manager has reviewed yet."""
        return [i for i in self.s["incidents"].values()
                if i["outcome"] in ("absent", "flagged_for_review") and not i["review"]]

    def set_attendance_manual(self, employee_id, date, status, manager_id, note="", now=None):
        """Admin override. Older records for that date are kept but marked superseded (audit trail)."""
        if status not in ("PRESENT", "ABSENT"):
            raise ValueError("status must be PRESENT or ABSENT")
        for a in self.s["attendance"]:
            if a["employee_id"] == employee_id and a["date"] == date:
                a["superseded"] = True
        self.s["attendance"].append({"employee_id": employee_id, "date": date, "status": status,
                                     "incident_id": None, "source": f"manual:{manager_id}", "note": note,
                                     "timestamp": (now or datetime.now()).isoformat(timespec="seconds")})
        self._save()

    def mark_present(self, employee_id, now=None):
        now = now or datetime.now()
        d = now.date().isoformat()
        if any(a["employee_id"] == employee_id and a["date"] == d for a in self.s["attendance"]):
            return
        self.s["attendance"].append({"employee_id": employee_id, "date": d, "status": "PRESENT",
                                     "incident_id": None, "source": "first-location-of-day",
                                     "timestamp": now.isoformat(timespec="seconds")})
        self._save()
