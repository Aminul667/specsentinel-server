from enum import StrEnum


class ExportFormat(StrEnum):
    XLSX = "xlsx"  # Excel: the table to work from
    DOCX = "docx"  # Word: the document to read


MEDIA_TYPES = {
    ExportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ExportFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
