"""
HTML templates for the application
"""
from flask import render_template_string, url_for

BASE_TMPL = """
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>BPE обработчик</title>
  <link href="https://fonts.googleapis.com/css2?family=Roboto:wght@300;400;500;700&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="{{ url_for('static', filename='css/material-ui.css') }}">
  <link rel="stylesheet" href="{{ url_for('static', filename='css/material-icons.css') }}">
</head>
<body>
  <header class="app-header">
    <div class="container">
      <h1 class="app-title">BPE обработчик</h1>
      <div class="header-actions">
        <div id="poller-status" class="status-indicator stopped">
          <span class="material-icons">stop_circle</span>
          <span>Опрос почты</span>
        </div>
        <div id="user-sync-status" class="status-indicator stopped">
          <span class="material-icons">stop_circle</span>
          <span>Синхр. польз.</span>
        </div>
        <a href="{{ url_for('main.sync_now') }}" class="btn btn-primary btn-icon">
          <span class="material-icons md-18">refresh</span>
          Проверить почту
        </a>
      </div>
    </div>
  </header>

  <div class="container">
    <nav class="nav-tabs">
      <a href="{{ url_for('main.index') }}" class="nav-tab">Статус</a>
      <a href="{{ url_for('main.config_view') }}" class="nav-tab">Настройки</a>
      <a href="{{ url_for('main.departments_view') }}" class="nav-tab">Отделы</a>
      <a href="{{ url_for('main.programs_view') }}" class="nav-tab">Программы→Отдел</a>
      <a href="{{ url_for('main.users_view') }}" class="nav-tab">Пользователи</a>
      <a href="{{ url_for('main.history_view') }}" class="nav-tab">История</a>
    </nav>

    {% with messages = get_flashed_messages() %}
      {% if messages %}
        {% for m in messages %}
          <div class="alert alert-info">{{ m }}</div>
        {% endfor %}
      {% endif %}
    {% endwith %}

    {{ body|safe }}
  </div>

  <script src="{{ url_for('static', filename='js/material-ui.js') }}"></script>
  <script src="{{ url_for('static', filename='js/components.js') }}"></script>
  <script>
  let pollerInterval = null;
  let userSyncInterval = null;

  function updatePollerStatus() {
    fetch('{{ url_for("main.poller_status") }}')
      .then(response => response.json())
      .then(data => {
        const statusEl = document.getElementById('poller-status');
        let info = '';
        if (data.running) {
          statusEl.className = 'status-indicator running';
          info = `<span class="material-icons">play_circle</span><span>Опрос почты</span>`;
          if (data.next_check_in > 0) {
            info += `<span class="timer-display">след. через ${data.next_check_in}с</span>`;
          }
          scheduleNextUpdate(2000, 'poller');
        } else {
          statusEl.className = 'status-indicator stopped';
          info = '<span class="material-icons">stop_circle</span><span>Опрос почты</span>';
          if (data.started_at === null) {
            if (pollerInterval) {
              clearInterval(pollerInterval);
              pollerInterval = null;
            }
          } else {
            scheduleNextUpdate(10000, 'poller');
          }
        }
        statusEl.innerHTML = info;
      })
      .catch(error => {
        console.error('Ошибка получения статуса поллера:', error);
        scheduleNextUpdate(5000, 'poller');
      });
  }

  function updateUserSyncStatus() {
    fetch('{{ url_for("main.user_sync_status") }}')
      .then(response => response.json())
      .then(data => {
        const statusEl = document.getElementById('user-sync-status');
        let info = '';
        if (data.running) {
          statusEl.className = 'status-indicator running';
          info = `<span class="material-icons">sync</span><span>Синхр. польз.</span>`;
          if (data.next_run_in > 0) {
            info += `<span class="timer-display">след. через ${data.next_run_in}с</span>`;
          }
          scheduleNextUpdate(5000, 'user_sync'); // check every 5s
        } else {
          statusEl.className = 'status-indicator stopped';
          info = '<span class="material-icons">sync_disabled</span><span>Синхр. польз.</span>';
           if (data.started_at === null) {
            if (userSyncInterval) {
              clearInterval(userSyncInterval);
              userSyncInterval = null;
            }
          } else {
            scheduleNextUpdate(10000, 'user_sync');
          }
        }
        statusEl.innerHTML = info;
      })
      .catch(error => {
        console.error('Ошибка получения статуса синхронизации:', error);
        scheduleNextUpdate(10000, 'user_sync');
      });
  }

  function scheduleNextUpdate(ms, type) {
    if (type === 'poller') {
      if (pollerInterval) clearTimeout(pollerInterval);
      pollerInterval = setTimeout(updatePollerStatus, ms);
    } else if (type === 'user_sync') {
      if (userSyncInterval) clearTimeout(userSyncInterval);
      userSyncInterval = setTimeout(updateUserSyncStatus, ms);
    }
  }

  // First run
  updatePollerStatus();
  updateUserSyncStatus();
  </script>
</body>
</html>
"""

def render(body: str):
    return render_template_string(BASE_TMPL, body=body)


def render(body: str):
    return render_template_string(BASE_TMPL, body=body)