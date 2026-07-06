"""
Flask routes for the application
"""
from flask import Blueprint, request, redirect, url_for, flash, jsonify
from sqlalchemy import func
from datetime import datetime, timedelta
from . import db
from .models import User, Department, ProgramDepartment, AppConfig, ProcessHistory
from .templates import render
from .mail_poller import MailPoller, get_cfg
from .user_sync import UserSyncThread
import logging

main_bp = Blueprint('main', __name__)
logger = logging.getLogger(__name__)

# Global background task instances
poller = None
user_syncer = None

@main_bp.route("/")
def index():
    cfg: AppConfig = get_cfg()
    last = ProcessHistory.query.order_by(ProcessHistory.id.desc()).limit(5).all()

    rows = "".join(
        f"<tr><td class='col-id'>{h.id}</td><td class='col-date'>{h.received_at.strftime('%d.%m.%Y %H:%M') if h.received_at else ''}</td><td class='col-status'><span class=\"status-{h.status.lower() if h.status else 'error'}\">{h.status}</span></td><td class='col-text'>{h.sender or ''}</td><td class='col-text'>{h.subject or ''}</td><td class='col-text'>{h.login or ''}</td><td class='col-text'>{h.fio or ''}</td><td class='col-text'>{h.saved_path or ''}</td></tr>"
        for h in last
    )

    body = f"""
    <div class="card">
      <h2 class="card-title">Конфигурация системы</h2>
      <div class="card-content">
        <div class="config-grid">
          <div>
            <strong>IMAP:</strong> {cfg.imap_host}:{cfg.imap_port}<br>
            <strong>Пользователь:</strong> {cfg.imap_user or '<em>не задан</em>'}
          </div>
          <div>
            <strong>Фильтр отправителя:</strong> {cfg.allowed_sender}<br>
            <strong>Ключевая фраза:</strong> "{cfg.subject_keyword}"
          </div>
          <div>
            <strong>Каталог сохранения:</strong> {cfg.base_results_dir}<br>
            <strong>Интервал опроса:</strong> {cfg.poll_seconds} сек.
          </div>
        </div>
      </div>
    </div>
    
    <div class="card">
      <h2 class="card-title">Управление фоновыми задачами</h2>
      <div class="config-grid">
        <!-- Управление опросом почты -->
        <div>
          <h3 class="card-title">Опрос почты</h3>
          <form method="post" action="{url_for('main.toggle_poller')}">
            <div class="btn-group">
              <button class="btn btn-primary btn-icon" name="action" value="start">
                <span class="material-icons md-18">play_arrow</span>
                Запустить
              </button>
              <button class="btn btn-secondary btn-icon" name="action" value="stop">
                <span class="material-icons md-18">stop</span>
                Остановить
              </button>
            </div>
          </form>
        </div>
        <!-- Управление синхронизацией пользователей -->
        <div>
          <h3 class="card-title">Синхронизация пользователей</h3>
          <form method="post" action="{url_for('main.toggle_user_sync')}">
            <div class="btn-group">
              <button class="btn btn-primary btn-icon" name="action" value="start">
                <span class="material-icons md-18">play_arrow</span>
                Запустить
              </button>
              <button class="btn btn-secondary btn-icon" name="action" value="stop">
                <span class="material-icons md-18">stop</span>
                Остановить
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
    
    <div class="card">
      <h2 class="card-title">Последние обработки</h2>
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr>
              <th>ID</th><th>Получено</th><th>Статус</th><th>Отправитель</th>
              <th>Тема</th><th>Логин</th><th>ФИО</th><th>Путь</th>
            </tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    </div>
    """
    return render(body)

@main_bp.route("/toggle", methods=["POST"])
def toggle_poller():
    global poller
    from flask import current_app
    cfg = get_cfg()
    action = request.form.get("action")
    
    if action == "start":
        if not (poller and poller.is_alive()):
            try:
                poller = MailPoller(current_app._get_current_object())
                poller.start()
                cfg.poller_started_at = datetime.utcnow()
                cfg.poller_processed_count = 0
                db.session.commit()
                flash("Фоновый опрос почты запущен.")
            except Exception as e:
                flash(f"Ошибка запуска опроса: {e}")
        else:
            flash("Опрос почты уже работает.")
    elif action == "stop":
      if poller and poller.is_alive():
          poller.stop()
          poller = None 
          cfg.poller_started_at = None
          cfg.poller_last_check = None
          db.session.commit()
          flash("Опрос почты будет остановлен.")
      else:
          flash("Опрос почты и так не запущен.")
    return redirect(url_for('main.index'))

