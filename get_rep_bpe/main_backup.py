"""
App: yandex_exam_processor
Описание: Сервис на Flask, который регулярно проверяет входящие письма (IMAP)
от info@sdo-safety.ru, скачивает .docx вложения по письмам с темой,
содержащей «завершил сдачу экзамена», парсит и дополняет документ,
а затем сохраняет его в структуру каталогов согласно правилам.

БД: PostgreSQL (через SQLAlchemy). Для локального запуска можно оставить
SQLite (если переменная окружения DATABASE_URL не задана).

Новое в этой версии:
- «История обработок» (страница /history)
- Группа папки берётся напрямую из логина как буквенный префикс ДО первого «-»
  (пример: «STU-25-1208059» → «STU»). Любые буквы поддерживаются.
- Отдельная сущность «ProgramDepartment» для сопоставления названий программ отделам
  и простой интерфейс для управления (/programs).

Запуск (локально):
1) Python 3.10+
2) pip install -r requirements.txt  (см. requirements внизу файла)
3) Заполнить .env или задать переменные окружения:
   - DATABASE_URL=postgresql+psycopg2://user:pass@host:5432/dbname
   - IMAP_HOST=imap.yandex.com
   - IMAP_PORT=993
   - IMAP_USER=ВАШ_ЯНДЕКС_ЛОГИН
   - IMAP_PASSWORD=ПАРОЛЬ_ПРИЛОЖЕНИЯ (или OAuth-токен)
   - BASE_RESULTS_DIR=/path/к/каталогу/Результаты  (будет создан при необходимости)
   - POLL_SECONDS=60  (частота проверки почты)
   - ALLOWED_SENDER=info@sdo-safety.ru
   - SUBJECT_KEYWORD=завершил сдачу экзамена

4) python app.py
5) Открыть http://127.0.0.1:5000  → Настроить маппинги/проверить работу.

Примечания:
- Для «активации по приходу письма» в обычном IMAP надёжнее использовать
  IDLE. Здесь для простоты реализован безопасный опрос (polling) каждые N секунд.
- Определение «Отдела» теперь поддерживает два источника: по предмету (шаблоны)
  и по названию программы (точное соответствие). При наличии программы в профиле
  пользователя приоритет отдан ProgramDepartment.
- Если в БД не найдены организация/должность, подставляются значения по умолчанию.
- В БД у пользователя можно хранить «пометку» как название программы
  («Карелия-мурманск», «СПБ», «Предаттестац.подготовка» и т.п.).
"""
from __future__ import annotations
import os
import re
import time
import imaplib
import email
from email.header import decode_header, make_header
from email.message import Message
from datetime import datetime
from pathlib import Path
import logging
import threading

import inspect
from dotenv import load_dotenv, find_dotenv

from flask import Flask, request, redirect, url_for, render_template_string, flash
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import relationship
from sqlalchemy import func

from docx import Document
from docx.shared import Pt

# -------------------------- Конфигурация и логгер ---------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("yandex_exam_processor")


def load_env_with_fallback(logger=None) -> bool:
    """
    Пытается загрузить .env сперва в UTF-8, затем CP1251.
    Если у вашей версии python-dotenv нет параметра `encoding`,
    вызываем без него. Возвращает True, если что-то загрузили.
    """
    dotenv_path = find_dotenv(usecwd=True)
    if not dotenv_path:
        if logger:
            logger.warning(".env не найден; используем только os.environ")
        return False

    supports_encoding = "encoding" in inspect.signature(load_dotenv).parameters
    loaded = False

    if supports_encoding:
        for enc in ("utf-8", "cp1251"):
            try:
                if load_dotenv(dotenv_path=dotenv_path, override=True, encoding=enc):
                    loaded = True
                    break
            except Exception:
                # пробуем следующий энкодинг
                pass
        # если оба энкодинга не помогли — финальная попытка без encoding
        if not loaded:
            try:
                loaded = load_dotenv(dotenv_path=dotenv_path, override=True)
            except Exception:
                pass
    else:
        # старая версия python-dotenv — просто без encoding
        try:
            loaded = load_dotenv(dotenv_path=dotenv_path, override=True)
        except Exception:
            pass

    if not loaded and logger:
        logger.warning("Не удалось корректно загрузить .env; используем только os.environ")

    return loaded

