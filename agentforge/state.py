"""Project state persistence and management."""

import json
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .models import Message, ProjectState


class StateManager:
    STATE_DIR = ".agentforge"
    STATE_FILE = "state.json"
    PLAN_FILE = "plan.json"
    LOG_FILE = "conversation_log.json"
    CHECKPOINTS_DIR = "checkpoints"

    def __init__(self, project_root: str = "."):
        self.project_root = Path(project_root).resolve()
        self.state_dir = self.project_root / self.STATE_DIR
        self.checkpoints_dir = self.state_dir / self.CHECKPOINTS_DIR

    def initialize(self, state: ProjectState) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        state.project_root = str(self.project_root)
        self.save(state)

    def save(self, state: ProjectState) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        state_path = self.state_dir / self.STATE_FILE
        with open(state_path, "w", encoding="utf-8") as f:
            f.write(state.to_json())

    def load(self) -> Optional[ProjectState]:
        state_path = self.state_dir / self.STATE_FILE
        if not state_path.exists():
            return None
        with open(state_path, "r", encoding="utf-8") as f:
            data = f.read()
        return ProjectState.from_json(data)

    def save_plan(self, state: ProjectState) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        plan_path = self.state_dir / self.PLAN_FILE
        plan_data = [t.model_dump() for t in state.plan]
        with open(plan_path, "w", encoding="utf-8") as f:
            json.dump(plan_data, f, indent=2)

    def save_log(self, state: ProjectState) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.state_dir / self.LOG_FILE
        log_data = [m.model_dump() for m in state.conversation_log]
        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(log_data, f, indent=2)

    def checkpoint(self, state: ProjectState, task_id: str) -> None:
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        cp_path = self.checkpoints_dir / f"task_{task_id}_{timestamp}.json"
        with open(cp_path, "w", encoding="utf-8") as f:
            f.write(state.to_json())

    def add_message(self, state: ProjectState, message: Message) -> None:
        state.conversation_log.append(message)
        self.save_log(state)

    def get_latest_checkpoint(self) -> Optional[ProjectState]:
        if not self.checkpoints_dir.exists():
            return None
        checkpoints = sorted(self.checkpoints_dir.glob("task_*.json"))
        if not checkpoints:
            return None
        latest = checkpoints[-1]
        with open(latest, "r", encoding="utf-8") as f:
            return ProjectState.from_json(f.read())

    def list_checkpoints(self) -> List[dict]:
        if not self.checkpoints_dir.exists():
            return []
        results = []
        for cp in sorted(self.checkpoints_dir.glob("task_*.json")):
            name = cp.stem
            parts = name.split("_")
            tid = parts[1] if len(parts) > 1 else "?"
            timestamp = "_".join(parts[2:]) if len(parts) > 2 else "?"
            stat = cp.stat()
            results.append({
                "file": cp.name,
                "task_id": tid,
                "timestamp": timestamp,
                "size": stat.st_size,
            })
        return results

    def project_exists(self) -> bool:
        return (self.state_dir / self.STATE_FILE).exists()