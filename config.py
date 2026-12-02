import os

from pathlib import Path
from requests import get
from utils.env import load_env
from utils.jsonUtils import fromJSON

load_env()


class Config:
    def __init__(self):
        self.TOKEN = os.getenv("TELEGRAM_TOKEN")  # TOKEN DEL BOT
        self.CANALE_LOG = os.getenv("TELEGRAM_LOG_CHANNEL") or None
        if not self.TOKEN:
            raise RuntimeError("TELEGRAM_TOKEN non impostato nell'ambiente o nel file .env")

        self.BOT_INFO = get(f'https://api.telegram.org/bot{self.TOKEN}/getMe', timeout=15)
        bot_info_json = fromJSON(self.BOT_INFO.text)
        if not isinstance(bot_info_json, dict) or not bot_info_json.get('ok') or 'result' not in bot_info_json:
            raise RuntimeError(f"Impossibile ottenere info bot da Telegram getMe: {self.BOT_INFO.text}")
        self.BOT_USERNAME = bot_info_json['result']['username']

LOGQUEUE_PATH = str(Path("secret/logQueue.json").resolve())
LOG_PATH = str(Path("secret/log.txt").resolve())

config = Config()
