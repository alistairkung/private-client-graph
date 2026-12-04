"""The explicitly configured synthetic Dense collection, pinned to acquired bytes."""
from dataclasses import dataclass
from hashlib import sha256

from pydantic import BaseModel, ConfigDict, Field

from .google import DriveFile, PdfPreview, ReadFailure, WorkspaceReader, item_id
from .limits import Action

MAX_DENSE_FOLDER_PDFS = 65
FOLDER_PAGE_SIZE = 40


class DenseDocument(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    drive_id: str
    source_id: str
    title: str
    content_revision: str
    pdf_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    extracted_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')

    @property
    def file(self) -> DriveFile:
        return DriveFile(self.drive_id, self.title, item_id(self.content_revision), self.pdf_sha256)


@dataclass(frozen=True)
class DenseFolder:
    documents: tuple[DenseDocument, ...]

    def __post_init__(self) -> None:
        count = len(self.documents)
        if (not 1 <= count <= MAX_DENSE_FOLDER_PDFS
                or len(set(self.drive_ids)) != count
                or len({row.source_id for row in self.documents}) != count):
            raise ValueError('Invalid synthetic Dense folder configuration')

    @property
    def drive_ids(self) -> tuple[str, ...]:
        return tuple(item_id(row.drive_id) for row in self.documents)

    def list_files(self, reader: WorkspaceReader, action: Action) -> tuple[DriveFile, ...]:
        """Walk every page and require one matching result per frozen Source."""
        files: dict[str, DriveFile] = {}
        tokens: set[str] = set()
        token = ''
        while True:
            page = reader.folder_page(token, action, FOLDER_PAGE_SIZE)
            rows = page.get('files', [])
            if page.get('incompleteSearch') or not isinstance(rows, list) or len(rows) > FOLDER_PAGE_SIZE:
                raise ReadFailure('Incomplete synthetic folder listing')
            for row in rows:
                file = reader.admitted_file(row)
                if file.id in files or len(files) >= len(self.documents):
                    raise ReadFailure('Unexpected synthetic folder member')
                files[file.id] = file
            token = page.get('nextPageToken', '')
            if not token:
                break
            if not isinstance(token, str) or token in tokens:
                raise ReadFailure('Invalid synthetic folder paging')
            tokens.add(token)
        expected = tuple(document.file for document in self.documents)
        if files != {file.id: file for file in expected}:
            raise ReadFailure('Missing or changed synthetic folder member')
        return expected

    def verify_pdf(self, index: int, preview: PdfPreview) -> str:
        expected = self.documents[index - 1]
        if (preview.file != expected.file or preview.sha256 != expected.pdf_sha256
                or sha256(preview.text.encode()).hexdigest() != expected.extracted_sha256):
            raise ReadFailure('Synthetic PDF differs from the approved corpus')
        return expected.source_id