# Загружаем переменные из .env (если файл есть рядом с приложением)
# Надёжная загрузка: пробуем UTF-8, затем cp1251 (Windows-1251), затем без указания кодировки
loaded = load_env_with_fallback(logger)


def env(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key, default)


def get_database_url() -> str:
    # 1) Если дан готовый DATABASE_URL — используем его
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    # 2) Сборка из POSTGRES_* (надёжнее для пароля с нестандартными символами)
    pg_host = os.environ.get("POSTGRES_HOST")
    pg_port = os.environ.get("POSTGRES_PORT", "5432")
    pg_user = os.environ.get("POSTGRES_USER")
    pg_password = os.environ.get("POSTGRES_PASSWORD")
    pg_db = os.environ.get("POSTGRES_DB")
    if pg_host and pg_user and pg_password and pg_db:
        from urllib.parse import quote_plus
        return (
            f"postgresql+psycopg2://{quote_plus(pg_user)}:{quote_plus(pg_password)}@"
            f"{pg_host}:{pg_port}/{quote_plus(pg_db)}"
        )
    # 3) Фоллбэк на SQLite, чтобы приложение не падало при отсутствии настроек
    return "sqlite:///app.db"

DATABASE_URL = get_database_url()
ALLOWED_SENDER = env("ALLOWED_SENDER", "info@sdo-safety.ru")
SUBJECT_KEYWORD = env("SUBJECT_KEYWORD", "завершил сдачу экзамена")
IMAP_BOXES = [s.strip() for s in env("IMAP_BOXES", "INBOX").split(",") if s.strip()]
IMAP_HOST = env("IMAP_HOST", "imap.yandex.com")
IMAP_PORT = int(env("IMAP_PORT", "993"))
IMAP_USER = env("IMAP_USER", "")
IMAP_PASSWORD = env("IMAP_PASSWORD", "")
BASE_RESULTS_DIR = Path(env("BASE_RESULTS_DIR", "./Результаты")).resolve()
POLL_SECONDS = int(env("POLL_SECONDS", "60"))

# ------------------------------- Flask + DB ---------------------------------
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", os.urandom(24))
app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# ------------------------------- Модели БД ----------------------------------
class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    fio = db.Column(db.String(255), nullable=False)
    login = db.Column(db.String(255), unique=True, nullable=False)
    organization = db.Column(db.String(255))
    position = db.Column(db.String(255))
    note = db.Column(db.String(100))  # название программы: «Карелия-мурманск», «СПБ», «Предаттестац.подготовка», ...

    def __repr__(self):
        return f"<User {self.login} {self.fio}>"

class Department(db.Model):
    __tablename__ = "departments"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(255))

    def __repr__(self):
        return f"<Department {self.name}>"
    
class ProgramDepartment(db.Model):
    __tablename__ = "program_departments"
    id = db.Column(db.Integer, primary_key=True)
    program_name = db.Column(db.String(255), nullable=False, unique=True)  # точное имя программы
    department_id = db.Column(db.Integer, db.ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False)

    # ORM-связь
    dept = relationship("Department", lazy="joined")

class AppConfig(db.Model):
    __tablename__ = "app_config"
    id = db.Column(db.Integer, primary_key=True)
    base_results_dir = db.Column(db.String(500), default=str(BASE_RESULTS_DIR))
    allowed_sender = db.Column(db.String(255), default=ALLOWED_SENDER)
    subject_keyword = db.Column(db.String(255), default=SUBJECT_KEYWORD)
    imap_host = db.Column(db.String(255), default=IMAP_HOST)
    imap_port = db.Column(db.Integer, default=IMAP_PORT)
    imap_user = db.Column(db.String(255), default=IMAP_USER)
    imap_password = db.Column(db.String(255), default=IMAP_PASSWORD)
    poll_seconds = db.Column(db.Integer, default=POLL_SECONDS)


