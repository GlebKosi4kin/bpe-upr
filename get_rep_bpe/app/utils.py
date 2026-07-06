"""
Utility functions for document processing and data extraction
"""
from __future__ import annotations
import re
from datetime import datetime
from pathlib import Path
from email.header import decode_header, make_header
from docx import Document
from docx.shared import Pt
from sqlalchemy import func
from .models import User
import logging
import unicodedata
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import numpy as np
from functools import lru_cache

logger = logging.getLogger("yandex_exam_processor")

LOGIN_PREFIX_RE = re.compile(r"^([^\-]+)")  # всё до первого '-'

def normalize_program_name(s: str | None) -> str:
    """
    Приводит название программы к каноническому виду для сравнения:
    - Удаляет префикс "Курс обучения по программе", если он есть в начале (регистронезависимо)
    - Юникод NFKC
    - обрезка пробелов
    - удаление внешних кавычек/ёлочек (включая "", «», “”, и т.п.)
    - схлопывание внутренних пробелов
    - приведение к lower
    """
    if not s:
        return ""
    
    # Удаляем префикс "Курс обучения по программе" (регистронезависимо, только в начале)
    prefix = "Курс обучения по программе"
    s_lower = s.strip()
    if s_lower.lower().startswith(prefix.lower()):
        s = s[len(prefix):].lstrip()  # удаляем ровно столько символов, сколько в оригинальном префиксе, и убираем пробелы

    # Нормализация Юникода
    s = unicodedata.normalize("NFKC", s)
    s = s.strip()
    
    # Удаление внешних кавычек и «ёлочек» (все распространённые типы)
    s = s.strip("«»\"“”„‟’‚′″")
    
    # Схлопнуть множественные пробелы
    s = re.sub(r"\s+", " ", s)
    
    return s.lower()

def decode_mime_words(s: str | bytes) -> str:
    if isinstance(s, bytes):
        try:
            s = s.decode("utf-8", errors="ignore")
        except Exception:
            s = s.decode("latin1", errors="ignore")
    try:
        return str(make_header(decode_header(s)))
    except Exception:
        return str(s)

def extract_login(text: str) -> str | None:
    m = re.search(r"^\s*Логин:\s*(.+)$", text, flags=re.MULTILINE)
    return m.group(1).strip() if m else None

def extract_subject_name(text: str) -> str | None:
    m = re.search(r"^\s*Предмет тестирования:\s*(.+)$", text, flags=re.MULTILINE)
    return m.group(1).strip() if m else None

def extract_start_dt(text: str) -> datetime | None:
    m = re.search(r"^\s*Дата и время начала тестирования:\s*(\d{2}\.\d{2}\.\d{4}),\s*(\d{2}:\d{2})\s*$", text, flags=re.MULTILINE)
    if not m:
        return None
    date_str = f"{m.group(1)} {m.group(2)}"
    return datetime.strptime(date_str, "%d.%m.%Y %H:%M")

def group_from_login(login: str | None) -> str:
    if not login:
        return "UNKNOWN"
    m = LOGIN_PREFIX_RE.search(login.strip())
    return (m.group(1) if m else login).upper()

# Кэшируем векторайзер и матрицу — перестраиваем только при изменении БД
@lru_cache(maxsize=1)
def _build_tfidf_index():
    """
    Строит TF-IDF индекс по всем программам из ProgramDepartment.
    Возвращает: (vectorizer, tfidf_matrix, program_names, program_objects)
    """
    from .models import ProgramDepartment
    programs = ProgramDepartment.query.all()
    if not programs:
        return None, None, [], []

    # Нормализуем и сохраняем оригинальные объекты
    norm_names = [normalize_program_name(p.program_name) for p in programs]
    raw_names = [p.program_name for p in programs]

    vectorizer = TfidfVectorizer(
        analyzer='char_wb',  # работает лучше для коротких и похожих строк
        ngram_range=(2, 4),  # char n-grams ловят опечатки и перефразировки
        lowercase=True,
        strip_accents='unicode'
    )
    tfidf_matrix = vectorizer.fit_transform(norm_names)

    return vectorizer, tfidf_matrix, raw_names, programs

def clear_program_cache():
    """Сбрасывает кэш TF-IDF индекса."""
    logger.info("Сброс кэша TF-IDF индекса программ")
    _build_tfidf_index.cache_clear()

