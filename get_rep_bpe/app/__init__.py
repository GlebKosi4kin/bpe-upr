"""
Yandex Exam Processor Flask Application
"""
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
import os
from sqlalchemy import event
from flask_migrate import Migrate

# 1. Создаём db СРАЗУ
db = SQLAlchemy()
migrate = Migrate()

def create_app():
    """Application factory pattern"""
    app = Flask(__name__)
    app.secret_key = os.environ.get("FLASK_SECRET", os.urandom(24))
    
    # Конфигурация
    from .config import get_database_url, REMOTE_DATABASE_URL
    app.config["SQLALCHEMY_DATABASE_URI"] = get_database_url()
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["REMOTE_DATABASE_URL"] = REMOTE_DATABASE_URL
    
    # Инициализация расширений
    db.init_app(app)
    migrate.init_app(app, db)
    
    # 2. Импортируем модели ТОЛЬКО внутри create_app (после db.init_app)
    from .models import ProgramDepartment
    from .utils import clear_program_cache

    # 3. Регистрируем события
    def _on_program_change(*args, **kwargs):
        clear_program_cache()

    event.listen(ProgramDepartment, 'after_insert', _on_program_change)
    event.listen(ProgramDepartment, 'after_update', _on_program_change)
    event.listen(ProgramDepartment, 'after_delete', _on_program_change)

    # 4. Регистрация blueprint'ов
    from .routes import main_bp
    app.register_blueprint(main_bp)
    
    # 5. Создание таблиц
    with app.app_context():
        db.create_all()
        # Инициализация данных
        from .models import AppConfig, Department
        if not AppConfig.query.first():
            db.session.add(AppConfig())
            db.session.commit()
        if not Department.query.filter_by(name="Отдел А").first():
            db.session.add(Department(name="Отдел А", description="Отдел по умолчанию"))
            db.session.commit()
    
    return app