@main_bp.route("/toggle-user-sync", methods=["POST"])
def toggle_user_sync():
    global user_syncer
    from flask import current_app
    cfg = get_cfg()
    action = request.form.get("action")

    if action == "start":
        if not (user_syncer and user_syncer.is_alive()):
            try:
                user_syncer = UserSyncThread(current_app._get_current_object())
                user_syncer.start()
                cfg.user_sync_started_at = datetime.utcnow()
                cfg.user_sync_added_count = 0
                cfg.user_sync_updated_count = 0
                db.session.commit()
                flash("Синхронизация пользователей запущена.")
            except Exception as e:
                flash(f"Ошибка запуска синхронизации: {e}")
        else:
            flash("Синхронизация уже работает.")
    elif action == "stop":
        if user_syncer and user_syncer.is_alive():
            user_syncer.stop()
            user_syncer = None
            cfg.user_sync_started_at = None
            cfg.user_sync_last_run = None
            db.session.commit()
            flash("Синхронизация будет остановлена.")
        else:
            flash("Синхронизация и так не запущена.")
    return redirect(url_for('main.index'))

@main_bp.route("/config", methods=["GET", "POST"])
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
        return redirect(url_for('main.config_view'))

    body = f"""
    <div class="card">
      <h2 class="card-title">Настройки системы</h2>
      <form method="post">
        <div class="config-grid">
          <div class="input-group">
            <label class="input-label">Каталог «Результаты»</label>
            <input name="base_results_dir" type="text" class="input-field" value="{cfg.base_results_dir}">
          </div>
          <div class="input-group">
            <label class="input-label">Допустимый отправитель</label>
            <input name="allowed_sender" type="text" class="input-field" value="{cfg.allowed_sender}">
          </div>
          <div class="input-group">
            <label class="input-label">Ключевая фраза темы</label>
            <input name="subject_keyword" type="text" class="input-field" value="{cfg.subject_keyword}">
          </div>
          <div class="input-group">
            <label class="input-label">IMAP host</label>
            <input name="imap_host" type="text" class="input-field" value="{cfg.imap_host}">
          </div>
          <div class="input-group">
            <label class="input-label">IMAP port</label>
            <input name="imap_port" type="number" class="input-field" value="{cfg.imap_port}">
          </div>
          <div class="input-group">
            <label class="input-label">IMAP user</label>
            <input name="imap_user" type="text" class="input-field" value="{cfg.imap_user}">
          </div>
          <div class="input-group">
            <label class="input-label">IMAP password</label>
            <input name="imap_password" type="password" class="input-field" value="{cfg.imap_password}">
          </div>
          <div class="input-group">
            <label class="input-label">Интервал опроса (сек)</label>
            <input name="poll_seconds" type="number" class="input-field" value="{cfg.poll_seconds}">
          </div>
        </div>
        <div class="btn-group">
          <button type="submit" class="btn btn-primary btn-icon">
            <span class="material-icons md-18">save</span>
            Сохранить настройки
          </button>
        </div>
      </form>
    </div>
    """
    return render(body)

