"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.models.chunk import Chunk
from app.models.enums import JobStatus, SourceType
from app.models.evidence import Citation, Evidence
from app.models.job_event import JobEvent
from app.models.report import Report, ReportSource
from app.models.research_job import ResearchJob
from app.models.source import Source
from app.models.upload import Upload
from app.models.user import User

__all__ = [
    "Chunk",
    "Citation",
    "Evidence",
    "JobEvent",
    "JobStatus",
    "Report",
    "ReportSource",
    "ResearchJob",
    "Source",
    "SourceType",
    "Upload",
    "User",
]
