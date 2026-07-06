"""
Document processing functionality
"""
from pathlib import Path
from docx import Document
from .utils import (
    read_docx_text, extract_login, extract_subject_name, extract_start_dt,
    find_user_by_login, set_line_with_runs
)
import logging

logger = logging.getLogger("yandex_exam_processor")

def process_docx(input_bytes: bytes) -> dict:
    tmp_path = Path("_tmp_input.docx")
    tmp_path.write_bytes(input_bytes)
    doc = Document(str(tmp_path))

    full_text = read_docx_text(doc)

    login = extract_login(full_text)
    subject_name = extract_subject_name(full_text)
    start_dt = extract_start_dt(full_text)

    # Ищем пользователя в БД
    user = find_user_by_login(login) if login else None
    fio_from_db = user.fio if user else None
    # Если нет организации/должности — оставить пустым
    org_from_db = user.organization if (user and user.organization) else ""
    pos_from_db = user.position if (user and user.position) else ""
    program_name = subject_name
    logger.info(f"Извлечённое из документа название программы: {program_name}")

    # === Форматирование и замена строк ===
    # ФИО: полностью заменить строку, Times New Roman 12 bold
    if fio_from_db:
        set_line_with_runs(doc, "ФИО", [(f"{fio_from_db}", 12, True)])

    # Организация: заголовок regular 7, значение (если есть) bold 7
    org_runs = [("Организация:", 7, False)]
    if org_from_db:
        org_runs.append((f" {org_from_db}", 7, True))
    set_line_with_runs(doc, "Организация:", org_runs)

    # Должность: заголовок regular 7, значение (если есть) bold 7
    pos_runs = [("Должность:", 7, False)]
    if pos_from_db:
        pos_runs.append((f" {pos_from_db}", 7, True))
    set_line_with_runs(doc, "Должность:", pos_runs)

    # НЕ добавляем строку «Программа: …»

    # Очистка временного файла
    try:
        tmp_path.unlink(missing_ok=True)
    except Exception:
        pass

    return {
        'fio': fio_from_db,
        'login': login,
        'subject_name': subject_name,
        'program_name': program_name,
        'start_dt': start_dt,
        'modified_doc': doc,
    }