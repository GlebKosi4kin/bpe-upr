"""
Скрипт импорта пользователей из CSV в БД приложения (Flask + SQLAlchemy).

Использование:
    python import_csv_users.py --csv path/to/file.csv [--encoding utf-8] [--create-programs] [--default-department "Отдел А"]

Требования:
    - запускать в той же папке, где лежит ваш основной файл приложения (main.py / app.py),
      чтобы можно было импортировать модели и db-сессию.
    - установлен python-dotenv (если используете .env)

CSV-формат (delimiter=';') ожидается как в примере:
  фИО;дата сдачи экзамена;организация;email;программа;дата подключения;количество дней на обучение;логин;пароль;Idprogram;регион;...

Из CSV заполняем таблицу users:
  - fio ← «фИО»
  - login ← «логин» (ключ для upsert)
  - organization ← «организация»
  - position ← не заполняем (None)
  - note ← «программа» (используем как название программы)

Опционально (--create-programs):
  - Добавляем отсутствующие записи ProgramDepartment(program_name → department),
    department берём из --default-department (по умолчанию «Отдел А»).

Примечания по кодировкам:
  Скрипт пытается открыть CSV в указанной кодировке, затем cp1251, затем utf-8.
"""
from __future__ import annotations
import argparse
import csv
import sys
from pathlib import Path
from datetime import datetime
from typing import Optional

from dotenv import load_dotenv

# Загружаем .env (UTF-8 → cp1251 → без указания)
for enc in ("utf-8", "cp1251", None):
    try:
        if enc is None:
            load_dotenv(override=True)
        else:
            load_dotenv(override=True, encoding=enc)
        break
    except Exception:
        continue

# Импортируем приложение и модели
try:
    from app import create_app, db
    from app.models import User, ProgramDepartment
    app = create_app()
except Exception as e:
    print("[ERROR] Не удалось импортировать модели из app. Убедитесь, что структура проекта корректна")
    print("Исключение:", e)
    sys.exit(1)


def try_open_csv(csv_path: Path, preferred_encoding: Optional[str] = None):
    """
    Открывает CSV c подбором кодировки. Возвращает файловый объект и название кодировки.
    Порядок проб: указанная → utf-8-sig → utf-8 → windows-1251 → windows-1252 → cp1251 → koi8-r → cp866 → latin-1
    """
    candidates: list[str] = []
    if preferred_encoding:
        candidates.append(preferred_encoding)
    candidates += [
        "utf-8-sig",
        "utf-8",
        "windows-1251",
        "windows-1252",
        "cp1251",
        "koi8-r",
        "cp866",
        "latin-1",
    ]
    last_err = None
    for enc in candidates:
        try:
            f = open(csv_path, "r", encoding=enc, newline="")
            # пробное чтение нескольких символов, чтобы спровоцировать ошибку, если кодировка неверная
            _ = f.read(2048)
            f.seek(0)
            return f, enc
        except Exception as e:
            last_err = e
            continue
    raise last_err


def clean(s: Optional[str]) -> str:
    if s is None:
        return ""
    s = s.strip().strip("\ufeff").strip("\u200b")  # BOM/ZWSP
    # Уберём внешние кавычки, если есть
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1]
    # Заменим удвоенные кавычки внутри (CSV-escape)
    s = s.replace('""', '"')
    return s.strip()


