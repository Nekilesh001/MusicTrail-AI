"""Optional Telegram Bot API remote control restricted to explicitly authorized user IDs."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

import httpx

from app.agent_runner import resume_agent_run, run_agent_command
from app.database import (
    get_connection,
    get_library_by_root,
    list_pending_approval_runs,
    query_tracks,
)
from app.llm.provider_factory import create_provider


def parse_allowed_user_ids(raw: str | None = None) -> set[int]:
    """Parse comma-separated numeric Telegram user IDs from env or argument."""
    val = raw if raw is not None else os.environ.get("TELEGRAM_ALLOWED_USER_IDS", "")
    ids: set[int] = set()
    for part in val.split(","):
        cleaned = part.strip()
        if cleaned.isdigit():
            ids.add(int(cleaned))
    return ids


class TelegramRemoteService:
    """Optional Bot API adapter; desktop app operates normally without Telegram credentials."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._stop_event = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._offset = 0

    def get_status(self) -> dict[str, Any]:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        allowed = sorted(parse_allowed_user_ids())
        return {
            "configured": bool(token and allowed),
            "token_configured": bool(token),
            "allowed_user_count": len(allowed),
            "polling": self._poll_thread is not None and self._poll_thread.is_alive(),
        }

    def poll_once(self, *, root_path: str | None = None) -> int:
        """Fetch incoming Telegram updates via Bot API getUpdates and process authorized ones."""
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            return 0
        processed = 0
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(
                f"https://api.telegram.org/bot{token}/getUpdates",
                params={"offset": self._offset, "timeout": 5},
            )
            if resp.status_code != 200:
                return 0
            data = resp.json()
        for upd in data.get("result", []):
            if not isinstance(upd, dict):
                continue
            upd_id = int(upd.get("update_id", 0))
            if upd_id >= self._offset:
                self._offset = upd_id + 1
            res = self.handle_update(upd, root_path=root_path)
            if res.get("chat_id") and res.get("reply"):
                self.send_notification(chat_id=int(res["chat_id"]), text=str(res["reply"]))
            processed += 1
        return processed

    def start_polling(self, *, root_path: str | None = None) -> dict[str, Any]:
        if not self.get_status()["configured"]:
            raise ValueError("Telegram bot token or allowed user IDs are not configured.")
        if self._poll_thread and self._poll_thread.is_alive():
            return self.get_status()
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.poll_once(root_path=root_path)
                except Exception:
                    pass
                self._stop_event.wait(2.0)

        self._poll_thread = threading.Thread(target=_loop, daemon=True)
        self._poll_thread.start()
        return self.get_status()

    def stop_polling(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._poll_thread:
            self._poll_thread.join(timeout=2.0)
        return self.get_status()

    def handle_update(
        self,
        update: dict[str, Any],
        *,
        root_path: str | None = None,
        thread_id: str = "telegram",
    ) -> dict[str, Any]:
        """Process a single Telegram Bot API update with strict user authorization."""
        msg = update.get("message") or {}
        sender = msg.get("from") or {}
        user_id = sender.get("id")
        chat_id = (msg.get("chat") or {}).get("id")
        allowed = parse_allowed_user_ids()

        if not isinstance(user_id, int) or user_id not in allowed:
            return {
                "authorized": False,
                "chat_id": chat_id,
                "reply": "Unauthorized Telegram user ID. Command rejected.",
            }

        text = str(msg.get("text") or "").strip()
        if not text:
            return {"authorized": True, "chat_id": chat_id, "reply": "Send a text command."}

        if text.startswith("/status"):
            with get_connection(self._db_path) as conn:
                pending = list_pending_approval_runs(conn)
            return {
                "authorized": True,
                "chat_id": chat_id,
                "reply": f"MusicTrail AI is online. Pending approvals: {len(pending)}.",
            }

        if text.startswith("/pending"):
            with get_connection(self._db_path) as conn:
                pending = list_pending_approval_runs(conn)
            if not pending:
                return {"authorized": True, "chat_id": chat_id, "reply": "No pending approvals."}
            lines = [f"- {p['run_id']}: {p['current_goal']}" for p in pending[:5]]
            return {"authorized": True, "chat_id": chat_id, "reply": "Pending approvals:\n" + "\n".join(lines)}

        if text.startswith("/approve ") or text.startswith("/reject "):
            parts = text.split(maxsplit=1)
            cmd = parts[0].lstrip("/")
            run_id = parts[1].strip() if len(parts) > 1 else ""
            with get_connection(self._db_path) as conn:
                pending = [p for p in list_pending_approval_runs(conn) if p["run_id"] == run_id]
            if not pending:
                return {"authorized": True, "chat_id": chat_id, "reply": f"Pending run '{run_id}' not found."}
            res = resume_agent_run(
                db_path=self._db_path,
                provider=None,
                thread_id=pending[0]["thread_id"],
                run_id=run_id,
                decision=cmd,
            )
            return {"authorized": True, "chat_id": chat_id, "reply": res["assistant_message"]}

        if text.startswith("/search "):
            query = text[len("/search "):].strip()
            if not root_path:
                return {"authorized": True, "chat_id": chat_id, "reply": "No library selected on desktop."}
            with get_connection(self._db_path) as conn:
                lib = get_library_by_root(conn, str(Path(root_path).resolve()))
                if not lib:
                    return {"authorized": True, "chat_id": chat_id, "reply": "Library not scanned."}
                tracks = query_tracks(conn, int(lib["id"]), search=query)[:5]
            if not tracks:
                return {"authorized": True, "chat_id": chat_id, "reply": f"No local tracks matched '{query}'."}
            lines = [f"- {t['title']} ({t['artist']})" for t in tracks]
            return {"authorized": True, "chat_id": chat_id, "reply": "\n".join(lines)}

        # Natural language command routed through the shared agent
        provider = create_provider()
        res = run_agent_command(
            db_path=self._db_path,
            provider=provider,
            command=text,
            thread_id=thread_id,
            root_path=root_path,
        )
        return {"authorized": True, "chat_id": chat_id, "reply": res["assistant_message"]}

    def send_notification(self, *, chat_id: int, text: str) -> bool:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            return False
        try:
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": text[:3800]},
                )
            return resp.status_code == 200
        except Exception:
            return False
