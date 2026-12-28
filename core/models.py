"""NextTrans 统一核心数据模型（解耦引擎提取、离线批量翻译与运行时翻译管线）。"""
from dataclasses import asdict, dataclass, field
import time
from typing import Optional


@dataclass
class ExtractedText:
    """跨引擎统一提取文本模型（Ren'Py / RPG Maker / TyranoScript / Unity 共享契约）。"""
    id: str
    engine: str
    text: str

    file_path: str = ""
    scene_id: str = ""
    branch: str = ""
    line: Optional[int] = None

    speaker: Optional[str] = None
    text_type: str = "dialogue"  # dialogue | narration | choice | ui | plugin | note

    speaker_id: Optional[str] = None
    kind: str = 'unknown'
    origin: str = 'static'
    order: int = 0
    order_in_scene: int = 0

    previous_text: Optional[str] = None
    next_text: Optional[str] = None

    tokens: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ExtractedText":
        if not isinstance(data, dict):
            raise ValueError("ExtractedText data must be a dict")
        return cls(
            id=str(data.get("id") or ""),
            speaker_id=data.get('speaker_id'), kind=data.get('kind', 'unknown'),
            order=data.get('order', 0), order_in_scene=data.get('order_in_scene', 0),
            origin=data.get('origin', 'static'),
            engine=str(data.get("engine") or ""),
            text=str(data.get("text") or ""),
            file_path=str(data.get("file_path") or data.get("file") or ""),
            scene_id=str(data.get("scene_id") or ""),
            branch=str(data.get("branch") or ""),
            line=data.get("line"),
            speaker=data.get("speaker"),
            text_type=str(data.get("text_type") or data.get("type") or "dialogue"),
            previous_text=data.get("previous_text"),
            next_text=data.get("next_text"),
            tokens=list(data.get("tokens") or []),
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass
class RuntimeTranslationJob:
    """运行时翻译任务状态机模型（PENDING -> INFLIGHT -> SUCCESS / RETRY_WAIT / FAILED）。"""
    key: str
    text: str
    project_id: str
    engine: str = ""
    contexts: list = field(default_factory=list)
    state: str = "pending"  # pending | inflight | success | retry_wait | failed
    attempts: int = 0
    result: Optional[str] = None
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def mark_inflight(self):
        self.state = "inflight"
        self.attempts += 1
        self.updated_at = time.time()

    def mark_success(self, dst: str):
        self.state = "success"
        self.result = dst
        self.error = ""
        self.updated_at = time.time()

    def mark_failure(self, err: str, retryable: bool = True, max_attempts: int = 3):
        self.error = str(err or "")
        self.state = "retry_wait" if (retryable and self.attempts < max_attempts) else "failed"
        self.updated_at = time.time()
