from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from typing_extensions import Annotated

from sqlalchemy import (
    Index, String, Integer, DateTime, ForeignKey, Text, Table, func, Boolean
)
from sqlalchemy.orm import (
    DeclarativeBase, Mapped, mapped_column, relationship
)


# Типы-алиасы для повторяющихся конфигураций
intpk = Annotated[int, mapped_column(primary_key=True, autoincrement=True)]
timestamp = Annotated[
    datetime,
    mapped_column(DateTime, nullable=False, server_default=func.now())
]
str_100 = Annotated[str, mapped_column(String(100))]
str_200 = Annotated[str, mapped_column(String(200))]
str_500 = Annotated[str, mapped_column(String(500))]
text_field = Annotated[str, mapped_column(Text)]


class Base(DeclarativeBase):
    """Базовый класс для всех моделей SQLAlchemy 2.0"""
    pass


# Ассоциативная таблица для связи многие-ко-многим между студентами и программами
class StudentProgram(Base):
    __tablename__ = 'student_programs'
    student_id: Mapped[int] = mapped_column(ForeignKey('students.id'), primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey('programs.id'), primary_key=True)
    enrollment_date: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    status: Mapped[str] = mapped_column(String(50), server_default='active', nullable=False)

    student: Mapped["Student"] = relationship(back_populates="student_programs")
    program: Mapped["Program"] = relationship(back_populates="student_programs")

    __table_args__ = (
        Index('idx_student_program_status', 'status'),
        Index('idx_student_program_enrollment', 'enrollment_date'),
    )


