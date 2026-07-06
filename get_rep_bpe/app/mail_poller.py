"""
Email polling functionality
"""
import time
import imaplib
import email
from email.message import Message
from datetime import datetime
from pathlib import Path
import threading
import logging
from flask import current_app
from . import db
from .models import AppConfig, ProcessHistory
from .utils import decode_mime_words, build_save_path, unique_filename
from .document_processor import process_docx
from .user_sync import get_exam_export_folder_for_login

logger = logging.getLogger("yandex_exam_processor")

def get_cfg() -> AppConfig:
    cfg = AppConfig.query.first()
    if cfg is None:
        cfg = AppConfig()
        db.session.add(cfg)
        db.session.commit()
    return cfg

def get_imap_boxes() -> list[str]:
    """
    Возвращает список почтовых папок для обхода.
    Читает из IMAP_BOXES (переменная окружения), по умолчанию ['INBOX'].
    """
    from .config import IMAP_BOXES
    return IMAP_BOXES or ["INBOX"]

class MailPoller(threading.Thread):
    def __init__(self, app):
        super().__init__(daemon=True)
        self._stop_event = threading.Event()
        self.app = app

    def stop(self):
        self._stop_event.set()

    def run(self):
        with self.app.app_context():
            cfg = get_cfg()
            logger.info("Mail poller started (interval: %ss)", cfg.poll_seconds)
            while not self._stop_event.is_set():
                try:
                    processed = self.check_mail_once()
                    # Обновляем статистику
                    cfg = get_cfg()
                    cfg.poller_last_check = datetime.utcnow()
                    if processed > 0:
                        cfg.poller_processed_count = (cfg.poller_processed_count or 0) + processed
                    db.session.commit()
                except Exception as e:
                    logger.exception("Ошибка проверки почты: %s", e)

                # Ждём, но прерываемся, если stop() был вызван
                if self._stop_event.wait(timeout=get_cfg().poll_seconds):
                    logger.info("Mail poller received stop signal. Exiting...")
                    break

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
            from . import create_app
            app = create_app()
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

                            # Новая логика: получаем кастомную папку
                            custom_folder = get_exam_export_folder_for_login(result["login"])

                            if custom_folder:
                                logger.info(f"Для логина '{result['login']}' найдена папка '{custom_folder}'. Используется для сохранения.")
                            else:
                                logger.info(f"Для логина '{result['login']}' кастомная папка не найдена. Используется распределение по отделам.")

                            save_dir = build_save_path(
                                result["subject_name"],
                                result["program_name"],
                                result["login"],
                                result["start_dt"],
                                base_dir,
                                custom_folder=custom_folder # Передаем ее в функцию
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