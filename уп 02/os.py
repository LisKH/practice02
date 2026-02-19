import os


class Config:
    SECRET_KEY = 'dev-secret-key-12345'  # Можешь изменить
    # ТВОИ НАСТРОЙКИ БД:
    DB_HOST = 'localhost'
    DB_NAME = 'ArleRose'
    DB_USER = 'postgres'
    DB_PASS = '1234'  # Твой пароль
    DB_PORT = '5432'

    # Папки для файлов
    UPLOAD_FOLDER = 'static/images'
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}