@main_bp.route("/programs", methods=["GET", "POST"])  # программа (точное имя) → отдел (FK)
def programs_view():
    if request.method == 'POST':
        if request.form.get('add_program'):
            name = request.form.get('program_name', '').strip()
            dept_id = request.form.get('department_id', '').strip()
            if name and dept_id.isdigit():
                dept = Department.query.get(int(dept_id))
                if not dept:
                    flash('Указанный отдел не найден.')
                    return redirect(url_for('main.programs_view'))
                # upsert по program_name
                row = ProgramDepartment.query.filter(func.lower(ProgramDepartment.program_name) == name.lower()).first()
                if row:
                    row.department_id = dept.id
                else:
                    db.session.add(ProgramDepartment(program_name=name, department_id=dept.id))
                db.session.commit()
                flash('Правило программа→отдел сохранено.')
                return redirect(url_for('main.programs_view'))

        # удаление правила
        for key in list(request.form.keys()):
            if key.startswith('del_prog_'):
                rid = int(key.split('_')[-1])
                ProgramDepartment.query.filter_by(id=rid).delete()
                db.session.commit()
                flash('Удалено правило программа→отдел.')
                return redirect(url_for('main.programs_view'))

    # GET
    progs = ProgramDepartment.query.order_by(ProgramDepartment.id.asc()).all()
    deps = Department.query.order_by(Department.name.asc()).all()

    rows = "".join(
        f"<tr><td class='col-id'>{p.id}</td><td class='col-text'>{p.program_name}</td><td class='col-text'>{p.dept.name if p.dept else ''}</td>"
        f"<td class='col-actions'><form method='post' style='display:inline'><button class='btn btn-danger btn-compact' name='del_prog_{p.id}'><span class='material-icons'>delete</span></button></form></td></tr>"
        for p in progs
    )

    # выпадающий список отделов
    dep_opts = "".join(
        f"<option value='{d.id}'>{d.name}</option>" for d in deps
    )

    body = f"""
    <div class="card">
      <h2 class="card-title">Правила: Программа → Отдел</h2>
      <p class="card-content">Точное совпадение названия программы</p>
      
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr><th>ID</th><th>Программа</th><th>Отдел</th><th>Действия</th></tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
      
      <h3 class="card-title mt-md">Добавить / Обновить правило</h3>
      <form method="post">
        <div class="input-group">
          <label class="input-label">Название программы</label>
          <input name="program_name" type="text" class="input-field" required>
        </div>
        <div class="input-group">
          <label class="input-label">Отдел</label>
          <select name="department_id" class="input-field custom-select" required>
            <option value="">— выбрать отдел —</option>
            {dep_opts}
          </select>
        </div>
        <div class="btn-group">
          <button type="submit" class="btn btn-primary btn-icon" name="add_program" value="1">
            <span class="material-icons md-18">add</span>
            Сохранить правило
          </button>
        </div>
      </form>
      <div class="alert alert-info mt-sm">
        Нет нужного отдела? Сначала создайте его на странице «Отделы».
      </div>
    </div>
    """
    return render(body)

@main_bp.route("/departments", methods=["GET", "POST"])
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
            return redirect(url_for("main.departments_view"))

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
                return redirect(url_for("main.departments_view"))

    # LIST
    deps = Department.query.order_by(Department.name.asc()).all()
    rows = "".join(
        f"<tr><td class='col-id'>{d.id}</td><td class='col-text'>{d.name}</td><td class='col-text'>{d.description or ''}</td>"
        f"<td class='col-actions'><form method='post' style='display:inline'><button class='btn btn-danger btn-compact' name='del_dep_{d.id}'><span class='material-icons'>delete</span></button></form></td></tr>"
        for d in deps
    )
    body = f"""
    <div class="card">
      <h2 class="card-title">Управление отделами</h2>
      
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr><th>ID</th><th>Название</th><th>Описание</th><th>Действия</th></tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
      
      <h3 class="card-title mt-md">Добавить / Обновить отдел</h3>
      <form method="post">
        <div class="input-group">
          <label class="input-label">Название отдела</label>
          <input name="name" type="text" class="input-field" required>
        </div>
        <div class="input-group">
          <label class="input-label">Описание</label>
          <input name="description" type="text" class="input-field">
        </div>
        <div class="btn-group">
          <button type="submit" class="btn btn-primary btn-icon" name="add_department" value="1">
            <span class="material-icons md-18">add</span>
            Сохранить отдел
          </button>
        </div>
      </form>
    </div>
    """
    return render(body)

@main_bp.route("/users", methods=["GET", "POST"])  # простая карточка пользователей БД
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
        return redirect(url_for('main.users_view'))

    users = User.query.order_by(User.id.desc()).all()
    rows = "".join(
        f"<tr><td class='col-id'>{u.id}</td><td class='col-text'>{u.fio}</td><td class='col-text'>{u.login}</td><td class='col-text'>{u.organization or ''}</td><td class='col-text'>{u.position or ''}</td><td class='col-text'>{u.note or ''}</td>"
        f"<td class='col-actions'><form method='post'><button class='btn btn-danger btn-compact' name='del_user_{u.id}'><span class='material-icons'>delete</span></button></form></td></tr>"
        for u in users
    )

    body = f"""
    <div class="card">
      <h2 class="card-title">Управление пользователями</h2>
      
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr>
              <th>ID</th><th>ФИО</th><th>Логин</th><th>Организация</th>
              <th>Должность</th><th>Программа</th><th>Действия</th>
            </tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
      
      <h3 class="card-title mt-md">Добавить пользователя</h3>
      <form method="post">
        <div class="config-grid">
          <div class="input-group">
            <label class="input-label">ФИО</label>
            <input name="fio" type="text" class="input-field" required>
          </div>
          <div class="input-group">
            <label class="input-label">Логин</label>
            <input name="login" type="text" class="input-field" required>
          </div>
          <div class="input-group">
            <label class="input-label">Организация</label>
            <input name="organization" type="text" class="input-field">
          </div>
          <div class="input-group">
            <label class="input-label">Должность</label>
            <input name="position" type="text" class="input-field">
          </div>
          <div class="input-group">
            <label class="input-label">Программа</label>
            <input name="note" type="text" class="input-field" placeholder="Карелия-мурманск / СПБ / Предаттестац.подготовка">
          </div>
        </div>
        <div class="btn-group">
          <button type="submit" class="btn btn-primary btn-icon" name="add_user" value="1">
            <span class="material-icons md-18">person_add</span>
            Добавить пользователя
          </button>
        </div>
      </form>
    </div>
    """
    return render(body)