class ProcessHistory(db.Model):
    __tablename__ = "process_history"
    id = db.Column(db.Integer, primary_key=True)
    received_at = db.Column(db.DateTime, default=datetime.utcnow)
    sender = db.Column(db.String(255))
    subject = db.Column(db.String(500))
    filename_in = db.Column(db.String(500))
    fio = db.Column(db.String(255))
    login = db.Column(db.String(255))
    subject_name = db.Column(db.String(500))
    program_name = db.Column(db.String(255))
    start_dt = db.Column(db.DateTime)
    saved_path = db.Column(db.String(1000))
    status = db.Column(db.String(20))  # OK / ERROR / SKIPPED
    error = db.Column(db.Text)


with app.app_context():
    db.create_all()
    # Гарантируем наличие строки конфигурации
    if not AppConfig.query.first():
        db.session.add(AppConfig())
        db.session.commit()
    if not Department.query.filter_by(name="Отдел А").first():
        db.session.add(Department(name="Отдел А", description="Отдел по умолчанию"))
        db.session.commit()

# ------------------------------ Шаблоны HTML --------------------------------
BASE_TMPL = """
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Яндекс → DOCX обработчик</title>
  <style>
    body { font-family: system-ui, -apple-system, Segoe UI, Roboto, Arial; margin: 2rem; }
    header { display:flex; gap:1rem; align-items:center; }
    nav a { margin-right: 1rem; }
    table { border-collapse: collapse; width: 100%; }
    th, td { border: 1px solid #ddd; padding: 8px; }
    th { background: #f4f4f4; }
    .ok { color: #2e7d32; }
    .warn { color: #e65100; }
    .err { color: #b71c1c; }
    .card { border:1px solid #ddd; padding:1rem; border-radius:10px; margin-bottom:1rem; }
    input[type=text], input[type=password], input[type=number] { width: 100%; padding: .5rem; }
    textarea { width:100%; height:140px; }
    form div { margin-bottom: .75rem; }
    .btn { padding:.6rem 1rem; border:1px solid #888; border-radius:8px; background:#fafafa; cursor:pointer; }
  </style>
</head>
<body>
<header>
  <h2>Яндекс → DOCX обработчик</h2>
</header>
<nav>
  <a href="{{ url_for('index') }}">Статус</a>
  <a href="{{ url_for('config_view') }}">Настройки</a>
  <a href="{{ url_for('departments_view') }}">Отделы</a>
  <a href="{{ url_for('programs_view') }}">Программы→Отдел</a>
  <a href="{{ url_for('users_view') }}">Пользователи</a>
  <a href="{{ url_for('history_view') }}">История обработок</a>
  <a href="{{ url_for('sync_now') }}">Запустить проверку</a>
</nav>
<hr/>
{% with messages = get_flashed_messages() %}
  {% if messages %}
    {% for m in messages %}<div class="card">{{ m }}</div>{% endfor %}
  {% endif %}
{% endwith %}
{{ body|safe }}
</body>
</html>
"""


def render(body: str):
    return render_template_string(BASE_TMPL, body=body)

# --------------------------- Утилиты обработки ------------------------------

def get_cfg() -> AppConfig:
    cfg = AppConfig.query.first()
    if cfg is None:
        cfg = AppConfig()
        db.session.add(cfg)
        db.session.commit()
    return cfg
LOGIN_PREFIX_RE = re.compile(r"^([^\-]+)")  # всё до первого '-'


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


