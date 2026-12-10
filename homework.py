"""Read-only QQ native homework client."""
import json
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from qq_http import HOME, Session, hash33
from mcp.server.mcpserver.exceptions import ToolError


class HomeworkError(ToolError):
    pass


class HomeworkClient:
    def __init__(self, directory, group):
        if not group.isascii() or not group.isdecimal():
            raise ValueError("QQ_GROUP_ID must be a numeric group ID")
        self.directory, self.group = directory, group
        self.lock = threading.RLock()

    def request(self, endpoint, fields):
        with self.lock:
            session = Session(self.directory)
            if not session.path.exists():
                raise HomeworkError("LOGIN_REQUIRED: run the admin login command")
            form = {"group_id": self.group, "client_type": "2",
                    "bkn": str(hash33(session.cookie("skey"), 5381)), **fields}
            try:
                result = json.loads(session.request(HOME + "cgi-bin/homework/hw/" + endpoint + ".fcg", form=form))
                session.save()
            except (OSError, ValueError):
                raise HomeworkError("UPSTREAM_UNAVAILABLE: QQ request failed; retry later") from None
            code = result.get("retcode")
            if code != 0:
                label = "LOGIN_REQUIRED" if code in {100000, 100021} else "QQ_ERROR"
                raise HomeworkError(f"{label}: QQ returned {code}")
            return result.get("data") or {}

    @staticmethod
    def normalize(data):
        blocks = (data.get("content") or {}).get("c") or []
        stamp = data.get("ts_create")
        return {"id": str(data["hw_id"]), "title": data.get("hw_title", ""),
                "subject": data.get("course_name", ""),
                "published_at": datetime.fromtimestamp(int(stamp), ZoneInfo("Asia/Shanghai")).isoformat() if stamp else None,
                "text": "\n".join(b.get("text", "") for b in blocks if b.get("type") == "str"),
                "attachments": [{k: b[k] for k in ("type", "name", "url", "title", "width", "height", "size") if b.get(k) is not None}
                                for b in blocks if b.get("type") != "str"],
                "submission_required": bool(data.get("need_feedback")),
                "qq_status": data.get("user_status", data.get("status"))}

    def list(self, page=1, page_size=10):
        if not 1 <= page <= 1000 or not 1 <= page_size <= 20:
            raise ValueError("page must be 1..1000; page_size must be 1..20")
        data = self.request("get_hw_list", {"cmd": "20", "num": str(page), "page_size": str(page_size), "need_hw_detail": "1"})
        return {"items": [self.normalize(x) for x in (data.get("homework") or [])],
                "page": page, "has_more": not bool(data.get("end_flag")),
                "next_page": page + 1 if not data.get("end_flag") else None}

    def detail(self, homework_id):
        if not homework_id.isascii() or not homework_id.isdecimal():
            raise ValueError("homework_id must be numeric")
        return self.normalize(self.request("get_hw_detail", {"hw_id": homework_id, "need_fb_detail": "0"}))

    def by_date(self, date):
        if datetime.strptime(date, "%Y-%m-%d").strftime("%Y-%m-%d") != date:
            raise ValueError("date must be YYYY-MM-DD")
        items, seen = [], set()
        for page in range(1, 21):
            result = self.list(page, 20)
            for item in result["items"]:
                if item["id"] not in seen and (item["published_at"] or "").startswith(date):
                    items.append(self.detail(item["id"]))
                seen.add(item["id"])
            if not result["has_more"]:
                return {"date": date, "date_basis": "publication date, Asia/Shanghai", "items": items,
                        "complete": True, "note": "No matching publication is not proof that no homework was assigned."}
        # shortcut: scans at most 400 records, use list_homework pagination for older records.
        return {"date": date, "date_basis": "publication date, Asia/Shanghai", "items": items,
                "complete": False, "note": "Scan limit reached; use list_homework pagination."}
