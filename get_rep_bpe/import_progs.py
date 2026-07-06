#!/usr/bin/env python3
"""
Импорт связей "программа → отдел" из CSV с 2 колонками.

Формат CSV (delimiter=';'):
  "Название программы ...";КодОтдела

Пример:
  «Обучение по общим вопросам...» (А) программа...;ОТ
  «Оператор товарный» ...;РП

Действия:
  1. Удаляет ВСЕ записи из program_departments.
  2. Читает CSV (2 колонки).
  3. Для каждой строки:
        - программа = колонка 0
        - код отдела = колонка 1
        - создаёт отдел (если не существует)
        - создаёт связь программа → отдел
"""

import argparse
import csv
import sys
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Загружаем .env
for enc in ("utf-8", "cp1251", None):
    try:
        load_dotenv(encoding=enc, override=True)
        break
    except Exception:
        continue

# Импорт моделей
try:
    from app import create_app, db
    from app.models import ProgramDepartment, Department
    app = create_app()
except Exception as e:
    print(f"[ERROR] Не удалось импортировать модели: {e}")
    sys.exit(1)


# === МАППИНГ: код отдела → полное название (опционально) ===
# Если вы хотите, чтобы отделы назывались как коды (ОТ, РП), оставьте словарь пустым: {}
DEPARTMENT_CODE_MAP = {
}
# ==========================================================


def try_open_csv(csv_path: Path, preferred_encoding: Optional[str] = None):
    candidates = ([preferred_encoding] if preferred_encoding else []) + [
        "utf-8-sig", "utf-8", "cp1251", "windows-1251"
    ]
    for enc in candidates:
        try:
            f = open(csv_path, "r", encoding=enc, newline="")
            f.read(1024)
            f.seek(0)
            return f, enc
        except Exception:
            continue
    raise RuntimeError(f"Не удалось открыть файл {csv_path}")


def clean(s: str | None) -> str:
    if not s:
        return ""
    s = s.strip().strip("\ufeff\u200b")
    # Убираем внешние кавычки (двойные или «ёлочки» не трогаем — они часть названия)
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        s = s[1:-1].replace('""', '"')
    return s.strip()


def main():
    parser = argparse.ArgumentParser(description="Импорт программ и отделов из CSV (2 колонки)")
    parser.add_argument("--csv", required=True, help="Путь к CSV-файлу")
    parser.add_argument("--encoding", default=None, help="Кодировка CSV")
    args = parser.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.exists():
        print(f"[ERROR] Файл не найден: {csv_path}")
        sys.exit(2)

    with app.app_context():
        # 1. Удаляем все существующие связи
        db.session.query(ProgramDepartment).delete()
        db.session.commit()
        print("[INFO] Все записи из program_departments удалены.")

        # 2. Открываем CSV
        f, enc = try_open_csv(csv_path, args.encoding)
        print(f"[INFO] Кодировка: {enc}")

        created_departments = 0
        created_programs = 0

        with f:
            reader = csv.reader(f, delimiter=';', quotechar='"')
            for row in reader:
                if not row or len(row) < 2:
                    continue

                program_raw = row[0]
                dept_code_raw = row[1]

                program_name = clean(program_raw)
                dept_code = clean(dept_code_raw)

                if not program_name or not dept_code:
                    continue

                # Определяем название отдела
                dept_name = DEPARTMENT_CODE_MAP.get(dept_code, dept_code)

                # Находим или создаём отдел
                dept = Department.query.filter(Department.name == dept_name).first()
                if not dept:
                    dept = Department(name=dept_name)
                    db.session.add(dept)
                    db.session.flush()  # Получаем ID без коммита
                    created_departments += 1

                # Создаём связь программа → отдел
                # Уникальность program_name обеспечена в модели
                try:
                    db.session.add(ProgramDepartment(
                        program_name=program_name,
                        department_id=dept.id
                    ))
                    created_programs += 1
                except Exception as e:
                    print(f"[WARN] Пропущена программа (дубль или ошибка): '{program_name}' — {e}")
                    db.session.rollback()
                    continue

            db.session.commit()

        print("\n✅ Импорт завершён!")
        print(f"  Создано отделов: {created_departments}")
        print(f"  Создано программ: {created_programs}")


if __name__ == "__main__":
    main()