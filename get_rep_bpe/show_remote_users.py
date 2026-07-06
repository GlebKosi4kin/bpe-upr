import os
import sys
import csv
from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
import logging

# Добавляем корневую папку проекта в путь Python, чтобы разрешить импорт из 'app'
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

# Теперь мы можем импортировать модели из app.user_sync
from app.user_sync import Student, Application, Organization

# Настраиваем базовое логирование
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def fetch_remote_users_data():
    """
    Подключается к удаленной БД, извлекает студентов с их организациями
    и возвращает их в виде списка.
    """
    # Загружаем переменные окружения из файла .env
    load_dotenv()
    remote_db_url = os.getenv("REMOTE_DATABASE_URL")

    if not remote_db_url:
        logging.error("REMOTE_DATABASE_URL не настроен в файле .env. Выход.")
        return None

    logging.info("Подключение к удаленной базе данных...")
    try:
        remote_engine = create_engine(remote_db_url)
        RemoteSession = sessionmaker(bind=remote_engine)
        remote_session = RemoteSession()
    except Exception as e:
        logging.error(f"Не удалось подключиться к базе данных: {e}")
        return None

    users_data = []
    try:
        logging.info("Извлечение пользователей из удаленной базы данных...")

        # Запрос для выбора логина, ФИО и названия организации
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
            .order_by(Organization.full_name, Student.full_name)
        )
        
        remote_students = remote_session.execute(stmt).all()

        logging.info(f"Успешно извлечено {len(remote_students)} пользователей.")
        users_data = remote_students

    except Exception as e:
        logging.error(f"Произошла ошибка при извлечении данных: {e}")
    finally:
        remote_session.close()
        logging.info("Соединение с базой данных закрыто.")

    return users_data

if __name__ == "__main__":
    print("--- Запуск скрипта для получения данных удаленных пользователей ---")
    fetched_users = fetch_remote_users_data()

    if fetched_users:
        output_filename = "remote_users.csv"
        print(f"\nНайдено {len(fetched_users)} пользователей. Запись в файл {output_filename}...")

        try:
            # Используем кодировку utf-8-sig, чтобы Excel корректно распознавал кириллицу
            with open(output_filename, 'w', newline='', encoding='utf-8-sig') as csvfile:
                # Используем точку с запятой, так как в некоторых региональных настройках Excel
                # ожидает именно этот разделитель для CSV.
                csv_writer = csv.writer(csvfile, delimiter=';')

                # Записываем заголовок
                csv_writer.writerow(['Логин', 'Полное имя', 'Организация'])

                # Записываем строки с данными
                for user in fetched_users:
                    login = user.login or ""
                    full_name = user.full_name or ""
                    org_name = user.organization_name or ""
                    csv_writer.writerow([login, full_name, org_name])
            
            print(f"Данные успешно сохранены в файл {output_filename}")

        except IOError as e:
            print(f"Ошибка при записи в файл: {e}")

    else:
        print("\nНе удалось получить пользователей. Файл не создан.")

    print("\n--- Скрипт завершил работу ---")