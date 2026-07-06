"""
Database models for the application
"""
from datetime import datetime
from sqlalchemy.orm import relationship
from . import db
from .config import ALLOWED_SENDER, SUBJECT_KEYWORD, IMAP_HOST, IMAP_PORT, IMAP_USER, IMAP_PASSWORD, BASE_RESULTS_DIR, POLL_SECONDS
import logging

logger = logging.getLogger(__name__)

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
    dept = relationship("Department", lazy="selectin")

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
    
    # Статус поллера
    poller_started_at = db.Column(db.DateTime)
    poller_last_check = db.Column(db.DateTime)
    poller_processed_count = db.Column(db.Integer, default=0)

    # Статус синхронизации пользователей
    user_sync_started_at = db.Column(db.DateTime)
    user_sync_last_run = db.Column(db.DateTime)
    user_sync_added_count = db.Column(db.Integer, default=0)
    user_sync_updated_count = db.Column(db.Integer, default=0)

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