def map_department(subject_name: str | None, program_name: str | None) -> str:

    if program_name:
        logger.info(f"Поиск отдела по названию программы: '{program_name}'")
        pd = ProgramDepartment.query.filter(
            func.lower(ProgramDepartment.program_name) == program_name.lower()
        ).first()
        if pd and pd.dept:
            logger.info(f"Найдено соответствие: программа '{program_name}' → отдел '{pd.dept.name}'")
            return pd.dept.name
        else:
            logger.warning(f"Программа '{program_name}' не найдена в ProgramDepartment. Используется дефолтный отдел.")
    else:
        logger.warning("Название программы не извлечено из документа. Используется дефолтный отдел.")

    return "Отдел А"  # дефолт при отсутствии совпадений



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
    logger.info(f"Извлечённое название программы из БД (user.note): {program_name}")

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


def build_save_path(subject_name: str | None, program_name: str | None, login: str | None, start_dt: datetime | None, base_dir: Path) -> Path:
    dept = map_department(subject_name, program_name)
    group = group_from_login(login)
    date_folder = (start_dt or datetime.now()).strftime("%d%m%Y")
    p = base_dir / dept / group / date_folder
    ensure_dir(p)
    return p

def get_imap_boxes() -> list[str]:
    """
    Возвращает список почтовых папок для обхода.
    Читает из IMAP_BOXES (переменная окружения), по умолчанию ['INBOX'].
    """
    return IMAP_BOXES or ["INBOX"]

