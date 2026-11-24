from enum import StrEnum


class ExportFormat(StrEnum):
    XLSX = "xlsx"  # Excel: the table to work from
    DOCX = "docx"  # Word: the document to read
    PDF = "pdf"  # PDF: the document to read, print or file as it is


MEDIA_TYPES = {
    ExportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ExportFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ExportFormat.PDF: "application/pdf",
}
