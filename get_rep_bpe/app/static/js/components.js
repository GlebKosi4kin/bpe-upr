// Дополнительные компоненты Material UI

class MaterialComponents {
  // Создание модального окна
  static createModal(title, content, actions = []) {
    const modal = document.createElement('div');
    modal.className = 'modal-overlay';
    modal.innerHTML = `
      <div class="modal-content">
        <div class="modal-header">
          <h3 class="modal-title">${title}</h3>
          <button class="modal-close" onclick="this.closest('.modal-overlay').remove()">
            <span class="material-icons">close</span>
          </button>
        </div>
        <div class="modal-body">
          ${content}
        </div>
        <div class="modal-actions">
          ${actions.map(action => `
            <button class="btn ${action.class || 'btn-secondary'}" onclick="${action.onclick || ''}">
              ${action.icon ? `<span class="material-icons md-18">${action.icon}</span>` : ''}
              ${action.text}
            </button>
          `).join('')}
        </div>
      </div>
    `;
    
    document.body.appendChild(modal);
    return modal;
  }

  // Создание уведомления (snackbar)
  static showSnackbar(message, type = 'info', duration = 4000) {
    const snackbar = document.createElement('div');
    snackbar.className = `snackbar snackbar-${type}`;
    
    const icons = {
      success: 'check_circle',
      error: 'error',
      warning: 'warning',
      info: 'info'
    };
    
    snackbar.innerHTML = `
      <span class="material-icons md-18">${icons[type] || icons.info}</span>
      <span class="snackbar-message">${message}</span>
      <button class="snackbar-close" onclick="this.parentElement.remove()">
        <span class="material-icons md-18">close</span>
      </button>
    `;
    
    document.body.appendChild(snackbar);
    
    // Автоматическое скрытие
    setTimeout(() => {
      if (snackbar.parentElement) {
        snackbar.remove();
      }
    }, duration);
    
    return snackbar;
  }

  // Создание карточки с действиями
  static createActionCard(title, content, actions = []) {
    return `
      <div class="card action-card">
        <div class="card-header">
          <h3 class="card-title">${title}</h3>
        </div>
        <div class="card-content">
          ${content}
        </div>
        <div class="card-actions">
          ${actions.map(action => `
            <button class="btn ${action.class || 'btn-secondary'}" onclick="${action.onclick || ''}">
              ${action.icon ? `<span class="material-icons md-18">${action.icon}</span>` : ''}
              ${action.text}
            </button>
          `).join('')}
        </div>
      </div>
    `;
  }

  // Создание прогресс-бара
  static createProgressBar(value = 0, max = 100, label = '') {
    return `
      <div class="progress-container">
        ${label ? `<div class="progress-label">${label}</div>` : ''}
        <div class="progress-bar">
          <div class="progress-fill" style="width: ${(value / max) * 100}%"></div>
        </div>
        <div class="progress-text">${value}/${max}</div>
      </div>
    `;
  }

  // Создание чипа (тега)
  static createChip(text, removable = false, onclick = '') {
    return `
      <div class="chip ${removable ? 'chip-removable' : ''}" ${onclick ? `onclick="${onclick}"` : ''}>
        <span class="chip-text">${text}</span>
        ${removable ? '<span class="material-icons chip-remove">close</span>' : ''}
      </div>
    `;
  }

  // Создание переключателя (switch)
  static createSwitch(id, label, checked = false, onchange = '') {
    return `
      <div class="switch-container">
        <label class="switch-label" for="${id}">${label}</label>
        <div class="switch">
          <input type="checkbox" id="${id}" ${checked ? 'checked' : ''} ${onchange ? `onchange="${onchange}"` : ''}>
          <span class="switch-slider"></span>
        </div>
      </div>
    `;
  }

  // Создание аккордеона
  static createAccordion(items) {
    return `
      <div class="accordion">
        ${items.map((item, index) => `
          <div class="accordion-item">
            <div class="accordion-header" onclick="this.parentElement.classList.toggle('active')">
              <span class="accordion-title">${item.title}</span>
              <span class="material-icons accordion-icon">expand_more</span>
            </div>
            <div class="accordion-content">
              <div class="accordion-body">
                ${item.content}
              </div>
            </div>
          </div>
        `).join('')}
      </div>
    `;
  }
}

// Экспорт для использования
window.MaterialComponents = MaterialComponents;