def parse_date(s: str) -> Optional[datetime]:
    s = clean(s)
    if not s:
        return None
    # Поддержим два формата: "DD.MM.YYYY, HH:MM" и "DD.MM.YYYY"
    for fmt in ("%d.%m.%Y, %H:%M", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            pass
    return None


def process_row(row: list[str]):
    """Вернёт словарь с распарсенными значениями по ожидаемым колонкам.
    Ожидаем минимум 11 колонок согласно примеру. Лишние игнорируем.
    """
    # Безопасно берём по индексу
    def col(i: int) -> str:
        return clean(row[i]) if i < len(row) else ""

    data = {
        "fio": col(0),
        "exam_dt": parse_date(col(1)),
        "organization": col(2),
        "email": col(3),
        "program": col(4),
        "connect_dt": parse_date(col(5)),
        "days": col(6),
        "login": col(7),
        "password": col(8),
        "idprogram": col(9),
        "region": col(10),
    }
    return data


def upsert_user(data: dict, create_programs: bool = False, default_department: str = "Отдел А") -> tuple[bool, str]:
    """Создаёт или обновляет пользователя по полю login.
    Возвращает (is_created, message).
    """
    login = data.get("login")
    fio = data.get("fio")
    organization = data.get("organization")
    program = data.get("program")

    if not login:
        return False, "Пропуск: пустой логин"

    user = User.query.filter(User.login.ilike(login)).first()
    if user:
        # Обновляем только непустыми значениями
        changed = []
        if fio and user.fio != fio:
            user.fio = fio; changed.append("fio")
        if organization and user.organization != organization:
            user.organization = organization; changed.append("organization")
        if program and user.note != program:
            user.note = program; changed.append("note(program)")
        if changed:
            db.session.commit()
            msg = f"Обновлён {login}: {', '.join(changed)}"
        else:
            msg = f"Без изменений {login}"
        # Программы → отдел
        if create_programs and program:
            ensure_program(program, default_department)
        return False, msg
    else:
        # Создаём нового
        user = User(
            fio=fio or login,
            login=login,
            organization=organization or None,
            position=None,
            note=program or None,
        )
        db.session.add(user)
        db.session.commit()
        # Программы → отдел
        if create_programs and program:
            ensure_program(program, default_department)
        return True, f"Создан {login}"


def ensure_program(program_name: str, department: str):
    from app.models import ProgramDepartment, Department
    row = ProgramDepartment.query.filter(ProgramDepartment.program_name.ilike(program_name)).first()
    if row:
        return
    # Найдем отдел по имени
    dept = Department.query.filter(Department.name.ilike(department)).first()
    if not dept:
        return  # Отдел не найден, пропускаем
    db.session.add(ProgramDepartment(program_name=program_name, department_id=dept.id))
    db.session.commit()


def main():
    parser = argparse.ArgumentParser(description="Импорт пользователей из CSV в БД.")
    parser.add_argument("--csv", required=True, help="Путь к CSV файлу")
    parser.add_argument("--encoding", default=None, help="Кодировка CSV (по умолчанию авто: указанная → cp1251 → utf-8)")
    parser.add_argument("--create-programs", action="store_true", help="Создавать записи ProgramDepartment для новых программ")
    parser.add_argument("--default-department", default="Отдел А", help="Отдел по умолчанию для новых программ")
    args = parser.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.exists():
        print(f"[ERROR] Файл не найден: {csv_path}")
        sys.exit(2)

    created = 0
    updated = 0
    skipped = 0

    with app.app_context():
        # Пытаемся открыть CSV
        f, used_enc = try_open_csv(csv_path, args.encoding)
        print(f"[INFO] Кодировка CSV: {used_enc}")
        with f:
            reader = csv.reader(f, delimiter=';', quotechar='\"')
            first_row = True
            for row in reader:
                # Пропустим пустые
                if not row or (len(row) == 1 and not clean(row[0])):
                    continue
                # Если первая строка — заголовок, пропустим
                if first_row:
                    # Проверим наличие известных слов
                    hdr = ";".join(row).lower()
                    if "логин" in hdr and "фио" in hdr:
                        first_row = False
                        continue
                    first_row = False
                data = process_row(row)
                is_created, msg = upsert_user(data, create_programs=args.create_programs, default_department=args.default_department)
                if "Пропуск" in msg:
                    skipped += 1
                elif is_created:
                    created += 1
                else:
                    # возможно обновлён, возможно без изменений
                    if msg.startswith("Обновлён"):
                        updated += 1
                print(msg)

    print("\nИТОГО:")
    print(f"  Создано:   {created}")
    print(f"  Обновлено: {updated}")
    print(f"  Пропущено: {skipped}")


if __name__ == "__main__":
    main()