# ----------------------------- Почтовый клиент -------------------------------
class MailPoller(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        with app.app_context():
            cfg = get_cfg()
            logger.info("Mail poller started (interval: %ss)", cfg.poll_seconds)
            while not self._stop.is_set():
                try:
                    self.check_mail_once()
                except Exception as e:
                    logger.exception("Ошибка проверки почты: %s", e)
                time.sleep(get_cfg().poll_seconds)

    @staticmethod
    def check_mail_once() -> int:
        # Гарантируем контекст приложения (если вызвали не из Flask-хэндлера)
        try:
            from flask import current_app
            _ = current_app.name  # пробный доступ
            in_ctx = True
        except Exception:
            in_ctx = False
        if not in_ctx:
            with app.app_context():
                return MailPoller._check_mail_once_inner()
        else:
            return MailPoller._check_mail_once_inner()

    @staticmethod
    def _check_mail_once_inner() -> int:
        cfg: AppConfig = get_cfg()
        if not (cfg.imap_host and cfg.imap_user and cfg.imap_password):
            logger.warning("IMAP не настроен.")
            return 0

        imap = None
        processed = 0

        try:
            imap = imaplib.IMAP4_SSL(cfg.imap_host, cfg.imap_port)
            imap.login(cfg.imap_user, cfg.imap_password)

            # Обходим все папки из IMAP_BOXES
            for box in get_imap_boxes():
                try:
                    status, _ = imap.select(box)
                    if status != "OK":
                        logger.warning("Не удалось открыть папку %s (status=%s)", box, status)
                        continue
                except Exception:
                    logger.warning("Не удалось открыть папку %s", box)
                    continue

                status, data = imap.search(None, "UNSEEN")
                if status != "OK":
                    continue

                ids = data[0].split() if data and data[0] else []
                for msg_id in ids:
                    res, msg_data = imap.fetch(msg_id, "(RFC822)")
                    if res != "OK" or not msg_data or not msg_data[0]:
                        continue

                    raw = msg_data[0][1]
                    msg: Message = email.message_from_bytes(raw)

                    sender = decode_mime_words(msg.get("From", ""))
                    subj = decode_mime_words(msg.get("Subject", ""))
                    received_at = datetime.utcnow()

                    # Фильтр отправителя
                    if cfg.allowed_sender and cfg.allowed_sender.lower() not in sender.lower():
                        db.session.add(
                            ProcessHistory(
                                received_at=received_at,
                                sender=sender,
                                subject=subj,
                                status="SKIPPED",
                                error="Отправитель не входит в список",
                            )
                        )
                        db.session.commit()
                        # Сообщение останется UNSEEN по текущей логике (как и раньше)
                        continue

                    # Фильтр темы
                    if cfg.subject_keyword and cfg.subject_keyword.lower() not in subj.lower():
                        db.session.add(
                            ProcessHistory(
                                received_at=received_at,
                                sender=sender,
                                subject=subj,
                                status="SKIPPED",
                                error="Тема не содержит ключевую фразу",
                            )
                        )
                        db.session.commit()
                        # Сообщение останется UNSEEN по текущей логике (как и раньше)
                        continue

                    # Обработка вложений
                    for part in msg.walk():
                        if part.get_content_maintype() == "multipart":
                            continue
                        if part.get("Content-Disposition") is None:
                            continue

                        filename = part.get_filename()
                        if not filename:
                            continue

                        filename_dec = decode_mime_words(filename)
                        if not filename_dec.lower().endswith(".docx"):
                            continue

                        file_bytes = part.get_payload(decode=True)
                        hist = ProcessHistory(
                            received_at=received_at,
                            sender=sender,
                            subject=subj,
                            filename_in=filename_dec,
                        )

                        try:
                            result = process_docx(file_bytes)
                            base_dir = Path(cfg.base_results_dir).resolve()
                            save_dir = build_save_path(
                                result["subject_name"],
                                result["program_name"],
                                result["login"],
                                result["start_dt"],
                                base_dir,
                            )

                            # Экранируем слеши в имени файла
                            base_name = (
                                (result["fio"] or result["login"] or "result")
                                .replace("/", "-")
                                .replace("\\", "-")
                            )

                            out_path = unique_filename(save_dir, base_name)
                            result["modified_doc"].save(str(out_path))

                            hist.fio = result["fio"]
                            hist.login = result["login"]
                            hist.subject_name = result["subject_name"]
                            hist.program_name = result["program_name"]
                            hist.start_dt = result["start_dt"]
                            hist.saved_path = str(out_path)
                            hist.status = "OK"
                            db.session.add(hist)
                            db.session.commit()

                            processed += 1
                            logger.info("Сохранён файл: %s", out_path)
                        except Exception as e:
                            hist.status = "ERROR"
                            hist.error = str(e)
                            db.session.add(hist)
                            db.session.commit()
                            logger.exception("Ошибка обработки вложения %s: %s", filename_dec, e)

                    # Помечаем письмо прочитанным (\\Seen)
                    try:
                        imap.store(msg_id, "+FLAGS", "\\Seen")
                    except Exception:
                        logger.warning("Не удалось пометить письмо %s как прочитанное в папке %s", msg_id, box)

            return processed

        finally:
            # Гарантированно закрываем соединение
            try:
                if imap is not None:
                    try:
                        imap.close()
                    except Exception:
                        pass
                    imap.logout()
            except Exception:
                pass



poller: MailPoller | None = None

# ------------------------------- Flask Views --------------------------------
@app.route("/")
def index():
    cfg: AppConfig = get_cfg()
    last = ProcessHistory.query.order_by(ProcessHistory.id.desc()).limit(5).all()

    rows = "".join(
        f"<tr><td>{h.id}</td><td>{h.received_at}</td><td>{h.status}</td><td>{h.sender or ''}</td><td>{h.subject or ''}</td><td>{h.login or ''}</td><td>{h.fio or ''}</td><td>{h.saved_path or ''}</td></tr>"
        for h in last
    )

    body = f"""
    <div class=card>
      <div><b>IMAP:</b> {cfg.imap_host}:{cfg.imap_port} | Пользователь: {cfg.imap_user or '<i>не задан</i>'}</div>
      <div><b>Фильтр отправителя:</b> {cfg.allowed_sender}</div>
      <div><b>Ключевая фраза темы:</b> “{cfg.subject_keyword}”</div>
      <div><b>Каталог сохранения:</b> {cfg.base_results_dir}</div>
      <div><b>Интервал опроса:</b> {cfg.poll_seconds} сек.</div>
    </div>
    <form method=\"post\" action=\"{url_for('toggle_poller')}\">
      <button class=\"btn\" name=\"action\" value=\"start\">Запустить фоновый опрос</button>
      <button class=\"btn\" name=\"action\" value=\"stop\">Остановить</button>
    </form>
    <div class=card>
      <h3>Последние обработки</h3>
      <table><tr><th>ID</th><th>Получено</th><th>Статус</th><th>Отправитель</th><th>Тема</th><th>Логин</th><th>ФИО</th><th>Путь</th></tr>{rows}</table>
    </div>
    """
    return render(body)


@app.route("/toggle", methods=["POST"])
def toggle_poller():
    global poller
    action = request.form.get("action")
    if action == "start":
        if not (poller and poller.is_alive()):
            try:
                poller = MailPoller()
                poller.start()
                flash("Фоновый опрос запущен.")
            except Exception as e:
                flash(f"Ошибка запуска: {e}")
        else:
            flash("Опрос уже работает.")
    elif action == "stop":
        if poller and poller.is_alive():
            poller.stop()
            flash("Опрос будет остановлен в ближайшее время.")
        else:
            flash("Опрос и так не запущен.")
    return redirect(url_for('index'))


@app.route("/config", methods=["GET", "POST"])
def config_view():
    cfg: AppConfig = get_cfg()
    if request.method == 'POST':
        cfg.base_results_dir = request.form.get('base_results_dir', cfg.base_results_dir)
        cfg.allowed_sender = request.form.get('allowed_sender', cfg.allowed_sender)
        cfg.subject_keyword = request.form.get('subject_keyword', cfg.subject_keyword)
        cfg.imap_host = request.form.get('imap_host', cfg.imap_host)
        cfg.imap_port = int(request.form.get('imap_port', cfg.imap_port))
        cfg.imap_user = request.form.get('imap_user', cfg.imap_user)
        cfg.imap_password = request.form.get('imap_password', cfg.imap_password)
        cfg.poll_seconds = int(request.form.get('poll_seconds', cfg.poll_seconds))
        db.session.commit()
        flash('Сохранено.')
        return redirect(url_for('config_view'))

    body = f"""
    <form method=post class=card>
      <div><label>Каталог «Результаты»<br><input name=base_results_dir type=text value=\"{cfg.base_results_dir}\"></label></div>
      <div><label>Допустимый отправитель<br><input name=allowed_sender type=text value=\"{cfg.allowed_sender}\"></label></div>
      <div><label>Ключевая фраза темы<br><input name=subject_keyword type=text value=\"{cfg.subject_keyword}\"></label></div>
      <div><label>IMAP host<br><input name=imap_host type=text value=\"{cfg.imap_host}\"></label></div>
      <div><label>IMAP port<br><input name=imap_port type=number value=\"{cfg.imap_port}\"></label></div>
      <div><label>IMAP user<br><input name=imap_user type=text value=\"{cfg.imap_user}\"></label></div>
      <div><label>IMAP password<br><input name=imap_password type=password value=\"{cfg.imap_password}\"></label></div>
      <div><label>Интервал опроса (сек)<br><input name=poll_seconds type=number value=\"{cfg.poll_seconds}\"></label></div>
      <button class=btn>Сохранить</button>
    </form>
    """
    return render(body)

@app.route("/programs", methods=["GET", "POST"])  # программа (точное имя) → отдел (FK)
def programs_view():
    if request.method == 'POST':
        if request.form.get('add_program'):
            name = request.form.get('program_name', '').strip()
            dept_id = request.form.get('department_id', '').strip()
            if name and dept_id.isdigit():
                dept = Department.query.get(int(dept_id))
                if not dept:
                    flash('Указанный отдел не найден.')
                    return redirect(url_for('programs_view'))
                # upsert по program_name
                row = ProgramDepartment.query.filter(func.lower(ProgramDepartment.program_name) == name.lower()).first()
                if row:
                    row.department_id = dept.id
                else:
                    db.session.add(ProgramDepartment(program_name=name, department_id=dept.id))
                db.session.commit()
                flash('Правило программа→отдел сохранено.')
                return redirect(url_for('programs_view'))

        # удаление правила
        for key in list(request.form.keys()):
            if key.startswith('del_prog_'):
                rid = int(key.split('_')[-1])
                ProgramDepartment.query.filter_by(id=rid).delete()
                db.session.commit()
                flash('Удалено правило программа→отдел.')
                return redirect(url_for('programs_view'))

    # GET
    progs = ProgramDepartment.query.order_by(ProgramDepartment.id.asc()).all()
    deps = Department.query.order_by(Department.name.asc()).all()

    rows = "".join(
        f"<tr><td>{p.id}</td><td>{p.program_name}</td><td>{p.dept.name if p.dept else ''}</td>"
        f"<td><form method=post style='display:inline'><button class=btn name=del_prog_{p.id}>Удалить</button></form></td></tr>"
        for p in progs
    )

    # выпадающий список отделов
    dep_opts = "".join(
        f"<option value='{d.id}'>{d.name}</option>" for d in deps
    )

    body = f"""
    <div class=card>
      <h3>Правила: Программа → Отдел (точное совпадение)</h3>
      <table><tr><th>ID</th><th>Программа</th><th>Отдел</th><th></th></tr>{rows}</table>
      <h4>Добавить / Обновить</h4>
      <form method=post>
        <div><label>Название программы <input name=program_name type=text required></label></div>
        <div><label>Отдел
          <select name="department_id" required>
            <option value="">— выбрать отдел —</option>
            {dep_opts}
          </select>
        </label></div>
        <button class=btn name=add_program value=1>Сохранить</button>
      </form>
      <p style="margin-top:.5rem">Нет нужного отдела? Сначала создайте его на странице «Отделы».</p>
    </div>
    """
    return render(body)


@app.route("/departments", methods=["GET", "POST"])
def departments_view():
    # CREATE / UPDATE / DELETE
    if request.method == "POST":
        # Добавить/обновить отдел
        if request.form.get("add_department"):
            name = request.form.get("name", "").strip()
            descr = request.form.get("description", "").strip() or None
            if name:
                dep = Department.query.filter(func.lower(Department.name) == name.lower()).first()
                if dep:
                    dep.description = descr
                else:
                    db.session.add(Department(name=name, description=descr))
                db.session.commit()
                flash("Отдел сохранён.")
            return redirect(url_for("departments_view"))

        # Удалить отдел
        for key in request.form.keys():
            if key.startswith("del_dep_"):
                did = int(key.split("_")[-1])
                # защита от удаления если есть связи
                linked = ProgramDepartment.query.filter_by(department_id=did).count()
                if linked:
                    flash("Нельзя удалить отдел: есть связанные программы.")
                else:
                    Department.query.filter_by(id=did).delete()
                    db.session.commit()
                    flash("Отдел удалён.")
                return redirect(url_for("departments_view"))

    # LIST
    deps = Department.query.order_by(Department.name.asc()).all()
    rows = "".join(
        f"<tr><td>{d.id}</td><td>{d.name}</td><td>{d.description or ''}</td>"
        f"<td><form method=post style='display:inline'><button class=btn name=del_dep_{d.id}>Удалить</button></form></td></tr>"
        for d in deps
    )
    body = f"""
    <div class=card>
      <h3>Отделы</h3>
      <table><tr><th>ID</th><th>Название</th><th>Описание</th><th></th></tr>{rows}</table>
      <h4>Добавить / Обновить</h4>
      <form method=post>
        <div><label>Название <input name=name type=text required></label></div>
        <div><label>Описание <input name=description type=text></label></div>
        <button class=btn name=add_department value=1>Сохранить</button>
      </form>
    </div>
    """
    return render(body)

@app.route("/users", methods=["GET", "POST"])  # простая карточка пользователей БД
def users_view():
    if request.method == 'POST':
        if request.form.get('add_user'):
            db.session.add(User(
                fio=request.form.get('fio','').strip(),
                login=request.form.get('login','').strip(),
                organization=request.form.get('organization','').strip() or None,
                position=request.form.get('position','').strip() or None,
                note=request.form.get('note','').strip() or None,
            ))
            db.session.commit()
            flash('Пользователь добавлен.')
        for key in list(request.form.keys()):
            if key.startswith('del_user_'):
                uid = int(key.split('_')[-1])
                User.query.filter_by(id=uid).delete()
                db.session.commit()
                flash('Пользователь удалён.')
        return redirect(url_for('users_view'))

    users = User.query.order_by(User.id.desc()).all()
    rows = "".join(
        f"<tr><td>{u.id}</td><td>{u.fio}</td><td>{u.login}</td><td>{u.organization or ''}</td><td>{u.position or ''}</td><td>{u.note or ''}</td>"
        f"<td><form method=post><button class=btn name=del_user_{u.id}>Удалить</button></form></td></tr>"
        for u in users
    )

    body = f"""
    <div class=card>
      <h3>Пользователи</h3>
      <table><tr><th>ID</th><th>ФИО</th><th>Логин</th><th>Организация</th><th>Должность</th><th>Программа (note)</th><th></th></tr>{rows}</table>
      <h4>Добавить</h4>
      <form method=post>
        <div><label>ФИО <input name=fio type=text required></label></div>
        <div><label>Логин <input name=login type=text required></label></div>
        <div><label>Организация <input name=organization type=text></label></div>
        <div><label>Должность <input name=position type=text></label></div>
        <div><label>Программа <input name=note type=text placeholder=\"Карелия-мурманск / СПБ / Предаттестац.подготовка\"></label></div>
        <button class=btn name=add_user value=1>Добавить</button>
      </form>
    </div>
    """
    return render(body)

@app.route("/history")
def history_view():
    rows = ProcessHistory.query.order_by(ProcessHistory.id.desc()).limit(200).all()
    trs = "".join(
        f"<tr><td>{h.id}</td><td>{h.received_at}</td><td class={'ok' if h.status=='OK' else ('warn' if h.status=='SKIPPED' else 'err')}>{h.status}</td><td>{h.sender or ''}</td><td>{h.subject or ''}</td><td>{h.filename_in or ''}</td><td>{h.login or ''}</td><td>{h.fio or ''}</td><td>{h.subject_name or ''}</td><td>{h.program_name or ''}</td><td>{h.start_dt or ''}</td><td>{h.saved_path or ''}</td><td>{h.error or ''}</td></tr>"
        for h in rows
    )
    body = f"""
    <div class=card>
      <h3>История обработок</h3>
      <table>
        <tr><th>ID</th><th>Получено</th><th>Статус</th><th>Отправитель</th><th>Тема</th><th>Вложение</th><th>Логин</th><th>ФИО</th><th>Предмет</th><th>Программа</th><th>Начало теста</th><th>Путь сохранения</th><th>Ошибка</th></tr>
        {trs}
      </table>
    </div>
    """
    return render(body)

@app.route("/sync-now")
def sync_now():
    try:
        n = MailPoller.check_mail_once()
        flash(f"Обработано вложений: {n}")
    except Exception as e:
        flash(f"Ошибка запуска проверки: {e}")
    return redirect(url_for('index'))


# ------------------------------- Requirements -------------------------------
REQUIREMENTS = """
Flask==3.0.3
SQLAlchemy==2.0.34
psycopg2-binary==2.9.9
Flask-SQLAlchemy==3.1.1
python-docx==1.1.2
python-dotenv==1.0.1
"""

if __name__ == "__main__":
    print("\n\n=== requirements.txt ===\n" + REQUIREMENTS)
    app.run(debug=True)