def find_closest_program(query: str, threshold: float = 0.8) -> "ProgramDepartment | None":
    """
    Находит наиболее похожую программу по TF-IDF + косинусному сходству.
    Возвращает объект ProgramDepartment или None.
    """
    if not query.strip():
        return None

    vectorizer, tfidf_matrix, raw_names, programs = _build_tfidf_index()
    if tfidf_matrix is None:
        return None

    # Нормализуем запрос
    norm_query = normalize_program_name(query)

    # Преобразуем запрос в вектор
    query_vec = vectorizer.transform([norm_query])

    # Считаем сходство
    similarities = cosine_similarity(query_vec, tfidf_matrix).flatten()

    best_idx = np.argmax(similarities)
    best_score = similarities[best_idx]

    logger.debug(f"Лучшее совпадение: '{raw_names[best_idx]}' (score={best_score:.3f}) для запроса '{query}'")

    if best_score >= threshold:
        return programs[best_idx]
    else:
        logger.debug(f"Максимальное сходство {best_score:.3f} < порога {threshold}")
        return None


def map_department(subject_name: str | None, program_name: str | None) -> str:
    if not program_name:
        logger.warning("Название программы отсутствует. Используется дефолтный отдел.")
        return "Отдел А"

    norm_query = normalize_program_name(program_name)
    logger.info(f"Поиск отдела по программе: '{program_name}' → нормализовано: '{norm_query}'")

    # Ленивый импорт — только когда нужно
    from .models import ProgramDepartment

    # 1. Точное совпадение (быстрый путь)
    pd_exact = ProgramDepartment.query.filter(
        func.lower(ProgramDepartment.program_name) == program_name.lower()
    ).first()

    if pd_exact and pd_exact.dept:
        logger.info(f"Найдено точное совпадение → отдел '{pd_exact.dept.name}'")
        return pd_exact.dept.name

    # 2. Поиск по нормализованным строкам
    for row in ProgramDepartment.query.all():
        if normalize_program_name(row.program_name) == norm_query and row.dept:
            logger.info(f"Найдено совпадение после нормализации → отдел '{row.dept.name}'")
            return row.dept.name

    # 3. Семантический поиск
    closest = find_closest_program(program_name, threshold=0.75)
    if closest and closest.dept:
        logger.info(f"Найдено по сходству → программа '{closest.program_name}' → отдел '{closest.dept.name}'")
        return closest.dept.name

    logger.warning(f"Программа не найдена ни по точному, ни по семантическому совпадению. Используется дефолт.")
    return "Отдел А"

def find_user_by_login(login: str) -> User | None:
    return User.query.filter(func.lower(User.login) == login.lower()).first()

def ensure_dir(p: Path):
    p.mkdir(parents=True, exist_ok=True)

def unique_filename(dir_path: Path, base_name: str, ext: str = ".docx") -> Path:
    candidate = dir_path / f"{base_name}{ext}"
    if not candidate.exists():
        return candidate
    i = 1
    while True:
        candidate = dir_path / f"{base_name}_{i}{ext}"
        if not candidate.exists():
            return candidate
        i += 1

def read_docx_text(doc: Document) -> str:
    return "\n".join(p.text for p in doc.paragraphs)

def set_line_with_runs(doc: Document, startswith: str, runs: list[tuple[str, int, bool]]):
    """Найти параграф, начинающийся с startswith (без учёта регистра),
    очистить его и записать переданные наборы ран (текст, pt, bold) с шрифтом Times New Roman.
    Если параграф не найден — добавить в конец."""
    target = None
    for para in doc.paragraphs:
        if para.text.strip().lower().startswith(startswith.lower()):
            target = para
            break
    if target is None:
        target = doc.add_paragraph()
    # очистить содержимое
    target.text = ""
    for text, size_pt, is_bold in runs:
        run = target.add_run(text)
        font = run.font
        font.name = 'Times New Roman'
        font.size = Pt(size_pt)
        font.bold = bool(is_bold)

def build_save_path(
    subject_name: str | None, 
    program_name: str | None, 
    login: str | None, 
    start_dt: datetime | None, 
    base_dir: Path,
    custom_folder: str | None = None
) -> Path:
    # Если передана кастомная папка, используем её. Иначе - по старой логике.
    top_level_folder = custom_folder if custom_folder else map_department(subject_name, program_name)
    
    group = group_from_login(login)
    date_folder = (start_dt or datetime.now()).strftime("%d%m%Y")
    
    p = base_dir / top_level_folder / group / date_folder
    ensure_dir(p)
    return p