class TimestampMixin:
    """Миксин для добавления полей времени создания и обновления"""
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class Organization(Base, TimestampMixin):
    """
    Модель организации
    Хранит информацию об организации из ЕГРЮЛ/ЕГРИП
    """
    __tablename__ = 'organizations'

    id: Mapped[intpk]
    full_name: Mapped[str_500]
    short_name: Mapped[Optional[str_200]]
    legal_address: Mapped[text_field]
    phone: Mapped[Optional[str_100]]
    email: Mapped[Optional[str_200]]

    # Информация о руководителе
    director_position: Mapped[Optional[str_200]]
    director_full_name: Mapped[Optional[str_200]]  # Объединенное ФИО руководителя

    # Связи
    applications: Mapped[List["Application"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    specialists: Mapped[List["ResponsibleSpecialist"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Organization(id={self.id}, short_name='{self.short_name}')>"


class ResponsibleSpecialist(Base, TimestampMixin):
    """
    Модель специалиста организации, ответственного за обучение
    """
    __tablename__ = 'responsible_specialists'

    id: Mapped[intpk]
    organization_id: Mapped[Optional[int]] = mapped_column(ForeignKey('organizations.id'), nullable=True)
    full_name: Mapped[str_200]  # Объединенное ФИО специалиста
    position: Mapped[str_200]
    phone: Mapped[Optional[str_100]]
    email: Mapped[Optional[str_200]]

    # Связи
    organization: Mapped[Optional["Organization"]] = relationship(back_populates="specialists")
    applications: Mapped[List["Application"]] = relationship(
        back_populates="responsible_specialist", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<ResponsibleSpecialist(id={self.id}, full_name='{self.full_name}')>"


class Application(Base, TimestampMixin):
    """
    Модель заявки на обучение
    Связывает организацию со студентами и ответственным специалистом
    """
    __tablename__ = 'applications'

    id: Mapped[intpk]
    organization_id: Mapped[int] = mapped_column(ForeignKey('organizations.id'), nullable=False)
    responsible_specialist_id: Mapped[int] = mapped_column(ForeignKey('responsible_specialists.id'), nullable=False)

    # Статус заявки: new -> approved -> processed -> sent
    status: Mapped[str] = mapped_column(
        String(50),
        default='new',
        comment="Статус заявки: new, approved, processed, sent"
    )
    submission_date: Mapped[timestamp]
    notes: Mapped[Optional[text_field]]

    # Связи
    organization: Mapped["Organization"] = relationship(back_populates="applications")
    responsible_specialist: Mapped["ResponsibleSpecialist"] = relationship(back_populates="applications")
    students: Mapped[List["Student"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Application(id={self.id}, organization_id={self.organization_id}, status='{self.status}')>"


class Student(Base, TimestampMixin):
    """
    Модель студента (слушателя)
    Связан с заявкой и может быть записан на множество программ
    """
    __tablename__ = 'students'

    id: Mapped[intpk]
    application_id: Mapped[int] = mapped_column(ForeignKey('applications.id'), nullable=False)
    full_name: Mapped[str_200]  # Объединенное ФИО студента
    email: Mapped[Optional[str_200]]
    # Дата начала обучения (по умолчанию текущая дата на сервере)
    start_date: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    # Данные авторизации
    login: Mapped[Optional[str_200]]
    password: Mapped[Optional[str_200]]

    # Внешняя привязка к платформе и агрегированный статус экзаменов
    platform_user_id: Mapped[Optional[str_100]]
    exam_status_cached: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default='0')
    exam_status_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Связи
    application: Mapped["Application"] = relationship(back_populates="students")
    student_programs: Mapped[List["StudentProgram"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    programs: Mapped[List["Program"]] = relationship(
        secondary='student_programs', viewonly=True
    )

    # Кэш экзаменов
    exam_cache_items: Mapped[List["ExamCache"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Student(id={self.id}, full_name='{self.full_name}')>"


class Program(Base, TimestampMixin):
    """
    Модель программы обучения
    Данные парсятся из API
    """
    __tablename__ = 'programs'

    id: Mapped[intpk]
    name: Mapped[str_500]
    duration_hours: Mapped[Optional[int]]
    is_active: Mapped[bool] = mapped_column(default=True)  # Активна ли программа
    external_url: Mapped[Optional[str_500]]  # Абсолютная ссылка на курс

    # Связи
    student_programs: Mapped[List["StudentProgram"]] = relationship(
        back_populates="program", cascade="all, delete-orphan"
    )
    students: Mapped[List["Student"]] = relationship(
        secondary='student_programs', viewonly=True
    )

    def __repr__(self) -> str:
        return f"<Program(id={self.id}, name='{self.name}')>"


class ExamCache(Base, TimestampMixin):
    """Кэш сведений об экзаменах по студенту (локальное хранение для снижения обращений к платформе)."""
    __tablename__ = 'exam_cache'

    id: Mapped[intpk]
    student_id: Mapped[int] = mapped_column(ForeignKey('students.id'), nullable=False, index=True)

    # Минимальный набор полей по аналогии с данными из ExamScraperService
    course_title: Mapped[Optional[str_500]]
    exam_time: Mapped[Optional[str_200]]
    exam_answers: Mapped[Optional[text_field]]
    exam_grade: Mapped[Optional[str_200]]
    exam_date: Mapped[Optional[str_200]]
    print_url: Mapped[Optional[str_500]]

    # Связи
    student: Mapped["Student"] = relationship(back_populates="exam_cache_items")


class DurationRule(Base):
    """Правило расчёта длительности обучения (в днях) по диапазону часов."""
    __tablename__ = 'duration_rules'

    id: Mapped[intpk]
    min_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    max_hours: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    days: Mapped[int] = mapped_column(Integer, nullable=False)

    def __repr__(self) -> str:
        return f"<DurationRule({self.min_hours}-{self.max_hours} -> {self.days}d)>"

class PasswordCounter(Base):
    """
    Таблица-автоинкремент для получения уникального ID.
    Каждая вставка даёт уникальный counter.id.
    Никаких других колонок не нужно.
    """
    __tablename__ = "password_counter"
    id: Mapped[intpk]
    
class LoginCounter(Base):
    """
    Ежедневный счётчик логинов. Одна строка на день, хранит последний выданный порядковый номер.
    date_key в формате YYYYMMDD (напр. 20250902).
    """
    __tablename__ = 'login_counters'
    id: Mapped[intpk]
    date_key: Mapped[str_100] = mapped_column(String(16), unique=True, nullable=False, index=True)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class EmailDeliveryLog(Base, TimestampMixin):
    """
    Модель для отслеживания статуса доставки электронных писем
    Requirements: 6.1, 6.2, 6.3, 6.5
    """
    __tablename__ = 'email_delivery_logs'
    
    id: Mapped[intpk]
    
    # Основная информация об отправке
    recipient_email: Mapped[str_200]
    subject: Mapped[str_500]
    email_type: Mapped[str_100]  # 'student', 'responsible', 'test', 'advanced'
    
    # Статус доставки
    delivery_status: Mapped[str] = mapped_column(
        String(50), 
        default='pending',
        comment="Статус доставки: pending, sent, failed, bounced"
    )
    
    # Временные метки
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    delivery_timestamp: Mapped[timestamp]  # Время записи в лог
    
    # Детали отправки
    smtp_response: Mapped[Optional[text_field]]
    error_message: Mapped[Optional[text_field]]
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    execution_time: Mapped[Optional[int]]  # Время выполнения в миллисекундах
    
    # Связанные данные
    student_id: Mapped[Optional[int]] = mapped_column(ForeignKey('students.id'), nullable=True)
    application_id: Mapped[Optional[int]] = mapped_column(ForeignKey('applications.id'), nullable=True)
    
    # Дополнительная информация
    from_email: Mapped[Optional[str_200]]
    batch_id: Mapped[Optional[str_100]]  # Для группировки массовых отправок
    debug_info: Mapped[Optional[text_field]]  # JSON с отладочной информацией
    
    # Связи
    student: Mapped[Optional["Student"]] = relationship()
    application: Mapped[Optional["Application"]] = relationship()
    
    def __repr__(self) -> str:
        return f"<EmailDeliveryLog(id={self.id}, recipient='{self.recipient_email}', status='{self.delivery_status}')>"

# Индексы для оптимизации запросов
Index('idx_organization_short_name', Organization.short_name)
Index('idx_organization_email', Organization.email)
Index('idx_application_status', Application.status)
Index('idx_application_submission_date', Application.submission_date)
Index('idx_student_email', Student.email)
Index('idx_student_full_name', Student.full_name)
Index('idx_student_start_date', Student.start_date)
Index('idx_student_platform_user', Student.platform_user_id)
Index('idx_program_active', Program.is_active)
Index('idx_program_name', Program.name)
Index('idx_duration_rule_bounds', DurationRule.min_hours, DurationRule.max_hours)
Index('idx_email_delivery_recipient', EmailDeliveryLog.recipient_email)
Index('idx_email_delivery_status', EmailDeliveryLog.delivery_status)
Index('idx_email_delivery_timestamp', EmailDeliveryLog.delivery_timestamp)
Index('idx_email_delivery_sent_at', EmailDeliveryLog.sent_at)
Index('idx_email_delivery_batch', EmailDeliveryLog.batch_id)
Index('idx_email_delivery_student', EmailDeliveryLog.student_id)
Index('idx_email_delivery_application', EmailDeliveryLog.application_id)




