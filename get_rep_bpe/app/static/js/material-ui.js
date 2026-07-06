// Material UI JavaScript для интерактивных элементов

class MaterialUI {
  constructor() {
    this.init();
  }

  init() {
    this.initCustomSelects();
    this.initTabs();
    this.initForms();
  }

  // Кастомизированный селект с поиском
  initCustomSelects() {
    document.querySelectorAll('.custom-select').forEach(select => {
      this.createCustomSelect(select);
    });
  }

  createCustomSelect(originalSelect) {
    const wrapper = document.createElement('div');
    wrapper.className = 'select-wrapper';
    
    const field = document.createElement('div');
    field.className = 'select-field';
    field.textContent = originalSelect.options[originalSelect.selectedIndex]?.text || 'Выберите опцию';
    
    const dropdown = document.createElement('div');
    dropdown.className = 'select-dropdown';
    
    // Поле поиска
    const searchInput = document.createElement('input');
    searchInput.type = 'text';
    searchInput.className = 'select-search';
    searchInput.placeholder = 'Поиск...';
    dropdown.appendChild(searchInput);
    
    // Опции
    const optionsContainer = document.createElement('div');
    Array.from(originalSelect.options).forEach(option => {
      if (option.value) {
        const optionDiv = document.createElement('div');
        optionDiv.className = 'select-option';
        optionDiv.textContent = option.text;
        optionDiv.dataset.value = option.value;
        optionsContainer.appendChild(optionDiv);
      }
    });
    dropdown.appendChild(optionsContainer);
    
    wrapper.appendChild(field);
    wrapper.appendChild(dropdown);
    
    // Заменяем оригинальный select
    originalSelect.style.display = 'none';
    originalSelect.parentNode.insertBefore(wrapper, originalSelect);
    
    // События
    field.addEventListener('click', () => {
      dropdown.classList.toggle('open');
      if (dropdown.classList.contains('open')) {
        searchInput.focus();
      }
    });
    
    // Поиск
    searchInput.addEventListener('input', (e) => {
      const searchTerm = e.target.value.toLowerCase();
      optionsContainer.querySelectorAll('.select-option').forEach(option => {
        const text = option.textContent.toLowerCase();
        option.style.display = text.includes(searchTerm) ? 'block' : 'none';
      });
    });
    
    // Выбор опции
    optionsContainer.addEventListener('click', (e) => {
      if (e.target.classList.contains('select-option')) {
        const value = e.target.dataset.value;
        const text = e.target.textContent;
        
        field.textContent = text;
        originalSelect.value = value;
        dropdown.classList.remove('open');
        searchInput.value = '';
        
        // Показываем все опции
        optionsContainer.querySelectorAll('.select-option').forEach(option => {
          option.style.display = 'block';
        });
        
        // Триггерим событие change
        originalSelect.dispatchEvent(new Event('change'));
      }
    });
    
    // Закрытие при клике вне
    document.addEventListener('click', (e) => {
      if (!wrapper.contains(e.target)) {
        dropdown.classList.remove('open');
      }
    });
  }

  // Инициализация вкладок
  initTabs() {
    document.querySelectorAll('.nav-tab').forEach(tab => {
      tab.addEventListener('click', (e) => {
        // Убираем активный класс у всех вкладок
        document.querySelectorAll('.nav-tab').forEach(t => t.classList.remove('active'));
        // Добавляем активный класс к текущей вкладке
        e.target.classList.add('active');
      });
    });
    
    // Устанавливаем активную вкладку на основе текущего URL
    const currentPath = window.location.pathname;
    document.querySelectorAll('.nav-tab').forEach(tab => {
      if (tab.getAttribute('href') === currentPath) {
        tab.classList.add('active');
      }
    });
  }

  // Улучшения форм
  initForms() {
    // Анимация для полей ввода
    document.querySelectorAll('.input-field').forEach(input => {
      input.addEventListener('focus', () => {
        input.parentElement.classList.add('focused');
      });
      
      input.addEventListener('blur', () => {
        input.parentElement.classList.remove('focused');
      });
    });

    // Подтверждение для опасных действий
    document.querySelectorAll('.btn-danger').forEach(btn => {
      btn.addEventListener('click', (e) => {
        if (!confirm('Вы уверены, что хотите выполнить это действие?')) {
          e.preventDefault();
        }
      });
    });

    // Индикатор загрузки для форм
    document.querySelectorAll('form').forEach(form => {
      form.addEventListener('submit', (e) => {
        const submitBtn = form.querySelector('button[type="submit"], .btn-primary');

        // ПРОБРОС имени/значения кнопки (если есть)
        const active = document.activeElement;
        if (active && active.form === form && active.name) {
          const hidden = document.createElement('input');
          hidden.type = 'hidden';
          hidden.name = active.name;
          hidden.value = active.value;
          form.appendChild(hidden);
        }

        // Отключаем кнопку уже после того, как инпут добавлен
        if (submitBtn) {
          // микрозадержка, чтобы сериализация формы гарантированно увидела поля
          setTimeout(() => {
            submitBtn.disabled = true;
            submitBtn.innerHTML = '<span class="loading"></span> Обработка...';
          }, 0);
        }
      });
    });
  }

  // Показ уведомлений
  static showAlert(message, type = 'info') {
    const alert = document.createElement('div');
    alert.className = `alert alert-${type}`;
    alert.textContent = message;
    
    const container = document.querySelector('.container');
    container.insertBefore(alert, container.firstChild);
    
    // Автоматическое скрытие через 5 секунд
    setTimeout(() => {
      alert.remove();
    }, 5000);
  }

  // Анимация появления карточек
  static animateCards() {
    const cards = document.querySelectorAll('.card');
    cards.forEach((card, index) => {
      card.style.opacity = '0';
      card.style.transform = 'translateY(20px)';
      
      setTimeout(() => {
        card.style.transition = 'all 0.3s ease';
        card.style.opacity = '1';
        card.style.transform = 'translateY(0)';
      }, index * 100);
    });
  }
}

// Инициализация при загрузке страницы
document.addEventListener('DOMContentLoaded', () => {
  new MaterialUI();
  MaterialUI.animateCards();
});

// Экспорт для использования в других скриптах
window.MaterialUI = MaterialUI;