@main_bp.route("/history")
def history_view():
    rows = ProcessHistory.query.order_by(ProcessHistory.id.desc()).limit(200).all()
    trs = "".join(
        f"<tr><td class='col-id'>{h.id}</td><td class='col-date'>{h.received_at.strftime('%d.%m.%Y %H:%M') if h.received_at else ''}</td><td class='col-status'><span class=\"status-{'ok' if h.status=='OK' else ('warn' if h.status=='SKIPPED' else 'error')}\">{h.status}</span></td><td class='col-text'>{h.sender or ''}</td><td class='col-text'>{h.subject or ''}</td><td class='col-text'>{h.filename_in or ''}</td><td class='col-text'>{h.login or ''}</td><td class='col-text'>{h.fio or ''}</td><td class='col-text'>{h.subject_name or ''}</td><td class='col-text'>{h.program_name or ''}</td><td class='col-date'>{h.start_dt.strftime('%d.%m.%Y %H:%M') if h.start_dt else ''}</td><td class='col-text'>{h.saved_path or ''}</td><td class='col-text'>{h.error or ''}</td></tr>"
        for h in rows
    )
    body = f"""
    <div class="card">
      <h2 class="card-title">История обработок</h2>
      <p class="card-content">Последние 200 записей</p>
      
      <div class="table-container">
        <table class="data-table">
          <thead>
            <tr>
              <th>ID</th><th>Получено</th><th>Статус</th><th>Отправитель</th>
              <th>Тема</th><th>Вложение</th><th>Логин</th><th>ФИО</th>
              <th>Предмет</th><th>Программа</th><th>Начало теста</th>
              <th>Путь сохранения</th><th>Ошибка</th>
            </tr>
          </thead>
          <tbody>{trs}</tbody>
        </table>
      </div>
    </div>
    """
    return render(body)

@main_bp.route("/sync-now")
def sync_now():
    try:
        n = MailPoller.check_mail_once()
        flash(f"Обработано вложений: {n}")
    except Exception as e:
        flash(f"Ошибка запуска проверки: {e}")
    return redirect(url_for('main.index'))

@main_bp.route("/api/poller-status")
def poller_status():
    global poller
    cfg = get_cfg()
    
    is_running = poller and poller.is_alive()
    
    data = {
        'running': is_running,
        'started_at': cfg.poller_started_at.isoformat() if cfg.poller_started_at else None,
        'last_check': cfg.poller_last_check.isoformat() if cfg.poller_last_check else None,
        'processed_count': cfg.poller_processed_count or 0,
        'poll_interval': cfg.poll_seconds,
        'next_check_in': 0
    }
    
    if is_running and cfg.poller_last_check:
        next_check = cfg.poller_last_check + timedelta(seconds=cfg.poll_seconds)
        now = datetime.utcnow()
        if next_check > now:
            data['next_check_in'] = int((next_check - now).total_seconds())
    
    # 🔍 Добавьте эту строку для отладки:
    logger.info("Poller status response: %s", data)

    return jsonify(data)

@main_bp.route("/api/user-sync-status")
def user_sync_status():
    global user_syncer
    cfg = get_cfg()
    
    is_running = user_syncer and user_syncer.is_alive()
    
    data = {
        'running': is_running,
        'started_at': cfg.user_sync_started_at.isoformat() if cfg.user_sync_started_at else None,
        'last_run': cfg.user_sync_last_run.isoformat() if cfg.user_sync_last_run else None,
        'added_count': cfg.user_sync_added_count or 0,
        'updated_count': cfg.user_sync_updated_count or 0,
        'sync_interval': 600,  # 10 minutes
        'next_run_in': 0
    }
    
    if is_running and cfg.user_sync_last_run:
        next_run = cfg.user_sync_last_run + timedelta(seconds=data['sync_interval'])
        now = datetime.utcnow()
        if next_run > now:
            data['next_run_in'] = int((next_run - now).total_seconds())
            
    return jsonify(data)