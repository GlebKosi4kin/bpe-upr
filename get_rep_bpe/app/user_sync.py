"""
User synchronization functionality from a remote database.
"""
import time
import threading
import logging
from sqlalchemy import create_engine, select, String, DateTime, ForeignKey
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Mapped, mapped_column, relationship
from datetime import datetime
from typing import List

from . import db
from .models import User, AppConfig

logger = logging.getLogger("yandex_exam_processor.user_sync")

# --- Remote Database Definition ---

REMOTE_DB_URL = None  # Will be set from Flask app config

class Base(DeclarativeBase):
    pass

class Organization(Base):
    __tablename__ = 'organizations'
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(500))
    applications: Mapped[List["Application"]] = relationship(back_populates="organization")

class Application(Base):
    __tablename__ = 'applications'
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey('organizations.id'), nullable=False)
    organization: Mapped["Organization"] = relationship(back_populates="applications")
    students: Mapped[List["Student"]] = relationship(back_populates="application")
    exam_export_folder: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Student(Base):
    __tablename__ = 'students'
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    login: Mapped[str | None] = mapped_column(String(200), nullable=True)
    application_id: Mapped[int] = mapped_column(ForeignKey('applications.id'), nullable=False)
    application: Mapped["Application"] = relationship(back_populates="students")

# --- Synchronization Logic ---

def _get_app_config():
    """Safely gets the AppConfig object."""
    cfg = AppConfig.query.first()
    if not cfg:
        cfg = AppConfig()
        db.session.add(cfg)
        db.session.commit()
    return cfg

def _sync_users_once_inner() -> dict:
    """
    Performs a single run of user synchronization.
    Connects to the remote DB, fetches students with their organizations, 
    and updates the local user table.
    """
    if not REMOTE_DB_URL:
        logger.warning("REMOTE_DATABASE_URL is not configured. Skipping user synchronization.")
        return {'added': 0, 'updated': 0, 'skipped': 0, 'total': 0}

    remote_engine = create_engine(REMOTE_DB_URL)
    RemoteSession = sessionmaker(bind=remote_engine)
    remote_session = RemoteSession()
    
    local_session = db.session
    
    stats = {'added': 0, 'updated': 0, 'skipped': 0, 'total': 0}

    try:
        logger.info("Starting user synchronization...")
        
        # 1. Fetch all students with their organization from the remote DB
        stmt = (
            select(
                Student.login,
                Student.full_name,
                Organization.full_name.label("organization_name")
            )
            .select_from(Student)
            .outerjoin(Application, Student.application_id == Application.id)
            .outerjoin(Organization, Application.organization_id == Organization.id)
            .where(Student.login != None)
        )
        remote_students = remote_session.execute(stmt).all()
        
        stats['total'] = len(remote_students)
        logger.info(f"Fetched {stats['total']} students from the remote database.")

        local_users = {user.login.lower(): user for user in local_session.query(User).all()}

        for remote_student in remote_students:
            remote_login = (remote_student.login or "").strip()
            remote_fio = (remote_student.full_name or "").strip()
            organization_name = (remote_student.organization_name or "").strip()

            if not remote_login or not remote_fio:
                stats['skipped'] += 1
                continue

            existing_user = local_users.get(remote_login.lower())
            
            if existing_user:
                should_update = False
                if existing_user.fio != remote_fio:
                    existing_user.fio = remote_fio
                    should_update = True
                if organization_name and existing_user.organization != organization_name:
                    existing_user.organization = organization_name
                    should_update = True
                
                if should_update:
                    stats['updated'] += 1
            else:
                new_user = User(
                    login=remote_login, 
                    fio=remote_fio, 
                    organization=organization_name if organization_name else None
                )
                local_session.add(new_user)
                stats['added'] += 1
        
        # 2. Find local users without an organization and try to backfill the data
        logger.info("Checking for local users with missing organization information...")
        users_to_check = local_session.query(User).filter((User.organization == None) | (User.organization == '')).all()
        
        if users_to_check:
            logins_to_check = [user.login for user in users_to_check]
            logger.info(f"Found {len(users_to_check)} users to check for organization. Querying remote DB...")

            stmt_check = (
                select(Student.login, Organization.full_name.label("organization_name"))
                .select_from(Student)
                .outerjoin(Application, Student.application_id == Application.id)
                .outerjoin(Organization, Application.organization_id == Organization.id)
                .where(Student.login.in_(logins_to_check))
            )
            
            remote_org_data = {
                row.login.lower().strip(): (row.organization_name or "").strip()
                for row in remote_session.execute(stmt_check).all()
                if row.organization_name
            }

            updated_in_pass_2 = 0
            for user in users_to_check:
                org_name = remote_org_data.get(user.login.lower())
                if org_name:
                    user.organization = org_name
                    updated_in_pass_2 += 1
            
            if updated_in_pass_2 > 0:
                logger.info(f"Updated organization for {updated_in_pass_2} existing users.")
                stats['updated'] += updated_in_pass_2

        if stats['added'] > 0 or stats['updated'] > 0:
            local_session.commit()
            logger.info(f"Synchronization complete. Added: {stats['added']}, Updated: {stats['updated']}.")
        else:
            logger.info("Synchronization complete. No changes.")

    except Exception as e:
        logger.exception("Error during user synchronization: %s", e)
        local_session.rollback()
    finally:
        remote_session.close()

    return stats

def get_exam_export_folder_for_login(login: str) -> str | None:
    """
    Connects to the remote DB to find the exam_export_folder for a given user login.
    """
    if not login or not REMOTE_DB_URL:
        return None

    remote_engine = create_engine(REMOTE_DB_URL)
    RemoteSession = sessionmaker(bind=remote_engine)
    remote_session = RemoteSession()

    try:
        stmt = (
            select(Application.exam_export_folder)
            .select_from(Student)
            .join(Application, Student.application_id == Application.id)
            .where(Student.login == login)
        )
        result = remote_session.execute(stmt).scalar_one_or_none()
        return result
    except Exception as e:
        logger.error(f"Error fetching exam_export_folder for login '{login}': {e}")
        return None
    finally:
        remote_session.close()


# --- Background Thread ---

class UserSyncThread(threading.Thread):
    """A background thread that periodically synchronizes users."""
    def __init__(self, app):
        super().__init__(daemon=True)
        self._stop_event = threading.Event()
        self.app = app
        self.sync_interval_seconds = 600  # 10 minutes

    def stop(self):
        self._stop_event.set()

    def run(self):
        with self.app.app_context():
            global REMOTE_DB_URL
            REMOTE_DB_URL = self.app.config.get("REMOTE_DATABASE_URL")
            
            logger.info("User sync thread started (interval: %ss)", self.sync_interval_seconds)
            while not self._stop_event.is_set():
                try:
                    result = _sync_users_once_inner()
                    
                    cfg = _get_app_config()
                    cfg.user_sync_last_run = datetime.utcnow()
                    cfg.user_sync_added_count = (cfg.user_sync_added_count or 0) + result['added']
                    cfg.user_sync_updated_count = (cfg.user_sync_updated_count or 0) + result['updated']
                    db.session.commit()

                except Exception as e:
                    logger.exception("Critical error in user sync thread: %s", e)

                if self._stop_event.wait(timeout=self.sync_interval_seconds):
                    logger.info("User sync thread received stop signal. Exiting...")
                    break
